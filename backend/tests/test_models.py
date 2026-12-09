"""Chạy mô hình giọng nói THẬT. Đặt HOANGSUB_MODELS tới thư mục chứa mô hình đã giải nén."""
import os
from pathlib import Path

import pytest
from conftest import ff, upload, wait

from services import ffmpeg

ROOT = Path(os.environ.get("HOANGSUB_MODELS", "/nonexistent"))
pytestmark = pytest.mark.skipif(not (ROOT / "silero_vad.onnx").exists(), reason="chưa có mô hình giọng nói")


@pytest.fixture
def real(make_client, tmp_path):
    piper = tmp_path / "piper"
    piper.mkdir()
    for folder in ROOT.glob("vits-piper-*"):
        if folder.is_dir():
            (piper / folder.name).symlink_to(folder)
    return make_client(piper_voices_dir=str(piper), sherpa_whisper_dir=str(ROOT / "sherpa-onnx-whisper-tiny"),
                       silero_vad_path=str(ROOT / "silero_vad.onnx"))


def test_real_voices(real):
    voices = real.get("/api/tts/voices", params={"provider": "piper", "language": "vi"}).json()["voices"]
    assert [v["name"] for v in voices] == ["vi_VN-vais1000-medium"] and voices[0]["gender"] is None


def test_full_pipeline_tts_asr_render(real, tmp_path):
    # 1) đọc phụ đề tiếng Anh bằng giọng Piper thật
    lines = [{"start_ms": 500, "end_ms": 3500, "text": "Hello, my name is John."},
             {"start_ms": 5000, "end_ms": 8000, "text": "Today the weather is very nice."}]
    job = wait(real, real.post("/api/tts", json={
        "project_id": "e2e", "provider": "piper", "voice_id": "vits-piper-en_US-lessac-low",
        "format": "wav", "segments": lines}), timeout=300)
    assert job["status"] == "completed", job
    speech = tmp_path / "speech.wav"
    speech.write_bytes(real.get(f"/api/files/{job['result']['file_id']}").content)

    # 2) làm video nguồn có đúng đoạn lời đó
    source = tmp_path / "talk.mp4"
    ff("-f", "lavfi", "-i", "color=c=black:s=360x640:r=25", "-i", str(speech), "-shortest",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(source))
    video = upload(real, source, "e2e")

    # 3) nhận diện bằng Whisper thật
    job = wait(real, real.post("/api/transcribe", json={
        "file_id": video["file_id"], "engine": "sherpa-whisper", "language": "auto"}), timeout=300)
    assert job["status"] == "completed", job
    segments = job["result"]["segments"]
    print("\nNHẬN DIỆN:", job["result"])
    heard = " ".join(s["text"] for s in segments).lower()
    assert "john" in heard and "weather" in heard
    assert abs(segments[0]["start_ms"] - 500) < 600 and abs(segments[-1]["start_ms"] - 5000) < 600

    # 4) lồng tiếng Việt rồi xuất video
    viet = [{**segments[0], "text": "Xin chào, tên tôi là John."},
            {**segments[-1], "text": "Hôm nay thời tiết rất đẹp."}]
    job = wait(real, real.post("/api/tts", json={
        "project_id": "e2e", "provider": "piper", "voice_id": "vits-piper-vi_VN-vais1000-medium",
        "segments": viet}), timeout=300)
    assert job["status"] == "completed", job
    job = wait(real, real.post("/api/render", json={
        "video_file_id": video["file_id"], "voice_file_id": job["result"]["file_id"], "segments": viet,
        "original_volume": 0.1}), timeout=300)
    assert job["status"] == "completed", job
    out = Path(os.environ.get("HOANGSUB_E2E_OUT", tmp_path / "final.mp4"))
    out.write_bytes(real.get(f"/api/files/{job['result']['file_id']}").content)
    info = ffmpeg.probe(out)
    assert (info["video_codec"], info["audio_codec"], info["width"], info["height"]) == ("h264", "aac", 360, 640)


def test_silence_reports_no_speech(real, tmp_path):
    quiet = tmp_path / "quiet.wav"
    ff("-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "3", str(quiet))
    audio = upload(real, quiet)
    job = wait(real, real.post("/api/transcribe", json={"file_id": audio["file_id"], "engine": "sherpa-whisper"}))
    assert job["status"] == "failed" and job["error"]["code"] == "no_speech"
