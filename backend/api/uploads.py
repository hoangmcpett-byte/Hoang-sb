"""Upload một lần (multipart) hoặc chia khối, tiếp tục được khi mất kết nối."""
import shutil
import threading
import time
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, File, Form, Query, Request, UploadFile

from models.schemas import PROJECT_ID, UploadInit
from services import ffmpeg
from services.errors import ServiceError
from services.storage import new_id

VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp", ".ts", ".flv"}
AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
CHUNK = 4 * 1024 * 1024

router = APIRouter()
_locks: dict[str, threading.Lock] = {}


def _check(app, filename: str, size: int) -> str:
    name = PurePosixPath(filename.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in VIDEO | AUDIO:
        raise ServiceError("unsupported_format", f"Định dạng '{suffix or '?'}' không được hỗ trợ.", 415)
    if size > app.settings.max_upload_mb * 1024 * 1024:
        raise ServiceError("too_large", f"File vượt giới hạn {app.settings.max_upload_mb} MB của máy chủ.", 413)
    if shutil.disk_usage(app.storage.root).free < size * 2:
        raise ServiceError("disk_full", "Máy chủ không đủ dung lượng trống.", 507)
    return name


def _finalize(app, part: Path, name: str, project_id: str) -> dict:
    named = part.with_name(part.name + Path(name).suffix.lower())
    part.rename(named)
    try:
        info = ffmpeg.probe(named)
        return app.storage.add_file(project_id, name, named, info)
    finally:
        named.unlink(missing_ok=True)


def _public(record: dict) -> dict:
    return {"file_id": record["id"], "filename": record["name"], "size": record["size"], "info": record["info"]}


@router.post("/upload")
def upload(request: Request, file: UploadFile = File(...), project_id: str = Form(..., pattern=PROJECT_ID)):
    app = request.app.state
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if size == 0:
        raise ServiceError("empty_file", "File rỗng.")
    name = _check(app, file.filename or "", size)
    part = app.storage.uploads_dir / new_id()
    with part.open("wb") as target:
        shutil.copyfileobj(file.file, target)
    app.storage.touch_project(project_id)
    return _public(_finalize(app, part, name, project_id))


def _state(app, upload_id: str) -> tuple[dict, int]:
    row = app.storage.one("SELECT * FROM uploads WHERE id=?", (upload_id,))
    if row is None:
        raise ServiceError("upload_not_found", "Phiên tải lên không còn.", 404)
    if row["file_id"]:
        return dict(row), row["size"]
    part = app.storage.uploads_dir / upload_id
    return dict(row), part.stat().st_size if part.exists() else 0


def _status(app, row: dict, received: int) -> dict:
    record = app.storage.file(row["file_id"]) if row["file_id"] else None
    return {"upload_id": row["id"], "received": received, "size": row["size"], "chunk_size": CHUNK,
            "complete": record is not None, "file": _public(record) if record else None}


@router.post("/upload/init")
def init(request: Request, body: UploadInit):
    app = request.app.state
    name = _check(app, body.filename, body.size)
    upload_id = new_id()
    (app.storage.uploads_dir / upload_id).touch()
    app.storage.touch_project(body.project_id, body.project_name)
    app.storage.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?)",
                        (upload_id, body.project_id, name, body.size, time.time(), None))
    return _status(app, *_state(app, upload_id))


@router.get("/upload/{upload_id}")
def progress(request: Request, upload_id: str):
    app = request.app.state
    return _status(app, *_state(app, upload_id))


@router.put("/upload/{upload_id}")
async def append(request: Request, upload_id: str, offset: int = Query(..., ge=0)):
    app = request.app.state
    _state(app, upload_id)
    lock = _locks.setdefault(upload_id, threading.Lock())
    if not lock.acquire(blocking=False):
        raise ServiceError("busy", "Khối trước của file này đang được ghi.", 409)
    try:
        row, received = _state(app, upload_id)
        if row["file_id"]:
            return _status(app, row, received)
        if offset != received:
            raise ServiceError("offset_mismatch", f"Máy chủ đã nhận {received} byte.", 409)
        part = app.storage.uploads_dir / upload_id
        with part.open("ab") as target:
            async for chunk in request.stream():
                received += len(chunk)
                if received > row["size"]:
                    target.truncate(offset)
                    raise ServiceError("too_large", "Dữ liệu nhiều hơn dung lượng đã khai báo.", 413)
                target.write(chunk)
        if received == row["size"]:
            try:
                record = _finalize(app, part, row["name"], row["project_id"])
            except ServiceError:
                app.storage.execute("DELETE FROM uploads WHERE id=?", (upload_id,))
                raise
            app.storage.execute("UPDATE uploads SET file_id=? WHERE id=?", (record["id"], upload_id))
        return _status(app, *_state(app, upload_id))
    finally:
        lock.release()
