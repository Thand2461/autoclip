"""Satellite maps that the app draws on: areas, what lies around a place, the way to drive, and a named road.

Nominatim knows where a place is, Overpass has the course of a road, and the OSRM server of FOSSGIS finds the way to drive.
All three use OpenStreetMap. The cloudless satellite picture is from EOX. Every distance is computed here, never by the AI.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import statistics
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from backend.core.path_utils import get_data_directory

from .errors import EditError

W, H = 1080, 1920
MIDDLE = (540, 1060)      # where the subject sits, below the title
ROOM = (700, 740)         # how large it may get
TILE, FARTHEST = 256, 13  # the picture has 10 m per pixel, so closer than this it only gets blurry
TILES = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter")
CREDIT = "© OpenStreetMap, Sentinel-2 cloudless 2016 by EOX"
_HEADERS = {"User-Agent": "AutoClip folder edit (map graphics)"}
POINT = re.compile(r"^\s*(-?\d{1,2}\.\d+)\s*[,; ]\s*(-?\d{1,3}\.\d+)\s*$")  # copied from a map app: latitude, longitude
UNIT = re.compile(r"^(?:tỉnh|thành phố|tp\.?|thị xã|thị trấn|quận|huyện|phường|xã)\s+", re.IGNORECASE)
ROADS = "motorway|trunk|primary|secondary|construction|proposed"
RAILS = "rail|subway|light_rail|monorail|construction|proposed"
AROUND = 60  # km: a namesake farther away than this is not "nearby"
Spot = tuple[float, float]  # longitude, latitude
_asking = threading.Lock()
_last = 0.0


def _world(lon: float, lat: float) -> tuple[float, float]:
    """Web Mercator, 0 to 1 from the top left."""
    lat = max(-85.0, min(85.0, lat))
    return (lon + 180) / 360, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2


def distance(a: Spot, b: Spot) -> float:
    """Kilometres in a straight line."""
    (lon1, lat1), (lon2, lat2) = ((math.radians(v) for v in spot) for spot in (a, b))
    return 12742 * math.asin(math.sqrt(math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2))


def _ask(name: str, fetch: Callable[[], Any]) -> Any:
    """An answer of a free service, kept on this computer. The services allow one question a second."""
    global _last
    folder = get_data_directory() / "folder-edit-geo"
    folder.mkdir(exist_ok=True)
    path = folder / f"{hashlib.sha256(name.casefold().encode()).hexdigest()[:24]}.json"
    with _asking:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        time.sleep(max(0.0, 1.1 - (time.monotonic() - _last)))
        try:
            try:
                found = fetch()
            except (requests.RequestException, ValueError):  # busy for a moment
                time.sleep(3)
                found = fetch()
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            raise EditError("map_unreachable") from exc
        finally:
            _last = time.monotonic()
        if found:
            path.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
        return found


def find(place: str, near: Spot | None = None) -> dict[str, Any]:
    """Box, middle and outline of a place. Of several with the same name, the one ``near`` comes first."""
    typed = POINT.match(place)
    if typed:
        lat, lon = float(typed[1]), float(typed[2])
        if abs(lat) > 85 or abs(lon) > 180:
            raise EditError("map_not_found")
        return {"at": [lon, lat], "box": [lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01], "shape": None}
    around = {"viewbox": f"{near[0] - 0.6:.2f},{near[1] + 0.6:.2f},{near[0] + 0.6:.2f},{near[1] - 0.6:.2f}"} if near else {}

    def search(query: str) -> list[dict[str, Any]]:
        def fetch() -> list[dict[str, Any]]:
            response = requests.get("https://nominatim.openstreetmap.org/search", headers=_HEADERS, timeout=30, params={
                "q": query, "format": "jsonv2", "limit": 5, "polygon_geojson": 1, "polygon_threshold": 0.001, "accept-language": "vi", **around})
            response.raise_for_status()
            return [{"name": row.get("name") or "", "area": row.get("category") in ("boundary", "place"), "at": [float(row["lon"]), float(row["lat"])],
                     "box": [float(row["boundingbox"][i]) for i in (2, 0, 3, 1)], "shape": row.get("geojson")} for row in response.json()]
        rows = _ask(f"place2 {query} {around.get('viewbox', '')}", fetch)
        return [row for row in rows if distance(near, row["at"]) <= AROUND] if near else rows
    first = place.split(",")[0]
    town, bare = bool(UNIT.match(first)), _bare(first)
    rows = search(place)
    same = [row for row in rows if _bare(row["name"]) == bare]
    if not same and (town or not rows):  # towns that were merged are only known by their short name
        same = [row for row in search(bare if near else f"{bare}, Việt Nam" if UNIT.match(first) else bare) if _bare(row["name"]) == bare]
    if not same and rows:  # "Dĩ An, Bình Dương" gives streets there, although the town itself is known
        same = [row for row in search(bare) if row["area"] and _bare(row["name"]) == bare and distance(row["at"], rows[0]["at"]) <= AROUND]
    # An office of the town must not stand for the town.
    found = sorted(same, key=lambda row: not row["area"]) if town else same
    if not found and not town:
        found = rows
    if not found:
        raise EditError("map_not_found")
    best, asked, got = found[0], UNIT.match(first), UNIT.match(found[0]["name"])
    if asked and got and _kind(asked) != _kind(got):  # the ward of today is not the town of that name before the merger
        best = {**best, "shape": None}
    return best


def _kind(unit: re.Match[str]) -> str:
    word = unit[0].strip().casefold()
    return "thành phố" if word.startswith("tp") else word


def _bare(name: str) -> str:
    """The name of a town without what kind of town it is, unless only a number is left."""
    short = UNIT.sub("", name.strip())
    return (name.strip() if re.fullmatch(r"\d*", short) else short).casefold()


def road(name: str, place: str = "") -> dict[str, Any]:
    """The course of a named road or railway: {"lines", "planned"}. ``planned`` when most of it is not open yet."""
    west, south, east, north = find(place or name)["box"]
    x, y = (west + east) / 2, (south + north) / 2
    reach = (min(1.2, max(0.35, (east - west) / 2 + 0.2)), min(1.2, max(0.35, (north - south) / 2 + 0.2)))
    box = f"({y - reach[1]:.3f},{x - reach[0]:.3f},{y + reach[1]:.3f},{x + reach[0]:.3f})"
    number = re.search(r"(?:quốc lộ|ql)\W*(\d+\w?)", name, re.IGNORECASE)
    short = re.sub(r"^(đường|tuyến|cao tốc|đường cao tốc|metro|tuyến metro)\s+", "", re.sub(r"\b(tp\.?\s*hcm|tp\.?\s*hồ chí minh|thành phố hồ chí minh|sài gòn)\b", "Hồ Chí Minh", name.strip(), flags=re.IGNORECASE), flags=re.IGNORECASE)
    words = ".{1,3}".join(re.findall(r"\w+", short))  # OpenStreetMap writes dashes in many ways
    if not words:
        raise EditError("map_not_found")
    named = f'["name"~"{words}",i]'
    parts = [f'way["highway"~"^({ROADS})$"]{named}{box};', f'way["railway"~"^({RAILS})$"]{named}{box};', f'rel["route"]{named}{box};way(r){box};']
    if number:
        parts.append(f'way["highway"]["ref"~"(^|;) *QL.?{number[1]}($|;)"]{box};')
    query = f"[out:json][timeout:50];({''.join(parts)});out tags geom qt 6000;"

    def fetch() -> dict[str, Any] | None:
        try:
            response = requests.post(OVERPASS[0], data={"data": query}, headers=_HEADERS, timeout=70)
            response.raise_for_status()
        except requests.RequestException:  # another server with the same data
            response = requests.post(OVERPASS[1], data={"data": query}, headers=_HEADERS, timeout=70)
        response.raise_for_status()
        ways = [way for way in response.json()["elements"] if way.get("type") == "way" and len(way.get("geometry") or []) > 1]
        main = [way for way in ways if "song hành" not in str((way.get("tags") or {}).get("name")).casefold()]
        ways = main or ways
        lines = [[[point["lon"], point["lat"]] for point in way["geometry"] if point] for way in ways]
        lines = [line for line in lines if len(line) > 1]
        if not lines:
            return None
        later = sum(_length(line) for way, line in zip(ways, lines, strict=False) if {"construction", "proposed"} & {(way.get("tags") or {}).get(key) for key in ("highway", "railway")})
        return {"lines": lines, "planned": later > 0.5 * sum(map(_length, lines))}
    found = _ask(f"road {query}", fetch)
    if not found or sum(map(_length, found["lines"])) < 1:
        raise EditError("map_not_found")
    return found


def _length(line: list[Spot]) -> float:
    return sum(distance(a, b) for a, b in pairwise(line))


def _osrm(service: str, spots: list[Spot], extra: str) -> dict[str, Any]:
    at = ";".join(f"{lon:.5f},{lat:.5f}" for lon, lat in spots)

    def fetch() -> dict[str, Any]:
        response = requests.get(f"https://routing.openstreetmap.de/routed-car/{service}/v1/driving/{at}?{extra}", headers=_HEADERS, timeout=30)
        response.raise_for_status()
        answer = response.json()
        if answer.get("code") != "Ok":
            raise ValueError(answer.get("code"))
        return answer
    return _ask(f"{service} {at} {extra}", fetch)


def drive(spots: list[Spot]) -> dict[str, Any]:
    """The way to drive through these places: {"line", "km", "minutes"}."""
    best = _osrm("route", spots, "overview=full&geometries=geojson")["routes"][0]
    return {"line": best["geometry"]["coordinates"], "km": best["distance"] / 1000, "minutes": best["duration"] / 60}


def _kilometres(km: float) -> str:
    return f"{km * 1000:.0f} m" if km < 0.95 else f"{km:.1f}".removesuffix(".0").replace(".", ",") + " km" if km < 9.95 else f"{km:.0f} km"


def _rings(shape: dict[str, Any] | None) -> list[list[list[float]]]:
    if not isinstance(shape, dict):
        return []
    if shape.get("type") == "Polygon":
        return shape["coordinates"]
    return [ring for polygon in shape["coordinates"] for ring in polygon] if shape.get("type") == "MultiPolygon" else []


def _largest(rings: list[list[list[float]]]) -> list[list[float]]:
    return max(rings, key=lambda ring: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in pairwise(ring))))


class Frame:
    """A piece of the world laid out on the picture, so that all the given spots are visible."""

    def __init__(self, spots: Iterable[Spot], closest: float = FARTHEST + 0.8, room: tuple[int, int] = ROOM):
        points = [_world(*spot[:2]) for spot in spots]
        x0, x1, y0, y1 = min(p[0] for p in points), max(p[0] for p in points), min(p[1] for p in points), max(p[1] for p in points)
        self.middle = (x0 + x1) / 2, (y0 + y1) / 2
        across, down = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        self.size = min(room[0] / across, room[1] / down, TILE * 2.0 ** closest)  # pixels for the whole world

    def at(self, x: float, y: float) -> tuple[float, float]:
        return MIDDLE[0] + (x - self.middle[0]) * self.size, MIDDLE[1] + (y - self.middle[1]) * self.size

    def spot(self, spot: Iterable[float]) -> dict[str, float]:
        lon, lat = list(spot)[:2]
        x, y = self.at(*_world(lon, lat))
        return {"x": round(x, 1), "y": round(y, 1)}

    def path(self, line: list[Spot], closed: bool = False) -> str:
        """SVG path without the points that nobody could tell apart."""
        kept: list[tuple[float, float]] = []
        for spot in line:
            x, y = self.at(*_world(*spot[:2]))
            if not kept or abs(x - kept[-1][0]) + abs(y - kept[-1][1]) >= 1.2:
                kept.append((x, y))
        if len(kept) < (3 if closed else 2):
            return ""
        return "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in kept) + ("Z" if closed else "")

    def area(self, shape: dict[str, Any] | None) -> str:
        return "".join(self.path(ring, True) for ring in _rings(shape))

    def layers(self) -> list[dict[str, Any]]:
        best = max(3, min(FARTHEST, math.ceil(math.log2(self.size / TILE) - 0.3)))
        found = []
        # The camera starts far away and comes closer, so wider and coarser pictures lie underneath.
        for zoom, reach in ((best - 2, 4.4), (best - 1, 2.6), (best, 1.35)):
            if zoom < 0:
                continue
            count, side, tiles = 2 ** zoom, self.size / 2 ** zoom, []
            left, top = self.middle[0] - MIDDLE[0] * reach / self.size, self.middle[1] - MIDDLE[1] * reach / self.size
            right, bottom = self.middle[0] + (W - MIDDLE[0]) * reach / self.size, self.middle[1] + (H - MIDDLE[1]) * reach / self.size
            for row in range(max(0, math.floor(top * count)), min(count - 1, math.floor(bottom * count)) + 1):
                for column in range(math.floor(left * count), math.floor(right * count) + 1):
                    x, y = self.at(column / count, row / count)
                    tiles.append({"z": zoom, "row": row, "column": column % count, "x": x, "y": y, "size": side})
            found.append({"reach": reach, "tiles": tiles})
        return found


def _outline(place: dict[str, Any]) -> list[Spot]:
    """What of a place must be in the picture. Far islands would make the main land tiny."""
    rings = _rings(place.get("shape"))
    west, south, east, north = place["box"]
    return _largest(rings) if rings else [(west, south), (east, north)]


def _middle(place: dict[str, Any]) -> Spot:
    outline = _outline(place)
    if not _rings(place.get("shape")):
        return tuple(place["at"])
    xs, ys = [spot[0] for spot in outline], [spot[1] for spot in outline]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _short(place: str) -> str:
    return "" if POINT.match(place) else place.split(",")[0].strip()


def _wide(frame: Frame, place: dict[str, Any]) -> bool:
    """Whether the outline can be seen at all. A pin shows a smaller place."""
    a, b = frame.spot(place["box"][:2]), frame.spot(place["box"][2:])
    return max(abs(a["x"] - b["x"]), abs(a["y"] - b["y"])) >= 60


def _areas(graphic: dict[str, Any], main: dict[str, Any]) -> tuple[Frame, dict[str, Any], list[dict[str, Any]]]:
    """One place, or several that belong together, each with its outline."""
    items, others = [], []
    for item in graphic.get("items") or []:
        try:
            others.append(find(item.get("place") or item["label"], _middle(main)))
            items.append(item)
        except EditError as exc:
            if exc.code != "map_not_found":
                raise
    every = [main, *others]
    alone = len(every) == 1 and not _rings(main.get("shape"))
    frame = Frame([spot for place in every for spot in (_outline(place) if not alone else [tuple(place["at"])])], closest=FARTHEST + 0.8 if _rings(main.get("shape")) or not alone else 11)
    drawn = [{"path": frame.area(place["shape"]) if _wide(frame, place) else "", "label": label, "item": i - 1, **frame.spot(_middle(place))}
             for i, (place, label) in enumerate(zip(every, [_short(graphic["place"]), *(item["label"] for item in items)], strict=True))]
    return frame, {"areas": drawn}, items


def _nearby(graphic: dict[str, Any], main: dict[str, Any], minute: str) -> tuple[Frame, dict[str, Any], list[dict[str, Any]]]:
    """A place in the middle and what lies around it, with the way there in kilometres and minutes."""
    centre, found = _middle(main), []
    for item in graphic.get("items") or []:
        try:
            place = find(item.get("place") or item["label"], centre)
        except EditError as exc:
            if exc.code != "map_not_found":
                raise
            continue
        if distance(centre, _middle(place)) > 0.05:
            found.append((item, _middle(place)))
    if not found:
        return _areas({**graphic, "items": []}, main)
    try:
        table = _osrm("table", [centre, *(spot for _, spot in found)], "sources=0&annotations=duration,distance")
        ways = [(km / 1000, seconds / 60) if km is not None and seconds is not None else None for km, seconds in zip(table["distances"][0][1:], table["durations"][0][1:], strict=True)]
    except (EditError, KeyError, IndexError, ValueError):
        ways = [None] * len(found)
    if any(way is None for way in ways):  # all of them in the same way, so they can be compared
        ways = [None] * len(found)
    items = [{**item, "value": f"{_kilometres(way[0])} · {max(1, round(way[1]))} {minute}" if way else f"≈ {_kilometres(distance(centre, spot))}"} for (item, spot), way in zip(found, ways, strict=True)]
    outline = _outline(main) if _rings(main.get("shape")) else []
    frame = Frame([centre, *(spot for _, spot in found)], room=(520, 700))  # names stand beside the pins
    pixels = frame.size / (40075 * math.cos(math.radians(centre[1])))  # for one kilometre
    step = next((km for km in (0.5, 1, 2, 5, 10, 20, 50) if km * pixels * 2.4 >= ROOM[0] / 2), 50)
    rings = [{"radius": round(step * n * pixels, 1), "label": _kilometres(step * n)} for n in (1, 2, 3) if step * n * pixels <= 620]
    return frame, {"areas": [{"path": frame.path(outline, True), "label": _short(graphic["place"]), "item": -1, **frame.spot(centre)}], "rings": rings,
                   "points": [{"label": item["label"], "value": item["value"], "icon": item.get("icon") or "map-pin", "item": i, **frame.spot(spot)} for i, (item, (_, spot)) in enumerate(zip(items, found, strict=True))]}, items


def _route(graphic: dict[str, Any], main: dict[str, Any], minute: str) -> tuple[Frame, dict[str, Any], list[dict[str, Any]]]:
    """The way to drive from the place through every item."""
    items = list(graphic.get("items") or [])
    spots = [tuple(main["at"])]
    for item in items:
        spots.append(tuple(find(item.get("place") or item["label"], None)["at"]))
    way = drive(spots)
    frame = Frame(way["line"])
    labels = [_short(graphic["place"]), *(item["label"] for item in items)]
    done = [0.0]
    for a, b in pairwise(way["line"]):
        done.append(done[-1] + distance(a, b))
    share = [done[min(range(len(way["line"])), key=lambda i, spot=spot: distance(way["line"][i], spot))] / max(done[-1], 1e-9) for spot in spots]
    share[0], share[-1] = 0.0, 1.0
    return frame, {"line": frame.path(way["line"]), "badge": [_kilometres(way["km"]), f"{max(1, round(way['minutes']))} {minute}"],
                   "points": [{"label": label, "value": "", "icon": "map-pin" if i else "house", "item": i - 1, "share": round(share[i], 3), **frame.spot(spot)} for i, (label, spot) in enumerate(zip(labels, spots, strict=True))]}, items


def _road(graphic: dict[str, Any]) -> tuple[Frame, dict[str, Any], list[dict[str, Any]]]:
    """A named road on the map, with places along it."""
    found = road(graphic["road"], graphic.get("place") or "")
    every = [spot for line in found["lines"] for spot in line]
    middle = statistics.median(spot[0] for spot in every), statistics.median(spot[1] for spot in every)
    items, spots = [], []
    for item in graphic.get("items") or []:
        try:
            place = find(item.get("place") or item["label"], middle)
        except EditError as exc:
            if exc.code != "map_not_found":
                raise
            continue
        items.append(item)
        spots.append(_middle(place))
    frame = Frame([*every, *spots])
    lines = [frame.path(line) for line in found["lines"]]
    across, down = (max(spot[k] for spot in every) - min(spot[k] for spot in every) for k in (0, 1))
    anchor = min(every, key=lambda spot: distance(spot, middle))
    return frame, {"road": "".join(lines), "planned": found["planned"], "sweep": "x" if across >= down else "y", "name": {"label": graphic["road"], **frame.spot(anchor)},
                   "points": [{"label": item["label"], "value": "", "icon": item.get("icon") or "map-pin", "item": i, **frame.spot(spot)} for i, (item, spot) in enumerate(zip(items, spots, strict=True))]}, items


def _tile(tile: dict[str, Any]) -> str | None:
    """Name of the downloaded tile. All edits share them. Where one is missing, the coarser tile below it shows."""
    folder = get_data_directory() / "folder-edit-tiles"
    folder.mkdir(exist_ok=True)
    path = folder / f"{tile['z']}-{tile['row']}-{tile['column']}.jpg"
    if not path.is_file():
        try:
            response = requests.get(TILES.format(z=tile["z"], y=tile["row"], x=tile["column"]), headers=_HEADERS, timeout=30)
        except requests.RequestException:
            return None
        if not response.ok or not response.content.startswith(b"\xff\xd8"):
            return None
        temp = path.with_name(f"{path.stem}-{threading.get_ident()}.part")
        temp.write_bytes(response.content)
        temp.replace(path)
    return path.name


def _picture(layer: dict[str, Any], names: list[str | None], target: Path) -> None:
    """One layer as a picture of the size of the frame. The page then only has to move three pictures."""
    reach, folder = layer["reach"], get_data_directory() / "folder-edit-tiles"
    left, top = MIDDLE[0] * (1 - reach), MIDDLE[1] * (1 - reach)
    wide = min(1.4, reach)  # the parts outside the frame need pixels of their own
    reach, width, height = reach / wide, round(W * wide), round(H * wide)
    picture = Image.new("RGB", (width, height), "#0B1A2E")
    for tile, name in zip(layer["tiles"], names, strict=True):
        if name is None:
            continue
        x0, y0, x1, y1 = (round((value - edge) / reach) for value, edge in ((tile["x"], left), (tile["y"], top), (tile["x"] + tile["size"], left), (tile["y"] + tile["size"], top)))
        if x1 > 0 and y1 > 0 and x0 < width and y0 < height:
            with Image.open(folder / name) as image:
                picture.paste(image.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0)), Image.Resampling.LANCZOS), (x0, y0))
    picture.save(target, quality=92)


def prepare(graphic: dict[str, Any], folder: Path, check: Callable[[], None]) -> dict[str, Any]:
    """Everything the map graphic needs, saved with the edit. Returns what to change in the graphic."""
    pictures, name = folder / "pictures", uuid.uuid4().hex[:12]
    pictures.mkdir(exist_ok=True)
    kind, minute = graphic["kind"], graphic.get("minute") or "phút"
    if kind == "road":
        frame, found, items = _road(graphic)
    else:
        main = find(graphic["place"])
        frame, found, items = _route(graphic, main, minute) if kind == "route" else _nearby(graphic, main, minute) if kind == "nearby" else _areas(graphic, main)
    check()
    wide = frame.layers()
    every = [tile for layer in wide for tile in layer["tiles"]]
    with ThreadPoolExecutor(6) as pool:
        names = list(pool.map(_tile, every))
    if names.count(None) > len(names) // 10:
        raise EditError("map_unreachable")
    layers, used = [], iter(names)
    for i, layer in enumerate(wide):
        target = pictures / f"{name}.map{i}.jpg"
        try:
            _picture(layer, [next(used) for _ in layer["tiles"]], target)
        except OSError as exc:
            raise EditError("map_unreachable") from exc
        layers.append({"src": target.name, "reach": layer["reach"]})
    (pictures / f"{name}.json").write_text(json.dumps({**found, "layers": layers}, ensure_ascii=False), encoding="utf-8")
    return {"file": f"{name}.json", "source": " · ".join(part for part in (graphic.get("source") if graphic.get("fact") else "", CREDIT) if part)[:160], "items": items}
