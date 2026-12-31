"""Full-screen graphics that take the speaker's place while the voice goes on: numbers, charts, lists, maps, photos.

``stage.html`` draws one graphic for any moment ``t``, so the same description always gives the same frames.
A browser on this computer takes the pictures. The page may only read the app's own files.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.utils.ffmpeg_utils import get_ffmpeg_path

from . import media
from .errors import EditError

W, H, FPS = 1080, 1920, 30
ASSETS = Path(__file__).resolve().parents[2] / "assets" / "graphics"
KINDS = ("number", "title", "bars", "compare", "list", "people", "photo", "steps", "map", "nearby", "route", "road")
GEO = {"map": (0, 5), "nearby": (1, 6), "route": (1, 4), "road": (0, 4)}  # drawn on a satellite map, with this many more places
LISTED = {"bars": (2, 6), "compare": (2, 2), "list": (2, 6), "steps": (2, 5)}  # how many items each of these needs
THEME = {"accent": "#F5AE1C", "strong": "#B3163A", "dark": "#121416", "dark2": "#2C3036"}
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@lru_cache(1)
def icons() -> dict[str, str]:
    return json.loads((ASSETS / "icons.json").read_text(encoding="utf-8"))


@lru_cache
def drawing() -> str:
    """Changes when the way graphics are drawn changes, so finished ones are drawn again."""
    return hashlib.sha256((ASSETS / "stage.html").read_bytes()).hexdigest()[:12]


def amount(text: Any) -> float | None:
    """The first number in the text. ``1.774`` and ``6,000`` group thousands, ``1,9`` and ``75.5`` have decimals."""
    found = NUMBER.search(str(text or ""))
    if not found:
        return None
    raw = found.group()
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", raw):
        return float(re.sub(r"[.,]", "", raw))
    whole, _, rest = raw.replace(",", ".").rpartition(".")
    return float(f"{whole.replace('.', '')}.{rest}") if whole else float(rest)


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def clean(raw: Any) -> dict[str, Any] | None:
    """What can be drawn of a described graphic, or None. Works on the model's answer and on the user's own edits."""
    if not isinstance(raw, dict) or raw.get("kind") not in KINDS:
        return None
    kind = raw["kind"]
    made: dict[str, Any] = {"kind": kind, **{key: _text(raw.get(key), limit) for key, limit in (("over", 70), ("main", 80), ("under", 80), ("place", 80), ("query", 80), ("road", 80), ("minute", 12))},
                            "icon": raw.get("icon") if raw.get("icon") in icons() else "", "light": raw.get("light") is True, "items": [], "mark": -1}
    for item in raw.get("items") if isinstance(raw.get("items"), list) else []:
        if isinstance(item, dict) and _text(item.get("label"), 60):
            made["items"].append({"label": _text(item["label"], 60), "value": _text(item.get("value"), 24), "icon": item.get("icon") if item.get("icon") in icons() else "", "at": item.get("at"), "place": _text(item.get("place"), 80)})
    if kind in LISTED:
        least, most = LISTED[kind]
        made["items"] = made["items"][:most]
        if len(made["items"]) < least or (kind == "bars" and any(amount(item["value"]) is None for item in made["items"])):
            return None
        mark = raw.get("mark")
        made["mark"] = mark if isinstance(mark, int) and not isinstance(mark, bool) and 0 <= mark < len(made["items"]) else -1
    elif kind in GEO:  # what the map finds out is not for the model to say
        least, most = GEO[kind]
        made["items"] = [{**item, "value": ""} if not raw.get("file") else item for item in made["items"][:most]]
        if len(made["items"]) < least or not made["road" if kind == "road" else "place"]:
            return None
    else:
        made["items"] = made["items"][:1] if kind == "photo" else []
    if kind == "people":
        try:
            made["share"], made["total"] = float(raw["share"]), max(5, min(50, int(raw.get("total") or 10)))
        except (KeyError, TypeError, ValueError):
            return None
        if not 0 < made["share"] <= 1:
            return None
    if kind == "photo" and not made["query"]:
        return None
    if kind == "number" and amount(made["main"]) is None:
        made["kind"] = "title"
    if kind in ("number", "title", "people") and not made["main"]:
        return None
    return made


def drawn(graphic: dict[str, Any], pictures: Path) -> dict[str, Any] | None:
    """The kind that can really be drawn: a map or a photo that was not found becomes a plain title."""
    file = pictures / graphic["file"] if graphic.get("file") else None
    if graphic["kind"] in ("photo", *GEO) and not (file and file.is_file()):
        item = (graphic.get("items") or [{}])[0]
        main = graphic.get("main") or graphic.get("road") or graphic.get("place") or item.get("label")
        return {**graphic, "kind": "title", "main": main, "icon": graphic.get("icon") or ("map-pin" if graphic["kind"] in GEO else "star"), "file": None} if main else None
    return graphic


def _scene(graphic: dict[str, Any], length: float, theme: dict[str, str], pictures: Path) -> dict[str, Any]:
    used = {graphic.get("icon"), "lightbulb", "star", "question", "map-pin", "house", "check-circle", "arrow-down", *(item.get("icon") for item in graphic.get("items") or [])}
    scene = {**{key: graphic.get(key) or "" for key in ("kind", "over", "main", "under", "icon", "source", "place", "road")}, "items": graphic.get("items") or [],
             "mark": graphic.get("mark", -1), "share": graphic.get("share") or 0, "total": graphic.get("total") or 10, "light": bool(graphic.get("light")) and graphic["kind"] not in ("photo", *GEO),
             "length": length, "theme": {**THEME, **theme}, "icons": {name: svg for name, svg in icons().items() if name in used}}
    if graphic["kind"] == "photo":
        from PIL import Image
        photo = pictures / graphic["file"]
        with Image.open(photo) as image:
            scene["ratio"] = image.width / image.height
        scene["image"], scene["backdrop"] = photo.resolve().as_uri(), photo.with_name(f"{photo.stem}.back.jpg").resolve().as_uri()
    if graphic["kind"] in GEO:
        found = json.loads((pictures / graphic["file"]).read_text(encoding="utf-8"))
        scene["map"] = {**found, "layers": [{**layer, "src": (pictures / layer["src"]).resolve().as_uri()} for layer in found["layers"]]}
        scene["main"] = "" if scene["main"].casefold() in (scene["place"].casefold(), scene["road"].casefold()) else scene["main"]
    return scene


async def _record(page: Any, scene: dict[str, Any], frames: int, target: Path, check: Callable[[], None], tick: Callable[[int], None]) -> None:
    await page.goto((ASSETS / "stage.html").as_uri())
    await page.evaluate("scene => setScene(scene)", scene)
    encoder = await asyncio.to_thread(
        media.popen, [get_ffmpeg_path(), "-nostdin", "-v", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-",
                      "-vf", "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=yuv420p", "-c:v", "libx264", "-crf", "14", "-preset", "veryfast", str(target)])
    try:
        for i in range(frames):
            check()
            await page.evaluate("t => seek(t)", i / FPS)
            picture = await page.screenshot(type="jpeg", quality=93)
            await asyncio.to_thread(encoder.stdin.write, picture)
            tick(1)
        encoder.stdin.close()
        if await asyncio.to_thread(encoder.wait, 120):
            raise RuntimeError("graphic could not be encoded")
    finally:
        if encoder.poll() is None:
            encoder.kill()
            encoder.wait()


async def _draw(jobs: list[tuple[dict[str, Any], int, Path]], pictures: Path, check: Callable[[], None], report: Callable[[float], None]) -> None:
    from backend.core.optional_deps import safe_import_optional
    from backend.services.packaging_runtime import launch_kwargs
    from backend.services.studio.chromium_sandbox import install_async_sandbox
    async_playwright = safe_import_optional("playwright.async_api", attr="async_playwright", reason="folder_edit_graphics")
    if async_playwright is None:
        raise EditError("graphics_missing")
    waiting, total, done = list(jobs), sum(frames for _, frames, _ in jobs), 0

    def tick(count: int) -> None:
        nonlocal done
        done += count
        report(done / total)

    async def work(browser: Any) -> None:
        page = await browser.new_page(viewport={"width": W, "height": H})
        await install_async_sandbox(page, [ASSETS, pictures])
        while waiting:
            scene, frames, target = waiting.pop(0)
            part = target.with_name(f"part-{target.name}")
            await _record(page, scene, frames, part, check, tick)
            part.replace(target)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_kwargs())
        try:
            workers = [asyncio.ensure_future(work(browser)) for _ in range(min(len(jobs), 3, max(1, (os.cpu_count() or 2) // 2)))]
            try:
                await asyncio.gather(*workers)
            finally:
                for worker in workers:
                    worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
        finally:
            await browser.close()


def ready() -> None:
    """Make sure a browser can be driven. The first time this downloads the small part that drives it."""
    from backend.services import packaging_runtime
    packaging_runtime.ensure_on_path()
    if not packaging_runtime.is_installed():
        packaging_runtime.install_blocking()
    if not packaging_runtime.is_installed():
        raise EditError("graphics_missing")


def make(jobs: list[tuple[dict[str, Any], int, Path]], theme: dict[str, str], pictures: Path, check: Callable[[], None], report: Callable[[float], None]) -> None:
    """Draw every (graphic, number of frames, target file) that is not there yet."""
    todo = [(_scene(graphic, frames / FPS, theme, pictures), frames, target) for graphic, frames, target in {str(job[2]): job for job in jobs}.values() if not target.is_file()]
    if not todo:
        return
    ready()
    from backend.services.studio.packaging_html import _run_capture_coro
    _run_capture_coro(_draw(todo, pictures, check, report))
