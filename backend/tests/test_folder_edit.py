"""Folder edit: line splitting, script building, Drive listing, the API and one real render."""
import itertools
import json
import math
import subprocess
import time
import wave
from array import array

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1.folder_edit import router
from backend.services.folder_edit import drive, media, render, runner, script, store
from backend.services.folder_edit.errors import EditError


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _tone(path, spans, seconds):
    """Speech stand-in: a tone inside ``spans``, near silence elsewhere."""
    samples = array("h", (
        int((9000 if any(a <= i / media.RATE < b for a, b in spans) else 5) * math.sin(i * 0.2)) for i in range(int(seconds * media.RATE))))
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, media.RATE, 0, "NONE", ""))
        out.writeframes(samples.tobytes())


def _srt(path, cues):
    def clock(t):
        return f"00:00:{int(t):02d},{round(t % 1 * 1000):03d}"
    path.write_text("\n".join(f"{i}\n{clock(a)} --> {clock(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues, 1)), encoding="utf-8")


def _clips():
    lines = [{"start": float(i), "end": i + 1.0, "text": f"câu {i}"} for i in range(6)]
    return [{"id": "c1", "duration": 6.0, "lines": lines}, {"id": "c2", "duration": 6.0, "lines": lines}, {"id": "c3", "duration": 1, "lines": None}]


def test_long_silence_is_removed_and_short_pause_stays(tmp_path):
    _tone(tmp_path / "a.wav", [(0, 1), (1.2, 2), (3.5, 5)], 5)
    parts = media.spoken_parts(media.loudness(tmp_path / "a.wav"), 0, 5)
    assert len(parts) == 2
    assert parts[0][1] == pytest.approx(2.12, abs=0.05)
    assert parts[1] == pytest.approx((3.38, 5), abs=0.05)


def test_captions_follow_speech_after_silence_is_removed():
    parts = [(1.0, 2.0), (4.0, 5.0)]
    assert render.remap(parts, 1.5) == pytest.approx(0.5)
    assert render.remap(parts, 3.0) == pytest.approx(1.0)
    assert render.remap(parts, 4.5) == pytest.approx(1.5)


def test_transcript_lines_are_short_ordered_and_skip_invented_text(tmp_path):
    _tone(tmp_path / "a.wav", [(0, 20)], 20)
    _srt(tmp_path / "a.srt", [
        (0, 9, "một hai ba bốn năm sáu bảy tám chín mười mười một mười hai mười ba mười bốn mười lăm"),
        (9, 11, "Hãy subscribe cho kênh Ghiền Mì Gõ Để không bỏ lỡ những video hấp dẫn"),
        (11, 15, "20, 21, " * 20),
        (15, 19.5, "ạ"),
    ])
    lines = media.read_lines(tmp_path / "a.srt", media.loudness(tmp_path / "a.wav"), 20)
    assert " ".join(line["text"] for line in lines).endswith("mười lăm")
    assert all(len(line["text"].split()) <= media.MAX_LINE_WORDS for line in lines)
    assert all(a["end"] <= b["start"] for a, b in itertools.pairwise(lines))


def test_script_keeps_only_real_unused_lines_and_splits_gaps():
    result = script.build({"title": "T", "scenes": [
        {"lines": ["c1:1", "c1:2", "c1:5", "c9:1", 3], "headline": "Giá"},
        {"lines": ["c1:1"], "headline": "lặp"},
        {"lines": ["c2:3"], "headline": None},
    ], "fix": {"c1:2": "câu đã sửa", "c2:3": 5}}, _clips())
    assert [(s["clip"], s["start"], s["end"], s["headline"]) for s in result["scenes"]] == [
        ("c1", 0.0, 2.0, "Giá"), ("c1", 4.0, 5.0, ""), ("c2", 2.0, 3.0, "")]
    assert result["scenes"][0]["captions"][1]["text"] == "câu đã sửa"


@pytest.mark.parametrize("answer", [None, [], {"scenes": "x"}, {"scenes": [{"lines": ["c7:1"]}]}])
def test_unusable_script_is_refused(answer):
    with pytest.raises(EditError, match="script_invalid"):
        script.build(answer, _clips())


def test_drive_links_and_listing(monkeypatch):
    assert drive.parse("https://drive.google.com/drive/folders/1Dte3W6XKOaj8?usp=sharing") == ("folder", "1Dte3W6XKOaj8")
    assert drive.parse("https://drive.google.com/file/d/1Dte3W6XKOaj8/view") == ("file", "1Dte3W6XKOaj8")
    with pytest.raises(EditError, match="drive_link_invalid"):
        drive.parse("https://example.com/drive/folders/1Dte3W6XKOaj8")

    def entry(item, href, name):
        return f'<div class="flip-entry" id="entry-{item}" tabindex="0"><a href="{href}"><div class="flip-entry-title">{name}</div></a></div>'

    class Page:
        status_code = 200
        text = entry("fileAAAAAAAA", "https://drive.google.com/file/d/fileAAAAAAAA/view", "a &amp; b.MOV") + entry(
            "foldBBBBBBBB", "https://drive.google.com/drive/folders/foldBBBBBBBB", "sub")
    monkeypatch.setattr(drive.requests, "get", lambda *a, **k: Page)
    assert drive.list_files("https://drive.google.com/drive/folders/1Dte3W6XKOaj8") == [("fileAAAAAAAA", "a & b.MOV")]


def test_headline_avoids_hiding_much_of_the_word():
    empty = bytes(render.MATTE_W * render.MATTE_H)
    assert render.place_headline([empty], 900, 200)[1] is True
    covered = bytes([255]) * (render.MATTE_W * render.MATTE_H)
    assert render.place_headline([covered], 900, 200)[1] is False
    assert render.place_headline([], 900, 200)[1] is False


def test_caption_text_cannot_inject_subtitle_commands():
    ass = render.caption_ass([{"start": 0, "end": 1, "text": r"{\p1}giá\Nrẻ"}], [(0, 1)], "clean")
    assert "p1}giá" not in ass and r"\N" not in ass


def test_api_rejects_bad_requests(client, monkeypatch):
    monkeypatch.setattr(runner, "start", lambda *a, **k: True)
    assert client.post("/folder-edits", data={}).status_code == 422
    assert client.post("/folder-edits", data={"link": "https://example.com"}).json()["detail"]["code"] == "drive_link_invalid"
    assert client.get("/folder-edits/..%2f..").status_code == 404
    assert client.get("/folder-edits/zzzzzzzzzzzz").status_code == 404
    job = client.post("/folder-edits", data={"link": "https://drive.google.com/drive/folders/1Dte3W6XKOaj8"}).json()
    store.update(job["id"], clips=[{"id": "c1", "duration": 3, "skipped": None}], script={"scenes": []})
    scene = {"id": "a", "clip": "c1", "start": 0, "end": 9, "headline": "", "captions": []}
    assert client.post(f"/folder-edits/{job['id']}/render", json={"scenes": [scene]}).status_code == 422
    store.update(job["id"], status="running")
    assert client.delete(f"/folder-edits/{job['id']}").status_code == 409
    store.fail_interrupted()
    assert store.get(job["id"])["error"]["code"] == "interrupted"


def test_clips_to_video_then_edit_and_render_again(client, tmp_path, monkeypatch):
    """Whole flow with real ffmpeg; only the language model's answer is supplied."""
    video = tmp_path / "a.mp4"
    subprocess.run([media.get_ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x360:r=25:d=5",
                    "-f", "lavfi", "-i", "sine=f=300:d=5", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)], check=True)
    _srt(tmp_path / "a.srt", [(0, 2, "Giá bao nhiêu?"), (2, 4, "Năm mươi nghìn thôi nhé.")])

    (tmp_path / "b.mp4").write_bytes(video.read_bytes() + b"\0\0\0\x0cfreecopy")  # same clip, different bytes

    class Manager:
        def call_with_retry(self, prompt, text):
            assert "c1:1" in text
            return json.dumps({"title": "Giá", "scenes": [{"lines": ["c1:2"], "headline": "Rẻ"}, {"lines": ["c1:1"], "headline": ""}]})
        parse_json_response = staticmethod(json.loads)
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", Manager)
    monkeypatch.setattr(script, "model_name", lambda: "test-model")
    monkeypatch.setattr(render.subject_matte, "generate_scene_matte", lambda *a, **k: None)

    def finish(job_id):
        for _ in range(300):
            job = client.get(f"/folder-edits/{job_id}").json()
            if job["status"] not in store.ACTIVE:
                assert job["status"] == "done", job["error"]
                return job
            time.sleep(0.2)
        raise AssertionError("still running")

    files = [("files", (name, (tmp_path / src).read_bytes())) for name, src in (("x/a.mp4", "a.mp4"), ("x/a.srt", "a.srt"), ("x/b.mp4", "b.mp4"), ("x/n.txt", "a.srt"))]
    job = finish(client.post("/folder-edits", files=files, data={"options": json.dumps({"target_seconds": 10})}).json()["id"])
    assert [clip["skipped"] for clip in job["clips"]] == [None, "duplicate", "not_video"]
    path = store.directory(job["id"]) / "final.mp4"
    info = media.probe(path)
    assert (info["width"], info["height"], info["has_audio"]) == (1080, 1920, True)
    assert info["duration"] == pytest.approx(4, abs=0.3)

    client.post(f"/folder-edits/{job['id']}/render", json={"scenes": job["script"]["scenes"][:1], "options": {"style": "box"}})
    again = finish(job["id"])
    assert again["options"]["style"] == "box" and len(again["script"]["scenes"]) == 1
    assert media.probe(path)["duration"] == pytest.approx(2, abs=0.3)
    assert client.get(f"/folder-edits/{job['id']}/video", headers={"Range": "bytes=0-9"}).status_code == 206
    assert client.delete(f"/folder-edits/{job['id']}").json() == {"ok": True}
    assert not path.exists()
