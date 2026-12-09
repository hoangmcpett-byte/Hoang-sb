import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

TOKEN = "test-token-123456"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    root = tmp_path_factory.mktemp("media")
    ff("-f", "lavfi", "-i", "color=c=blue:s=640x360:r=25:d=4", "-f", "lavfi", "-i", "sine=f=440:d=4",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(root / "video.mp4"))
    for ext in ("mov", "mkv"):
        ff("-i", str(root / "video.mp4"), "-c", "copy", str(root / f"video.{ext}"))
    ff("-f", "lavfi", "-i", "sine=f=880:d=1", str(root / "tone.wav"))
    ff("-i", str(root / "tone.wav"), str(root / "tone.mp3"))
    for ext in ("m4a", "aac"):
        ff("-i", str(root / "tone.wav"), "-c:a", "aac", str(root / f"tone.{ext}"))
    return root


class Mock:
    """Giả lập giao thức của ElevenLabs, Vbee và API dịch. KHÔNG phải dịch vụ thật."""

    def __init__(self, audio: bytes):
        self.audio = audio
        self.requests = []
        self.drop_ids = set()
        self.fail_status = None
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, body, status=200, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_any(self):
                url = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                multipart = (self.headers.get("Content-Type") or "").startswith("multipart/")
                body = None if multipart else json.loads(raw or b"null")
                mock.requests.append({"method": self.command, "path": url.path, "query": parse_qs(url.query),
                                      "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if mock.fail_status:
                    # cố tình lặp lại header để kiểm tra việc che khoá
                    return self.reply({"detail": f"bad key {self.headers.get('Authorization')}"
                                                 f" {self.headers.get('xi-api-key')}"}, mock.fail_status)
                p = url.path
                if p == "/v2/voices":
                    return self.reply({"voices": [{"voice_id": "abc123", "name": "Rachel",
                                                   "labels": {"gender": "female"}}], "has_more": False})
                if p.startswith("/v1/text-to-speech/"):
                    return self.reply(mock.audio, kind="audio/mpeg")
                if p == "/vbee-voices":
                    return self.reply({"status": 1, "result": {"pagination": {"has_next_page": False}, "voices": [
                        {"code": "hn_female_x", "name": "HN Nữ", "gender": "female", "language_code": "vi-VN"}]}})
                if p == "/v1/tts":
                    return self.reply({"requestId": "r1", "status": "PROCESSING"})
                if p == "/v1/tts/requests/r1":
                    return self.reply({"requestId": "r1", "status": "COMPLETED", "audioLink": f"{mock.url}/audio.mp3"})
                if p == "/audio.mp3":
                    return self.reply(mock.audio, kind="audio/mpeg")
                if p == "/audio/transcriptions":
                    # API thật kiểu OpenAI trả tên đầy đủ của ngôn ngữ trong verbose_json
                    return self.reply({"language": "english",
                                       "segments": [{"start": 0.5, "end": 2.0, "text": " Hello "}]})
                if p == "/chat/completions":
                    items = json.loads(body["messages"][1]["content"])["items"]
                    out = [{"id": i["id"], "text": "EN:" + i["text"]} for i in items if i["id"] not in mock.drop_ids]
                    content = "```json\n" + json.dumps({"translations": out}) + "\n```"
                    return self.reply({"choices": [{"message": {"content": content}}]})
                return self.reply({"detail": "not found"}, 404)

            do_GET = do_POST = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def mock(media):
    server = Mock((media / "tone.mp3").read_bytes())
    yield server
    server.server.shutdown()


def make_settings(tmp_path, **overrides) -> Settings:
    values = dict(api_token=TOKEN, data_dir=tmp_path / "data", max_upload_mb=50, whisper_model="tiny",
                  sherpa_whisper_dir="", silero_vad_path="", asr_base_url="", asr_api_key="",
                  translate_base_url="", translate_api_key="", translate_model="",
                  elevenlabs_api_key="", vbee_app_id="", vbee_token="", vbee_webhook_url="", piper_voices_dir="")
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def factory(**overrides):
        client = TestClient(create_app(make_settings(tmp_path, **overrides)), headers=AUTH)
        client.__enter__()
        clients.append(client)
        return client

    yield factory
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


def upload(client, path: Path, project="p1") -> dict:
    with path.open("rb") as handle:
        response = client.post("/api/upload", data={"project_id": project}, files={"file": (path.name, handle)})
    assert response.status_code == 200, response.text
    return response.json()


def wait(client, response, timeout=120) -> dict:
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    end = time.time() + timeout
    while time.time() < end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")
