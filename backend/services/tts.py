"""Nhà cung cấp giọng đọc. Thêm nhà cung cấp mới: kế thừa TtsProvider và thêm vào PROVIDERS."""
import importlib.util
import json
import time
import wave
from pathlib import Path

from services import http
from services.errors import NotConfigured, ServiceError


class TtsProvider:
    id = ""
    name = ""
    speed_range = (1.0, 1.0)
    supports_pitch = False
    max_chars = 2500
    extension = ".mp3"

    def __init__(self, settings):
        self.settings = settings

    def reason(self) -> str | None:
        """None nếu đã cấu hình, ngược lại là lý do."""
        raise NotImplementedError

    def require(self):
        if self.reason():
            raise NotConfigured(self.reason())

    def voices(self, language: str | None) -> list[dict]:
        raise NotImplementedError

    def synthesize(self, job, text: str, voice_id: str, speed: float, out: Path):
        raise NotImplementedError

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "configured": self.reason() is None, "reason": self.reason(),
                "speed_min": self.speed_range[0], "speed_max": self.speed_range[1], "pitch": self.supports_pitch}


class ElevenLabs(TtsProvider):
    id = "elevenlabs"
    name = "ElevenLabs"
    speed_range = (0.7, 1.2)

    def reason(self):
        return None if self.settings.elevenlabs_api_key else "Chưa đặt ELEVENLABS_API_KEY trên máy chủ."

    def _headers(self):
        return {"xi-api-key": self.settings.elevenlabs_api_key}

    def voices(self, language):
        self.require()
        out, token = [], None
        for _ in range(20):
            params = {"page_size": 100}
            if token:
                params["next_page_token"] = token
            body = http.request(self.settings, "GET", self.settings.elevenlabs_base_url + "/v2/voices",
                                service=self.name, headers=self._headers(), params=params).json()
            for v in body.get("voices", []):
                labels = v.get("labels") or {}
                out.append({"id": v["voice_id"], "name": v.get("name", v["voice_id"]), "gender": labels.get("gender"),
                            "language": labels.get("language"), "preview_url": v.get("preview_url")})
            token = body.get("next_page_token")
            if not body.get("has_more") or not token:
                break
        # Giọng ElevenLabs đa ngôn ngữ nên không lọc theo ngôn ngữ.
        return out

    def synthesize(self, job, text, voice_id, speed, out):
        self.require()
        response = http.request(
            self.settings, "POST", f"{self.settings.elevenlabs_base_url}/v1/text-to-speech/{voice_id}",
            service=self.name, headers=self._headers(), params={"output_format": "mp3_44100_128"},
            json={"text": text, "model_id": self.settings.elevenlabs_model, "voice_settings": {"speed": speed}})
        out.write_bytes(response.content)


class Vbee(TtsProvider):
    id = "vbee"
    name = "Vbee"
    speed_range = (0.25, 1.9)

    def reason(self):
        s = self.settings
        if not (s.vbee_app_id and s.vbee_token):
            return "Chưa đặt VBEE_APP_ID và VBEE_TOKEN trên máy chủ."
        if not s.vbee_webhook_url:
            return "Vbee bắt buộc webhook: đặt VBEE_WEBHOOK_URL=https://<máy-chủ-công-khai>/api/vbee/callback."
        return None

    def _headers(self):
        return {"Authorization": f"Bearer {self.settings.vbee_token}", "App-Id": self.settings.vbee_app_id}

    def voices(self, language):
        self.require()
        out, cursor = [], None
        for _ in range(20):
            params = {"limit": 100}
            if cursor:
                params["cursor"] = cursor
            if language:
                params["language_code"] = {"vi": "vi-VN", "en": "en-US"}.get(language, language)
            body = http.request(self.settings, "GET", self.settings.vbee_voices_url, service=self.name,
                                headers=self._headers(), params=params).json()
            if body.get("status") != 1:
                raise ServiceError("provider_error", "Vbee không trả được danh sách giọng.", 502)
            result = body.get("result", {})
            for v in result.get("voices", []):
                out.append({"id": v["code"], "name": v.get("name", v["code"]), "gender": v.get("gender"),
                            "language": v.get("language_code"), "preview_url": v.get("demo")})
            page = result.get("pagination", {})
            cursor = page.get("next_cursor")
            if not page.get("has_next_page") or not cursor:
                break
        return out

    def synthesize(self, job, text, voice_id, speed, out):
        self.require()
        base = self.settings.vbee_api_url.rstrip("/")
        created = http.request(self.settings, "POST", base + "/v1/tts", service=self.name, headers=self._headers(),
                               json={"text": text, "mode": "async", "webhookUrl": self.settings.vbee_webhook_url,
                                     "voiceCode": voice_id, "outputFormat": "mp3", "speed": speed}).json()
        request_id = created.get("requestId")
        if not request_id:
            raise ServiceError("provider_error", f"Vbee từ chối yêu cầu: {json.dumps(created, ensure_ascii=False)[:200]}", 502)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            job.check()
            state = http.request(self.settings, "GET", f"{base}/v1/tts/requests/{request_id}",
                                 service=self.name, headers=self._headers()).json()
            if state.get("status") == "COMPLETED" and state.get("audioLink"):
                out.write_bytes(http.request(self.settings, "GET", state["audioLink"], service=self.name).content)
                return
            if state.get("status") == "FAILED" or state.get("error"):
                detail = state.get("error_message") or (state.get("error") or {}).get("message", "")
                raise ServiceError("provider_error", f"Vbee tạo giọng thất bại: {detail}", 502)
            time.sleep(1.5)
        raise ServiceError("timeout", "Vbee không trả kết quả sau 5 phút.", 504)


class Piper(TtsProvider):
    """Giọng Piper chạy ngay trên máy chủ qua sherpa-onnx, không cần khoá API."""
    id = "piper"
    name = "Piper (trên máy chủ)"
    speed_range = (0.5, 2.0)
    extension = ".wav"
    _cache: dict = {}

    def _models(self) -> dict[str, Path]:
        root = Path(self.settings.piper_voices_dir) if self.settings.piper_voices_dir else None
        if root is None or not root.is_dir():
            return {}
        return {d.name: d for d in sorted(root.iterdir())
                if d.is_dir() and (d / "tokens.txt").is_file() and any(d.glob("*.onnx"))}

    def reason(self):
        if importlib.util.find_spec("sherpa_onnx") is None:
            return "Máy chủ chưa cài sherpa-onnx."
        if not self._models():
            return "Chưa có giọng Piper trong PIPER_VOICES_DIR."
        return None

    def voices(self, language):
        self.require()
        out = []
        for key, folder in self._models().items():
            code = None
            meta = next(folder.glob("*.onnx.json"), None)
            if meta:
                code = json.loads(meta.read_text(encoding="utf-8")).get("language", {}).get("code")
            if language and code and not code.lower().startswith(language.lower()):
                continue
            out.append({"id": key, "name": key.removeprefix("vits-piper-"), "gender": None,
                        "language": code, "preview_url": None})
        return out

    def synthesize(self, job, text, voice_id, speed, out):
        self.require()
        import numpy as np
        import sherpa_onnx

        folder = self._models().get(voice_id)
        if folder is None:
            raise ServiceError("bad_voice", "Không tìm thấy giọng đọc đã chọn.")
        engine = self._cache.get(str(folder))
        if engine is None:
            config = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(next(folder.glob("*.onnx"))), tokens=str(folder / "tokens.txt"),
                    data_dir=str(folder / "espeak-ng-data")), num_threads=2))
            engine = self._cache[str(folder)] = sherpa_onnx.OfflineTts(config)
        audio = engine.generate(text, sid=0, speed=speed)
        if len(audio.samples) == 0:
            raise ServiceError("provider_error", f"Giọng Piper không đọc được đoạn: {text[:60]}", 502)
        pcm = (np.clip(np.asarray(audio.samples), -1, 1) * 32767).astype(np.int16)
        with wave.open(str(out), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(audio.sample_rate)
            writer.writeframes(pcm.tobytes())


PROVIDERS = {p.id: p for p in (ElevenLabs, Vbee, Piper)}


def provider(settings, provider_id: str) -> TtsProvider:
    cls = PROVIDERS.get(provider_id)
    if cls is None:
        raise ServiceError("bad_request", "Nhà cung cấp giọng đọc không tồn tại.")
    return cls(settings)
