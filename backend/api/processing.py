from fastapi import APIRouter, Request

from models import schemas
from services import tts
from services.errors import ServiceError
from workers import tasks

router = APIRouter()


@router.post("/transcribe", status_code=202)
def transcribe(request: Request, body: schemas.TranscribeRequest):
    return tasks.transcribe(request.app.state, body)


@router.post("/translate", status_code=202)
def translate(request: Request, body: schemas.TranslateRequest):
    return tasks.translate_job(request.app.state, body)


@router.post("/tts", status_code=202)
def speak(request: Request, body: schemas.TtsRequest):
    return tasks.speech_job(request.app.state, body)


@router.get("/tts/voices")
def voices(request: Request, provider: str, language: str | None = None):
    engine = tts.provider(request.app.state.settings, provider)
    return {"provider": provider, "voices": engine.voices(language)}


@router.post("/render", status_code=202)
def render(request: Request, body: schemas.RenderRequest):
    return tasks.render_job(request.app.state, body)


@router.post("/convert/audio", status_code=202)
def convert(request: Request, body: schemas.ConvertAudioRequest):
    return tasks.convert_audio(request.app.state, body)


@router.get("/jobs/{job_id}")
def job(request: Request, job_id: str):
    data = request.app.state.queue.get(job_id)
    if data is None:
        raise ServiceError("job_not_found", "Không tìm thấy công việc.", 404)
    return data


@router.delete("/jobs/{job_id}")
def cancel(request: Request, job_id: str):
    job(request, job_id)
    return {"cancelled": request.app.state.queue.cancel(job_id)}
