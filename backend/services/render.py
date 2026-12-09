"""Ghép video: trộn tiếng, gắn phụ đề (libass), xuất H.264 + AAC."""
from pathlib import Path

from services import ffmpeg
from services.errors import ServiceError

RESOLUTIONS = ("original", "1080", "720", "480")


def output_size(width: int, height: int, resolution: str) -> tuple[int, int]:
    """'720' nghĩa là cạnh ngắn 720 (đúng cho cả video dọc). Không phóng to."""
    short = min(width, height)
    scale = 1.0
    if resolution != "original" and short > int(resolution):
        scale = int(resolution) / short
    return max(2, round(width * scale / 2) * 2), max(2, round(height * scale / 2) * 2)


def _ass_time(ms: int) -> str:
    return f"{ms // 3600000}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000 // 10:02d}"


def _ass_text(text: str) -> str:
    # Vô hiệu hoá thẻ điều khiển ASS có trong nội dung phụ đề.
    text = text.replace("\\", "\\⁠").replace("{", "\\{").replace("}", "\\}")
    return "\\N".join(line for line in text.replace("\r", "").split("\n") if line.strip())


def build_ass(segments: list[dict], width: int, height: int, style: dict) -> str:
    base = min(width, height) / 1080
    size = max(8, round(style["font_size"] * base))
    rgb = style["color"].lstrip("#")
    colour = f"&H00{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}".upper()
    align = {"bottom": 2, "middle": 5, "top": 8}[style["position"]]
    margin_v = round(height * 0.07)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Default,Noto Sans,{size},{colour},&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,"
        f"{max(1, round(size / 18))},1,{align},{round(width * 0.05)},{round(width * 0.05)},{margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for s in segments:
        if s["text"].strip() and s["end_ms"] > s["start_ms"]:
            lines.append(f"Dialogue: 0,{_ass_time(s['start_ms'])},{_ass_time(s['end_ms'])},Default,,0,0,0,,{_ass_text(s['text'])}")
    return "\n".join(lines) + "\n"


def render(job, video: Path, voice: Path | None, params: dict, workdir: Path) -> Path:
    info = ffmpeg.probe(video)
    if not info["has_video"]:
        raise ServiceError("bad_media", "File gốc không có hình.")
    duration = info["duration_ms"]
    width, height = output_size(info["width"], info["height"], params["resolution"])

    args = [*ffmpeg.SAFE_INPUT, "-i", str(video)]
    if voice is not None:
        if not ffmpeg.probe(voice)["has_audio"]:
            raise ServiceError("bad_media", "File giọng đọc không có âm thanh.")
        args += [*ffmpeg.SAFE_INPUT, "-i", str(voice)]

    video_chain = f"scale={width}:{height},setsar=1"
    if params["burn_subtitles"]:
        if not params.get("segments"):
            raise ServiceError("bad_request", "Đã bật phụ đề nhưng chưa có đoạn phụ đề nào.")
        (workdir / "subs.ass").write_text(build_ass(params["segments"], width, height, params), encoding="utf-8")
        video_chain += ",subtitles=subs.ass"
    graph = [f"[0:v:0]{video_chain},format=yuv420p[v]"]

    tracks = []
    if info["has_audio"] and params["original_volume"] > 0:
        graph.append(f"[0:a:0]volume={params['original_volume']:.3f},aresample=48000,aformat=channel_layouts=stereo[a0]")
        tracks.append("[a0]")
    if voice is not None and params["voice_volume"] > 0:
        delay = params["audio_delay_ms"]
        shift = f"adelay={delay}:all=1," if delay > 0 else (
            f"atrim=start={-delay / 1000:.3f},asetpts=PTS-STARTPTS," if delay < 0 else "")
        graph.append(f"[1:a:0]aresample=48000,aformat=channel_layouts=stereo,{shift}volume={params['voice_volume']:.3f}[a1]")
        tracks.append("[a1]")
    if tracks:
        mix = (f"{''.join(tracks)}amix=inputs=2:duration=longest:normalize=0," if len(tracks) == 2 else tracks[0])
        # apad + atrim: tiếng dài đúng bằng video.
        graph.append(f"{mix}alimiter=limit=0.97,apad,atrim=end={duration / 1000:.3f}[a]")

    args += ["-filter_complex", ";".join(graph), "-map", "[v]"]
    if tracks:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    out = workdir / f"output.{params['container']}"
    args += ["-c:v", "libx264", "-preset", "medium", "-crf", str(params["crf"]), "-movflags", "+faststart",
             "-t", f"{duration / 1000:.3f}", str(out)]
    ffmpeg.run(args, cwd=workdir, duration_ms=duration, job=job)
    return out
