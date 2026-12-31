"""Render the script: tight cuts, headline behind the speaker, word-by-word captions, music."""
from __future__ import annotations

import itertools
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import ImageFont

from backend.services import video_encoder
from backend.services.studio import subject_matte
from backend.utils.ffmpeg_utils import get_ffmpeg_path

from . import media, stumbles

W, H, FPS = 1080, 1920, 30
FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
HEADLINE_FONT, CAPTION_FONT = "Anton-Regular.ttf", "Montserrat-ExtraBold.ttf"
MATTE_W, MATTE_H = 270, 480
WORDS_PER_CAPTION = 4

# ASS colours are &HAABBGGRR. libass sizes are line heights, so glyphs look about a fifth smaller.
STYLES: dict[str, dict[str, Any]] = {
    "bold": {"headline": "&H0033D6FF", "caption": "&H00FFFFFF", "active": "&H0033D6FF", "outline": 5, "box": False, "upper": True, "size": 92},
    "clean": {"headline": "&H00FFFFFF", "caption": "&H00FFFFFF", "active": "&H00FFFFFF", "outline": 3, "box": False, "upper": False, "size": 74},
    "box": {"headline": "&H00FFFFFF", "caption": "&H00FFFFFF", "active": "&H0033D6FF", "outline": 16, "box": True, "upper": False, "size": 70},
}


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


def caption_ass(captions: list[dict[str, Any]], parts: list[tuple[float, float]], style: str, window: tuple[float, float] | None = None) -> str:
    """``window`` limits the captions to that part of the scene."""
    look = STYLES[style]
    border = 3 if look["box"] else 1
    header = (f"Style: C,Montserrat ExtraBold,{look['size']},{look['caption']},{look['caption']},&H00151210,&H80000000,0,0,0,0,"
              f"100,100,0,0,{border},{look['outline']},{0 if look['box'] else 2},2,90,90,470,1")
    events = []
    for cue in captions:
        begin, end = remap(parts, cue["start"]), remap(parts, cue["end"])
        words = _plain(cue["text"]).split()
        if not words or end - begin < 0.1:
            continue
        if look["upper"]:
            words = [word.upper() for word in words]
        weights = [len(word) + 1.5 for word in words]
        scale, at, times = (end - begin) / sum(weights), begin, []
        for weight in weights:
            times.append((at, at + weight * scale))
            at += weight * scale
        if len(cue.get("words") or []) == len(words):  # the speech model's own times
            starts = [remap(parts, word[0]) for word in cue["words"]]
            times = list(itertools.pairwise([*starts, max(end, starts[-1])]))
        if window:
            times = [(max(a, window[0]), min(b, window[1])) for a, b in times]
            kept = [i for i, (a, b) in enumerate(times) if b - a > 0.02]
            if not kept:
                continue
            words, times = words[kept[0]:kept[-1] + 1], times[kept[0]:kept[-1] + 1]
        count = max(1, round(len(words) / WORDS_PER_CAPTION))
        edges = [round(i * len(words) / count) for i in range(count + 1)]
        for low, high in itertools.pairwise(edges):
            if look["active"] == look["caption"]:
                events.append(f"Dialogue: 0,{_clock(times[low][0])},{_clock(times[high - 1][1])},C,,0,0,0,,{{\\fad(60,0)}}{' '.join(words[low:high])}")
                continue
            for i in range(low, high):
                text = " ".join(f"{{\\c{look['active']}}}{w}{{\\c{look['caption']}}}" if k == i else w for k, w in enumerate(words[low:high], low))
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


def headline_ass(text: str, style: str, y: int, size: int, duration: float) -> str:
    look = STYLES[style]
    header = (f"Style: H,Anton,{size},{look['headline']},{look['headline']},&H00201A16,&H90000000,0,0,0,0,"
              "100,100,0,0,1,0,5,5,20,20,0,1")
    # \an5 centres on the line box; Anton's glyphs sit slightly above it.
    move = f"{{\\an5\\move({W // 2},{y + 50},{W // 2},{y},0,220)\\fad(160,120)}}"
    return _ass(header, [f"Dialogue: 0,{_clock(0)},{_clock(duration)},H,,0,0,0,,{move}{text}"])


def _matte_frames(matte: Path) -> list[bytes]:
    proc = media.run([get_ffmpeg_path(), "-v", "error", "-i", matte, "-vf", f"fps=2,scale={MATTE_W}:{MATTE_H},format=gray", "-f", "rawvideo", "-"], timeout=120)
    size = MATTE_W * MATTE_H
    return [proc.stdout[i:i + size] for i in range(0, len(proc.stdout) - size + 1, size)][:40]


def _encode(build: Callable[[str], list[Any]], cwd: Path) -> None:
    proc = video_encoder.run_with_fallback(
        lambda name: [get_ffmpeg_path(), "-nostdin", "-v", "error", "-y", *build(name)], lambda cmd: media.run(cmd, cwd=cwd))
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-600:])


def render_scene(index: int, scene: dict[str, Any], clip: dict[str, Any], levels: list[float], options: dict[str, Any], work: Path) -> Path:
    captions = scene["captions"]
    cuts = [cut for caption in captions for cut in caption.get("cuts") or []]
    if cuts and not options.get("cut_stumbles", True):
        captions = [{**c, "text": c.get("full") or c["text"], "words": None} if c.get("cuts") else c for c in captions]
        cuts = []
    duration = clip["duration"]
    start = media.quietest(levels, scene["start"], 0.12)
    end = min(duration, media.quietest(levels, scene["end"], 0.12))
    parts = media.spoken_parts(levels, start, end) if options.get("cut_silence", True) else [(start, end)]
    parts = stumbles.subtract(parts, cuts) or parts
    parts = [(a, a + max(1, round((b - a) * FPS)) / FPS) for a, b in parts]
    length = sum(b - a for a, b in parts)
    origin = max(0.0, start - 1.0)
    zoom = 1.08 if index % 2 and options.get("zoom", True) else 1.0
    zw, zh = round(W * zoom / 2) * 2, round(H * zoom / 2) * 2
    graph, joins = [], ""
    for i, (a, b) in enumerate(parts):
        a, b = a - origin, b - origin
        graph.append(f"[0:v]trim={a:.4f}:{b:.4f},setpts=PTS-STARTPTS,fps={FPS},scale={zw}:{zh}:force_original_aspect_ratio=increase,"
                     f"crop={W}:{H}:(iw-ow)/2:(ih-oh)*0.35,setsar=1[v{i}]")
        graph.append(f"[0:a]atrim={a:.4f}:{b:.4f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                     f"afade=t=in:d=0.012,afade=t=out:st={max(0, b - a - 0.015):.4f}:d=0.015[a{i}]")
        joins += f"[v{i}][a{i}]"
    graph.append(f"{joins}concat=n={len(parts)}:v=1:a=1[v][a]")
    base = work / f"base{index}.mov"
    media.ffmpeg("-ss", f"{origin:.4f}", "-i", clip["path"], "-t", f"{end - origin + 0.5:.4f}", "-filter_complex", ";".join(graph),
                 "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", 14, "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", base)

    style = options["style"]
    show_captions = options["captions"] == "on" or (options["captions"] == "auto" and not clip.get("burned_captions"))
    headline = _plain(scene.get("headline") or "").upper() if options.get("headline", True) else ""
    inputs, graph, last = ["-i", base.name], [], "0:v"
    window = None
    picture = scene.get("picture") if options.get("pictures", True) else None
    path = work.parent / "pictures" / picture["file"] if picture and picture.get("file") else None
    if path and path.is_file():
        window = (remap(parts, picture["start"]), remap(parts, picture["end"]))
        if window[1] - window[0] < 0.5:
            window = None
    if window:
        frames = max(1, round((window[1] - window[0]) * FPS))
        if path.suffix == ".mp4":
            inputs += ["-stream_loop", -1, "-t", f"{frames / FPS:.4f}", "-i", path]
            move = f"fps={FPS}"
        else:
            inputs += ["-loop", 1, "-framerate", FPS, "-t", f"{frames / FPS:.4f}", "-i", path]
            move = f"zoompan=z='1+0.08*on/{frames}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={FPS}"
        shown = f"enable='between(t,{window[0]:.4f},{window[1] - 0.5 / FPS:.4f})'"
        graph.append(f"[1:v]{move},setsar=1,format=yuv420p,setpts=PTS-STARTPTS+{window[0]:.4f}/TB[pic];"
                     f"[0:v][pic]overlay=eof_action=pass:{shown},format=yuv420p[p]")
        last = "p"
    if headline:
        matte = subject_matte.generate_scene_matte(base, start=0, duration=length, picture_filter="[0:v]null[pic]", picture_label="pic", dest=work / f"matte{index}.mp4")
        size, width, height = headline_size(headline)
        y, behind = place_headline(_matte_frames(matte) if matte else [], width, height)
        # libass sizes fonts by ascent + descent, Pillow by the em square.
        ascent, descent = ImageFont.truetype(str(FONTS / HEADLINE_FONT), size).getmetrics()
        (work / f"head{index}.ass").write_text(headline_ass(headline, style, y, ascent + descent, length), encoding="utf-8")
        if behind:
            mask = inputs.count("-i")
            inputs += ["-i", matte.name]
            # The person returns to the front only while no picture covers them.
            visible = f":enable='not(between(t,{window[0]:.4f},{window[1] - 0.5 / FPS:.4f}))'" if window else ""
            graph += [f"[{last}]split[under][person];[{mask}:v]scale={W}:{H},format=gray[mask];[person][mask]alphamerge[front]",
                      f"[under]ass=head{index}.ass:fontsdir=fonts[text];[text][front]overlay=shortest=1{visible},format=yuv420p[h]"]
        else:
            graph.append(f"[{last}]ass=head{index}.ass:fontsdir=fonts[h]")
        last = "h"
    # A picture hides captions that are part of the clip, so it brings its own.
    if show_captions or (window and options["captions"] == "auto"):
        text = caption_ass(captions, parts, style, None if show_captions else window)
        (work / f"cap{index}.ass").write_text(text, encoding="utf-8")
        graph.append(f"[{last}]ass=cap{index}.ass:fontsdir=fonts[c]")
        last = "c"
    if not graph:
        return base
    out = work / f"scene{index}.mov"
    media.ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "0:a", "-t", f"{length:.4f}",
                 "-c:v", "libx264", "-crf", 15, "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "copy", out, cwd=work)
    base.unlink(missing_ok=True)
    return out


def render(job: dict[str, Any], folder: Path, progress: Callable[[float], None], check: Callable[[], None]) -> float:
    clips = {clip["id"]: {**clip, "path": folder / "clips" / clip["file"]} for clip in job["clips"]}
    work = folder / "render"
    shutil.rmtree(work, ignore_errors=True)
    (work / "fonts").mkdir(parents=True)
    for name in (HEADLINE_FONT, CAPTION_FONT):
        shutil.copy(FONTS / name, work / "fonts" / name)
    scenes = job["script"]["scenes"]
    levels = {clip_id: media.loudness(folder / "work" / f"{clip_id}.wav") for clip_id in {scene["clip"] for scene in scenes}}
    done = 0

    def one(index: int) -> Path:
        nonlocal done
        check()
        scene = scenes[index]
        output = render_scene(index, scene, clips[scene["clip"]], levels[scene["clip"]], job["options"], work)
        with counting:
            done += 1
            progress(done / (len(scenes) + 1))
        return output

    counting = threading.Lock()
    try:
        with ThreadPoolExecutor(2, thread_name_prefix="folder-edit-scene") as pool:
            try:
                outputs = list(pool.map(one, range(len(scenes))))
            except BaseException:
                pool.shutdown(wait=True, cancel_futures=True)
                raise
        check()
        (work / "list.txt").write_text("".join(f"file '{path.name}'\n" for path in outputs), encoding="utf-8")
        music = folder / "music" if (folder / "music").is_file() else None
        audio = "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
        extra: list[Any] = []
        if music:
            extra = ["-stream_loop", -1, "-i", music]
            audio = ("[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,asplit[voice][key];[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                     "loudnorm=I=-26:TP=-3,aresample=48000[bed];[bed][key]sidechaincompress=threshold=0.03:ratio=5:attack=30:release=400[low];"
                     "[voice][low]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.9[a]")
        temp = work / "final.mp4"
        _encode(lambda name: ["-f", "concat", "-safe", 0, "-i", "list.txt", *extra, "-filter_complex", audio, "-map", "0:v", "-map", "[a]",
                              *video_encoder.h264_args(W, H, name, fps=FPS), "-c:a", "aac", "-b:a", "192k", "-shortest",
                              "-movflags", "+faststart", temp.name], work)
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
        return info["duration"]
    finally:
        shutil.rmtree(work, ignore_errors=True)
