"""Dự án trên máy chủ, tải file kết quả, thông tin nhà cung cấp."""
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from services import asr, render, translate, tts
from services.errors import ServiceError

router = APIRouter()


@router.get("/providers")
def providers(request: Request):
    settings = request.app.state.settings
    return {"asr": asr.engines(settings), "translate": translate.status(settings),
            "tts": [cls(settings).info() for cls in tts.PROVIDERS.values()],
            "resolutions": list(render.RESOLUTIONS), "containers": ["mp4", "mov"]}


@router.get("/projects")
def projects(request: Request):
    rows = request.app.state.storage.execute(
        "SELECT p.id, p.name, p.updated, "
        "(SELECT COUNT(*) FROM files f WHERE f.project_id=p.id) AS files, "
        "(SELECT COALESCE(SUM(size),0) FROM files f WHERE f.project_id=p.id) AS bytes "
        "FROM projects p ORDER BY p.updated DESC")
    return {"projects": [dict(r) for r in rows]}


@router.delete("/projects/{project_id}")
def delete(request: Request, project_id: str):
    app = request.app.state
    if app.storage.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
        raise ServiceError("project_not_found", "Không tìm thấy dự án trên máy chủ.", 404)
    for row in app.storage.execute("SELECT id FROM jobs WHERE project_id=?", (project_id,)):
        app.queue.cancel(row["id"])
    app.storage.delete_project(project_id)
    return {"deleted": project_id}


@router.get("/files/{file_id}")
def download(request: Request, file_id: str):
    record = request.app.state.storage.file(file_id)
    if record is None:
        raise ServiceError("file_not_found", "File không còn trên máy chủ.", 404)
    return FileResponse(record["path"], filename=record["name"], media_type="application/octet-stream")
