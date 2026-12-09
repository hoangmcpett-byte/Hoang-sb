"""Gọi ffprobe/ffmpeg thật. Chỉ cho phép giao thức file để file tải lên không kéo dữ liệu mạng."""
import json
import subprocess
import tempfile
import time
from pathlib import Path

from services.errors import Cancelled, ServiceError

SAFE_INPUT = ["-protocol_whitelist", "file,pipe,fd"]
BLOCKED_FORMATS = {"hls", "applehttp", "concat", "dash", "webm_dash_manifest", "sdp", "rtsp", "image2", "tty", "lavfi"}


def probe(path: Path) -> dict:
    cmd = ["ffprobe", "-v", "error", *SAFE_INPUT, "-print_format", "json", "-show_format", "-show_streams", str(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise ServiceError("bad_media", "Không đọc được file media (quá thời gian).")
    if out.returncode != 0:
        raise ServiceError("bad_media", "File không phải video/âm thanh hợp lệ hoặc đã hỏng.")
    data = json.loads(out.stdout or "{}")
    names = set(data.get("format", {}).get("format_name", "").split(","))
    if names & BLOCKED_FORMATS:
        raise ServiceError("bad_media", "Định dạng này không được hỗ trợ.")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        raise ServiceError("bad_media", "File không có luồng video hoặc âm thanh.")
    info = {
        "duration_ms": int(float(data.get("format", {}).get("duration", 0) or 0) * 1000),
        "has_video": video is not None,
        "has_audio": audio is not None,
        "video_codec": video.get("codec_name") if video else None,
        "audio_codec": audio.get("codec_name") if audio else None,
        "width": video.get("width") if video else None,
        "height": video.get("height") if video else None,
    }
    if video:
        rotation = next((int(float(d["rotation"])) for d in video.get("side_data_list", []) if "rotation" in d), 0)
        if rotation % 180 != 0:  # video quay dọc từ điện thoại
            info["width"], info["height"] = info["height"], info["width"]
    return info


def run(args: list[str], cwd: Path | None = None, duration_ms: int = 0, job=None, timeout: int = 3 * 3600):
    """Chạy ffmpeg. Tiến độ lấy từ -progress của chính ffmpeg, không ước lượng."""
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error", "-progress", "pipe:1", "-nostats", *args]
    started = time.monotonic()
    with tempfile.TemporaryFile(mode="w+") as errors:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=errors, text=True)
        try:
            for line in proc.stdout:
                if job is not None:
                    job.check()
                    if duration_ms > 0 and line.startswith("out_time_us="):
                        value = line.split("=", 1)[1].strip()
                        if value.isdigit():
                            job.progress(min(int(value) / 1000 / duration_ms, 1.0))
                if time.monotonic() - started > timeout:
                    raise ServiceError("timeout", "FFmpeg xử lý quá thời gian cho phép.")
            proc.wait(timeout=60)
        except (Cancelled, ServiceError):
            proc.kill()
            raise
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        if proc.returncode != 0:
            errors.seek(0)
            tail = " | ".join(errors.read().strip().splitlines()[-4:])
            if cwd is not None:
                tail = tail.replace(str(cwd), ".")
            raise ServiceError("ffmpeg_failed", f"FFmpeg lỗi: {tail[:600]}", 500)
