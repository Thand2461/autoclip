"""One background worker. Finished stages are kept, so a retry continues where it stopped."""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from backend.core.failure_logging import failure_logger

from . import drive, media, pictures, render, research, script, store
from .errors import Cancelled, EditError, reason

logger = failure_logger(__name__)
_executor = ThreadPoolExecutor(1, thread_name_prefix="folder-edit")
_cancelled: set[str] = set()
_guard = threading.Lock()


def cancel(job_id: str) -> None:
    with _guard:
        _cancelled.add(job_id)


def start(job_id: str, *, rewrite: bool = False, revise: bool = False, note: str = "") -> bool:
    if not store.claim(job_id):
        return False
    with _guard:
        _cancelled.discard(job_id)
    _executor.submit(_run, job_id, rewrite, note, revise)
    return True


def _run(job_id: str, rewrite: bool, note: str, revise: bool = False) -> None:
    def check() -> None:
        with _guard:
            if job_id in _cancelled:
                raise Cancelled

    def stage(name: str):
        store.update(job_id, status="running", stage=name, progress=0)
        last = [0]

        def report(share: float) -> None:
            percent = min(99, int(share * 100))
            if percent > last[0]:
                last[0] = percent
                store.update(job_id, progress=percent)
        return report

    try:
        check()
        folder = store.directory(job_id)
        job = store.get(job_id)
        if job["source"].get("link") and not job["source"].get("done"):
            _download(job, folder, stage("downloading"), check)
        if not store.get(job_id)["clips"]:
            store.update(job_id, clips=_collect(folder, stage("filtering"), check))
        _listen(job_id, folder, stage("listening"), check)
        job = store.get(job_id)
        if revise and job["script"]:
            stage("writing")
            current = job["script"]
            result = {**current, **script.write(job["clips"], job["options"], note, check, current.get("facts") or [], current)}
            check()
            job = store.update(job_id, script=result, feedback=[*(job.get("feedback") or []), note][-20:])
        elif rewrite or not job["script"]:
            facts, problem = [], ""
            if (job["options"].get("sample") or {}).get("facts") and job["options"].get("facts", True) and script.directed(job["options"]):
                stage("researching")
                facts, problem = research.find(script.spoken(job["clips"]), note, check)
                check()
            stage("writing")
            result = {**script.write(job["clips"], job["options"], note, check, facts), "facts_problem": problem}
            check()
            job = store.update(job_id, script=result, feedback=[])
        if any(pictures.wanted(scene) for scene in job["script"]["scenes"]):
            problem = pictures.illustrate(job["script"]["scenes"], folder, stage("illustrating"), check)
            job = store.update(job_id, script={**job["script"], "picture_problem": problem})
        duration = render.render(job, folder, stage("rendering"), check)
        store.update(job_id, status="done", stage="", progress=100, rendered_at=time.time(), duration=duration, timeline=job["timeline"])
    except Cancelled:
        _finish(job_id, "cancelled", None)
    except EditError as exc:
        _finish(job_id, "failed", {"code": exc.code, "detail": exc.detail})
    except Exception as exc:
        logger.log(logging.ERROR, "Folder edit failed: %s", type(exc).__name__, exc_info=True)
        _finish(job_id, "failed", {"code": "unexpected", "detail": str(exc)[-300:]})


def whisper_model() -> str | None:
    """The Whisper model chosen in settings, or else the most accurate one on this computer. None when another engine listens."""
    from backend.services.ai_model_settings import load
    from backend.services.whisper_model_manager import get_model_manager
    settings = load()
    chosen = settings.transcription if settings else None
    if chosen:
        return chosen.model if chosen.provider == "whisper_local" else None
    manager = get_model_manager()
    return next((name for name in ("large-v3", "large-v3-turbo", "medium", "small", "base", "tiny") if manager.get_local_model_path(name)), None)


def _finish(job_id: str, status: str, error: dict | None) -> None:
    try:
        store.update(job_id, status=status, stage="", error=error)
    except store.NotFound:
        pass  # deleted while it was running


def _download(job: dict[str, Any], folder: Path, report, check) -> None:
    files = drive.list_files(job["source"]["link"])
    for i, (file_id, name) in enumerate(files):
        check()
        target = folder / "clips" / f"{i:03d}{Path(name).suffix.lower() if len(Path(name).suffix) <= 5 else ''}"
        if not target.exists():
            drive.download(file_id, target, lambda share, i=i: report((i + share) / len(files)), check)
        store.update(job["id"], names={**store.get(job["id"]).get("names", {}), target.name: name})
    store.update(job["id"], source={**job["source"], "done": True})


def _collect(folder: Path, report, check) -> list[dict[str, Any]]:
    """Every readable clip, with the reason when one is left out."""
    from backend.services.studio import burned_subtitles
    names = store.get(folder.name).get("names", {})
    files = sorted(path for path in (folder / "clips").iterdir() if path.suffix.lower() not in (".srt", ".part"))
    clips, seen = [], {}
    (folder / "work").mkdir(exist_ok=True)
    for i, path in enumerate(files):
        check()
        info = media.probe(path)
        clip = {"id": f"c{i + 1}", "file": path.name, "name": names.get(path.name, path.name), "duration": 0, "skipped": None, "lines": None}
        if not info:
            clip["skipped"] = "not_video"
        elif not info["has_audio"]:
            clip.update(duration=info["duration"], skipped="no_audio")
        else:
            clip.update(duration=info["duration"], width=info["width"], height=info["height"], hdr=info["hdr"])
            # Compare the sound: a second export or re-upload of a clip can differ in a few header bytes.
            wav = folder / "work" / f"{clip['id']}.wav"
            media.extract_wav(path, wav)
            key = media.digest(wav)
            if key in seen:
                clip["skipped"] = "duplicate"
                wav.unlink()
            else:
                seen[key] = True
                clip["burned_captions"] = burned_subtitles.has_burned_subtitles(path, info["duration"])
        clips.append(clip)
        report((i + 1) / len(files))
    if not any(clip["skipped"] is None for clip in clips):
        raise EditError("no_usable_clip")
    return clips


def _listen(job_id: str, folder: Path, report, check) -> None:
    from backend.utils.speech_recognizer import generate_subtitle_for_video
    clips = store.get(job_id)["clips"]
    todo = [clip for clip in clips if clip["skipped"] is None and clip["lines"] is None]
    for i, clip in enumerate(todo):
        check()
        video, wav = folder / "clips" / clip["file"], folder / "work" / f"{clip['id']}.wav"
        srt = video.with_suffix(".srt")
        if not srt.is_file():
            srt = folder / "work" / f"{clip['id']}.srt"
            try:
                srt = Path(generate_subtitle_for_video(wav, output_path=srt, model=whisper_model()))
            except Exception as exc:
                raise EditError("listen_failed", reason(exc)) from exc
        clip["lines"] = media.read_lines(srt, media.loudness(wav), clip["duration"])
        if not clip["lines"]:
            clip["skipped"] = "no_speech"
        store.update(job_id, clips=clips)
        report((i + 1) / len(todo))
