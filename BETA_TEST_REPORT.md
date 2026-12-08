# HOANG SUB Beta 0.2.0-beta1 — verification report

Date: 2026-12-08

## Passed in this workspace

- Python backend syntax compilation: PASS (`python -m py_compile backend/app/main.py`).
- Backend API test suite: PASS (11 tests).
- Kotlin SRT source compilation with standalone Kotlin compiler: PASS.
- Kotlin SRT smoke checks (BOM/CRLF parsing, validation, split timing): PASS.
- FFmpeg render smoke test using a generated test video plus imported audio: PASS.

## Not verified here

- Full Android Gradle build: NOT RUN. Android SDK and Gradle are not installed in this workspace. The GitHub Actions workflow `.github/workflows/android-build.yml` is configured to run `assembleDebug` and `testDebugUnitTest` after push.
- APK installation and UI testing on a physical Android device: NOT RUN.
- Live OpenAI, ElevenLabs and Vbee requests: NOT RUN; valid provider credentials and account entitlements are required.
- VPS deployment, domain, HTTPS reverse proxy and real-world large-file performance: NOT RUN.

## Release status

This is an improved **Beta source candidate**, not a production release. Do not distribute it as a verified APK until the Android CI workflow passes and the app has been tested on a real device with a deployed HTTPS backend.
