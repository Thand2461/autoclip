"""Templates: directed scenes, honest numbers, facts with sources, learning from several videos, transitions."""
import io
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.v1.folder_edit import Options, Sample, router
from backend.services.folder_edit import (
    graphics,
    learn,
    maps,
    render,
    research,
    script,
    study,
    templates,
    writers,
)
from backend.services.folder_edit.errors import EditError
from backend.utils.ffmpeg_utils import get_ffmpeg_path

FACTS = [{"id": "f1", "at": "c1:2", "text": "Năm 2025 có 83% hộ dùng loại này.", "source": "Cục Thống kê, 2025", "url": "https://example.org/a"}]


def _clips():
    said = ["Giá là 110 triệu", "Đây là câu hai", "Đây là câu ba", "Đây là câu bốn"]
    return [{"id": "c1", "duration": 8.0, "lines": [{"start": i * 2.0, "end": i * 2 + 2.0, "text": text} for i, text in enumerate(said)]}]


def _scenes(*scenes, facts=FACTS, **more):
    return script.build({"scenes": list(scenes), **more}, _clips(), facts=facts, keep=True)["scenes"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_every_line_is_kept_in_order_unless_dropped():
    scenes = _scenes({"lines": ["c1:3"]}, {"lines": ["c1:1"]}, drop=["c1:4"])
    assert [scene["start"] for scene in scenes] == [0.0, 2.0, 4.0]


@pytest.mark.parametrize(("graphic", "shown"), [
    ({"kind": "number", "main": "110", "under": "triệu"}, True),
    ({"kind": "number", "main": "83%", "fact": "f1"}, True),
    ({"kind": "number", "main": "83%"}, False),  # no source
    ({"kind": "number", "main": "99%", "fact": "f1"}, False),  # not in the source
    ({"kind": "bars", "items": [{"label": "A", "value": "nhiều"}, {"label": "B", "value": "ít"}]}, False),
])
def test_a_number_needs_the_speaker_or_a_source(graphic, shown):
    made = _scenes({"lines": ["c1:1"], "graphic": graphic})[0]["graphic"]
    assert bool(made) is shown
    if shown and graphic.get("fact"):
        assert made["source_url"] == FACTS[0]["url"]
        assert "Cục Thống kê" in made["source"]


def test_a_map_or_photo_that_was_not_found_becomes_a_title(tmp_path):
    made = graphics.clean({"kind": "map", "place": "Đồng Nai"})
    assert graphics.drawn({**made, "file": None}, tmp_path)["kind"] == "title"
    assert graphics.clean({"kind": "map"}) is None


def test_web_facts_need_a_page_that_was_found(monkeypatch):
    answer = '{"facts": [{"at": "c1:1", "text": "A 5%", "source": "S", "url": "https://www.example.org/a/"}, {"at": "c1:1", "text": "B", "source": "S", "url": "https://made.up/b"}]}'
    monkeypatch.setattr(writers, "search_web", lambda *a: (answer, ["https://example.org/a"]))
    found, problem = research.find("lời", "", lambda: None)
    assert [fact["url"] for fact in found] == ["https://example.org/a"]
    assert not problem


def test_encyclopedia_facts_need_their_numbers_on_the_page(monkeypatch):
    replies = iter(['{"lang": "vi", "topics": [{"at": "c1:1", "find": "Đồng Nai"}]}',
                    '{"facts": [{"at": "c1:1", "text": "Rộng 5.900 km2", "page": 1}, {"at": "c1:1", "text": "Rộng 7.000 km2", "page": 1}, {"at": "c1:1", "text": "Sai trang", "page": 4}]}'])
    monkeypatch.setattr(writers, "search_web", lambda *a: None)
    monkeypatch.setattr(writers, "ask", lambda *a: next(replies))
    monkeypatch.setattr(research, "_wikipedia", lambda name, lang: {"title": name, "url": "https://vi.wikipedia.org/x", "text": "Diện tích 5.900 km2"})
    found, _ = research.find("lời", "", lambda: None)
    assert [fact["text"] for fact in found] == ["Rộng 5.900 km2"]


def test_failed_search_does_not_stop_the_edit(monkeypatch):
    monkeypatch.setattr(writers, "search_web", lambda *a: (_ for _ in ()).throw(RuntimeError("refused")))
    monkeypatch.setattr(writers, "ask", lambda *a: (_ for _ in ()).throw(EditError("model_failed")))
    assert research.find("lời", "", lambda: None) == ([], "facts_none")


def test_map_covers_the_place():
    ring = [[106.8, 10.5], [107.6, 10.5], [107.6, 11.5], [106.8, 11.5], [106.8, 10.5]]
    found = maps.layout({"name": "X", "lat": 11.0, "lon": 107.2, "box": [10.5, 11.5, 106.8, 107.6], "shape": {"type": "Polygon", "coordinates": [ring]}})
    assert found["layers"]


def test_light_covers_only_changes_between_speaker_and_graphic():
    def plan(graphic):
        return {"graphic": {"kind": "title"} if graphic else None, "window": (0, 4.0), "length": 4.0, "key": "k"}
    plans = [plan(False), plan(True), plan(True), plan(False)]
    render.link(plans, "leak")
    assert [[edge[1] for edge in item["edges"]] for item in plans] == [["light"], ["in"], ["out"], ["light"]]


def test_highlight_finds_the_phrase_and_ignores_punctuation():
    words = ["Giá", "là", "110", "triệu,", "rất", "cao"]
    assert render.marked(words, ["110 triệu"]) == {2, 3}


def _video(path, colours):
    parts = [f"color=c={colour}:s=108x192:r=30:d=1.5" for colour in colours]
    subprocess.run([get_ffmpeg_path(), "-v", "error", "-y", *(arg for part in parts for arg in ("-f", "lavfi", "-i", part)),
                    "-filter_complex", f"concat=n={len(parts)}:v=1", "-pix_fmt", "yuv420p", str(path)], check=True)


def test_template_is_learned_from_several_videos(client, tmp_path, monkeypatch):
    seen = {}

    def look(prompt, pictures, check):
        seen["pictures"] = [Image.open(io.BytesIO(picture)).size for picture in pictures]
        return {"summary": "Số lớn", "outline": "Mở bằng số", "rules": ["một", "hai"], "caption_layout": "bar", "graphics_share": 0.6, "graphics": ["number", "hologram"],
                "accent": "#ffaa00", "strong": "red", "transition": "leak", "facts": True}
    monkeypatch.setattr(writers, "look", look)
    for name, colours in (("a", ("red", "blue", "green")), ("b", ("white", "black", "yellow"))):
        _video(tmp_path / f"{name}.mp4", colours)
    files = [("file", (f"{name}.mp4", (tmp_path / f"{name}.mp4").read_bytes())) for name in "ab"]
    sample = client.post("/folder-edits/samples", files=files, data={"name": "Của tôi"}).json()
    assert len(seen["pictures"]) >= 2
    assert (sample["name"], sample["videos"], sample["layout"], sample["rules"]) == ("Của tôi", 2, "bar", "một\nhai")
    assert sample["graphics"] == {"share": 0.6, "kinds": ["number"]}
    assert sample["theme"]["accent"] == "#FFAA00"
    assert sample["theme"]["strong"] == graphics.THEME["strong"]
    listed = client.get("/folder-edits/samples").json()
    assert [item["id"] for item in listed] == [templates.NUMBERS, sample["id"]]
    assert script.directed(Options(sample=Sample(**{key: value for key, value in listed[1].items() if key in Sample.model_fields})).model_dump())


def test_without_an_ai_that_sees_only_measurements_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(writers, "look", lambda *a: (_ for _ in ()).throw(EditError("model_failed")))
    _video(tmp_path / "a.mp4", ("red", "blue", "green", "white"))
    found = study.study([tmp_path / "a.mp4"])
    assert found["shot"]
    assert found["problem"]
    assert "graphics" not in found


def test_built_in_template_has_a_picture_and_stays(client):
    assert client.get(f"/folder-edits/samples/{templates.NUMBERS}/picture").status_code == 200
    client.delete(f"/folder-edits/samples/{templates.NUMBERS}")
    assert templates.NUMBERS in [sample["id"] for sample in learn.samples()]
    Options(sample=Sample(**{key: value for key, value in templates.BUILT_IN[0].items() if key in Sample.model_fields}))
