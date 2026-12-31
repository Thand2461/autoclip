"""Templates: directed scenes, honest numbers, facts with sources, learning from several videos, transitions."""
import io
import subprocess
from itertools import pairwise

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.v1.folder_edit import Options, Sample, router
from backend.services.folder_edit import (
    faces,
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


def _place(name, lon, lat, size=0.1, area=True):
    ring = [[lon - size, lat - size], [lon + size, lat - size], [lon + size, lat + size], [lon - size, lat + size], [lon - size, lat - size]]
    return {"name": name, "area": area, "at": [lon, lat], "box": [lon - size, lat - size, lon + size, lat + size], "shape": {"type": "Polygon", "coordinates": [ring]}}


def _osm(monkeypatch, tmp_path, places):
    monkeypatch.setattr(maps, "get_data_directory", lambda: tmp_path)
    monkeypatch.setattr(maps, "_ask", lambda name, fetch: next((rows for query, rows in places.items() if name.startswith(f"place2 {query} ")), []))


def test_a_town_is_not_mixed_up_with_an_office_or_a_ward(monkeypatch, tmp_path):
    _osm(monkeypatch, tmp_path, {"Thành phố Thủ Đức": [_place("Ban chỉ huy Thành phố Thủ Đức", 106.7, 10.8, 0.001, False)],
                                 "thủ đức, Việt Nam": [_place("Phường Thủ Đức", 106.75, 10.85, 0.02)], "Quận 7": [_place("Quận 7", 106.7, 10.7)]})
    found = maps.find("Thành phố Thủ Đức")
    assert found["name"] == "Phường Thủ Đức" and found["shape"] is None  # the pin is right, the outline of the ward would not be
    assert maps.find("Quận 7")["shape"]
    assert maps.find("10.85, 106.75")["at"] == [106.75, 10.85]
    with pytest.raises(EditError):
        maps.find("Tỉnh Không Có")


def test_distances_come_from_the_map_and_not_from_the_model(monkeypatch, tmp_path):
    _osm(monkeypatch, tmp_path, {"Dự án A": [_place("Dự án A", 107.0, 10.8, 0.001)], "Chợ B": [_place("Chợ B", 107.1, 10.8, 0.001)]})
    asked = {"kind": "nearby", "place": "Dự án A", "items": [{"label": "Chợ B", "value": "1 km"}, {"label": "Không có"}]}
    graphic = graphics.clean(asked)
    assert graphic["items"][0]["value"] == ""
    monkeypatch.setattr(maps, "_osrm", lambda *_: {"distances": [[0, 12_340]], "durations": [[0, 1_080]]})
    _, drawn, items = maps._nearby(graphic, maps.find("Dự án A"), "phút")
    assert [item["value"] for item in items] == ["12 km · 18 phút"] and len(drawn["points"]) == 1

    def down(*_):
        raise EditError("map_unreachable")
    monkeypatch.setattr(maps, "_osrm", down)
    _, _, items = maps._nearby(graphic, maps.find("Dự án A"), "phút")
    assert items[0]["value"] == "≈ 11 km"  # as the crow flies, and it says so


def test_map_covers_all_places():
    frame = maps.Frame([(106.8, 10.5), (107.6, 11.5)])
    a, b = frame.spot((106.8, 11.5)), frame.spot((107.6, 10.5))
    assert 0 < a["x"] < b["x"] < 1080 and 400 < a["y"] < b["y"] < 1500
    layers = frame.layers()
    assert len(layers) == 3
    last = layers[-1]["tiles"]
    assert min(t["x"] for t in last) <= 0 and max(t["x"] + t["size"] for t in last) >= 1080 and min(t["y"] for t in last) <= 0 and max(t["y"] + t["size"] for t in last) >= 1920


def test_numbers_said_in_two_halves_and_names_with_a_number():
    def told(text, everything="", **shown):
        return script._told({"kind": "number", "over": "", "main": "", "under": "", "items": [], **shown}, text, everything)
    assert told("giá là 2 tỷ 9", main="2,9 tỷ")
    assert not told("giá là 2 tỷ", main="2,9 tỷ")
    assert told("giá là 5 tỷ", "tại FPT Plaza 1 này", over="FPT Plaza 1", main="5 tỷ")
    assert not told("giá là 5 tỷ", "tại FPT Plaza 1 này", over="Lãi 1%", main="5 tỷ")


def test_captions_stay_short_and_keep_the_stressed_phrase_together():
    words = ["Nhưng", "đây", "là", "căn", "ngon", "nhất", "trong", "ba", "phòng", "ngủ", "đang", "bán", "ở", "đây"]
    stressed = render.marked(words, ["căn ngon nhất"])
    edges = render._breaks(words, stressed, 3)
    assert edges[0] == 0 and edges[-1] == len(words) and all(0 < b - a <= render.MOST_WORDS for a, b in pairwise(edges))
    assert not {4, 5} & set(edges)


def test_punch_only_happens_on_the_speaker():
    parts = [(0.0, 10.0)]
    captions = [{"start": 1.0, "end": 3.0, "punch": True}, {"start": 3.1, "end": 4.0, "punch": True}, {"start": 7.0, "end": 9.0, "punch": True}]
    assert render._punches(captions, parts, None) == [(1.0, 4.0), (7.0, 9.0)]
    assert render._punches(captions, parts, (6.0, 10.0)) == [(1.0, 4.0)]
    assert render._closer([], 10) == ""


def test_wide_clip_follows_the_face():
    assert faces.is_wide({"width": 1920, "height": 1080}) and not faces.is_wide({"width": 1080, "height": 1920})
    assert faces.path([], 0, 5) == [(0.0, 0.5)]
    assert faces.path([(t, 0.7) for t in range(6)], 0, 5) == [(0.0, 0.7)]
    moving = faces.path([(float(t), 0.2 + 0.1 * t) for t in range(6)], 0, 5)
    assert len(moving) > 2 and moving[0][1] < moving[-1][1]
    assert "if(lt(t," in faces.crop(moving)


def test_revision_changes_only_what_the_answer_mentions():
    clips = [{"id": "c1", "lines": [{"start": i * 2.0, "end": i * 2.0 + 1.8, "text": f"câu {word}"} for i, word in enumerate(("một", "hai", "ba"))]}]
    first = script.build({"title": "T", "scenes": [{"lines": ["c1:1"]}, {"lines": ["c1:2"], "graphic": {"kind": "title", "main": "GIỮ"}}], "punch": ["c1:1"], "marks": {"c1:1": ["một"]}, "drop": ["c1:3"]}, clips, keep=True)
    first["scenes"][0]["start"] = 0.2  # trimmed by hand
    told, before = script.plan(first, clips)
    assert "GIỮ" in told
    after = script.build({"scenes": [{"lines": ["c1:1"]}, {"lines": ["c1:2"], "graphic": "same"}], "fix": {"c1:2": "câu số hai"}, "no_punch": ["c1:1"]}, clips, keep=True, before=before)
    one, two = after["scenes"]
    assert len(after["scenes"]) == 2 and one["start"] == 0.2 and one["captions"][0]["marks"] == ["một"] and "punch" not in one["captions"][0]
    assert two["graphic"] == first["scenes"][1]["graphic"] and two["captions"][0]["text"] == "câu số hai"


def test_changed_template_is_kept_and_a_ready_made_one_stays(client):
    estate = client.get("/folder-edits/samples").json()[0]
    saved = client.post("/folder-edits/samples/save", json={"sample": {**estate, "name": "Của tôi", "rules": "- Mới"}}).json()
    assert saved["id"] != estate["id"] and not saved["builtin"] and client.get(f"/folder-edits/samples/{saved['id']}/picture").status_code == 200
    again = client.post("/folder-edits/samples/save", json={"sample": {**saved, "rules": "- Mới hơn"}}).json()
    listed = client.get("/folder-edits/samples").json()
    assert again["id"] == saved["id"] and listed[0] == estate and [item["rules"] for item in listed if item["name"] == "Của tôi"] == ["- Mới hơn"]
    assert client.post("/folder-edits/samples/save", json={"sample": {**saved, "name": " "}}).status_code == 422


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
    assert [item["id"] for item in listed] == [templates.ESTATE, templates.NUMBERS, sample["id"]]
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
