"""Nối request đã kiểm tra với dịch vụ xử lý. Kiểm tra cấu hình ngay khi nhận, không để job chờ rồi mới lỗi."""
from pathlib import Path

from services import asr, ffmpeg, render, speech, translate, tts
from services.errors import ServiceError


def _file(storage, file_id: str) -> dict:
    record = storage.file(file_id)
    if record is None:
        raise ServiceError("file_not_found", "File trên máy chủ không còn. Hãy tải lên lại.", 404)
    return record


def _publish(storage, project_id: str, path: Path, name: str) -> dict:
    info = ffmpeg.probe(path) if path.suffix != ".zip" else {}
    record = storage.add_file(project_id, name, path, info)
    return {"file_id": record["id"], "filename": name, "size": record["size"],
            "duration_ms": info.get("duration_ms")}


def transcribe(app, req):
    asr.require(app.settings, req.engine)
    record = _file(app.storage, req.file_id)
    language = None if req.language == "auto" else req.language.split("-")[0]
    return app.queue.submit(record["project_id"], "transcribe", lambda job, wd: asr.transcribe(
        app.settings, job, Path(record["path"]), req.engine, language, wd))


def translate_job(app, req):
    translate.require(app.settings)
    segments = [s.model_dump() for s in req.segments]
    return app.queue.submit(req.project_id, "translate", lambda job, wd: translate.translate(
        app.settings, job, segments, req.source_lang, req.target_lang, req.style))


def speech_job(app, req):
    tts.provider(app.settings, req.provider).require()
    params = req.model_dump()

    def work(job, wd):
        job.stage("Đang tạo giọng đọc", 0.0, 1.0)
        output, stats, archive = speech.create(app.settings, job, params, wd)
        result = {**_publish(app.storage, req.project_id, output, f"giong-doc.{req.format}"), **stats}
        if archive:
            result["segments_zip"] = _publish(app.storage, req.project_id, archive, "tung-doan.zip")
        return result

    return app.queue.submit(req.project_id, "tts", work)


def render_job(app, req):
    video = _file(app.storage, req.video_file_id)
    voice = _file(app.storage, req.voice_file_id) if req.voice_file_id else None
    if req.burn_subtitles and not req.segments:
        raise ServiceError("bad_request", "Đã bật phụ đề nhưng chưa có đoạn phụ đề nào.")
    params = req.model_dump()

    def work(job, wd):
        job.stage("Đang ghép và mã hoá video", 0.0, 1.0)
        out = render.render(job, Path(video["path"]), Path(voice["path"]) if voice else None, params, wd)
        return _publish(app.storage, video["project_id"], out, f"hoang-sub.{req.container}")

    return app.queue.submit(video["project_id"], "render", work)


def convert_audio(app, req):
    record = _file(app.storage, req.file_id)
    if not record["info"].get("has_audio"):
        raise ServiceError("no_audio", "File không có âm thanh.")
    codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", "192k"], "wav": ["-c:a", "pcm_s16le"],
             "m4a": ["-c:a", "aac", "-b:a", "192k"]}[req.format]

    def work(job, wd):
        job.stage("Đang chuyển đổi âm thanh", 0.0, 1.0)
        out = wd / f"converted.{req.format}"
        ffmpeg.run([*ffmpeg.SAFE_INPUT, "-i", record["path"], "-vn", *codec, str(out)],
                   duration_ms=record["info"].get("duration_ms", 0), job=job)
        return _publish(app.storage, record["project_id"], out, Path(record["name"]).stem + f".{req.format}")

    return app.queue.submit(record["project_id"], "convert", work)
