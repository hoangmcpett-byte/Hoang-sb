# HOANG SUB FastAPI backend

Private single-user API for HOANG SUB Android. Requires Python 3.11+, FFmpeg and a strong `APP_API_TOKEN`.

## Local setup

```bash
cp .env.example .env
# Edit .env and set a unique APP_API_TOKEN plus provider credentials.
pip install -r requirements.txt
uvicorn app.main:APP --host 127.0.0.1 --port 8000
```

`GET /health` is a public liveness probe only. The Android app uses authenticated `GET /api/status` to verify its bearer token and check FFmpeg/FFprobe availability.

## Docker

```bash
cp .env.example .env
# Edit .env before starting.
docker compose up --build -d
```

Compose binds port 8000 to `127.0.0.1` only. Place a reverse proxy with HTTPS in front of it. The container runs as an unprivileged user and persists uploaded files in the Docker volume `hoang-sub-data`.

## Environment

See `.env.example`. Provider API keys stay on the backend and must never be added to Android source or committed to Git. Set a unique random `APP_API_TOKEN`; the default placeholder intentionally disables authenticated API access with HTTP 503.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## Notes

- Upload accepts common video and audio file extensions and enforces `MAX_UPLOAD_MB`.
- Whisper is cached in process (up to two model/device configurations).
- Translation uses an OpenAI-compatible Chat Completions endpoint.
- Vbee synchronous TTS is intended for short text; verify endpoint, voice code and quota against your account.
- Render currently runs synchronously. Large media needs a job queue and progress endpoint before production use.
- Original audio is mixed, not source-separated; music and effects are not isolated from dialogue.
