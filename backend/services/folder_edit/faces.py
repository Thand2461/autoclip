"""Where the speaker's face is, so that a wide clip can be cropped to a tall picture without losing the person."""
from __future__ import annotations

import hashlib
import json
import logging
import statistics
from collections.abc import Callable
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from backend.core.failure_logging import failure_logger

logger = failure_logger(__name__)
WHOLE = 240  # seconds: a shorter clip is looked at once and for all, a longer one only where it is used
STILL = 0.035  # share of the width: a smaller movement does not move the picture
Spot = tuple[float, float]  # seconds in the clip, face centre as a share of the width


@dataclass
class _Range:
    id: str
    start: float
    end: float

    def model_dump(self) -> dict[str, Any]:
        return asdict(self)


def is_wide(clip: dict[str, Any]) -> bool:
    return (clip.get("width") or 0) * 16 > (clip.get("height") or 1) * 9 * 1.05


def find(clip: dict[str, Any], used: list[tuple[float, float]], folder: Path, check: Callable[[], None]) -> list[Spot]:
    """The main face about once a second. Empty when nobody is seen or the detector is missing; then the middle is kept."""
    ranges = [(0.0, clip["duration"])] if clip["duration"] <= WHOLE else [(max(0.0, a - 0.5), min(clip["duration"], b + 0.5)) for a, b in sorted(set(used))]
    key = hashlib.sha256(json.dumps([clip["file"], ranges]).encode()).hexdigest()[:12]
    saved = folder / "work" / f"faces-{clip['id']}-{key}.json"
    try:
        return [tuple(spot) for spot in json.loads(saved.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        pass
    from backend.services.studio import framing, subject_matte
    if not subject_matte.ensure_ready():
        return []
    check()
    try:
        scans = framing.scan_speakers(clip["path"], [_Range(f"r{i}", a, b) for i, (a, b) in enumerate(ranges)])
    except Exception as exc:
        logger.log(logging.WARNING, "Faces could not be found: %s", type(exc).__name__)
        return []
    found: list[Spot] = []
    for scan in scans:
        for _, _, samples in scan["shots"]:
            for sample in samples:
                seen = sample["frontal"] or sample["turned"]
                if seen:
                    face = max(seen, key=lambda face: face["area"])
                    found.append((round(float(sample["t"]), 2), round(float(face["x"]), 4)))
    found.sort()
    saved.write_text(json.dumps(found), encoding="utf-8")
    return found


def path(spots: list[Spot], start: float, end: float) -> list[Spot]:
    """How the crop moves during a shot: (seconds after its start, centre). One entry when the person stays about where they are."""
    if not spots:
        return [(0.0, 0.5)]
    near = [spot for spot in spots if start - 0.6 <= spot[0] <= end + 0.6] or [min(spots, key=lambda spot: abs(spot[0] - (start + end) / 2))]
    middle = statistics.median(x for _, x in near)
    calm = [(at, statistics.median(x for other, x in near if abs(other - at) <= 1.1)) for at, _ in near]
    if len(calm) < 3 or max(x for _, x in calm) - min(x for _, x in calm) < STILL:
        return [(0.0, round(middle, 4))]
    step = max(1, -(-len(calm) // 8))
    return [(round(at - start, 2), round(x, 4)) for at, x in calm[::step]]


def crop(points: list[Spot]) -> str:
    """ffmpeg expression for the left edge of the crop."""
    centre = f"{points[-1][1]}"
    for (a, x), (b, y) in reversed(list(pairwise(points))):
        centre = f"if(lt(t,{b}),{x}+({y - x:.4f})*min(1,max(0,(t-{a})/{max(0.1, b - a):.2f})),{centre})"
    return f"'max(0,min(iw-ow,({centre})*iw-ow/2))'"
