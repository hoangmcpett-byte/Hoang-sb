import subprocess
import time

import pytest
from conftest import AUTH, TOKEN, make_settings, upload, wait

from app.main import create_app
from services import ffmpeg, render


def fetch(client, file_id, target):
    response = client.get(f"/api/files/{file_id}")
    assert response.status_code == 200
    target.write_bytes(response.content)
    return target


SEGMENTS = [{"start_ms": 500, "end_ms": 1500, "text": "Xin chào {\\b1} bạn"},
            {"start_ms": 2000, "end_ms": 3500, "text": "Tạm biệt"}]


def test_status_and_auth(client):
    assert client.get("/api/status").json()["authorized"] is True
    bad = {"Authorization": "Bearer nope"}
    status = client.get("/api/status", headers=bad).json()
    assert status["authorized"] is False and "max_upload_mb" not in status
    for path in ("/api/projects", "/api/providers", "/api/jobs/x", "/api/files/x"):
        response = client.get(path, headers=bad)
        assert response.status_code == 401 and response.json()["error"]["code"] == "unauthorized"


def test_server_refuses_to_start_without_token(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(make_settings(tmp_path, api_token="", allow_no_auth=False))


def test_providers_report_unconfigured_and_never_leak(make_client):
    client = make_client(elevenlabs_api_key="sk-SECRET-VALUE")
    body = client.get("/api/providers")
    assert "sk-SECRET-VALUE" not in body.text and TOKEN not in body.text
    data = body.json()
    assert data["translate"]["configured"] is False
    assert {p["id"]: p["configured"] for p in data["tts"]} == {"elevenlabs": True, "vbee": False, "piper": False}


@pytest.mark.parametrize("name", ["video.mp4", "video.mov", "video.mkv", "tone.wav", "tone.mp3", "tone.m4a", "tone.aac"])
def test_upload_formats(client, media, name):
    info = upload(client, media / name)["info"]
    assert info["has_audio"] and info["has_video"] == name.startswith("video")


def test_upload_rejects_bad_input(make_client, media, tmp_path):
    client = make_client(max_upload_mb=1)

    def post(name, data, project="p1"):
        return client.post("/api/upload", data={"project_id": project}, files={"file": (name, data)})

    assert post("a.exe", b"MZ").status_code == 415
    assert post("a.mp4", b"this is not a video").json()["error"]["code"] == "bad_media"
    assert post("a.mp4", b"").status_code == 400
    assert post("a.mp4", b"0" * (2 * 1024 * 1024)).status_code == 413
    assert post("a.mp4", b"x", project="../etc").status_code == 422
    playlist = b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:1/x.ts\n#EXT-X-ENDLIST\n"
    assert post("a.mp4", playlist).status_code == 400
    assert client.get("/api/projects").json()["projects"] == [] or \
        client.get("/api/projects").json()["projects"][0]["files"] == 0


def test_resumable_upload(client, media):
    data = (media / "video.mp4").read_bytes()
    start = client.post("/api/upload/init", json={"filename": "v.mp4", "size": len(data), "project_id": "p2"}).json()
    url = f"/api/upload/{start['upload_id']}"
    half = len(data) // 2
    assert client.put(url, params={"offset": 0}, content=data[:half]).json()["received"] == half
    wrong = client.put(url, params={"offset": 0}, content=data[:half])
    assert wrong.status_code == 409 and wrong.json()["error"]["code"] == "offset_mismatch"
    assert client.get(url).json()["received"] == half  # client hỏi lại sau khi mất mạng
    done = client.put(url, params={"offset": half}, content=data[half:]).json()
    assert done["complete"] and done["file"]["info"]["has_video"]
    assert client.get(url).json()["file"]["file_id"] == done["file"]["file_id"]
    assert client.get(f"/api/files/{done['file']['file_id']}").content == data


def test_resumable_upload_rejects_extra_bytes(client):
    start = client.post("/api/upload/init", json={"filename": "v.mp4", "size": 10, "project_id": "p"}).json()
    response = client.put(f"/api/upload/{start['upload_id']}", params={"offset": 0}, content=b"x" * 11)
    assert response.status_code == 413


def test_render_real_ffmpeg(client, media, tmp_path):
    video = upload(client, media / "video.mp4")
    voice = upload(client, media / "tone.wav")
    job = wait(client, client.post("/api/render", json={
        "video_file_id": video["file_id"], "voice_file_id": voice["file_id"], "segments": SEGMENTS,
        "color": "#FFFF00", "position": "bottom", "audio_delay_ms": 2500, "original_volume": 0.0}))
    assert job["status"] == "completed", job
    out = fetch(client, job["result"]["file_id"], tmp_path / "out.mp4")
    info = ffmpeg.probe(out)
    assert (info["video_codec"], info["audio_codec"], info["width"], info["height"]) == ("h264", "aac", 640, 360)
    assert abs(info["duration_ms"] - 4000) < 150

    def frame(path, at):
        return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout

    def yellow(raw):
        return sum(1 for i in range(0, len(raw), 3) if raw[i] > 180 and raw[i + 1] > 180 and raw[i + 2] < 100)

    assert yellow(frame(out, 1.0)) > 100, "phụ đề phải hiện trên hình"
    assert yellow(frame(out, 1.8)) == 0, "không có phụ đề giữa hai đoạn"

    def loudness(start, length):
        log = subprocess.run(["ffmpeg", "-ss", str(start), "-t", str(length), "-i", str(out), "-af", "volumedetect",
                              "-f", "null", "-"], capture_output=True, text=True).stderr
        return float(log.split("mean_volume:")[1].split()[0])

    assert loudness(0.2, 1.5) < -60, "tiếng gốc đã tắt, giọng đọc chưa vào"
    assert loudness(2.7, 0.6) > -35, "giọng đọc vào sau độ trễ 2.5s"


def test_render_options(client, media, tmp_path):
    video = upload(client, media / "video.mkv")
    job = wait(client, client.post("/api/render", json={
        "video_file_id": video["file_id"], "burn_subtitles": False, "container": "mov",
        "resolution": "1080", "original_volume": 0}))
    assert job["status"] == "completed", job
    info = ffmpeg.probe(fetch(client, job["result"]["file_id"], tmp_path / "o.mov"))
    assert info["has_audio"] is False and info["height"] == 360  # không phóng to
    assert render.output_size(1080, 1920, "720") == (720, 1280)
    assert render.output_size(1920, 1080, "480") == (854, 480)


def test_render_validation(client, media):
    video = upload(client, media / "video.mp4")
    base = {"video_file_id": video["file_id"]}
    assert client.post("/api/render", json=base).status_code == 400  # bật phụ đề nhưng không có đoạn nào
    assert client.post("/api/render", json={**base, "color": "red"}).status_code == 422
    assert client.post("/api/render", json={"video_file_id": "0" * 32, "burn_subtitles": False}).status_code == 404
    audio = upload(client, media / "tone.wav")
    job = wait(client, client.post("/api/render", json={"video_file_id": audio["file_id"], "burn_subtitles": False}))
    assert job["status"] == "failed" and job["error"]["code"] == "bad_media"


def test_cancel_job(make_client, tmp_path):
    client = make_client(max_upload_mb=1000)
    long_video = tmp_path / "long.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=120",
                    "-c:v", "libx264", "-preset", "ultrafast", str(long_video)], check=True)
    video = upload(client, long_video)
    response = client.post("/api/render", json={"video_file_id": video["file_id"], "burn_subtitles": False})
    job_id = response.json()["job_id"]
    seen = []
    for _ in range(600):
        state = client.get(f"/api/jobs/{job_id}").json()
        seen.append(state["progress"])
        if state["status"] == "processing" and state["progress"] > 0:
            break
        time.sleep(0.1)
    assert 0 < seen[-1] < 1, "tiến độ phải lấy từ ffmpeg"
    assert client.delete(f"/api/jobs/{job_id}").json()["cancelled"] is True
    job = wait(client, response, timeout=30)
    assert job["status"] == "failed" and job["error"]["code"] == "cancelled" and job["result"] is None


def test_restart_marks_running_jobs_failed(make_client):
    first = make_client()
    first.app.state.storage.execute(
        "INSERT INTO jobs VALUES('j1','p','render','processing',0.5,'x',NULL,NULL,NULL,0,?)", (time.time(),))
    second = make_client()
    job = second.get("/api/jobs/j1").json()
    assert job["status"] == "failed" and job["error"]["code"] == "interrupted"


def test_audio_convert(client, media, tmp_path):
    audio = upload(client, media / "tone.m4a")
    for fmt, codec in (("mp3", "mp3"), ("wav", "pcm_s16le"), ("m4a", "aac")):
        job = wait(client, client.post("/api/convert/audio", json={"file_id": audio["file_id"], "format": fmt}))
        assert job["status"] == "completed", job
        assert ffmpeg.probe(fetch(client, job["result"]["file_id"], tmp_path / f"a.{fmt}"))["audio_codec"] == codec


def test_projects(client, media):
    uploaded = upload(client, media / "tone.wav", project="proj-x")
    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["id"] == "proj-x" and listed[0]["files"] == 1 and listed[0]["bytes"] > 0
    assert client.delete("/api/projects/proj-x").status_code == 200
    assert client.get(f"/api/files/{uploaded['file_id']}").status_code == 404
    assert client.delete("/api/projects/proj-x").status_code == 404


def test_translate_not_configured(client):
    response = client.post("/api/translate", json={"project_id": "p", "target_lang": "en",
                                                   "segments": [{"id": 1, "text": "chào"}]})
    assert response.status_code == 503 and response.json()["error"]["code"] == "not_configured"


def translate_client(make_client, mock):
    return make_client(translate_base_url=mock.url, translate_api_key="tr-SECRET", translate_model="m")


def test_translate_protocol_mock(make_client, mock):
    client = translate_client(make_client, mock)
    segments = [{"id": i, "text": f"câu {i}"} for i in range(1, 91)] + [{"id": 99, "text": ""}]
    job = wait(client, client.post("/api/translate", json={
        "project_id": "p", "source_lang": "vi", "target_lang": "en", "style": "concise", "segments": segments}))
    assert job["status"] == "completed", job
    out = job["result"]["segments"]
    assert [s["id"] for s in out] == [s["id"] for s in segments]
    assert out[0]["text"] == "EN:câu 1" and out[-1]["text"] == ""
    assert len(mock.requests) == 3 and "concisely" in mock.requests[0]["body"]["messages"][0]["content"]


def test_translate_never_drops_lines(make_client, mock):
    mock.drop_ids = {2}
    client = translate_client(make_client, mock)
    job = wait(client, client.post("/api/translate", json={
        "project_id": "p", "target_lang": "en", "segments": [{"id": 1, "text": "a"}, {"id": 2, "text": "b"}]}))
    assert job["status"] == "failed" and job["error"]["code"] == "incomplete_translation" and job["result"] is None


def test_provider_error_hides_secrets(make_client, mock):
    mock.fail_status = 401
    client = translate_client(make_client, mock)
    job = wait(client, client.post("/api/translate", json={
        "project_id": "p", "target_lang": "en", "segments": [{"id": 1, "text": "a"}]}))
    assert job["status"] == "failed" and "tr-SECRET" not in job["error"]["message"]
    assert len(mock.requests) == 1  # 401 không thử lại


def test_retry_on_temporary_error(make_client, mock):
    mock.fail_status = 503
    client = translate_client(make_client, mock)
    wait(client, client.post("/api/translate", json={
        "project_id": "p", "target_lang": "en", "segments": [{"id": 1, "text": "a"}]}))
    assert len(mock.requests) == 3


def test_provider_unreachable(make_client):
    client = make_client(translate_base_url="http://127.0.0.1:9", translate_api_key="k" * 8, translate_model="m")
    job = wait(client, client.post("/api/translate", json={
        "project_id": "p", "target_lang": "en", "segments": [{"id": 1, "text": "a"}]}))
    assert job["status"] == "failed" and "không kết nối được" in job["error"]["message"]


def test_elevenlabs_protocol_mock(make_client, mock, tmp_path):
    client = make_client(elevenlabs_api_key="xi-SECRET", elevenlabs_base_url=mock.url)
    voices = client.get("/api/tts/voices", params={"provider": "elevenlabs"}).json()["voices"]
    assert voices[0]["id"] == "abc123" and voices[0]["gender"] == "female"
    job = wait(client, client.post("/api/tts", json={
        "project_id": "p", "provider": "elevenlabs", "voice_id": "abc123", "speed": 2.0, "format": "wav",
        "include_segments": True, "segments": SEGMENTS}))
    assert job["status"] == "completed", job
    assert job["result"]["clips"] == 2 and job["result"]["segments_zip"]["size"] > 0
    assert job["result"]["duration_ms"] == pytest.approx(3500, abs=100)
    sent = [r for r in mock.requests if r["path"] == "/v1/text-to-speech/abc123"]
    assert sent[0]["headers"]["xi-api-key"] == "xi-SECRET"
    assert sent[0]["body"]["voice_settings"]["speed"] == 1.2  # kẹp trong dải của ElevenLabs


def test_vbee_protocol_mock(make_client, mock):
    client = make_client(vbee_app_id="app", vbee_token="vb-SECRET", vbee_webhook_url="https://x/api/vbee/callback",
                         vbee_api_url=mock.url, vbee_voices_url=mock.url + "/vbee-voices")
    voices = client.get("/api/tts/voices", params={"provider": "vbee", "language": "vi"}).json()["voices"]
    assert voices[0]["id"] == "hn_female_x"
    assert mock.requests[-1]["query"]["language_code"] == ["vi-VN"]
    job = wait(client, client.post("/api/tts", json={
        "project_id": "p", "provider": "vbee", "voice_id": "hn_female_x", "text": "Xin chào"}))
    assert job["status"] == "completed", job
    create = next(r for r in mock.requests if r["path"] == "/v1/tts")
    assert create["body"]["mode"] == "async" and create["body"]["voiceCode"] == "hn_female_x"
    assert create["headers"]["app-id"] == "app"
    assert client.post("/api/vbee/callback", headers={"Authorization": ""}).status_code == 200


def test_tts_not_configured(client):
    response = client.post("/api/tts", json={"project_id": "p", "provider": "elevenlabs", "voice_id": "a",
                                             "text": "hi"})
    assert response.status_code == 503
    assert client.get("/api/tts/voices", params={"provider": "vbee"}).status_code == 503


def test_openai_transcribe_returns_language_code(make_client, mock, media):
    client = make_client(asr_base_url=mock.url, asr_api_key="mock-asr-key", translate_base_url=mock.url,
                         translate_api_key="mock-key", translate_model="m")
    video = upload(client, media / "video.mp4")
    response = client.post("/api/transcribe", json={"file_id": video["file_id"], "engine": "openai-api"})
    result = wait(client, response)["result"]
    assert result["segments"] == [{"start_ms": 500, "end_ms": 2000, "text": "Hello"}]
    assert result["language"] == "en"
    # app gửi lại đúng mã này khi dịch nên API dịch phải chấp nhận
    translation = client.post("/api/translate", json={"project_id": "p", "source_lang": result["language"],
                                                      "target_lang": "vi",
                                                      "segments": [{"id": 1, "text": "Hello"}]})
    assert wait(client, translation)["status"] == "completed"


def test_transcribe_not_configured(client, media):
    video = upload(client, media / "video.mp4")
    response = client.post("/api/transcribe", json={"file_id": video["file_id"], "engine": "openai-api"})
    assert response.status_code == 503
