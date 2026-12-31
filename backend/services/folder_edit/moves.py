"""Measure how a sample video moves: the kind of each transition, slow zooms, and its colours.

Works on very small frames, on this computer. A change that fits no known kind is reported as ``other``.
"""
from __future__ import annotations

import statistics
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageStat

from backend.utils.ffmpeg_utils import get_ffmpeg_path

from . import media

RATE = 24
MAX_SECONDS = 150
KINDS = ("cut", "dissolve", "black", "white", "slide_left", "slide_right", "slide_up", "slide_down", "zoom", "blur")
WIDE = 9            # frames on each side when looking for slow changes
CHANGED = 16.0      # mean difference, 0 to 255, between two different shots


def read(video: Path, info: dict[str, Any]) -> list[Image.Image]:
    width, height = (72, 128) if info["height"] > info["width"] else (128, 72)
    proc = media.run([get_ffmpeg_path(), "-nostdin", "-v", "error", "-t", MAX_SECONDS, "-i", video, "-vf", f"fps={RATE},scale={width}:{height}:flags=area,format=rgb24",
                      "-f", "rawvideo", "-"], timeout=900)
    size = width * height * 3
    return [Image.frombytes("RGB", (width, height), proc.stdout[i:i + size]) for i in range(0, len(proc.stdout) - size + 1, size)]


def _far(a: Image.Image, b: Image.Image) -> float:
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def _luma(frame: Image.Image) -> float:
    return ImageStat.Stat(frame.convert("L")).mean[0]


def _detail(frame: Image.Image) -> float:
    """How sharp the frame is across, which a whip or a blur takes away."""
    grey = frame.convert("L")
    return ImageStat.Stat(ImageChops.difference(grey, ImageChops.offset(grey, 1, 0))).mean[0]


def _crop(frame: Image.Image, zoom: float) -> Image.Image:
    width, height = frame.size
    x, y = width * (1 - 1 / zoom) / 2, height * (1 - 1 / zoom) / 2
    return frame.resize(frame.size, Image.Resampling.BILINEAR, (x, y, width - x, height - y))


def _pushed(a: Image.Image, b: Image.Image, way: str, share: float, moving: bool) -> Image.Image:
    """``b`` has come in over ``share`` of the frame, pushing ``a`` out or covering it."""
    width, height = a.size
    dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[way]
    x, y = round(dx * share * width), round(dy * share * height)
    out = Image.new("RGB", a.size)
    out.paste(a, (x, y) if moving else (0, 0))
    out.paste(b, (x - dx * width, y - dy * height))
    return out


def _fits(first: Image.Image, last: Image.Image, probe: list[Image.Image]) -> dict[str, float]:
    """How far the frames are from what each kind of transition would look like."""
    def blended(frame: Image.Image) -> float:
        return min(_far(frame, Image.blend(first, last, share / 10)) for share in range(1, 10))

    found = {"dissolve": statistics.fmean(blended(frame) for frame in probe)}
    for way in ("left", "right", "up", "down"):
        found[f"slide_{way}"] = min(
            statistics.fmean(min(_far(frame, _pushed(first, last, way, share / 18, moving)) for share in range(1, 18)) for frame in probe) for moving in (True, False))
    return found


def _kind(frames: list[Image.Image], a: int, b: int) -> str:
    """What happens between the frames ``a`` and ``b``, the last one before and the first one after the change."""
    first, last, between = frames[a], frames[b], frames[a + 1:b]
    whole = max(_far(first, last), 1.0)
    if between:
        lumas = [_luma(frame) for frame in between]
        ends = _luma(first), _luma(last)
        spread = [ImageStat.Stat(frame.convert("L")).stddev[0] for frame in between]
        if min(lumas) < 0.4 * min(ends) and min(ends) > 12:
            return "black"
        if max(lumas) - max(ends) > 0.45 * (255 - max(ends)) and spread[lumas.index(max(lumas))] < 50 and max(ends) < 215:
            return "white"
    mixed = [frame for frame in between if min(_far(frame, first), _far(frame, last)) > 0.12 * whole]
    if len(mixed) >= 2:
        fits = _fits(first, last, mixed[::max(1, len(mixed) // 5)])
        slide = min((name for name in fits if name != "dissolve"), key=fits.__getitem__)
        if fits[slide] < 0.45 * whole and fits[slide] < 0.72 * fits["dissolve"]:
            return slide
        sharp = min(_detail(frame) for frame in mixed) / max(0.1, min(_detail(first), _detail(last)))
        if fits["dissolve"] < 0.3 * whole:
            # A blurred frame in the middle is also close to a blend of the two sides, but softer than a blend can be.
            blend = _detail(Image.blend(first, last, 0.5)) / max(0.1, min(_detail(first), _detail(last)))
            return "blur" if sharp < 0.62 * blend else "dissolve"
    # A zoom enlarges the picture right next to the change.
    sizes = (1.15, 1.3, 1.5, 1.75, 2.0, 2.5, 3.0)
    for i in range(a + 1, b):
        for side in (first, last):
            still = _far(frames[i], side)
            if still > 0.25 * whole and min(_far(frames[i], _crop(side, size)) for size in sizes) < 0.6 * still:
                return "zoom"
    if len(mixed) >= 2 and min(_detail(frame) for frame in mixed) < 0.6 * min(_detail(first), _detail(last)):
        return "blur"
    return "other" if len(mixed) >= 3 else "cut"


def changes(frames: list[Image.Image], cuts: list[float]) -> list[dict[str, Any]]:
    """Every change of shot: ``at`` its middle, ``seconds`` how long it takes, and its ``kind``."""
    count, found = len(frames), []
    if count < 3 * WIDE:
        return []
    steps = [_far(a, b) for a, b in zip(frames, frames[1:], strict=False)]
    calm = [max(0.4, statistics.median(steps[max(0, i - RATE):i + RATE])) for i in range(count - 1)]
    marks = {min(count - 2, max(0, round(cut * RATE) - 1)) for cut in cuts}
    marks |= {i for i, step in enumerate(steps) if step > max(CHANGED, 6 * calm[i])}
    # A slow change moves little from frame to frame, but its two sides have nothing in common.
    apart = [_far(frames[i - WIDE], frames[i + WIDE]) if WIDE <= i < count - WIDE else 0.0 for i in range(count)]
    marks |= {i for i in range(WIDE, count - WIDE) if apart[i] >= 1.2 * CHANGED and apart[i] > 7 * calm[i] and apart[i] == max(apart[i - WIDE:i + WIDE + 1])}
    end = -1
    for mark in sorted(marks):
        if mark <= end + 1:
            continue
        peak = max(range(max(end + 1, mark - 3), min(count - 1, mark + 4)), key=steps.__getitem__)
        limit = max(1.2, 2.2 * calm[peak], 0.03 * steps[peak])
        a = b = peak
        while a > end + 1 and peak - a < RATE * 0.6 and max(steps[max(end + 1, a - 2):a]) > limit:
            a -= 1
        while b < count - 2 and b - peak < RATE * 0.6 and max(steps[b + 1:b + 3]) > limit:
            b += 1
        b += 1
        if _far(frames[a], frames[b]) < 0.6 * CHANGED:
            continue
        kind = _kind(frames, a, b)
        found.append({"at": round((a + b) / 2 / RATE, 2), "kind": kind, "seconds": 0.0 if kind == "cut" else round(min(1.0, (b - a) / RATE), 2)})
        end = b
    return found


def zoom_of(frames: list[Image.Image], start: float, end: float) -> float:
    """Slow zoom over one shot, as the change of size per second. Positive is towards the subject."""
    a, b = round(start * RATE) + 3, min(len(frames) - 1, round(end * RATE) - 3)
    if b - a < 14:
        return 0.0
    first, last = frames[a], frames[b]
    still = _far(first, last)
    sizes = [1 + i * 0.02 for i in range(1, 19)]
    closer = min((_far(last, _crop(first, size)), size) for size in sizes)
    wider = min((_far(first, _crop(last, size)), size) for size in sizes)
    best, sign = (closer, 1) if closer[0] < wider[0] else (wider, -1)
    if still < 2 or best[0] > 0.72 * still:
        return 0.0
    return sign * (best[1] - 1) / ((b - a) / RATE)


def colours(frames: list[Image.Image]) -> dict[str, float]:
    """Brightness and contrast (0 to 255), colourfulness (0 to 1) and warmth (red over blue, -1 to 1)."""
    rows = []
    for frame in frames:
        small = frame.resize((48, 48), Image.Resampling.BOX)
        grey = ImageStat.Stat(small.convert("L"))
        red, _, blue = ImageStat.Stat(small).mean
        channels = small.split()
        strong = ImageChops.difference(ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]), ImageChops.darker(ImageChops.darker(*channels[:2]), channels[2]))
        rows.append((grey.mean[0], grey.stddev[0], ImageStat.Stat(strong).mean[0] / 255, (red - blue) / 255))
    return {name: round(statistics.median(row[i] for row in rows), 4) for i, name in enumerate(("bright", "contrast", "colour", "warmth"))}
