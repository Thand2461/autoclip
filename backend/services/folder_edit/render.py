"""Render the script: tight cuts, headline behind the speaker, word-by-word captions, music."""
from __future__ import annotations

import hashlib
import itertools
import json
import re
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import ImageFont

from backend.services.studio import subject_matte
from backend.utils.ffmpeg_utils import get_ffmpeg_path

from . import media, stumbles

W, H, FPS = 1080, 1920, 30
FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
HEADLINE_FONT, CAPTION_FONT, NARROW_FONT = "Anton-Regular.ttf", "Montserrat-ExtraBold.ttf", "BarlowCondensed-Black.ttf"
MATTE_W, MATTE_H = 270, 480
WORDS_PER_CAPTION = 4
RECIPE = 3  # raise it when a change here makes scenes look different, so finished scenes are rendered again
SOUNDS = Path(__file__).resolve().parents[2] / "assets" / "sounds"
VOICE_LUFS, MUSIC_LUFS = -14.0, -24.0  # the music also ducks under speech
EFFECTS = {"whoosh": 0.22, "pop": 0.22, "hit": 0.4}
# Phones often record HDR. Without this step the picture turns grey and flat in an ordinary video.
HDR_TO_SDR = "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:param=0.6:peak=5:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"

# ASS colours are &HAABBGGRR. libass sizes are line heights, so glyphs look about a fifth smaller.
STYLES: dict[str, dict[str, Any]] = {
    "bold": {"headline": "&H0033D6FF", "caption": "&H00FFFFFF", "active": "&H0033D6FF", "outline": 5, "box": False, "upper": True, "size": 92},
    "clean": {"headline": "&H00FFFFFF", "caption": "&H00FFFFFF", "active": "&H00FFFFFF", "outline": 3, "box": False, "upper": False, "size": 74},
    "box": {"headline": "&H00FFFFFF", "caption": "&H00FFFFFF", "active": "&H0033D6FF", "outline": 16, "box": True, "upper": False, "size": 70},
}


def _ass_color(value: str) -> str:
    return f"&H00{value[5:7]}{value[3:5]}{value[1:3]}"


def look_of(options: dict[str, Any]) -> dict[str, Any]:
    """The chosen text style, with what a sample video taught on top of it."""
    base = {"font": "Montserrat ExtraBold", "words": WORDS_PER_CAPTION, "margin": 470, "pill": None, "plate": "&H00151210", **STYLES[options["style"]]}
    learned = (options.get("sample") or {}).get("captions")
    if not learned:
        return base
    color, accent = _ass_color(learned["color"]), _ass_color(learned["accent"]) if learned["accent"] else None
    pill = accent if learned["accent_plate"] else None
    size = base["size"]
    narrow = bool(learned.get("narrow"))
    if learned["letters"]:  # measured height of a capital, or of a small letter, to the libass font size
        factor = (1.9 if learned["upper"] else 2.6) if narrow else (2.19 if learned["upper"] else 2.87)
        size = round(max(44, min(160 if narrow else 130, learned["letters"] * W * factor)))
    # The line ends below the baseline. Stay clear of the edges, where apps put their own buttons.
    margin = round(max(120, min(1500, H * (1 - learned["base"]) - (0.22 if narrow else 0.28) * size))) if learned["base"] else base["margin"]
    return {**base, "font": "Barlow Condensed Black" if narrow else base["font"], "caption": color, "active": color if pill or not accent else accent, "pill": pill, "headline": accent or color, "upper": learned["upper"],
            "words": learned["words"], "size": size, "margin": margin, "box": bool(learned["plate"]),
            "plate": _ass_color(learned["plate"]) if learned["plate"] else base["plate"], "outline": round(size * (0.23 if learned["plate"] else 0.055))}


def _clock(seconds: float) -> str:
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _plain(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _ass(style: str, events: list[str]) -> str:
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"),
        style, "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", *events, "",
    ])


def remap(parts: list[tuple[float, float]], at: float) -> float:
    """Source time to scene time after the silences are gone."""
    done = 0.0
    for start, end in parts:
        if at < start:
            return done
        if at <= end:
            return done + at - start
        done += end - start
    return done


def caption_ass(captions: list[dict[str, Any]], parts: list[tuple[float, float]], look: dict[str, Any], window: tuple[float, float] | None = None) -> str:
    """``window`` limits the captions to that part of the scene."""
    border = 3 if look["box"] else 1
    header = (f"Style: C,{look['font']},{look['size']},{look['caption']},{look['caption']},{look['plate']},&H80000000,0,0,0,0,"
              f"100,100,0,0,{border},{look['outline']},{0 if look['box'] else 2},2,90,90,{look['margin']},1")
    on, off = f"{{\\c{look['active']}}}", f"{{\\c{look['caption']}}}"
    if look["pill"] and not look["box"]:  # a thick outline in the highlight colour makes a rounded plate behind the word
        on, off = f"{{\\3c{look['pill']}\\bord{round(look['size'] * 0.17)}\\shad0}}", f"{{\\3c{look['plate']}\\bord{look['outline']}\\shad2}}"
    elif look["pill"]:
        on = f"{{\\c{look['pill']}}}"
    events = []
    for cue in captions:
        end = remap(parts, cue["end"])
        words = _plain(cue["text"]).split()
        if not words or end - remap(parts, cue["start"]) < 0.1:
            continue
        if look["upper"]:
            words = [word.upper() for word in words]
        weights = [len(word) + 1.5 for word in words]
        scale, at, times = (cue["end"] - cue["start"]) / sum(weights), cue["start"], []
        for weight in weights:
            times.append((remap(parts, at), remap(parts, at + weight * scale)))
            at += weight * scale
        if len(cue.get("words") or []) == len(words):  # the speech model's own times
            starts = [remap(parts, word[0]) for word in cue["words"]]
            times = list(itertools.pairwise([*starts, max(end, starts[-1])]))
        if window:
            times = [(max(a, window[0]), min(b, window[1])) for a, b in times]
        kept = [i for i, (a, b) in enumerate(times) if b - a > 0.08]  # a trimmed scene no longer holds every word
        if not kept:
            continue
        words, times = words[kept[0]:kept[-1] + 1], times[kept[0]:kept[-1] + 1]
        count = max(1, round(len(words) / look["words"]))
        edges = [round(i * len(words) / count) for i in range(count + 1)]
        for low, high in itertools.pairwise(edges):
            if look["active"] == look["caption"] and not look["pill"]:
                events.append(f"Dialogue: 0,{_clock(times[low][0])},{_clock(times[high - 1][1])},C,,0,0,0,,{{\\fad(60,0)}}{' '.join(words[low:high])}")
                continue
            for i in range(low, high):
                text = " ".join(f"{on}{w}{off}" if k == i else w for k, w in enumerate(words[low:high], low))
                events.append(f"Dialogue: 0,{_clock(times[i][0])},{_clock(times[i][1])},C,,0,0,0,,{text}")
    return _ass(header, events)


def headline_size(text: str) -> tuple[int, int, int]:
    """(font size, width, height) of one line that fills the frame width."""
    size = 330
    while True:
        box = ImageFont.truetype(str(FONTS / HEADLINE_FONT), size).getbbox(text)
        width, height = round(box[2] - box[0]), round(box[3] - box[1])
        if (width <= 980 and height <= 330) or size <= 60:
            return size, width, height
        size -= 6


def place_headline(frames: list[bytes], width: int, height: int) -> tuple[int, bool]:
    """(centre y, goes behind the person). The head should touch the word but never hide much of it."""
    if not frames:
        return 380, False
    w, h = max(1, width * MATTE_W // W), max(1, height * MATTE_H // H)
    x0 = max(0, (MATTE_W - w) // 2)
    cell = max(1, w // 16)
    best = None
    for y in range(230, 900, 20):
        top = y * MATTE_H // H - h // 2
        if top < 0:
            continue
        worst = total = 0.0
        for frame in frames:
            hidden = worst_column = 0
            for x in range(x0, min(MATTE_W, x0 + w), cell):
                column = sum(frame[row * MATTE_W + x] > 110 for row in range(top, min(MATTE_H, top + h), 3)) / max(1, len(range(top, min(MATTE_H, top + h), 3)))
                hidden += column
                worst_column = max(worst_column, column)
            share = hidden / max(1, len(range(x0, min(MATTE_W, x0 + w), cell)))
            total += share
            worst = max(worst, share)
        mean = total / len(frames)
        if worst <= 0.24:
            score = abs(mean - 0.1) + y / 40000
            if best is None or score < best[0]:
                best = (score, y)
    return (best[1], True) if best else (300, False)


def headline_ass(text: str, look: dict[str, Any], y: int, size: int, start: float, end: float) -> str:
    header = (f"Style: H,Anton,{size},{look['headline']},{look['headline']},&H00201A16,&H90000000,0,0,0,0,"
              "100,100,0,0,1,0,5,5,20,20,0,1")
    # \an5 centres on the line box; Anton's glyphs sit slightly above it.
    move = f"{{\\an5\\move({W // 2},{y + 50},{W // 2},{y},0,220)\\fad(160,120)}}"
    return _ass(header, [f"Dialogue: 0,{_clock(start)},{_clock(end)},H,,0,0,0,,{move}{text}"])


def _matte_frames(matte: Path) -> list[bytes]:
    proc = media.run([get_ffmpeg_path(), "-v", "error", "-i", matte, "-vf", f"fps=2,scale={MATTE_W}:{MATTE_H},format=gray", "-f", "rawvideo", "-"], timeout=120)
    size = MATTE_W * MATTE_H
    return [proc.stdout[i:i + size] for i in range(0, len(proc.stdout) - size + 1, size)][:40]


def _key(*parts: Any) -> str:
    return hashlib.sha256(json.dumps([RECIPE, *parts], ensure_ascii=False, default=str).encode()).hexdigest()[:20]


def shots(parts: list[tuple[float, float]], captions: list[dict[str, Any]], seconds: float) -> list[tuple[float, float, int]]:
    """Cut a scene into shots of about ``seconds``: (start, end, shot number). A shot changes where a new caption or word begins."""
    phrases = {c["start"] for c in captions}
    spots = sorted((remap(parts, at), at in phrases) for at in phrases | {word[0] for c in captions for word in c.get("words") or []})
    total, last, changes = sum(b - a for a, b in parts), 0.0, []
    while total - last > 1.5 * seconds:
        near = [(abs(at - last - seconds) - (0.25 * seconds if phrase else 0), at) for at, phrase in spots if 0.6 * seconds <= at - last <= 1.6 * seconds and total - at >= 0.5 * seconds]
        last = min(near)[1] if near else last + seconds
        changes.append(last)
    pieces, done, number = [], 0.0, 0
    for a, b in parts:
        at = a
        while changes and changes[0] < done + b - a - 1 / FPS:
            cut = a + round((changes.pop(0) - done) * FPS) / FPS
            if cut - at >= 1 / FPS:
                pieces.append((at, cut, number))
                at = cut
            number += 1
        pieces.append((at, b, number))
        done += b - a
    return pieces


def plan_scene(index: int, scene: dict[str, Any], clip: dict[str, Any], levels: list[float], options: dict[str, Any], pictures: Path) -> dict[str, Any]:
    """Everything that decides how a scene looks. Equal plans give equal files, so an unchanged scene is not rendered twice."""
    captions = scene["captions"]
    cuts = [cut for caption in captions for cut in caption.get("cuts") or []]
    if cuts and not options.get("cut_stumbles", True):
        captions = [{**c, "text": c.get("full") or c["text"], "words": None} if c.get("cuts") else c for c in captions]
        cuts = []
    start = media.quietest(levels, scene["start"], 0.12)
    end = min(clip["duration"], media.quietest(levels, scene["end"], 0.12))
    parts = media.spoken_parts(levels, start, end) if options.get("cut_silence", True) else [(start, end)]
    parts = stumbles.subtract(parts, cuts) or parts
    parts = [(a, a + max(1, round((b - a) * FPS)) / FPS) for a, b in parts]

    window = None
    picture = scene.get("picture") if options.get("pictures", True) else None
    path = pictures / picture["file"] if picture and picture.get("file") else None
    if path and path.is_file():
        window = (remap(parts, picture["start"]), remap(parts, picture["end"]))
        if window[1] - window[0] < 0.5:
            window = None

    total = sum(b - a for a, b in parts)
    text_at = (0.0, total)
    if scene.get("headline_start") is not None and scene.get("headline_end") is not None:
        shown = remap(parts, scene["headline_start"]), remap(parts, scene["headline_end"])
        text_at = shown if shown[1] - shown[0] >= 0.3 else text_at

    look = look_of(options)
    # A picture hides captions that are part of the clip, so it brings its own.
    show = options["captions"] == "on" or (options["captions"] == "auto" and not clip.get("burned_captions"))
    text = caption_ass(captions, parts, look, None if show else window) if show or (window and options["captions"] == "auto") else ""
    pace = (options.get("sample") or {}).get("shot") if options.get("zoom", True) else None
    pieces = [(a, b, 1.12 if (index + number) % 2 else 1.0) for a, b, number in shots(parts, captions, pace)] if pace else None
    plan = {
        "start": start, "end": end, "parts": parts, "length": total, "window": window, "picture": path if window else None,
        "zoom": 1.08 if index % 2 and options.get("zoom", True) else 1.0, "pieces": pieces, "look": look, "captions": text,
        "headline": _plain(scene.get("headline") or "").upper() if options.get("headline", True) else "", "text_at": text_at,
    }
    plan["base_key"] = _key(clip["file"], bool(clip.get("hdr")), start, end, parts, pieces or plan["zoom"])
    plan["key"] = _key(plan["base_key"], plan["headline"], text_at, look["headline"], text, window, path.name if window else None)
    return plan


def _cut(plan: dict[str, Any], clip: dict[str, Any], work: Path, target: Path) -> None:
    """The spoken parts of the clip, joined and framed, without any overlay."""
    origin = max(0.0, plan["start"] - 1.0)
    colour = f",{HDR_TO_SDR}" if clip.get("hdr") else ""
    pieces = plan.get("pieces") or [(a, b, plan["zoom"]) for a, b in plan["parts"]]
    graph = []
    for i, (a, b, zoom) in enumerate(pieces):
        zw, zh = round(W * zoom / 2) * 2, round(H * zoom / 2) * 2
        graph.append(f"[0:v]trim={a - origin:.4f}:{b - origin:.4f},setpts=PTS-STARTPTS,fps={FPS},scale={zw}:{zh}:force_original_aspect_ratio=increase,"
                     f"crop={W}:{H}:(iw-ow)/2:(ih-oh)*0.35,setsar=1{colour}[v{i}]")
    for i, (a, b) in enumerate(plan["parts"]):
        graph.append(f"[0:a]atrim={a - origin:.4f}:{b - origin:.4f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                     f"afade=t=in:d=0.012,afade=t=out:st={max(0, b - a - 0.015):.4f}:d=0.015[a{i}]")
    graph.append("".join(f"[v{i}]" for i in range(len(pieces))) + f"concat=n={len(pieces)}:v=1:a=0[v]")
    graph.append("".join(f"[a{i}]" for i in range(len(plan["parts"]))) + f"concat=n={len(plan['parts'])}:v=0:a=1[a]")
    temp = work / target.name
    media.ffmpeg("-ss", f"{origin:.4f}", "-i", clip["path"], "-t", f"{plan['end'] - origin + 0.5:.4f}", "-filter_complex", ";".join(graph),
                 "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", 12, "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", temp)
    temp.replace(target)


def render_scene(plan: dict[str, Any], clip: dict[str, Any], work: Path, cache: Path) -> Path:
    out = cache / f"{plan['key']}.scene.mov"
    if out.is_file():
        return out
    base, matte = cache / f"{plan['base_key']}.base.mov", cache / f"{plan['base_key']}.matte.mp4"
    if not base.is_file():
        _cut(plan, clip, work, base)
    name, length, window, headline = plan["key"], plan["length"], plan["window"], plan["headline"]
    inputs, graph, last = ["-i", base], [], "0:v"
    if window:
        frames = max(1, round((window[1] - window[0]) * FPS))
        if plan["picture"].suffix == ".mp4":
            inputs += ["-stream_loop", -1, "-t", f"{frames / FPS:.4f}", "-i", plan["picture"]]
            move = f"fps={FPS}"
        else:
            inputs += ["-loop", 1, "-framerate", FPS, "-t", f"{frames / FPS:.4f}", "-i", plan["picture"]]
            move = f"zoompan=z='1+0.08*on/{frames}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={FPS}"
        shown = f"enable='between(t,{window[0]:.4f},{window[1] - 0.5 / FPS:.4f})'"
        graph.append(f"[1:v]{move},setsar=1,format=yuv420p,setpts=PTS-STARTPTS+{window[0]:.4f}/TB[pic];"
                     f"[0:v][pic]overlay=eof_action=pass:{shown},format=yuv420p[p]")
        last = "p"
    if headline:
        if not matte.is_file():
            made = subject_matte.generate_scene_matte(base, start=0, duration=length, picture_filter="[0:v]null[pic]", picture_label="pic", dest=work / matte.name)
            if made:
                made.replace(matte)
        size, width, height = headline_size(headline)
        y, behind = place_headline(_matte_frames(matte) if matte.is_file() else [], width, height)
        # libass sizes fonts by ascent + descent, Pillow by the em square.
        ascent, descent = ImageFont.truetype(str(FONTS / HEADLINE_FONT), size).getmetrics()
        (work / f"{name}.head.ass").write_text(headline_ass(headline, plan["look"], y, ascent + descent, *plan["text_at"]), encoding="utf-8")
        if behind:
            mask = inputs.count("-i")
            inputs += ["-i", matte]
            # The person returns to the front only while no picture covers them.
            visible = f":enable='not(between(t,{window[0]:.4f},{window[1] - 0.5 / FPS:.4f}))'" if window else ""
            graph += [f"[{last}]split[under][person];[{mask}:v]scale={W}:{H},format=gray[mask];[person][mask]alphamerge[front]",
                      f"[under]ass={name}.head.ass:fontsdir=fonts[text];[text][front]overlay=shortest=1{visible},format=yuv420p[h]"]
        else:
            graph.append(f"[{last}]ass={name}.head.ass:fontsdir=fonts[h]")
        last = "h"
    if plan["captions"]:
        (work / f"{name}.cap.ass").write_text(plan["captions"], encoding="utf-8")
        graph.append(f"[{last}]ass={name}.cap.ass:fontsdir=fonts[c]")
        last = "c"
    # The finished scenes are joined without encoding again, so all of them need the same stream settings.
    graph.append(f"[{last}]format=yuv420p,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709[out]")
    temp = work / out.name
    media.ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[out]", "-map", "0:a", "-t", f"{length:.4f}",
                 "-c:v", "libx264", "-crf", 18, "-preset", "veryfast", "-profile:v", "high", "-g", FPS * 2, "-x264-params", "stitchable=1",
                 "-video_track_timescale", 30000, "-c:a", "copy", temp, cwd=work)
    temp.replace(out)
    return out


def _loudness(*source: Any, cwd: Path | None = None) -> float | None:
    """Integrated loudness in LUFS, or None for silence."""
    proc = media.run([get_ffmpeg_path(), "-nostdin", "-nostats", "-hide_banner", *source, "-map", "0:a:0", "-af", "ebur128=framelog=quiet", "-f", "null", "-"], cwd=cwd)
    found = re.findall(rb"I:\s+(-?[\d.]+) LUFS", proc.stderr)
    return float(found[-1]) if found and float(found[-1]) > -60 else None


def scene_sounds(plans: list[dict[str, Any]], scenes: list[dict[str, Any]]) -> list[list[tuple[str, float]]]:
    """(effect, seconds after the start of the scene) for each scene. The user's own choice wins. Otherwise: a hit under
    the first large text, air at a change of scene, a pop when a picture appears."""
    found, at, last_whoosh = [], 0.0, -9.0
    for i, (plan, scene) in enumerate(zip(plans, scenes, strict=True)):
        events = []
        if scene.get("sounds") is not None:
            events = [(sound["name"], sound["at"]) for sound in scene["sounds"] if sound["at"] < plan["length"]]
        else:
            if i == 0 and plan["headline"]:
                events.append(("hit", 0.05))
            elif i and (plan["headline"] or scene["clip"] != scenes[i - 1]["clip"]) and at - last_whoosh >= 2.5:
                events.append(("whoosh", -0.2))
                last_whoosh = at
            if plan["window"] and plan["window"][0] > 0.4:
                events.append(("pop", plan["window"][0]))
        found.append(events)
        at += plan["length"]
    return found


def sound_events(plans: list[dict[str, Any]], scenes: list[dict[str, Any]]) -> list[tuple[str, float]]:
    """(effect, time in the video)."""
    starts = itertools.accumulate((plan["length"] for plan in plans), initial=0.0)
    return [(name, max(0.0, start + at)) for start, sounds in zip(starts, scene_sounds(plans, scenes), strict=False) for name, at in sounds]


def music_file(options: dict[str, Any], folder: Path) -> Path | None:
    own = folder / "music"
    choice = options.get("music", "own")  # edits made before the built-in music only have their own file
    if choice == "own":
        return own if own.is_file() else None
    path = SOUNDS / f"music-{choice}.ogg"
    return path if path.is_file() else None


def _mix(work: Path, total: float, music: Path | None, events: list[tuple[str, float]], volume: float = 0) -> tuple[list[Any], str]:
    """(extra inputs, filter graph): speech at a steady level, music well below it, short effects between."""
    voice = _loudness("-f", "concat", "-safe", 0, "-i", "list.txt", cwd=work)
    gain = max(-15.0, min(20.0, VOICE_LUFS - voice)) if voice is not None else 0.0
    inputs: list[Any] = []
    graph = [f"[0:a]aresample=48000,volume={gain:.2f}dB,alimiter=limit=0.84:level=disabled[voice]"]
    layers = ["voice"]
    if music:
        level = _loudness("-i", music)
        if level is not None:
            inputs += ["-stream_loop", -1, "-i", music]
            graph[0] = graph[0].replace("[voice]", ",asplit[voice][key]")
            graph.append(f"[1:a]aresample=48000,aformat=channel_layouts=stereo,volume={MUSIC_LUFS + volume - level:.2f}dB,atrim=0:{total:.3f},"
                         f"afade=t=in:d=0.3,afade=t=out:st={max(0.0, total - 1.2):.3f}:d=1.2[bed];"
                         "[bed][key]sidechaincompress=threshold=0.06:ratio=3:attack=30:release=450[music]")
            layers.append("music")
    for name in dict.fromkeys(name for name, _ in events):
        times = [at for kind, at in events if kind == name]
        index = inputs.count("-i") + 1
        inputs += ["-i", SOUNDS / f"{name}.ogg"]
        graph.append(f"[{index}:a]aresample=48000,volume={EFFECTS[name]},asplit={len(times)}" + "".join(f"[{name}{i}]" for i in range(len(times))))
        for i, at in enumerate(times):
            graph.append(f"[{name}{i}]adelay={round(at * 1000)}:all=1[{name}{i}d]")
            layers.append(f"{name}{i}d")
    graph.append("".join(f"[{layer}]" for layer in layers) + f"amix=inputs={len(layers)}:duration=first:normalize=0,alimiter=limit=0.84:level=disabled[a]")
    return inputs, ";".join(graph)


def render(job: dict[str, Any], folder: Path, progress: Callable[[float], None], check: Callable[[], None]) -> float:
    clips = {clip["id"]: {**clip, "path": folder / "clips" / clip["file"]} for clip in job["clips"]}
    work, cache = folder / "render", folder / "cache"
    shutil.rmtree(work, ignore_errors=True)
    (work / "fonts").mkdir(parents=True)
    cache.mkdir(exist_ok=True)
    for name in (HEADLINE_FONT, CAPTION_FONT, NARROW_FONT):
        shutil.copy(FONTS / name, work / "fonts" / name)
    scenes, options = job["script"]["scenes"], job["options"]
    levels = {clip_id: media.loudness(folder / "work" / f"{clip_id}.wav") for clip_id in {scene["clip"] for scene in scenes}}
    plans = [plan_scene(i, scene, clips[scene["clip"]], levels[scene["clip"]], options, folder / "pictures") for i, scene in enumerate(scenes)]
    done = 0

    def one(index: int) -> Path:
        nonlocal done
        check()
        output = render_scene(plans[index], clips[scenes[index]["clip"]], work, cache)
        with counting:
            done += 1
            progress(done / (len(scenes) + 1))
        return output

    counting = threading.Lock()
    try:
        # Two scenes with the same plan would write the same files, so each plan is rendered once.
        unique = list({plan["key"]: i for i, plan in enumerate(plans)}.values())
        with ThreadPoolExecutor(2, thread_name_prefix="folder-edit-scene") as pool:
            try:
                list(pool.map(one, unique))
            except BaseException:
                pool.shutdown(wait=True, cancel_futures=True)
                raise
        check()
        (work / "list.txt").write_text("".join(f"file '../cache/{plan['key']}.scene.mov'\n" for plan in plans), encoding="utf-8")
        total = sum(plan["length"] for plan in plans)
        extra, audio = _mix(work, total, music_file(options, folder), sound_events(plans, scenes) if options.get("sounds") else [], options.get("music_volume", 0))
        temp = work / "final.mp4"
        media.ffmpeg("-f", "concat", "-safe", 0, "-i", "list.txt", *extra, "-filter_complex", audio, "-map", "0:v", "-map", "[a]",
                     "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", temp.name, cwd=work)
        info = media.probe(temp)
        if not info:
            raise RuntimeError("rendered file is not playable")
        for attempt in range(6):  # Windows: the old file may still be open in the player
            try:
                temp.replace(folder / "final.mp4")
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.5)
        media.ffmpeg("-ss", min(1.0, info["duration"] / 2), "-i", folder / "final.mp4", "-frames:v", 1, "-vf", "scale=360:-2", folder / "poster.jpg")
        used = {key for plan in plans for key in (plan["key"], plan["base_key"])}
        for path in cache.iterdir():
            if path.name.split(".")[0] not in used:
                path.unlink(missing_ok=True)
        # What the timeline shows: which part of which clip is where, and the effects that were placed.
        job["timeline"] = [{"id": scene["id"], "clip": scene["clip"], "start": scene["start"], "end": scene["end"], "parts": plan["parts"],
                            "sounds": [{"name": name, "at": round(at, 3)} for name, at in sounds]}
                           for scene, plan, sounds in zip(scenes, plans, scene_sounds(plans, scenes), strict=True)]
        return info["duration"]
    finally:
        shutil.rmtree(work, ignore_errors=True)
