"""Tạo giọng đọc cho văn bản hoặc cho từng đoạn phụ đề rồi ghép đúng mốc thời gian."""
import hashlib
import re
import wave
import zipfile
from pathlib import Path

from services import ffmpeg, tts
from services.errors import ServiceError

RATE = 44100
MAX_FIT_TEMPO = 1.6


def chunks(text: str, limit: int) -> list[str]:
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?。！？\n])\s*", text.strip()):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            parts, current = parts + ([current] if current else []) + [sentence[:cut]], ""
            sentence = sentence[cut:].strip()
        if current and len(current) + len(sentence) + 1 > limit:
            parts.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return parts + ([current] if current else [])


def _to_pcm(source: Path, target: Path, tempo: float = 1.0):
    filters = ["-af", f"atempo={tempo:.4f}"] if tempo > 1.001 else []
    ffmpeg.run(["-i", str(source), *filters, "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(target)])


def _read(path: Path):
    import numpy as np
    with wave.open(str(path), "rb") as reader:
        return np.frombuffer(reader.readframes(reader.getnframes()), dtype=np.int16)


def _write(path: Path, samples):
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(samples.tobytes())


def _encode(source: Path, fmt: str, workdir: Path) -> Path:
    if fmt == "wav":
        return source
    out = workdir / "speech.mp3"
    ffmpeg.run(["-i", str(source), "-c:a", "libmp3lame", "-b:a", "192k", str(out)])
    return out


def _synth(provider, job, text, voice, speed, workdir) -> Path:
    key = hashlib.sha1(text.encode()).hexdigest()
    out = workdir / f"tts_{key}{provider.extension}"
    if not out.exists():
        provider.synthesize(job, text, voice, speed, out)
    return out


def create(settings, job, params: dict, workdir: Path) -> tuple[Path, dict, Path | None]:
    import numpy as np

    provider = tts.provider(settings, params["provider"])
    provider.require()
    low, high = provider.speed_range
    speed = min(max(params["speed"], low), high)
    voice, fmt = params["voice_id"], params["format"]
    segments = params.get("segments")

    if not segments:
        pieces = chunks(params["text"], provider.max_chars)
        clips = []
        for index, piece in enumerate(pieces):
            job.check()
            pcm = workdir / f"part{index}.wav"
            _to_pcm(_synth(provider, job, piece, voice, speed, workdir), pcm)
            clips.append(_read(pcm))
            job.progress((index + 1) / len(pieces) * 0.95)
        mixed = workdir / "speech.wav"
        _write(mixed, np.concatenate(clips))
        return _encode(mixed, fmt, workdir), {"clips": len(pieces), "sped_up": 0, "overflow": 0}, None

    spoken = sorted((s for s in segments if s["text"].strip()), key=lambda s: s["start_ms"])
    if not spoken:
        raise ServiceError("bad_request", "Phụ đề không có nội dung để đọc.")
    placed, sped_up, overflow = [], 0, 0
    for index, seg in enumerate(spoken):
        job.check()
        raw = _synth(provider, job, seg["text"].replace("\n", " "), voice, speed, workdir)
        pcm = workdir / f"seg{index:05d}.wav"
        _to_pcm(raw, pcm)
        samples = _read(pcm)
        next_start = spoken[index + 1]["start_ms"] if index + 1 < len(spoken) else None
        if next_start is not None and next_start > seg["start_ms"]:
            slot = max(seg["end_ms"], next_start) - seg["start_ms"]
            length = len(samples) * 1000 / RATE
            if length > slot + 50:
                if params.get("fit_to_timing", True):
                    tempo = min(length / slot, MAX_FIT_TEMPO)
                    faster = workdir / f"seg{index:05d}f.wav"
                    _to_pcm(pcm, faster, tempo)
                    samples, pcm = _read(faster), faster
                    sped_up += 1
                if len(samples) * 1000 / RATE > slot + 50:
                    overflow += 1
        placed.append((seg["start_ms"] * RATE // 1000, pcm, len(samples)))
        job.progress((index + 1) / len(spoken) * 0.9)

    total = max(max(offset + n for offset, _, n in placed), max(s["end_ms"] for s in segments) * RATE // 1000)
    timeline = np.zeros(total, dtype=np.int16)
    for offset, path, n in placed:
        window = timeline[offset:offset + n].astype(np.int32) + _read(path)
        timeline[offset:offset + n] = np.clip(window, -32768, 32767).astype(np.int16)
    mixed = workdir / "speech.wav"
    _write(mixed, timeline)

    archive = None
    if params.get("include_segments"):
        archive = workdir / "segments.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            for index, (_, path, _) in enumerate(placed):
                bundle.write(path, f"{index + 1:04d}.wav")
    return _encode(mixed, fmt, workdir), {"clips": len(placed), "sped_up": sped_up, "overflow": overflow}, archive
