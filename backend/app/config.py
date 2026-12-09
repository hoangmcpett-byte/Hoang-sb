"""Cấu hình đọc từ biến môi trường. Khoá API chỉ tồn tại ở đây, không bao giờ trả về client."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Settings:
    api_token: str = field(default_factory=lambda: _env("API_TOKEN"))
    allow_no_auth: bool = field(default_factory=lambda: _env("ALLOW_NO_AUTH") == "1")
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", "./data")).resolve())
    max_upload_mb: int = field(default_factory=lambda: int(_env("MAX_UPLOAD_MB", "2048")))
    job_workers: int = field(default_factory=lambda: int(_env("JOB_WORKERS", "1")))
    job_timeout_minutes: int = field(default_factory=lambda: int(_env("JOB_TIMEOUT_MINUTES", "180")))
    retention_days: int = field(default_factory=lambda: int(_env("RETENTION_DAYS", "7")))

    whisper_model: str = field(default_factory=lambda: _env("WHISPER_MODEL", "small"))
    sherpa_whisper_dir: str = field(default_factory=lambda: _env("SHERPA_WHISPER_DIR"))
    silero_vad_path: str = field(default_factory=lambda: _env("SILERO_VAD_PATH"))
    asr_base_url: str = field(default_factory=lambda: _env("ASR_BASE_URL"))
    asr_api_key: str = field(default_factory=lambda: _env("ASR_API_KEY"))
    asr_model: str = field(default_factory=lambda: _env("ASR_MODEL", "whisper-1"))

    translate_base_url: str = field(default_factory=lambda: _env("TRANSLATE_BASE_URL"))
    translate_api_key: str = field(default_factory=lambda: _env("TRANSLATE_API_KEY"))
    translate_model: str = field(default_factory=lambda: _env("TRANSLATE_MODEL"))

    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"))
    elevenlabs_model: str = field(default_factory=lambda: _env("ELEVENLABS_MODEL", "eleven_multilingual_v2"))
    elevenlabs_base_url: str = field(default_factory=lambda: _env("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io"))
    vbee_app_id: str = field(default_factory=lambda: _env("VBEE_APP_ID"))
    vbee_token: str = field(default_factory=lambda: _env("VBEE_TOKEN"))
    vbee_webhook_url: str = field(default_factory=lambda: _env("VBEE_WEBHOOK_URL"))
    vbee_api_url: str = field(default_factory=lambda: _env("VBEE_API_URL", "https://api.vbee.vn"))
    vbee_voices_url: str = field(default_factory=lambda: _env("VBEE_VOICES_URL", "https://vbee.vn/api/public/v1/voices"))
    piper_voices_dir: str = field(default_factory=lambda: _env("PIPER_VOICES_DIR"))

    def secrets(self) -> list[str]:
        return [s for s in (self.api_token, self.asr_api_key, self.translate_api_key,
                            self.elevenlabs_api_key, self.vbee_token) if len(s) >= 4]

    def scrub(self, text: str) -> str:
        for secret in self.secrets():
            text = text.replace(secret, "***")
        return text
