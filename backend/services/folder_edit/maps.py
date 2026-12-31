"""Satellite maps with one place marked: OpenStreetMap knows where it is, EOX has the cloudless picture."""
from __future__ import annotations

import json
import math
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from backend.core.path_utils import get_data_directory

from .errors import EditError

W, H = 1080, 1920
MIDDLE = (540, 1080)      # where the place sits, below the title
ROOM = (680, 760)         # how large its outline may get
TILE, FARTHEST = 256, 13  # the picture has 10 m per pixel, so closer than this it only gets blurry
TILES = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless_3857/default/g/{z}/{y}/{x}.jpg"
CREDIT = "© OpenStreetMap, Sentinel-2 cloudless 2016 by EOX"
_HEADERS = {"User-Agent": "AutoClip folder edit (map graphics)"}
_asking = threading.Lock()
_last = 0.0


def _world(lon: float, lat: float) -> tuple[float, float]:
    """Web Mercator, 0 to 1 from the top left."""
    lat = max(-85.0, min(85.0, lat))
    return (lon + 180) / 360, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2


def find(place: str) -> dict[str, Any]:
    """Outline and box of a place. Answers are kept: the free service allows one question a second."""
    global _last
    store = get_data_directory() / "folder-edit-places.json"
    with _asking:
        try:
            known = json.loads(store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        key = place.casefold()
        if key in known:
            return known[key]
        time.sleep(max(0.0, 1.1 - (time.monotonic() - _last)))
        try:
            response = requests.get("https://nominatim.openstreetmap.org/search", headers=_HEADERS, timeout=30, params={
                "q": place, "format": "jsonv2", "limit": 1, "polygon_geojson": 1, "polygon_threshold": 0.002, "accept-language": "vi"})
            response.raise_for_status()
            rows = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise EditError("map_unreachable") from exc
        finally:
            _last = time.monotonic()
        if not isinstance(rows, list) or not rows:
            raise EditError("map_not_found")
        south, north, west, east = map(float, rows[0]["boundingbox"])
        known[key] = {"box": [west, south, east, north], "shape": rows[0].get("geojson")}
        store.write_text(json.dumps(dict(list(known.items())[-200:]), ensure_ascii=False), encoding="utf-8")
        return known[key]


def _rings(shape: dict[str, Any] | None) -> list[list[list[float]]]:
    if not isinstance(shape, dict):
        return []
    if shape.get("type") == "Polygon":
        return shape["coordinates"]
    return [ring for polygon in shape["coordinates"] for ring in polygon] if shape.get("type") == "MultiPolygon" else []


def layout(place: dict[str, Any]) -> dict[str, Any]:
    """Tiles, outline and label position in the pixels of the frame."""
    west, south, east, north = place["box"]
    rings = _rings(place.get("shape"))
    (x0, y0), (x1, y1) = _world(west, north), _world(east, south)
    if len(rings) > 1:  # far islands would make the main land tiny
        largest = max(rings, key=lambda ring: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:], strict=False))))
        points = [_world(*point[:2]) for point in largest]
        x0, x1, y0, y1 = min(p[0] for p in points), max(p[0] for p in points), min(p[1] for p in points), max(p[1] for p in points)
    size = min(ROOM[0] / max(x1 - x0, 1e-9), ROOM[1] / max(y1 - y0, 1e-9), TILE * 2.0 ** (FARTHEST + 0.8 if rings else 11))  # pixels for the whole world
    middle = (x0 + x1) / 2, (y0 + y1) / 2

    def at(x: float, y: float) -> tuple[float, float]:
        return MIDDLE[0] + (x - middle[0]) * size, MIDDLE[1] + (y - middle[1]) * size

    best = max(3, min(FARTHEST, math.ceil(math.log2(size / TILE) - 0.3)))
    layers = []
    # The map starts far away and comes closer, so wider and coarser pictures lie underneath.
    for zoom, reach in ((best - 2, 4.3), (best - 1, 2.1), (best, 1.05)):
        if zoom < 0:
            continue
        count, side, tiles = 2 ** zoom, size / 2 ** zoom, []
        left, top = middle[0] - MIDDLE[0] * reach / size, middle[1] - MIDDLE[1] * reach / size
        right, bottom = middle[0] + (W - MIDDLE[0]) * reach / size, middle[1] + (H - MIDDLE[1]) * reach / size
        for row in range(max(0, math.floor(top * count)), min(count - 1, math.floor(bottom * count)) + 1):
            for column in range(math.floor(left * count), math.floor(right * count) + 1):
                x, y = at(column / count, row / count)
                tiles.append({"z": zoom, "row": row, "column": column % count, "x": x, "y": y, "size": side})
        layers.append({"reach": reach, "tiles": tiles})
    path = []
    for ring in rings:
        points = [at(*_world(*point[:2])) for point in ring]
        if max(p[0] for p in points) - min(p[0] for p in points) >= 3:
            path.append("M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in points) + "Z")
    return {"layers": layers, "path": "".join(path), "x": MIDDLE[0], "y": MIDDLE[1] if path else MIDDLE[1] - 80}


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
    picture = Image.new("RGB", (W, H), "#0B1A2E")
    for tile, name in zip(layer["tiles"], names, strict=True):
        if name is None:
            continue
        x0, y0, x1, y1 = (round((value - edge) / reach) for value, edge in ((tile["x"], left), (tile["y"], top), (tile["x"] + tile["size"], left), (tile["y"] + tile["size"], top)))
        if x1 > 0 and y1 > 0 and x0 < W and y0 < H:
            with Image.open(folder / name) as image:
                picture.paste(image.convert("RGB").resize((max(1, x1 - x0), max(1, y1 - y0)), Image.Resampling.LANCZOS), (x0, y0))
    picture.save(target, quality=92)


def prepare(place: str, folder: Path, check: Callable[[], None]) -> dict[str, Any]:
    """Everything the map graphic needs, saved with the edit."""
    pictures, name = folder / "pictures", uuid.uuid4().hex[:12]
    pictures.mkdir(exist_ok=True)
    found = layout(find(place))
    check()
    every = [tile for layer in found["layers"] for tile in layer["tiles"]]
    with ThreadPoolExecutor(6) as pool:
        names = list(pool.map(_tile, every))
    if names.count(None) > len(names) // 10:
        raise EditError("map_unreachable")
    layers, used = [], iter(names)
    for i, layer in enumerate(found["layers"]):
        target = pictures / f"{name}.map{i}.jpg"
        try:
            _picture(layer, [next(used) for _ in layer["tiles"]], target)
        except OSError as exc:
            raise EditError("map_unreachable") from exc
        layers.append({"src": target.name, "reach": layer["reach"]})
    (pictures / f"{name}.json").write_text(json.dumps({**found, "layers": layers}), encoding="utf-8")
    return {"file": f"{name}.json", "source": CREDIT}
