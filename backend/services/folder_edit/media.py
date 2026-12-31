"""Clip probing, speech audio and transcript lines with usable cut points."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import wave
from pathlib import Path
from typing import Any

import pysrt

from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

RATE = 16000
MAX_LINE_WORDS = 12
MIN_PAUSE = 0.45   # a longer silence inside a scene is cut out
KEEP_PAUSE = 0.12  # what stays on each side of a removed silence
_NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


def run(cmd: list[Any], *, timeout: float = 1800, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(part) for part in cmd], capture_output=True, timeout=timeout, check=False,
                          cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL, **_NO_WINDOW)


def popen(cmd: list[str]) -> subprocess.Popen:
    """A program that is fed through ``stdin``."""
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **_NO_WINDOW)


def ffmpeg(*args: Any, cwd: Path | None = None) -> None:
    proc = run([get_ffmpeg_path(), "-nostdin", "-v", "error", "-y", *args], cwd=cwd)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-600:])


def probe(path: Path) -> dict[str, Any] | None:
    """Duration, size and audio of a playable video; None for anything else."""
    proc = run([get_ffprobe_path(), "-v", "error", "-show_entries",
                "stream=codec_type,width,height,color_transfer:stream_disposition=attached_pic:format=duration", "-of", "json", path], timeout=60)
    try:
        data = json.loads(proc.stdout or b"{}")
        duration = float(data["format"]["duration"])
        streams = data["streams"]
        video = next(s for s in streams if s["codec_type"] == "video" and not (s.get("disposition") or {}).get("attached_pic"))
    except (ValueError, KeyError, StopIteration, TypeError):
        return None
    if duration <= 0.5:
        return None
    return {"duration": round(duration, 3), "width": video["width"], "height": video["height"],
            "hdr": video.get("color_transfer") in ("arib-std-b67", "smpte2084"),
            "has_audio": any(s["codec_type"] == "audio" for s in streams)}


def frame(video: Path, at: float, target: Path) -> None:
    """A small still picture of one moment."""
    temp = target.with_name(f"{target.stem}-{os.getpid()}-{threading.get_ident()}.jpg")
    ffmpeg("-ss", f"{at:.3f}", "-i", video, "-frames:v", 1, "-vf", "scale=120:-2", "-q:v", 5, temp)
    if not temp.is_file():
        raise RuntimeError("no picture at this time")
    temp.replace(target)


def has_sound(path: Path) -> bool:
    proc = run([get_ffprobe_path(), "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0", path], timeout=60)
    return bool(proc.stdout.strip())


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def extract_wav(video: Path, wav: Path) -> None:
    ffmpeg("-i", video, "-vn", "-ac", 1, "-ar", RATE, "-c:a", "pcm_s16le", wav)


def loudness(wav: Path, step: float = 0.02) -> list[float]:
    """RMS per 20 ms window."""
    import array
    with wave.open(str(wav)) as source:
        samples = array.array("h", source.readframes(source.getnframes()))
    size = int(RATE * step)
    return [(sum(v * v for v in samples[i:i + size:4]) / (size / 4)) ** 0.5 for i in range(0, len(samples) - size + 1, size)]


def quietest(levels: list[float], at: float, reach: float = 0.15, step: float = 0.02) -> float:
    """Move a cut to the quietest moment nearby, so it does not split a word."""
    low, high = max(0, int((at - reach) / step)), min(len(levels), int((at + reach) / step) + 1)
    if high - low < 2:
        return max(0.0, at)
    index = min(range(low, high), key=lambda i: (levels[i], abs(i * step - at)))
    return (index + 0.5) * step


def spoken_parts(levels: list[float], start: float, end: float, step: float = 0.02) -> list[tuple[float, float]]:
    """Split [start, end] around long silences."""
    low, high = int(start / step), min(len(levels), int(end / step))
    window = levels[low:high]
    if not window:
        return [(start, end)]
    ordered = sorted(window)
    floor, voice = ordered[len(ordered) // 10], ordered[len(ordered) * 9 // 10]
    limit = max(60.0, floor + (voice - floor) * 0.08)
    parts, begin, quiet = [], start, None
    for i, level in enumerate([*window, voice + limit]):
        now = start + i * step
        if level < limit:
            quiet = now if quiet is None else quiet
            continue
        if quiet is not None and now - quiet >= MIN_PAUSE:
            cut = start if quiet <= start + step else quiet + KEEP_PAUSE
            if cut - begin > 0.2:
                parts.append((begin, cut))
            begin = max(begin, now - KEEP_PAUSE) if i < len(window) else end
        quiet = None
    if end - begin > 0.2:
        parts.append((begin, end))
    return [(round(a, 3), round(b, 3)) for a, b in parts] or [(start, end)]


# Sentences Whisper is known to invent over silence or music in Vietnamese clips.
_INVENTED = re.compile(r"ghiền mì gõ|subscribe cho kênh|đăng ký kênh để ủng hộ kênh của chúng mình", re.IGNORECASE)


def _unreliable(text: str, seconds: float) -> bool:
    """Invented sentences, one phrase repeated for a whole cue, or a few letters over a long stretch."""
    words = re.findall(r"\w+", text.lower())
    return bool(_INVENTED.search(text)) or (len(words) >= 24 and len(set(words)) / len(words) < 0.3) or (seconds > 4 and len(text) / seconds < 2)


# Words that usually open a new clause when the transcript has no punctuation.
_CLAUSE = {
    "thì", "và", "mà", "nhưng", "như", "vì", "nên", "để", "chứ", "còn", "hoặc", "khi", "nếu",
    "đấy", "đây", "sau", "thứ", "ngoài", "ví", "bác", "các", "bên", "nó", "về", "với",
}


def _clauses(group: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split a long run of words at its pauses and at words that open a clause."""
    pieces = []
    while len(group) > MAX_LINE_WORDS:
        def score(i: int, group: list[dict[str, Any]] = group) -> float:
            pause = group[i]["start"] - group[i - 1]["end"]
            return pause * 4 + (0.6 if group[i]["text"].lower().strip(",.") in _CLAUSE else 0) - abs(i - 9) * 0.06
        at = max(range(4, min(MAX_LINE_WORDS, len(group) - 3) + 1), key=score)
        pieces.append(group[:at])
        group = group[at:]
    return [*pieces, group] if group else pieces


def _timed_lines(segments: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    """Short lines from real word times: split at punctuation, a pause or a new sentence, then long ones by clause."""
    words = [{"start": round(w["start"], 3), "end": round(min(duration, w["end"]), 3), "text": w["text"].strip(), "first": i == 0}
             for segment in segments if not _unreliable(segment["text"], segment["end"] - segment["start"])
             for i, w in enumerate(segment["words"]) if w["start"] < duration]
    groups: list[list[dict[str, Any]]] = [[]]
    for i, word in enumerate(words):
        if word.pop("first") and word["text"][0].isupper() and len(groups[-1]) >= 2:
            groups.append([])
        groups[-1].append(word)
        mark = word["text"][-1]
        if mark in ".!?…" or (mark in ",;:" and len(groups[-1]) >= 4) or (i + 1 < len(words) and words[i + 1]["start"] - word["end"] > 0.6):
            groups.append([])
    lines = []
    for group in groups:
        for piece in _clauses(group):
            if piece[-1]["end"] - piece[0]["start"] >= 0.2:
                lines.append({"start": piece[0]["start"], "end": piece[-1]["end"], "text": " ".join(w["text"] for w in piece), "words": piece})
    return lines


def read_lines(srt: Path, levels: list[float], duration: float) -> list[dict[str, Any]]:
    """Transcript as short lines. With word times from the speech model the lines follow them. Otherwise long
    cues are split at punctuation or every few words, and each inner boundary moves to a quiet moment."""
    from backend.utils.word_timing import load_word_timing
    segments = load_word_timing(srt)
    if segments:
        return _timed_lines(segments, duration)
    lines: list[dict[str, Any]] = []
    for cue in pysrt.open(str(srt), encoding="utf-8-sig"):
        text = re.sub(r"<[^>]+>|\s+", " ", cue.text).strip()
        start, end = cue.start.ordinal / 1000, min(duration, cue.end.ordinal / 1000)
        if not text or end - start < 0.2 or _unreliable(text, end - start):
            continue
        pieces: list[str] = []
        for clause in re.split(r"(?<=[.!?…,;:])\s+", text):
            words = clause.split()
            count = max(1, -(-len(words) // MAX_LINE_WORDS))
            size = -(-len(words) // count)
            for i in range(0, len(words), size):
                piece = " ".join(words[i:i + size])
                if pieces and len(pieces[-1].split()) + len(piece.split()) <= 6:
                    pieces[-1] += " " + piece
                else:
                    pieces.append(piece)
        total, seen, begin = sum(map(len, pieces)), 0, start
        for i, piece in enumerate(pieces):
            seen += len(piece)
            stop = end if i == len(pieces) - 1 else quietest(levels, start + (end - start) * seen / total, 0.3)
            if stop - begin >= 0.2:
                lines.append({"start": round(begin, 3), "end": round(stop, 3), "text": piece})
                begin = stop
            elif lines:
                lines[-1]["text"] += " " + piece
    return lines
