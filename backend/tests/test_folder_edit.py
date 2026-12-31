"""Folder edit: line splitting, script building, Drive listing, the API and one real render."""
import io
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
from PIL import Image

from backend.api.v1.folder_edit import Options, router
from backend.services.folder_edit import (
    drive,
    learn,
    media,
    pictures,
    render,
    runner,
    script,
    store,
    stumbles,
)
from backend.services.folder_edit.errors import EditError
from backend.utils.word_timing import write_word_timing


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
    ass = render.caption_ass([{"start": 0, "end": 1, "text": r"{\p1}giá\Nrẻ"}], [(0, 1)], render.look_of({"style": "clean"}))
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


def _words(text, start=0.0, step=0.3):
    return [{"start": round(start + i * step, 3), "end": round(start + i * step + 0.25, 3), "text": w} for i, w in enumerate(text.split())]


@pytest.mark.parametrize(("text", "kept"), [
    ("ờ, giá này ờm rẻ", "giá này rẻ"),
    ("bên em sẽ bên em sẽ bảo hành", "bên em sẽ bảo hành"),
    ("mà không bao, mà không bao giờ gỉ", "mà không bao giờ gỉ"),
    ("rất rất đẹp, xinh xinh", "rất rất đẹp, xinh xinh"),
    ("cỡ ba mươi ba mươi hoặc 30 60 30 60", "cỡ ba mươi ba mươi hoặc 30 60 30 60"),
    ("à đúng, ừ nhé", "à đúng, ừ nhé"),
    ("em không thể nào mà mà mà làm một kích thước để để lại", "em không thể nào mà làm một kích thước để lại"),
])
def test_only_hesitations_and_repeated_starts_are_cut(text, kept):
    words = text.split()
    cut = stumbles.automatic(words)
    assert " ".join(w for i, w in enumerate(words) if i not in cut) == kept


def test_word_times_from_the_speech_model_drive_lines_cuts_and_captions(tmp_path):
    words = _words("Nhà tắm thì là mà chật thì sao?")
    _srt(tmp_path / "a.srt", [(0, 2.5, "Nhà tắm thì là mà chật thì sao?")])
    write_word_timing(tmp_path / "a.srt", [{"start": 0, "end": 2.5, "text": "Nhà tắm thì là mà chật thì sao?", "words": [{**w, "text": " " + w["text"]} for w in words]}])
    lines = media.read_lines(tmp_path / "a.srt", [], 3)
    assert lines == [{"start": 0.0, "end": 2.35, "text": "Nhà tắm thì là mà chật thì sao?", "words": words}]
    clips = [{"id": "c1", "duration": 3, "lines": lines}]
    answer = {"scenes": [{"lines": ["c1:1"], "picture": {"at": "c1:1", "find": "small bathroom"}}], "cut": {"c1:1": ["thì là mà"]}, "fix": {"c1:1": "Nhà tắm chật thì sao?"}}
    result = script.build(answer, clips)
    caption = result["scenes"][0]["captions"][0]
    assert caption["text"] == "Nhà tắm chật thì sao?" and caption["full"] == lines[0]["text"]
    assert caption["cuts"] == [{"start": 0.6, "end": 1.5, "text": "thì là mà"}]
    assert len(caption["words"]) == 5 and script.length(result) == pytest.approx(1.45)
    assert stumbles.subtract([(0, 2.35)], caption["cuts"]) == [(0, 0.6), (1.5, 2.35)]
    assert result["scenes"][0]["picture"] == {"start": 0.0, "end": 2.35, "query": "small bathroom"}
    plain = script.build({**answer, "fix": {}}, clips, cut_stumbles=False, pictures=False)["scenes"][0]
    assert plain["picture"] is None and "cuts" not in plain["captions"][0] and plain["captions"][0]["text"] == lines[0]["text"]
    # Cutting everything would leave a silent scene, so the line stays whole.
    whole = script.build({**answer, "cut": {"c1:1": [lines[0]["text"]]}, "fix": {}}, clips)["scenes"][0]["captions"][0]
    assert "cuts" not in whole


def test_words_stacked_on_a_sentence_end_do_not_lose_the_word_times_of_the_file(tmp_path):
    _srt(tmp_path / "a.srt", [(0, 2, "một hai ba bốn"), (2, 4, "năm sáu bảy tám")])
    stacked = [{"start": 2.0, "end": 3.9, "text": "năm"}, *({"start": 4.0, "end": 4.0, "text": w} for w in ("sáu", "bảy", "tám"))]
    write_word_timing(tmp_path / "a.srt", [{"start": 0, "end": 2, "text": "một hai ba bốn", "words": _words("một hai ba bốn")},
                                           {"start": 2, "end": 4, "text": "năm sáu bảy tám", "words": stacked}])
    assert all(line["words"] for line in media.read_lines(tmp_path / "a.srt", [], 4))


def _level(path, start, seconds):
    """RMS in dB of one stretch of a file."""
    proc = media.run([media.get_ffmpeg_path(), "-v", "error", "-ss", start, "-t", seconds, "-i", path, "-ac", 1, "-ar", 16000, "-f", "s16le", "-"])
    samples = array("h", proc.stdout)
    return 10 * math.log10(sum(v * v for v in samples) / len(samples) / 32768 ** 2 + 1e-12)


def test_sounds_music_and_only_changed_scenes_are_rendered_again(client, tmp_path, monkeypatch):
    clip = tmp_path / "a.mp4"
    subprocess.run([media.get_ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=360x640:r=30:d=9",
                    "-f", "lavfi", "-i", "sine=f=300:d=9,volume='if(between(mod(t,3),1,2),0.0001,1)':eval=frame",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)], check=True)
    options = {"target_seconds": 10, "style": "bold", "captions": "on", "headline": False, "cut_silence": False, "zoom": False, "music": "off", "sounds": False}
    job = store.create("", options, {})
    folder = store.directory(job["id"])
    (folder / "clips" / "000.mp4").write_bytes(clip.read_bytes())
    (folder / "work").mkdir()
    media.extract_wav(clip, folder / "work" / "c1.wav")
    scenes = [{"id": str(i), "clip": "c1", "start": i * 3.0, "end": i * 3 + 3.0, "headline": "", "captions": [{"start": i * 3.0, "end": i * 3 + 3.0, "text": f"câu {i}"}]} for i in range(3)]
    job.update(clips=[{"id": "c1", "file": "000.mp4", "duration": 9.0, "skipped": None, "lines": []}], script={"scenes": scenes})
    made = []
    original = render._cut
    monkeypatch.setattr(render, "_cut", lambda plan, *a: (made.append(plan["start"]), original(plan, *a)))

    def go(**changes):
        job["options"] = {**options, **changes}
        made.clear()
        length = render.render(job, folder, lambda share: None, lambda: None)
        assert length == pytest.approx(sum(s["end"] - s["start"] for s in scenes), abs=0.35)
        decoded = media.run([media.get_ffmpeg_path(), "-v", "error", "-i", folder / "final.mp4", "-f", "null", "-"])
        assert decoded.returncode == 0 and not decoded.stderr
        return {path.name for path in (folder / "cache").glob("*.scene.mov")}

    final = folder / "final.mp4"
    before = go()
    assert len(before) == 3 and len(made) == 3
    quiet = _level(final, 1.3, 0.4)
    assert go(music="calm") == before and not made
    assert _level(final, 1.3, 0.4) > quiet + 15
    assert _level(final, 0.2, 0.6) - _level(final, 1.3, 0.4) > 6  # speech stays well above the music
    (folder / "music").write_bytes((render.SOUNDS / "hit.ogg").read_bytes())
    go(music="own")
    assert _level(final, 1.3, 0.4) > quiet + 10

    scenes[1]["captions"][0]["text"] = "đã sửa"
    after = go()
    assert len(after & before) == 2 and not made  # new text on the same cut
    assert go(style="box").isdisjoint(after)
    scenes[2], scenes[0] = scenes[0], scenes[2]
    scenes.append(scenes[0])  # the same scene twice
    assert len(go()) == 3

    plans = [{"headline": "A", "length": 3.0, "window": None}, {"headline": "", "length": 3.0, "window": (1.0, 2.0)}, {"headline": "B", "length": 3.0, "window": None}]
    events = render.sound_events(plans, [{"clip": "c1"}, {"clip": "c1"}, {"clip": "c1"}])
    assert events == [("hit", 0.05), ("pop", 4.0), ("whoosh", 5.8)]
    go(sounds=True, headline=True)
    assert [scene["parts"] for scene in job["timeline"]] and job["timeline"][0]["sounds"] == []
    scenes[0]["sounds"] = [{"name": "pop", "at": 1.0}, {"name": "hit", "at": 99}]
    go(sounds=True)
    assert job["timeline"][0]["sounds"] == [{"name": "pop", "at": 1.0}]


def test_hdr_clip_becomes_an_ordinary_video(tmp_path):
    source = tmp_path / "hdr.mp4"
    tags = "setparams=range=tv:color_primaries=bt2020:color_trc=arib-std-b67:colorspace=bt2020nc"
    subprocess.run([media.get_ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=white:s=360x640:r=30:d=2,format=yuv420p10le,{tags}",
                    "-f", "lavfi", "-i", "sine=d=2", "-c:v", "libx264", str(source)], check=True)
    assert media.probe(source)["hdr"] is True
    plan = {"start": 0, "end": 1.0, "parts": [(0, 1.0)], "zoom": 1.0}
    (tmp_path / "work").mkdir()
    render._cut(plan, {"path": source, "hdr": True}, tmp_path / "work", tmp_path / "base.mov")
    assert media.probe(tmp_path / "base.mov")["hdr"] is False


def _sample(folder, look, seconds=12):
    """A video with six shots of two seconds and captions drawn in the given look."""
    fonts = folder / "fonts"
    fonts.mkdir()
    for name in (render.CAPTION_FONT, render.NARROW_FONT):
        (fonts / name).write_bytes((render.FONTS / name).read_bytes())
    words = ["mà", "nhà", "tắm", "của", "mình", "quá", "chật", "nên", "các", "bạn", "phải", "đặt", "riêng", "một", "cái", "hộc", "âm", "tường", "đúng", "kích", "thước", "để", "đồ", "dầu", "gội"]
    cues = [{"start": i * 1.0, "end": i + 0.95, "text": " ".join(words[i * 2 % 20:i * 2 % 20 + 4])} for i in range(seconds)]
    (folder / "s.ass").write_text(render.caption_ass(cues, [(0, seconds)], look), encoding="utf-8")
    colours = ["0x5B7F86", "0xB08A60", "0x303A44", "0xA8B8B0", "0x5A3A48", "0x80A070"]
    inputs = [arg for colour in colours for arg in ("-f", "lavfi", "-i", f"color={colour}:s=540x960:r=15:d=2")]
    media.ffmpeg(*inputs, "-filter_complex", "".join(f"[{i}:v]" for i in range(6)) + "concat=n=6,noise=alls=12:allf=t,ass=s.ass:fontsdir=fonts,format=yuv420p[v]",
                 "-map", "[v]", "-preset", "ultrafast", "sample.mp4", cwd=folder)
    return folder / "sample.mp4"


@pytest.mark.parametrize(("style", "upper", "accent", "plate"), [("bold", True, "#FFD633", None), ("box", False, "#FFD633", "#101215"), ("clean", False, None, None)])
def test_sample_video_teaches_pace_and_captions(tmp_path, style, upper, accent, plate):
    found = learn.measure(_sample(tmp_path, render.look_of({"style": style})))
    assert found["shot"] == pytest.approx(2.0, abs=0.15)
    captions = found["captions"]
    assert (captions["upper"], captions["plate"], captions["accent_plate"]) == (upper, plate, False)
    assert captions["words"] in (3, 4, 5)
    assert bool(captions["accent"]) == bool(accent)
    if accent:
        assert all(abs(int(captions["accent"][i:i + 2], 16) - int(accent[i:i + 2], 16)) < 24 for i in (1, 3, 5))
    # Rendering with what was learned gives the look back.
    look, wanted = render.look_of({"style": "clean", "sample": found}), render.look_of({"style": style})
    assert look["size"] == pytest.approx(wanted["size"], rel=0.12)
    assert look["margin"] == pytest.approx(wanted["margin"], abs=25)
    assert (look["box"], look["font"]) == (wanted["box"], wanted["font"])


def test_highlight_behind_the_word_is_learned(tmp_path):
    look = {**render.look_of({"style": "bold"}), "font": "Barlow Condensed Black", "size": 120, "pill": "&H00552DFF", "active": "&H00FFFFFF"}
    captions = learn.measure(_sample(tmp_path, look))["captions"]
    assert captions["accent_plate"] is True and captions["accent"].startswith("#F")
    learned = render.look_of({"style": "bold", "sample": {"captions": captions}})
    assert learned["pill"] and learned["font"] == "Barlow Condensed Black"
    assert learned["size"] == pytest.approx(120, rel=0.12)


def test_shots_follow_the_learned_pace():
    captions = [{"start": 10.0, "words": [[10.0, 10.4], [10.5, 11.0]]}, {"start": 12.1}, {"start": 14.2}]
    parts = [(10.0, 13.0), (13.5, 16.5)]
    pieces = render.shots(parts, captions, 2.0)
    assert [n for *_, n in pieces] == [0, 1, 1, 2]
    assert pieces[0][1] == pytest.approx(12.1, abs=0.04)  # changes where the caption begins
    assert sum(b - a for a, b, _ in pieces) == pytest.approx(6.0)
    assert [n for *_, n in render.shots(parts, captions, 30.0)] == [0, 0]


def test_sample_api(client, tmp_path):
    video = _sample(tmp_path, render.look_of({"style": "bold"}))
    added = client.post("/folder-edits/samples", files={"file": ("Mẫu đẹp.mp4", video.read_bytes())}).json()
    assert added["name"] == "Mẫu đẹp" and client.get("/folder-edits/samples").json() == [added]
    assert client.get(f"/folder-edits/samples/{added['id']}/picture").headers["content-type"] == "image/jpeg"
    assert not list(store.root().glob("sample-*"))
    assert Options(sample=added).model_dump()["sample"]["captions"] == added["captions"]
    assert client.post("/folder-edits/samples", files={"file": ("a.mp4", b"text")}).json()["detail"]["code"] == "sample_unusable"
    assert client.delete(f"/folder-edits/samples/{added['id']}").json() == {"ok": True}
    assert client.get("/folder-edits/samples").json() == [] and store.list_jobs() == []


def test_music_upload_and_preview(client):
    job = store.create("", {}, {})
    assert client.get("/folder-edits/sounds/calm").headers["content-type"] == "audio/ogg"
    assert client.get("/folder-edits/sounds/other").status_code == 422
    good = (render.SOUNDS / "pop.ogg").read_bytes()
    assert client.post(f"/folder-edits/{job['id']}/music", files={"file": ("a.ogg", good)}).json() == {"ok": True}
    assert client.post(f"/folder-edits/{job['id']}/music", files={"file": ("a.txt", b"text")}).json()["detail"]["code"] == "music_unusable"
    folder = store.directory(job["id"])
    assert (folder / "music").read_bytes() == good and not list(folder.glob("*.part"))
    assert render.music_file({}, folder) == folder / "music" and render.music_file({"music": "off"}, folder) is None


def test_timeline_pictures_and_own_sounds(client, tmp_path):
    job = store.create("", {}, {})
    folder = store.directory(job["id"])
    subprocess.run([media.get_ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=360x640:d=2", str(folder / "clips" / "000.mp4")], check=True)
    store.update(job["id"], clips=[{"id": "c1", "file": "000.mp4", "duration": 2.0}])
    url = f"/folder-edits/{job['id']}/frames"
    assert Image.open(io.BytesIO(client.get(f"{url}/c1/12").content)).size == (120, 214)
    assert client.get(f"{url}/c1/9999").status_code == 200  # past the end: the last picture
    assert client.get(f"{url}/c2/1").status_code == 404 and client.get(f"{url}/c1/-1").status_code == 422
    plans = [{"headline": "A", "length": 3.0, "window": None}, {"headline": "B", "length": 3.0, "window": None}]
    assert render.sound_events(plans, [{"clip": "c1", "sounds": []}, {"clip": "c1", "sounds": [{"name": "pop", "at": 1.5}]}]) == [("pop", 4.5)]


def test_trimmed_scene_drops_the_words_it_no_longer_holds():
    cue = {"start": 0.0, "end": 4.0, "text": "một hai ba bốn"}
    look = render.look_of({"style": "clean"})
    assert "ba bốn" in render.caption_ass([cue], [(2.05, 4.0)], look) and "hai" not in render.caption_ass([cue], [(2.05, 4.0)], look)
    timed = {**cue, "words": [[0, 1], [1, 2], [2, 3], [3, 4]]}
    assert ",một hai\n" in render.caption_ass([timed], [(0, 2.0)], look).replace("}", ",")


def test_large_text_can_have_its_own_time(tmp_path):
    scene = {"id": "a", "clip": "c1", "start": 0.0, "end": 6.0, "headline": "giá", "captions": [], "headline_start": 2.0, "headline_end": 4.0}
    options = {"style": "bold", "captions": "off", "cut_silence": False}
    plan = render.plan_scene(0, scene, {"file": "a", "duration": 6.0}, [0.0] * 300, options, tmp_path)
    assert plan["text_at"] == pytest.approx((2.0, 4.0), abs=0.15)
    moved = render.plan_scene(0, {**scene, "headline_end": 5.0}, {"file": "a", "duration": 6.0}, [0.0] * 300, options, tmp_path)
    assert moved["key"] != plan["key"] and moved["base_key"] == plan["base_key"]


def test_picture_sources_and_key(client, monkeypatch):
    calls = []

    def answer(url, params, headers=None):
        calls.append((url, params, headers))
        if "openverse" in url:
            return {"results": [
                {"title": "Bath", "url": "https://x.test/a.jpg", "thumbnail": "https://x.test/t.jpg", "creator": "An", "width": 900, "height": 1600, "tags": [{"name": "tub"}]},
                {"title": "tiny", "url": "https://x.test/b.jpg", "width": 100, "height": 100}]}
        if headers["Authorization"] != "good":
            raise EditError("picture_key_invalid")
        if "videos" in url:
            files = [{"file_type": "video/mp4", "width": w, "height": h, "link": f"https://x.test/{w}.mp4"} for w, h in ((2160, 3840), (1080, 1920), (1920, 1080))]
            return {"videos": [{"url": "https://www.pexels.com/video/a-small-bathroom-123/", "image": "i", "duration": 9, "user": {"name": "B"}, "video_files": files}]}
        return {"photos": [{"url": "https://www.pexels.com/photo/1/", "alt": "sink", "photographer": "C", "src": {"medium": "m", "large2x": "l"}}]}
    monkeypatch.setattr(pictures, "_json", answer)
    found = client.get("/folder-edits/picture-search", params={"q": "bath"}).json()
    assert [(item["title"], item["credit"]) for item in found] == [("Bath (tub)", "An / Openverse")]
    assert "url" not in found[0] and calls[0][1]["license"] == "cc0,pdm"

    assert client.put("/folder-edits/picture-source", json={"key": "bad"}).json()["detail"]["code"] == "picture_key_invalid"
    assert client.put("/folder-edits/picture-source", json={"key": "good"}).json() == {"pictures": "pexels"}
    found = pictures.search("bath")
    assert [(item["kind"], item["title"]) for item in found] == [("video", "a small bathroom"), ("image", "sink")]
    assert pictures._found[found[0]["id"]]["url"].endswith("/1080.mp4")
    assert client.put("/folder-edits/picture-source", json={"key": ""}).json() == {"pictures": "openverse"}


def test_pictures_cover_the_speaker_and_a_missing_one_does_not_stop_the_video(client, tmp_path, monkeypatch):
    clip = tmp_path / "a.mp4"
    subprocess.run([media.get_ffmpeg_path(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=blue:s=360x640:r=30:d=6",
                    "-f", "lavfi", "-i", "sine=f=300:d=6", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip)], check=True)
    red = io.BytesIO()
    Image.new("RGB", (900, 1600), "red").save(red, "JPEG")
    job = store.create("", {"target_seconds": 10, "style": "bold", "captions": "auto", "headline": True, "cut_silence": False, "zoom": False, "pictures": True}, {})
    folder = store.directory(job["id"])
    (folder / "clips" / "000.mp4").write_bytes(clip.read_bytes())
    (folder / "work").mkdir()
    media.extract_wav(clip, folder / "work" / "c1.wav")

    def scene(name, start, query):
        return {"id": name, "clip": "c1", "start": start, "end": start + 3, "headline": "Giá", "captions": [{"start": start, "end": start + 3, "text": "một hai ba"}],
                "picture": {"start": start + 1, "end": start + 2, "query": query}}
    store.update(job["id"], clips=[{"id": "c1", "file": "000.mp4", "duration": 6, "skipped": None, "lines": [], "burned_captions": True}],
                 script={"title": "", "idea": "", "model": "m", "scenes": [scene("a", 0, "red wall"), scene("b", 3, "offline")]})

    def found(query):
        if query == "offline":
            raise EditError("picture_unreachable")
        pictures._found["0" * 12] = {"url": "https://x.test/a.jpg", "credit": "An", "link": "https://x.test"}
        return [{"id": "0" * 12, "kind": "image", "title": "red wall"}]

    class Response:
        def __enter__(self): return self
        def __exit__(self, *a): return None
        def raise_for_status(self): return None
        def iter_content(self, size): return [red.getvalue()]
    monkeypatch.setattr(pictures, "search", found)
    monkeypatch.setattr(pictures, "_choose", lambda wanted: {"1": 1})
    monkeypatch.setattr(pictures.requests, "get", lambda *a, **k: Response())
    # A person fills the right half, so the headline goes behind them while no picture is shown.
    monkeypatch.setattr(render, "place_headline", lambda *a: (400, True))

    def matte(base, dest, **kwargs):
        media.ffmpeg("-f", "lavfi", "-i", "color=black:s=540x960:r=30:d=3,drawbox=x=270:w=270:h=960:color=white:t=fill", dest)
        return dest
    monkeypatch.setattr(render.subject_matte, "generate_scene_matte", matte)
    runner._run(job["id"], False, "")
    job = store.get(job["id"])
    assert job["status"] == "done", job["error"]
    first, second = (s["picture"] for s in job["script"]["scenes"])
    assert first["file"] and first["credit"] == "An" and second["tried"] and not second.get("file")
    assert job["script"]["picture_problem"] == "picture_unreachable"
    assert client.get(f"/folder-edits/{job['id']}/pictures/{first['file']}").status_code == 200
    assert client.get(f"/folder-edits/{job['id']}/pictures/job.json").status_code == 404

    def pixel(at, x, y):
        proc = media.run([media.get_ffmpeg_path(), "-v", "error", "-ss", at, "-i", folder / "final.mp4", "-frames:v", 1,
                          "-vf", f"crop=2:2:{x}:{y},format=rgb24", "-f", "rawvideo", "-"])
        return tuple(proc.stdout[:3])
    assert pixel(0.5, 100, 1000)[2] > 150 and pixel(2.5, 100, 1000)[2] > 150
    assert pixel(1.5, 100, 1000)[0] > 150 and pixel(1.5, 1000, 1000)[0] > 150  # also over the person
    assert pixel(4.5, 100, 1000)[2] > 150

    files = {"file": ("mine.png", red.getvalue())}
    assert client.post(f"/folder-edits/{job['id']}/pictures/upload", files=files).json()["kind"] == "image"
    assert client.post(f"/folder-edits/{job['id']}/pictures/upload", files={"file": ("x.png", b"no")}).json()["detail"]["code"] == "picture_unusable"
    assert client.post(f"/folder-edits/{job['id']}/pictures", json={"id": "gone"}).json()["detail"]["code"] == "picture_expired"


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
