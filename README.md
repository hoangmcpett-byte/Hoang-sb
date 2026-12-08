# HOANG SUB — Beta source candidate

HOANG SUB is a native Android application (Kotlin + Jetpack Compose) with a self-hosted FastAPI backend. This archive is a **Beta source candidate**, not a signed or device-verified APK. It preserves the original package name `com.hoangsub.app`.

## Included features

### Android
- Dark Material 3 interface with Home, Projects, Tools and Settings sections.
- Import video and audio through Android's document picker.
- Upload supported video/audio formats while preserving their file extension.
- Run faster-whisper transcription on the backend.
- Import, edit, normalize, split, merge and export SRT subtitles.
- Validate subtitle timestamps and blank cues before rendering.
- Translate subtitle cues through an OpenAI-compatible Chat Completions API.
- Generate a voice preview with ElevenLabs or Vbee; save MP3/WAV.
- Import a complete narration track from CapCut and mix it into a video.
- Render an MP4 with generated voice aligned to SRT start times.
- Store backend URL and app token using AndroidX encrypted preferences.

### Backend
- FastAPI service with bearer-token authentication for app endpoints.
- Separate public liveness route (`/health`) and authenticated connection check (`/api/status`).
- Upload allowlist, size cap, empty-file rejection and generated UUID file IDs.
- Cached faster-whisper model instance.
- OpenAI-compatible subtitle translation with structured input checks.
- ElevenLabs and Vbee TTS adapters.
- MP3/WAV download and FFmpeg video rendering.
- File cleanup after failed TTS/render operations.
- Non-root Docker image and localhost-only published port by default.

## Beta changes from Alpha

- Fixed connection testing: Android now calls authenticated `/api/status`; `/health` remains a public liveness probe only.
- Restricted file IDs to UUID hex strings and validated render IDs.
- Restricted uploaded file extensions to supported audio/video formats and reject empty uploads.
- Preserve original extension when Android copies picked media into its cache.
- Validate SRT timestamps and cue text before render; split requires at least one second of duration.
- Cache Whisper model to avoid reloading it on every transcription request.
- Validate ElevenLabs voice IDs and check provider output is non-empty.
- Clean up partial TTS/render output on failures.
- Harden Docker runtime and bind the API port to `127.0.0.1` so a reverse proxy can provide HTTPS.
- Add backend API tests, Kotlin SRT unit tests, and GitHub Actions workflows for backend tests and Android build.

## Important limitations

- **No APK is included.** The source has not been built on a full Android SDK in this workspace. GitHub Actions is configured to build `assembleDebug` and run Kotlin unit tests after you push the source; its result must be checked before calling this a verified Beta release.
- No VPS, domain, TLS certificate, provider API keys, Vbee account entitlement or ElevenLabs voice ID is included.
- Vbee API response shape and account permissions must be verified using the owner's actual Vbee credentials and voice code.
- The renderer mixes original audio at the selected volume; it does not separate dialogue from background music/effects.
- Imported CapCut audio is overlaid as one complete track with one start offset. Per-cue audio editing is not implemented.
- Whisper and FFmpeg work synchronously. Long videos can exceed server memory, CPU or request timeouts. A production release still needs a background job queue, progress polling, resumable uploads, project persistence, retention cleanup, quotas and stronger multi-user authentication.
- The current app is single-user oriented. Do not expose the backend directly to the public Internet without HTTPS, reverse proxy controls, firewalling and a strong random `APP_API_TOKEN`.

## Build Android APK

Requirements: Android Studio, JDK 17, Android SDK 35, and internet access for Gradle dependencies. The archive does not include a Gradle Wrapper; the included GitHub Actions workflow installs Gradle 8.11.1.

1. Extract this ZIP and open the `hoang-sub` folder in Android Studio.
2. Allow Gradle sync to complete.
3. Select **Build → Build APK(s)**.
4. If successful, the debug APK is at `app/build/outputs/apk/debug/app-debug.apk`.
5. Install on Android 10+ and configure the backend URL and app token in Settings.

For a CI build, push the repository to GitHub and inspect the **Android build** workflow. A green workflow is required before treating the Android source as build-verified.

## Deploy backend

Requires a Linux VPS or another always-on Linux Docker host. A phone alone is not a suitable Whisper/FFmpeg server for long videos.

1. Enter `backend/` and copy `.env.example` to `.env`.
2. Generate a strong random token, e.g. `openssl rand -hex 32`, and set `APP_API_TOKEN`.
3. Set `OPENAI_API_KEY` for translation.
4. Set `ELEVENLABS_API_KEY` and `ELEVENLABS_DEFAULT_VOICE_ID` for ElevenLabs, and/or Vbee App ID, token and default voice.
5. Start with `docker compose up --build -d`.
6. The compose file binds port 8000 to localhost only. Put Caddy/Nginx or another reverse proxy in front and configure HTTPS.
7. Verify public liveness at `https://YOUR_DOMAIN/health`.
8. In the Android app, set the HTTPS backend URL and the same `APP_API_TOKEN`, save, then tap **Kiểm tra kết nối**. This checks the authenticated `/api/status` route.

Never commit `.env`, provider keys, app tokens, private voice credentials or user media. `.gitignore` excludes these local files by default.

## API routes

- `GET /health` — public liveness only; does not validate app credentials.
- `GET /api/status` — authenticated status and dependency check.
- `POST /api/upload`
- `POST /api/transcribe/{file_id}`
- `POST /api/translate`
- `POST /api/tts`
- `GET /api/audio/{audio_id}.mp3`
- `GET /api/audio/{audio_id}.wav`
- `POST /api/render`
- `GET /api/video/{video_id}.mp4`
- `POST /api/export-srt`

## Run backend tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest -q
```

## Version

- Android version name: `0.2.0-beta1`
- Android version code: `2`
- Backend version: `0.3.0`
- Package: `com.hoangsub.app`
