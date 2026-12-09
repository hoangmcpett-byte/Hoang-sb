"""Kiểm tra dữ liệu đầu vào."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ID = r"^[a-f0-9]{32}$"
PROJECT_ID = r"^[A-Za-z0-9_-]{1,64}$"
LANG = r"^(auto|[a-z]{2,3}(-[A-Za-z]{2,4})?)$"


class UploadInit(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    project_id: str = Field(pattern=PROJECT_ID)
    project_name: str | None = Field(default=None, max_length=200)


class Segment(BaseModel):
    start_ms: int = Field(ge=0, le=86_400_000)
    end_ms: int = Field(ge=0, le=86_400_000)
    text: str = Field(max_length=5000)


class TranslateSegment(BaseModel):
    id: int
    text: str = Field(max_length=5000)


class TranscribeRequest(BaseModel):
    file_id: str = Field(pattern=ID)
    language: str = Field(default="auto", pattern=LANG)
    engine: Literal["faster-whisper", "sherpa-whisper", "openai-api"] = "faster-whisper"


class TranslateRequest(BaseModel):
    project_id: str = Field(pattern=PROJECT_ID)
    source_lang: str = Field(default="auto", pattern=LANG)
    target_lang: str = Field(pattern=LANG)
    style: Literal["natural", "literal", "concise"] = "natural"
    segments: list[TranslateSegment] = Field(min_length=1, max_length=6000)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({s.id for s in self.segments}) != len(self.segments):
            raise ValueError("segment id bị trùng")
        if self.target_lang == "auto":
            raise ValueError("phải chọn ngôn ngữ đích")
        return self


class TtsRequest(BaseModel):
    project_id: str = Field(pattern=PROJECT_ID)
    provider: str = Field(max_length=40)
    voice_id: str = Field(pattern=r"^[A-Za-z0-9_.\-]{1,120}$")
    speed: float = Field(default=1.0, ge=0.25, le=2.0)
    format: Literal["mp3", "wav"] = "mp3"
    text: str | None = Field(default=None, max_length=50_000)
    segments: list[Segment] | None = Field(default=None, max_length=6000)
    fit_to_timing: bool = True
    include_segments: bool = False

    @model_validator(mode="after")
    def has_input(self):
        if not (self.text and self.text.strip()) and not self.segments:
            raise ValueError("cần text hoặc segments")
        return self


class RenderRequest(BaseModel):
    video_file_id: str = Field(pattern=ID)
    voice_file_id: str | None = Field(default=None, pattern=ID)
    segments: list[Segment] | None = Field(default=None, max_length=6000)
    burn_subtitles: bool = True
    position: Literal["bottom", "middle", "top"] = "bottom"
    font_size: int = Field(default=54, ge=16, le=160)
    color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    original_volume: float = Field(default=1.0, ge=0, le=2)
    voice_volume: float = Field(default=1.0, ge=0, le=2)
    audio_delay_ms: int = Field(default=0, ge=-600_000, le=600_000)
    resolution: Literal["original", "1080", "720", "480"] = "original"
    container: Literal["mp4", "mov"] = "mp4"
    crf: int = Field(default=21, ge=16, le=32)


class ConvertAudioRequest(BaseModel):
    file_id: str = Field(pattern=ID)
    format: Literal["mp3", "wav", "m4a"]
