import io
import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setenv("APP_API_TOKEN", "test-token-that-is-long-enough")
    return TestClient(main.APP)


def test_health_is_public_liveness_only(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert "authenticated" not in response.json()


def test_status_requires_valid_app_token(client):
    assert client.get("/api/status").status_code == 401
    response = client.get("/api/status", headers={"Authorization": "Bearer test-token-that-is-long-enough"})
    assert response.status_code == 200
    assert response.json()["authenticated"] is True


def test_upload_rejects_missing_auth(client):
    response = client.post("/api/upload", files={"file": ("clip.mp4", b"video-data", "video/mp4")})
    assert response.status_code == 401


def test_upload_accepts_video_and_returns_uuid(client):
    response = client.post(
        "/api/upload",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        files={"file": ("clip.MP4", b"video-data", "video/mp4")},
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["file_id"]) == 32
    assert data["extension"] == ".mp4"
    assert data["size"] == len(b"video-data")


def test_upload_rejects_unsupported_extension(client):
    response = client.post(
        "/api/upload",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        files={"file": ("payload.exe", b"not-an-audio-or-video", "application/octet-stream")},
    )
    assert response.status_code == 415


def test_upload_rejects_empty_file(client):
    response = client.post(
        "/api/upload",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        files={"file": ("empty.wav", b"", "audio/wav")},
    )
    assert response.status_code == 400


def test_transcribe_rejects_non_uuid_file_id(client):
    response = client.post(
        "/api/transcribe/../../etc/passwd",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
    )
    assert response.status_code in (400, 404)


def test_render_validates_video_id(client):
    response = client.post(
        "/api/render",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        json={"video_id": "../../etc/passwd", "cues": []},
    )
    assert response.status_code == 422


def test_render_rejects_empty_cues_without_imported_audio(client):
    video_id = "a" * 32
    (client.app.state.DATA if hasattr(client.app.state, "DATA") else main.DATA / f"{video_id}.mp4").write_bytes(b"fake")
    response = client.post(
        "/api/render",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        json={"video_id": video_id, "cues": []},
    )
    assert response.status_code == 400


def test_render_rejects_invalid_subtitle_timestamps_before_render(client):
    video_id = "b" * 32
    (main.DATA / f"{video_id}.mp4").write_bytes(b"fake-video")
    response = client.post(
        "/api/render",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        json={
            "video_id": video_id,
            "cues": [{"start": "00:00:05,000", "end": "00:00:04,000", "text": "Xin chào"}],
        },
    )
    assert response.status_code == 422


def test_render_with_imported_audio_smoke(client, tmp_path):
    import shutil
    import subprocess
    import uuid

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg/FFprobe are not installed")

    video_id = uuid.uuid4().hex
    audio_id = uuid.uuid4().hex
    video_path = main.DATA / f"{video_id}.mp4"
    audio_path = main.DATA / f"{audio_id}.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=24",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-t", "2", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video_path)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=660:duration=1",
         "-q:a", "8", str(audio_path)],
        check=True,
    )

    response = client.post(
        "/api/render",
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
        json={"video_id": video_id, "audio_id": audio_id, "audio_start_ms": 0},
    )
    assert response.status_code == 200, response.text
    download = client.get(
        response.json()["download_url"],
        headers={"Authorization": "Bearer test-token-that-is-long-enough"},
    )
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("video/mp4")
    assert len(download.content) > 1000
