"""Nhận diện giọng nói. Ba engine: faster-whisper, sherpa-onnx Whisper, API kiểu OpenAI."""
import importlib.util
import threading
import wave
from pathlib import Path

from services import ffmpeg, http
from services.errors import NotConfigured, ServiceError

_cache: dict = {}
_lock = threading.Lock()

# API kiểu OpenAI trả tên tiếng Anh của ngôn ngữ trong verbose_json; phần còn lại của app dùng mã ISO.
LANGUAGE_CODES = {name: code for code, name in (pair.split(":") for pair in (
    "af:afrikaans ar:arabic bg:bulgarian bn:bengali ca:catalan cs:czech cy:welsh da:danish de:german "
    "el:greek en:english es:spanish et:estonian fa:persian fi:finnish fr:french he:hebrew hi:hindi "
    "hr:croatian hu:hungarian hy:armenian id:indonesian is:icelandic it:italian ja:japanese km:khmer "
    "ko:korean lo:lao lt:lithuanian lv:latvian mk:macedonian mn:mongolian ms:malay my:myanmar ne:nepali "
    "nl:dutch no:norwegian pl:polish pt:portuguese ro:romanian ru:russian sk:slovak sl:slovenian "
    "sr:serbian sv:swedish sw:swahili ta:tamil te:telugu th:thai tl:tagalog tr:turkish uk:ukrainian "
    "ur:urdu vi:vietnamese zh:chinese").split())}


def language_code(value: str | None) -> str | None:
    """Đổi "english" hoặc "en" thành "en". Không nhận ra thì trả None."""
    value = (value or "").strip().lower()
    if value in LANGUAGE_CODES:
        return LANGUAGE_CODES[value]
    return value if 2 <= len(value) <= 3 and value.isalpha() else None


def engines(settings) -> list[dict]:
    fw = importlib.util.find_spec("faster_whisper") is not None
    sherpa_ok = (importlib.util.find_spec("sherpa_onnx") is not None
                 and bool(settings.sherpa_whisper_dir) and Path(settings.sherpa_whisper_dir).is_dir()
                 and bool(settings.silero_vad_path) and Path(settings.silero_vad_path).is_file())
    api_ok = bool(settings.asr_base_url and settings.asr_api_key)
    return [
        {"id": "faster-whisper", "name": f"Whisper trên máy chủ ({Path(settings.whisper_model).name})",
         "configured": fw, "reason": None if fw else "Máy chủ chưa cài faster-whisper."},
        {"id": "sherpa-whisper", "name": "Whisper ONNX (sherpa)", "configured": sherpa_ok,
         "reason": None if sherpa_ok else "Chưa đặt SHERPA_WHISPER_DIR và SILERO_VAD_PATH."},
        {"id": "openai-api", "name": f"API nhận diện ({settings.asr_model})", "configured": api_ok,
         "reason": None if api_ok else "Chưa đặt ASR_BASE_URL và ASR_API_KEY."},
    ]


def require(settings, engine: str):
    info = next((e for e in engines(settings) if e["id"] == engine), None)
    if info is None:
        raise ServiceError("bad_request", "Phương pháp nhận diện không tồn tại.")
    if not info["configured"]:
        raise NotConfigured(info["reason"])


def transcribe(settings, job, source: Path, engine: str, language: str | None, workdir: Path) -> dict:
    require(settings, engine)
    wav = workdir / "audio16k.wav"
    job.stage("Đang tách âm thanh", 0.0, 0.1)
    info = ffmpeg.probe(source)
    if not info["has_audio"]:
        raise ServiceError("no_audio", "Video không có âm thanh để nhận diện.")
    ffmpeg.run([*ffmpeg.SAFE_INPUT, "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
               duration_ms=info["duration_ms"], job=job)
    job.stage("Đang nhận diện giọng nói", 0.1, 1.0)
    runner = {"faster-whisper": _faster_whisper, "sherpa-whisper": _sherpa, "openai-api": _openai}[engine]
    result = runner(settings, job, wav, language, workdir)
    result["segments"] = [s for s in result["segments"] if s["text"] and s["end_ms"] > s["start_ms"]]
    if not result["segments"]:
        raise ServiceError("no_speech", "Không phát hiện được lời nói trong file.")
    return result


def _faster_whisper(settings, job, wav, language, workdir) -> dict:
    from faster_whisper import WhisperModel

    with _lock:
        if "fw" not in _cache:
            try:
                _cache["fw"] = WhisperModel(settings.whisper_model, device="auto", compute_type="int8")
            except Exception as exc:
                raise ServiceError("model_unavailable",
                                   f"Không tải được mô hình Whisper '{Path(settings.whisper_model).name}' "
                                   f"({type(exc).__name__}). Kiểm tra mạng của máy chủ hoặc WHISPER_MODEL.", 503)
        model = _cache["fw"]
    segments, info = model.transcribe(str(wav), language=language, vad_filter=True)
    out = []
    for seg in segments:
        job.check()
        out.append({"start_ms": int(seg.start * 1000), "end_ms": int(seg.end * 1000), "text": seg.text.strip()})
        if info.duration:
            job.progress(seg.end / info.duration)
    return {"language": info.language, "segments": out}


def _sherpa(settings, job, wav, language, workdir) -> dict:
    import numpy as np
    import sherpa_onnx

    root = Path(settings.sherpa_whisper_dir)

    def pick(kind: str) -> str:
        found = sorted(root.glob(f"*{kind}*.int8.onnx")) or sorted(root.glob(f"*{kind}*.onnx"))
        if not found:
            raise NotConfigured(f"Thiếu file {kind} trong SHERPA_WHISPER_DIR.")
        return str(found[0])

    tokens = next(root.glob("*tokens.txt"), None)
    if tokens is None:
        raise NotConfigured("Thiếu tokens.txt trong SHERPA_WHISPER_DIR.")
    recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
        encoder=pick("encoder"), decoder=pick("decoder"), tokens=str(tokens), language=language or "",
        task="transcribe", num_threads=2)
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = settings.silero_vad_path
    config.silero_vad.min_silence_duration = 0.25
    config.silero_vad.max_speech_duration = 8
    config.sample_rate = 16000
    vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
    window = config.silero_vad.window_size

    out, detected = [], language
    with wave.open(str(wav), "rb") as reader:
        total = reader.getnframes()
        done = 0

        def drain():
            nonlocal detected
            while not vad.empty():
                start = vad.front.start
                samples = np.array(vad.front.samples, dtype=np.float32)
                vad.pop()
                stream = recognizer.create_stream()
                stream.accept_waveform(16000, samples)
                recognizer.decode_stream(stream)
                detected = detected or stream.result.lang.strip("<|>") or None
                out.append({"start_ms": start * 1000 // 16000,
                            "end_ms": (start + len(samples)) * 1000 // 16000,
                            "text": stream.result.text.strip()})

        while True:
            frames = reader.readframes(window)
            if not frames:
                break
            job.check()
            chunk = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768
            done += len(chunk)
            if len(chunk) < window:
                chunk = np.pad(chunk, (0, window - len(chunk)))
            vad.accept_waveform(chunk)
            drain()
            job.progress(done / max(total, 1))
        vad.flush()
        drain()
    return {"language": detected, "segments": out}


def _openai(settings, job, wav, language, workdir) -> dict:
    mp3 = workdir / "audio.mp3"
    ffmpeg.run(["-i", str(wav), "-b:a", "48k", str(mp3)], job=job)
    if mp3.stat().st_size > 25 * 1024 * 1024:
        raise ServiceError("too_large", "Âm thanh dài hơn giới hạn 25 MB của API. Hãy dùng Whisper trên máy chủ.")
    data = {"model": settings.asr_model, "response_format": "verbose_json"}
    if language:
        data["language"] = language
    response = http.request(settings, "POST", settings.asr_base_url.rstrip("/") + "/audio/transcriptions",
                            service="API nhận diện", timeout=600,
                            headers={"Authorization": f"Bearer {settings.asr_api_key}"},
                            data=data, files={"file": ("audio.mp3", mp3.read_bytes(), "audio/mpeg")})
    try:
        body = response.json()
        segments = [{"start_ms": int(s["start"] * 1000), "end_ms": int(s["end"] * 1000), "text": s["text"].strip()}
                    for s in body["segments"]]
    except (ValueError, KeyError, TypeError):
        raise ServiceError("provider_error", "API nhận diện không trả về mốc thời gian (cần verbose_json).", 502)
    return {"language": language_code(body.get("language")) or language, "segments": segments}
