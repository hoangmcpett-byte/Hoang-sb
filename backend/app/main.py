"""HOANG SUB backend."""
import asyncio
import contextlib
import hmac
import logging
import shutil

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from api import library, processing, uploads
from app.config import Settings
from services.errors import ServiceError
from services.storage import Storage
from workers.queue import JobQueue

VERSION = "1.0.0"


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _authorized(request: Request) -> bool:
    settings = request.app.state.settings
    if not settings.api_token:
        return settings.allow_no_auth
    header = request.headers.get("authorization", "")
    return header.startswith("Bearer ") and hmac.compare_digest(header[7:].encode(), settings.api_token.encode())


def require_token(request: Request):
    if not _authorized(request):
        raise ServiceError("unauthorized", "Token không đúng hoặc chưa nhập.", 401)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    if not settings.api_token and not settings.allow_no_auth:
        raise RuntimeError("Phải đặt API_TOKEN (hoặc ALLOW_NO_AUTH=1 khi chỉ chạy thử trên máy mình).")

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.storage = Storage(settings.data_dir)
        app.state.queue = JobQueue(settings, app.state.storage)

        async def cleanup():
            while True:
                app.state.storage.purge_older_than(settings.retention_days)
                await asyncio.sleep(3600)

        task = asyncio.create_task(cleanup())
        yield
        task.cancel()
        app.state.queue.shutdown()
        app.state.storage.close()

    app = FastAPI(title="HOANG SUB API", version=VERSION, lifespan=lifespan)
    app.state.settings = settings

    @app.exception_handler(ServiceError)
    async def service_error(request, exc: ServiceError):
        return _error(exc.status, exc.code, settings.scrub(exc.message))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc: RequestValidationError):
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"][1:])
        return _error(422, "invalid_input", f"Dữ liệu không hợp lệ ({where}: {first['msg']}).")

    @app.exception_handler(Exception)
    async def unexpected(request, exc: Exception):
        logging.getLogger("hoangsub").error("unhandled: %s", settings.scrub(repr(exc)))
        return _error(500, "internal", "Lỗi máy chủ.")

    @app.get("/api/status")
    def status(request: Request):
        ok = _authorized(request)
        data = {"service": "hoang-sub", "version": VERSION, "authorized": ok}
        if ok:
            data["ffmpeg"] = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
            data["max_upload_mb"] = settings.max_upload_mb
        return data

    @app.post("/api/vbee/callback")
    def vbee_callback():
        # Vbee bắt buộc có webhook; kết quả được lấy bằng cách hỏi trạng thái nên ở đây chỉ xác nhận.
        return {"ok": True}

    for module in (uploads, processing, library):
        app.include_router(module.router, prefix="/api", dependencies=[Depends(require_token)])
    return app


def __getattr__(name):
    # Cho phép `uvicorn app.main:app` mà test vẫn import được create_app không cần biến môi trường.
    if name == "app":
        return create_app()
    raise AttributeError(name)
