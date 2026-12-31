"""Folder edit API: clips in, scripted vertical video out."""
from __future__ import annotations

import asyncio
import json
import tempfile
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from backend.services.folder_edit import (
    drive,
    graphics,
    learn,
    media,
    pictures,
    render,
    runner,
    store,
    study,
    writers,
)
from backend.services.folder_edit.errors import EditError

router = APIRouter(prefix="/folder-edits")
MAX_FILES = 60


COLOR = r"^#[0-9A-Fa-f]{6}$"


class LearnedCaptions(BaseModel):
    base: float | None = Field(default=None, gt=0, lt=1)
    letters: float | None = Field(default=None, gt=0, lt=0.5)
    upper: bool
    narrow: bool = False
    words: int = Field(ge=1, le=8)
    color: str = Field(pattern=COLOR)
    accent: str | None = Field(default=None, pattern=COLOR)
    accent_plate: bool = False
    plate: str | None = Field(default=None, pattern=COLOR)


class Theme(BaseModel):
    accent: str = Field(pattern=COLOR)
    strong: str = Field(pattern=COLOR)
    dark: str = Field(pattern=COLOR)
    dark2: str = Field(pattern=COLOR)


class GraphicUse(BaseModel):
    share: float = Field(ge=0, le=1)
    kinds: list[Literal[graphics.KINDS]] = Field(max_length=len(graphics.KINDS))


class Sample(BaseModel):
    """A template: ready-made, or learned from sample videos. An edit keeps its own copy, so it still renders after the template is removed."""
    id: str = Field(pattern=learn.ID.pattern)
    name: str = Field(max_length=120)
    shot: float | None = Field(default=None, ge=0.5, le=600)
    captions: LearnedCaptions | None = None
    builtin: bool = False
    summary: str = Field(default="", max_length=600)
    outline: str = Field(default="", max_length=2000)
    rules: str = Field(default="", max_length=4000)
    layout: Literal["center", "bar"] = "center"
    theme: Theme | None = None
    graphics: GraphicUse | None = None
    transition: Literal["cut", "leak", "white", "black", "dissolve", "slide"] = "cut"
    headline: bool = True
    facts: bool = False


class Options(BaseModel):
    target_seconds: int = Field(default=45, ge=0, le=600)  # 0 keeps everything that is said
    style: Literal["bold", "clean", "box"] = "bold"
    captions: Literal["auto", "on", "off"] = "auto"
    headline: bool = True
    cut_silence: bool = True
    cut_stumbles: bool = True
    pictures: bool = True
    zoom: bool = True
    music: Literal["off", "calm", "bright", "drive", "own"] = "calm"
    music_volume: int = Field(default=0, ge=-12, le=12)  # dB
    sounds: bool = True
    sample: Sample | None = None
    graphics: bool = True
    facts: bool = True

    @field_validator("target_seconds")
    @classmethod
    def _not_too_short(cls, value: int) -> int:
        if 0 < value < 10:
            raise ValueError("too short")
        return value


class Cut(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=300)


class Caption(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str = Field(max_length=300)
    full: str | None = Field(default=None, max_length=300)
    words: list[tuple[float, float]] | None = Field(default=None, max_length=100)
    cuts: list[Cut] | None = Field(default=None, max_length=50)
    marks: list[str] | None = Field(default=None, max_length=5)
    punch: bool = False


class Picture(BaseModel):
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    query: str = Field(default="", max_length=80)
    file: str | None = Field(default=None, pattern=pictures.FILE.pattern)
    kind: str | None = Field(default=None, max_length=10)
    credit: str | None = Field(default=None, max_length=300)
    link: str | None = Field(default=None, max_length=1000)
    tried: bool = False


class GraphicItem(BaseModel):
    label: str = Field(max_length=60)
    value: str = Field(default="", max_length=24)
    icon: str = Field(default="", max_length=60)
    place: str = Field(default="", max_length=80)
    at: float | None = Field(default=None, ge=0)


class Graphic(BaseModel):
    kind: Literal[graphics.KINDS]
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    over: str = Field(default="", max_length=70)
    main: str = Field(default="", max_length=80)
    under: str = Field(default="", max_length=80)
    icon: str = Field(default="", max_length=60)
    light: bool = False
    items: list[GraphicItem] = Field(default=[], max_length=6)
    mark: int = -1
    share: float | None = Field(default=None, gt=0, le=1)
    total: int | None = Field(default=None, ge=5, le=50)
    place: str = Field(default="", max_length=80)
    query: str = Field(default="", max_length=80)
    road: str = Field(default="", max_length=80)
    minute: str = Field(default="", max_length=12)
    source: str = Field(default="", max_length=160)
    source_url: str = Field(default="", max_length=2000)
    fact: str = Field(default="", max_length=10)
    file: str | None = Field(default=None, pattern=pictures.FILE.pattern)
    credit: str | None = Field(default=None, max_length=300)
    link: str | None = Field(default=None, max_length=1000)
    tried: bool = False

    @model_validator(mode="after")
    def _drawable(self):
        """An edit in the page can leave too little to draw. Then the kind that needs less is used."""
        made = graphics.clean(self.model_dump())
        if made is None:
            text = self.main or self.over or self.under or self.road or self.place or (self.items[0].label if self.items else "")
            if not text:
                raise ValueError("graphic has no text")
            made = graphics.clean({"kind": "title", "main": text, "over": self.over if self.main else "", "icon": self.icon, "light": self.light})
        for key, value in made.items():
            setattr(self, key, [GraphicItem(**item) for item in value] if key == "items" else value)
        return self


class Sound(BaseModel):
    name: Literal["whoosh", "pop", "hit"]
    at: float = Field(ge=-1, le=3600)  # seconds after the start of the scene


class Scene(BaseModel):
    id: str = Field(max_length=20)
    clip: str = Field(max_length=10)
    start: float = Field(ge=0)
    end: float
    headline: str = Field(default="", max_length=40)
    captions: list[Caption] = Field(max_length=200)
    picture: Picture | None = None
    graphic: Graphic | None = None
    headline_start: float | None = Field(default=None, ge=0)
    headline_end: float | None = Field(default=None, ge=0)
    sounds: list[Sound] | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def _ordered(self):
        if self.end - self.start < 0.3:
            raise ValueError("scene is too short")
        return self


class Writer(BaseModel):
    writer: Literal["chatgpt", "claude", "gemini", "antigravity"]


class PictureKey(BaseModel):
    key: str = Field(default="", max_length=200)


class PictureChoice(BaseModel):
    id: str = Field(max_length=20)


class RenderRequest(BaseModel):
    scenes: list[Scene] | None = Field(default=None, min_length=1, max_length=100)
    options: Options | None = None


class TemplateRequest(BaseModel):
    sample: Sample
    job: str | None = Field(default=None, pattern=r"^[0-9a-f]{1,40}$")  # take the picture from this edit


class RewriteRequest(BaseModel):
    note: str = Field(default="", max_length=2000)
    revise: bool = False  # change the edit as the note asks, instead of a new one
    scenes: list[Scene] | None = Field(default=None, min_length=1, max_length=100)
    options: Options | None = None


def _get(job_id: str) -> dict:
    try:
        return store.get(job_id)
    except store.NotFound:
        raise HTTPException(404, "folder edit not found") from None


def _idle(job_id: str) -> dict:
    job = _get(job_id)
    if job["status"] in store.ACTIVE:
        raise HTTPException(409, "folder edit is running")
    return job


def _summary(job: dict) -> dict:
    return {key: job.get(key) for key in ("id", "name", "created_at", "status", "stage", "progress", "error", "rendered_at", "duration")}


@router.get("/readiness")
def readiness():
    """Whether the two models this feature needs are set up."""
    from backend.services import sensevoice_runtime, whisper_runtime
    from backend.services.ai_model_settings import load
    settings = load()
    chosen = settings.transcription.provider if settings and settings.transcription else None
    if chosen == "cloud":
        listening = True
    else:
        listening = whisper_runtime.is_installed() or sensevoice_runtime.status().get("status") == "ready"
    model = runner.whisper_model()
    return {"writer": writers.current(), "listening": listening,
            # Small Whisper models get many Vietnamese words wrong, and the script is built from those words.
            "weak_model": model if listening and model in ("tiny", "base", "small") else None, "pictures": pictures.source()}


@router.get("/writers")
def list_writers():
    """The AIs that can write the script, which are set up and which one is in use."""
    return writers.overview()


@router.put("/writer")
def choose_writer(body: Writer):
    try:
        writers.choose(body.writer)
    except EditError as exc:
        raise HTTPException(422, {"code": exc.code}) from None
    return writers.overview()


@router.put("/picture-source")
def picture_source(body: PictureKey):
    """Use Pexels with this key, or the free source when it is empty."""
    try:
        pictures.save_key(body.key.strip())
    except EditError as exc:
        raise HTTPException(422, {"code": exc.code}) from None
    return {"pictures": pictures.source()}


@router.get("/picture-search")
def picture_search(q: str = Query(min_length=1, max_length=80)):
    try:
        return pictures.search(q)
    except EditError as exc:
        raise HTTPException(502, {"code": exc.code}) from None


@router.get("/sounds/{name}")
def built_in_music(name: Literal["calm", "bright", "drive"]):
    return FileResponse(render.SOUNDS / f"music-{name}.ogg", media_type="audio/ogg")


@router.get("/samples")
def list_samples():
    return learn.samples()


@router.post("/samples")
async def add_sample(file: list[UploadFile] = File(), name: str = Form(default="", max_length=120)):
    """Learn a template from one or several videos that share a style."""
    if len(file) > study.MOST:
        raise HTTPException(422, {"code": "sample_too_many"})
    with tempfile.TemporaryDirectory(prefix="sample-", dir=store.root(), ignore_cleanup_errors=True) as folder:
        videos = [Path(folder) / f"sample-{n}" for n in range(len(file))]
        for upload, video in zip(file, videos, strict=True):
            await _save(upload, video)
        try:
            return await asyncio.to_thread(learn.add, videos, name.strip() or Path((file[0].filename or "").replace("\\", "/")).stem)
        except EditError as exc:
            raise HTTPException(422, {"code": exc.code}) from None


@router.post("/samples/save")
def save_sample(body: TemplateRequest):
    """Keep a changed template. A ready-made one stays as it is, and the change becomes a template of its own."""
    sample = body.sample.model_dump()
    if not sample["name"].strip():
        raise HTTPException(422, "template needs a name")
    poster = _file(body.job, "poster.jpg", "image/jpeg").path if body.job else None
    return learn.save(sample, Path(poster) if poster else None)


@router.delete("/samples/{sample_id}")
def remove_sample(sample_id: str):
    learn.remove(sample_id)
    return {"ok": True}


@router.get("/samples/{sample_id}/picture")
def sample_picture(sample_id: str):
    path = learn.picture(sample_id)
    if not path:
        raise HTTPException(404, "file not found")
    return FileResponse(path, media_type="image/jpeg")


@router.get("")
def list_edits():
    return [_summary(job) for job in store.list_jobs()]


async def _save(upload: UploadFile, target: Path) -> None:
    with target.open("wb") as output:
        while chunk := await upload.read(1 << 20):
            await asyncio.to_thread(output.write, chunk)


@router.post("")
async def create_edit(
    files: list[UploadFile] = File(default=[]),
    music: UploadFile | None = File(default=None),
    link: str = Form(default=""),
    name: str = Form(default="", max_length=120),
    note: str = Form(default="", max_length=1000),
    options: str = Form(default="{}"),
):
    try:
        parsed = Options.model_validate(json.loads(options))
    except (ValueError, ValidationError):
        raise HTTPException(422, "invalid options") from None
    link = link.strip()
    if link:
        try:
            drive.parse(link)
        except EditError as exc:
            raise HTTPException(422, {"code": exc.code}) from None
    if bool(files) == bool(link) or len(files) > MAX_FILES:
        raise HTTPException(422, {"code": "choose_source"})
    job = store.create(name.strip(), parsed.model_dump(), {"link": link} if link else {})
    folder, names, stems = store.directory(job["id"]), {}, {}
    try:
        uploads = sorted(files, key=lambda item: item.filename or "")
        for upload in uploads:
            original = Path((upload.filename or "clip").replace("\\", "/"))
            if original.name.startswith("."):
                continue
            stem = stems.setdefault(str(original.with_suffix("")), f"{len(stems):03d}")
            suffix = original.suffix.lower()
            stored = stem + (suffix if suffix[1:].isalnum() and len(suffix) <= 6 else "")
            await _save(upload, folder / "clips" / stored)
            names[stored] = original.name
        if music is not None and music.filename:
            await _save(music, folder / "music")
            parsed.music = "own"
    except BaseException:
        store.delete(job["id"])
        raise
    store.update(job["id"], names=names, note=note, options=parsed.model_dump())
    runner.start(job["id"], note=note)
    return store.get(job["id"])


@router.get("/{job_id}")
def get_edit(job_id: str):
    return _get(job_id)


def _edited(job: dict, scenes: list[Scene]) -> dict:
    """The script with the scenes as they were changed in the page."""
    if not job["script"]:
        raise HTTPException(409, "no script yet")
    clips = {clip["id"]: clip for clip in job["clips"] if not clip["skipped"]}
    for scene in scenes:
        if scene.clip not in clips or scene.end > clips[scene.clip]["duration"] + 0.1:
            raise HTTPException(422, {"code": "script_invalid"})
    return {**job["script"], "scenes": [scene.model_dump() for scene in scenes]}


@router.post("/{job_id}/render")
def render_edit(job_id: str, body: RenderRequest):
    """Render again with the edited script. Without a script it resumes the unfinished stages."""
    job = _idle(job_id)
    changes: dict = {}
    if body.options:
        changes["options"] = body.options.model_dump()
    if body.scenes is not None:
        changes["script"] = _edited(job, body.scenes)
    if changes:
        store.update(job_id, **changes)
    if not runner.start(job_id, note=job.get("note", "")):
        raise HTTPException(409, "folder edit is running")
    return store.get(job_id)


@router.post("/{job_id}/rewrite")
def rewrite_edit(job_id: str, body: RewriteRequest):
    """Ask the model for a new edit, or for the changes in the note, then render it."""
    job = _idle(job_id)
    changes: dict = {"options": body.options.model_dump()} if body.options else {}
    if body.revise:
        if not body.note.strip():
            raise HTTPException(422, "nothing to change")
        changes["script"] = _edited(job, body.scenes or [Scene(**scene) for scene in (job["script"] or {}).get("scenes", [])])
    else:
        changes["note"] = body.note
    store.update(job_id, **changes)
    if not runner.start(job_id, rewrite=not body.revise, revise=body.revise, note=body.note):
        raise HTTPException(409, "folder edit is running")
    return store.get(job_id)


@router.post("/{job_id}/cancel")
def cancel_edit(job_id: str):
    if _get(job_id)["status"] in store.ACTIVE:
        runner.cancel(job_id)
    return {"ok": True}


@router.delete("/{job_id}")
def delete_edit(job_id: str):
    _idle(job_id)
    store.delete(job_id)
    return {"ok": True}


def _file(job_id: str, name: str, media_type: str, download: str | None = None):
    _get(job_id)
    path = store.directory(job_id) / name
    if not path.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(path, media_type=media_type, filename=download, headers={"Cache-Control": "no-cache"})


@router.get("/{job_id}/video")
def video(job_id: str, download: bool = False):
    return _file(job_id, "final.mp4", "video/mp4", f"video-{job_id}.mp4" if download else None)


@router.get("/{job_id}/frames/{clip_id}/{tenths}")
def clip_frame(job_id: str, clip_id: str, tenths: int = PathParam(ge=0, le=1_000_000)):
    """A small picture of a source clip, for the timeline. Kept after the first request."""
    clip = next((clip for clip in _get(job_id)["clips"] if clip["id"] == clip_id and clip.get("duration")), None)
    if not clip:
        raise HTTPException(404, "file not found")
    folder = store.directory(job_id)
    (folder / "frames").mkdir(exist_ok=True)
    path = folder / "frames" / f"{clip_id}-{tenths}.jpg"
    if not path.is_file():
        try:
            media.frame(folder / "clips" / clip["file"], min(tenths / 10, max(0, clip["duration"] - 0.2)), path)
        except RuntimeError:
            raise HTTPException(404, "file not found") from None
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@router.get("/{job_id}/poster")
def poster(job_id: str):
    return _file(job_id, "poster.jpg", "image/jpeg")


@router.post("/{job_id}/pictures")
def choose_picture(job_id: str, body: PictureChoice):
    """Download a search result into this edit. The caller puts it into a scene and renders."""
    _idle(job_id)
    try:
        return pictures.fetch(body.id, store.directory(job_id))
    except EditError as exc:
        raise HTTPException(422, {"code": exc.code}) from None


@router.post("/{job_id}/pictures/upload")
async def upload_picture(job_id: str, file: UploadFile = File()):
    _idle(job_id)
    folder = store.directory(job_id)
    (folder / "work").mkdir(exist_ok=True)
    raw = folder / "work" / f"picture-{uuid.uuid4().hex[:12]}"
    try:
        await _save(file, raw)
        return {**await asyncio.to_thread(pictures.add, raw, folder, whole=True), "credit": None, "link": None}
    except EditError as exc:
        raise HTTPException(422, {"code": exc.code}) from None
    finally:
        raw.unlink(missing_ok=True)


@router.post("/{job_id}/music")
async def upload_music(job_id: str, file: UploadFile = File()):
    """Own background music. It is used when the ``music`` option is ``own``."""
    _idle(job_id)
    folder = store.directory(job_id)
    temp = folder / f"music-{uuid.uuid4().hex[:8]}.part"
    try:
        await _save(file, temp)
        if not await asyncio.to_thread(media.has_sound, temp):
            raise HTTPException(422, {"code": "music_unusable"})
        temp.replace(folder / "music")
    finally:
        temp.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/{job_id}/pictures/{name}")
def picture_thumb(job_id: str, name: str):
    if not pictures.FILE.match(name):
        raise HTTPException(404, "file not found")
    return _file(job_id, f"pictures/{name.split('.')[0]}.thumb.jpg", "image/jpeg")
