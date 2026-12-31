"""Measure how a sample video is edited: how often it cuts, and how its captions look.

Everything is measured on this computer from the pixels, without a language model. What cannot be
measured with confidence is left out, and the chosen text style stays in place for that part.
"""
from __future__ import annotations

import colorsys
import itertools
import json
import re
import statistics
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageOps

from backend.core.path_utils import get_data_directory
from backend.utils.ffmpeg_utils import get_ffmpeg_path

from . import media, templates
from .errors import EditError

ID = re.compile(r"^[0-9a-f]{12}$")

FRAMES = 40
MAX_SECONDS = 600  # longer samples are measured on their first ten minutes
CUT_SCORE = 7.0     # ffmpeg scdet, 0 to 100
EDGE = 0.06         # captions stay out of the outermost part of the frame
MIN_SEEN = 0.45     # share of the frames that must show a caption
CONTRAST = 90       # glyphs against their outline, plate or highlight


def _read(video: Path, info: dict[str, Any]) -> tuple[list[float], list[Image.Image]]:
    """(times of the cuts, frames spread over the video) from one pass."""
    duration = min(MAX_SECONDS, info["duration"])
    width = 540 if info["height"] > info["width"] else 960
    height = round(width * info["height"] / info["width"] / 2) * 2
    graph = (f"[0:v]split[a][b];[a]fps=15,scale=160:-2,scdet=threshold={CUT_SCORE}:sc_pass=1,metadata=print:key=lavfi.scd.time,nullsink;"
             f"[b]fps={FRAMES / duration:.6f},scale={width}:{height},format=rgb24[o]")
    proc = media.run([get_ffmpeg_path(), "-nostdin", "-nostats", "-v", "info", "-t", duration, "-i", video, "-filter_complex", graph, "-map", "[o]", "-f", "rawvideo", "-"], timeout=900)
    size = width * height * 3
    frames = [Image.frombytes("RGB", (width, height), proc.stdout[i:i + size]) for i in range(0, len(proc.stdout) - size + 1, size)]
    cuts = sorted({float(t) for t in re.findall(rb"lavfi\.scd\.time[=:]\s*([\d.]+)", proc.stderr)})
    return [t for t in cuts if 0.2 < t < duration - 0.2], frames


def _glyphs(frame: Image.Image) -> Image.Image:
    """Bright or strongly coloured pixels that have something much darker right beside them."""
    luma = frame.convert("L")
    red, green, blue = frame.split()
    strong = ImageChops.lighter(ImageChops.lighter(red, green), blue).point([255 if v > 185 else 0 for v in range(256)])
    darkest = luma
    for _ in range(4):  # the same as one MinFilter(9), many times faster
        darkest = darkest.filter(ImageFilter.MinFilter(3))
    step = ImageChops.subtract(luma, darkest).point([255 if v > CONTRAST else 0 for v in range(256)])
    return ImageChops.multiply(strong, step)


def _rows(mask: Image.Image) -> list[float]:
    """Share of glyph pixels in each row of the middle of the frame."""
    edge = round(mask.width * EDGE)
    column = mask.crop((edge, 0, mask.width - edge, mask.height)).resize((1, mask.height), Image.Resampling.BOX)
    return [value / 255 for value in column.tobytes()]


def _moving(masks: list[Image.Image]) -> list[Image.Image]:
    """Without what stays in place for most of the video, such as a logo."""
    share = [255 / len(masks) * value / 255 for value in range(256)]
    total = Image.new("L", masks[0].size)
    for mask in masks:
        total = ImageChops.add(total, mask.point(share))
    keep = total.point([255 if v < 255 * 0.4 else 0 for v in range(256)])
    return [ImageChops.multiply(mask, keep) for mask in masks]


def _band(rows: list[list[float]]) -> tuple[int, int] | None:
    """(top, bottom) of the strip where text keeps appearing: full of glyphs, with little right above and below."""
    height = len(rows[0])
    sums = [[0.0, *itertools.accumulate(row)] for row in rows]
    best = None

    def look(sizes: range, tops: range) -> None:
        nonlocal best
        for size in sizes:
            gap = max(3, size // 4)
            for top in tops:
                bottom = top + size
                if bottom + gap + 2 > height or top - gap - 2 < 0:
                    continue
                hits, total = 0, 0.0
                for t in sums:
                    around = max(t[top - 2] - t[top - gap - 2], t[bottom + gap + 2] - t[bottom + 2]) / gap
                    clear = (t[bottom] - t[top]) / size - around
                    if clear > 0.025:
                        hits += 1
                        total += clear
                if hits >= MIN_SEEN * len(rows):
                    score = total * size ** 0.5
                    if best is None or score > best[0]:
                        best = (score, top, bottom)

    look(range(round(height * 0.012), round(height * 0.13), 6), range(round(height * 0.12), round(height * 0.94), 6))
    if best:
        _, top, bottom = best
        look(range(max(8, bottom - top - 5), bottom - top + 6), range(top - 6, top + 7))
    return best[1:] if best else None


def _runs(values: list[float], limit: float, join: int = 0) -> list[tuple[int, int]]:
    """Stretches above the limit, bridging gaps of up to ``join``."""
    runs: list[list[int]] = []
    for i, value in enumerate(values):
        if value <= limit:
            continue
        if runs and i - runs[-1][1] <= join:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    return [(a, b) for a, b in runs]


def _columns(mask: Image.Image) -> list[float]:
    return [value / 255 for value in mask.resize((mask.width, 1), Image.Resampling.BOX).tobytes()]


def _hue(pixel: tuple[int, int, int]) -> int | None:
    """One of 12 strong hues, -1 for white and light grey, None for anything else."""
    h, s, v = colorsys.rgb_to_hsv(*(value / 255 for value in pixel))
    if s < 0.22 and v > 0.72:
        return -1
    return round(h * 12) % 12 if s > 0.55 and v > 0.55 else None


def _typical(pixels: list[tuple[int, int, int]]) -> str:
    """The most common colour, as #RRGGBB."""
    common = Counter((r // 24, g // 24, b // 24) for r, g, b in pixels).most_common(1)[0][0]
    near = [p for p in pixels if (p[0] // 24, p[1] // 24, p[2] // 24) == common]
    return "#" + "".join(f"{round(statistics.fmean(p[i] for p in near)):02X}" for i in range(3))


def _pixels(image: Image.Image, box: tuple[int, int, int, int]) -> list[tuple[int, int, int]]:
    if box[2] <= box[0] or box[3] <= box[1]:
        return []
    return list(zip(*[iter(image.crop(box).tobytes())] * 3, strict=True))


def _shares(pixels: list[tuple[int, int, int]]) -> Counter:
    counts = Counter(_hue(pixel) for pixel in pixels)
    return Counter({hue: count / len(pixels) for hue, count in counts.items()})


def _shapes(mask: Image.Image) -> list[tuple[int, int, int, int]]:
    """Boxes (left, top, right, bottom) of the connected shapes."""
    width, height = mask.size
    left = bytearray(mask.tobytes())
    boxes = []
    at = left.find(255)
    while at >= 0:
        left[at] = 0
        stack, x0, y0, x1, y1 = [at], width, height, 0, 0
        while stack:
            i = stack.pop()
            y, x = divmod(i, width)
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
            for j in ((i - 1) if x else -1, (i + 1) if x < width - 1 else -1, i - width, i + width):
                if 0 <= j < len(left) and left[j]:
                    left[j] = 0
                    stack.append(j)
        boxes.append((x0, y0, x1 + 1, y1 + 1))
        at = left.find(255, at)
    return boxes


def _captions(frames: list[Image.Image]) -> dict[str, Any] | None:
    """How the captions look. Expects light letters on something darker."""
    masks = [_glyphs(frame) for frame in frames]
    band = _band([_rows(mask) for mask in _moving(masks)])
    if not band:
        return None
    width, height = frames[0].size
    low, high = max(0, band[0] - 8), min(height, band[1] + 8)
    seen = []
    for frame, mask in zip(frames, masks, strict=True):
        groups = _runs(_columns(mask.crop((0, low, width, high))), 0.02, round((high - low) * 0.6))
        left, right = max(groups, key=lambda run: run[1] - run[0]) if groups else (0, 0)
        # Captions sit in the middle. Anything else is a detail of the picture, or runs into one.
        if right - left > (high - low) * 0.8 and abs((left + right) / 2 - width / 2) < width * 0.075:
            seen.append((frame, mask))
    if len(seen) < MIN_SEEN * len(frames):
        return None

    # Most letters stand on the baseline, so it is the height where most shapes end.
    above = max(0, band[0] - 2 * (band[1] - band[0]))
    shapes = [[(x0, y0 + above, x1, y1 + above) for x0, y0, x1, y1 in _shapes(mask.crop((0, above, width, high))) if 7 <= y1 - y0 <= height * 0.08 and x1 - x0 <= height * 0.1]
              for _, mask in seen]
    ends = Counter(shape[3] for group in shapes for shape in group)
    standing = {y: ends[y - 1] + ends[y] + ends[y + 1] for y in range(above, high + 1)}
    most = max(standing.values())
    base = max(y for y, count in standing.items() if count >= most * 0.6 and count >= max(standing.get(y - 1, 0), standing.get(y + 1, 0)))
    on_line = [[shape for shape in group if abs(shape[3] - base) <= 2] for group in shapes]
    heights = sorted(shape[3] - shape[1] for group in on_line for shape in group)
    if len(heights) < 2 * len(seen):
        return None
    letters = round(statistics.median(heights))
    # Small letters mix short shapes with tall ones (h, t, d) and with tails under the line (g, y).
    tall = sum(value > letters * 1.22 for value in heights)
    tails = sum(abs(shape[1] - (base - letters)) <= 2 and letters * 0.15 < shape[3] - base < letters * 0.6 for group in shapes for shape in group)
    upper = (tall + tails) / len(heights) < 0.15
    top = base - letters
    widths = [(shape[2] - shape[0]) / letters for group in on_line for shape in group if abs(shape[3] - shape[1] - letters) <= 2]
    narrow = bool(widths) and statistics.median(widths) < (0.78 if upper else 0.9)
    rows = 1 + (max((count for y, count in standing.items() if y < base - letters * 1.3), default=0) >= most * 0.5)
    pad = (min(height - 2, base + max(2, round(letters * 0.15))), min(height, base + max(5, round(letters * 0.4))))
    words, ink, between, inks, ground, beside, plate_dark = [], [], [], [], [], [], []
    for (frame, mask), group in zip(seen, on_line, strict=True):
        spans = sorted((shape[0], shape[2]) for shape in group if 0.75 < (shape[3] - shape[1]) / letters < 1.6)
        if len(spans) < 2:
            continue
        gaps = sum(b[0] - max(x[1] for x in spans[:i + 1]) > letters * (0.21 if upper else 0.27) for i, b in enumerate(spans[1:]))
        words.append((gaps + 1) * rows)
        left, right = spans[0][0], max(span[1] for span in spans)
        pixels, glyph = _pixels(frame, (left, top, right, base)), mask.crop((left, top, right, base)).tobytes()
        text = [p for p, on in zip(pixels, glyph, strict=True) if on]
        ink.append(text)
        inks.append(_shares(text))
        rest = [p for p, on in zip(pixels, glyph, strict=True) if not on]
        between += rest
        ground.append(_shares(rest))
        beside.append(_shares(_pixels(frame, (0, top, left, base)) + _pixels(frame, (right, top, width, base)) + _pixels(frame, (left, top - 2 * letters, right, top - letters))))
        under = _pixels(frame, (left, pad[0], right, pad[1]))
        plate_dark.append(sum(max(p) < 70 for p in under) / len(under))
    if len(words) < MIN_SEEN * len(frames):
        return None

    def usual(rows: list[Counter], hue: int) -> float:
        return statistics.median(row[hue] for row in rows)

    every = [pixel for text in ink for pixel in text]
    main = Counter(_hue(pixel) for pixel in every if _hue(pixel) is not None).most_common(1)
    main_hue = main[0][0] if main else -1
    accent = plate = None
    for hue in range(12):
        if hue == main_hue or usual(beside, hue) > 0.015:
            continue
        # A coloured word shows in the letters, a highlight behind the word shows between them.
        if usual(inks, hue) > 0.08 and (accent is None or usual(inks, hue) > usual(inks, accent)):
            accent = hue
        if usual(ground, hue) > 0.02 and usual(ground, hue) > 4 * usual(beside, hue) and (plate is None or usual(ground, hue) > usual(ground, plate)):
            plate = hue
    if accent is not None:
        plate = None
    # A highlight often fades in and out, so its colour is taken where it is strongest.
    strong = sorted((p for p in between if _hue(p) == plate), key=lambda p: max(p) - min(p))[-max(1, len(between) // 100):] if plate is not None else []
    return {
        "base": round(base / height, 4), "letters": round(letters / width, 4), "upper": upper, "narrow": narrow, "words": max(1, min(8, round(statistics.median(words)))),
        "color": _typical([p for p in every if _hue(p) == main_hue] or every),
        "accent": _typical([p for p in every if _hue(p) == accent] if accent is not None else strong) if (accent, plate) != (None, None) else None,
        "accent_plate": plate is not None, "plate": statistics.median(plate_dark) > 0.8,
    }


def _inverted(color: str | None) -> str | None:
    return color and f"#{0xFFFFFF - int(color[1:], 16):06X}"


def measure(video: Path) -> dict[str, Any]:
    """``shot``: usual seconds between cuts, or None. ``captions``: their look, or None when no steady captions were found."""
    info = media.probe(video)
    if not info:
        raise EditError("sample_unusable")
    cuts, frames = _read(video, info)
    if len(frames) < 8:
        raise EditError("sample_unusable")
    captions = _captions(frames)
    if not captions:  # dark letters on a light plate
        captions = _captions([ImageOps.invert(frame) for frame in frames])
        if captions and not captions["plate"]:
            captions = None
        if captions:
            captions.update(color=_inverted(captions["color"]), accent=_inverted(captions["accent"]))
    if captions:
        captions["plate"] = None if not captions["plate"] else "#FFFFFF" if int(captions["color"][3:5], 16) < 110 else "#101215"
        if info["height"] < info["width"] * 1.2:  # places and sizes of a wide video do not fit a tall one
            captions["base"] = captions["letters"] = None
    duration = min(MAX_SECONDS, info["duration"])
    shots = [b - a for a, b in itertools.pairwise([0.0, *cuts, duration])]
    return {"cuts": cuts, "duration": round(info["duration"], 1), "shot": round(max(0.8, statistics.median(shots)), 1) if len(shots) >= 4 else None, "captions": captions}


def _root() -> Path:
    path = get_data_directory() / "folder-edit-samples"
    path.mkdir(parents=True, exist_ok=True)
    return path


def add(videos: list[Path], name: str) -> dict[str, Any]:
    """Learn a template from sample videos and keep it with a small picture. The videos themselves are not kept."""
    from .study import study
    sample = {"id": uuid.uuid4().hex[:12], "name": name[:120], "created_at": time.time(), **study(videos)}
    if not sample["shot"] and not sample["captions"] and not sample.get("summary"):
        raise EditError("sample_empty")
    media.ffmpeg("-ss", min(1.0, sample["duration"] / 2), "-i", videos[0], "-frames:v", 1, "-vf", "scale=240:-2", _root() / f"{sample['id']}.jpg")
    (_root() / f"{sample['id']}.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
    return sample


def save(sample: dict[str, Any], poster: Path | None = None) -> dict[str, Any]:
    """Keep a template that was changed by hand. One that is not among the learned ones becomes a new template."""
    path = _root() / f"{sample['id']}.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"created_at": time.time()}
    image = poster or picture(sample["id"])
    if not path.is_file():
        sample = {**sample, "id": uuid.uuid4().hex[:12]}
    sample = {**old, **sample, "builtin": False, "name": sample["name"].strip()}
    target = _root() / f"{sample['id']}.jpg"
    if image and image.is_file() and image != target:
        with Image.open(image) as still:
            still.convert("RGB").resize((240, round(240 * still.height / still.width))).save(target, quality=88)
    (_root() / f"{sample['id']}.json").write_text(json.dumps(sample, ensure_ascii=False), encoding="utf-8")
    return sample


def samples() -> list[dict[str, Any]]:
    found = []
    for path in _root().glob("*.json"):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return [*templates.BUILT_IN, *sorted(found, key=lambda sample: sample["created_at"], reverse=True)]


def picture(sample_id: str) -> Path | None:
    if templates.built_in(sample_id):
        return templates.picture(sample_id)
    path = _root() / f"{sample_id}.jpg"
    return path if ID.match(sample_id) and path.is_file() else None


def remove(sample_id: str) -> None:
    if ID.match(sample_id):
        for suffix in (".json", ".jpg"):
            (_root() / f"{sample_id}{suffix}").unlink(missing_ok=True)
