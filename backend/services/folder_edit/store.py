"""One directory per edit: ``<data>/folder-edits/<id>/{job.json, clips/, work/, final.mp4}``."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core.path_utils import get_data_directory

_lock = threading.RLock()
_ID = re.compile(r"^[0-9a-f]{12}$")
ACTIVE = ("queued", "running")


class NotFound(LookupError):
    pass


def root() -> Path:
    path = get_data_directory() / "folder-edits"
    path.mkdir(parents=True, exist_ok=True)
    return path


def directory(job_id: str) -> Path:
    if not _ID.match(job_id or ""):
        raise NotFound(job_id)
    return root() / job_id


def create(name: str, options: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    (directory(job_id) / "clips").mkdir(parents=True)
    job = {
        "id": job_id, "name": name, "created_at": time.time(), "status": "draft", "stage": "", "progress": 0,
        "error": None, "options": options, "source": source, "clips": [], "script": None, "rendered_at": None,
    }
    _write(job)
    return job


def _write(job: dict[str, Any]) -> None:
    path = directory(job["id"]) / "job.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(6):  # Windows: a reader or antivirus can hold the file for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


def get(job_id: str) -> dict[str, Any]:
    with _lock:
        try:
            return json.loads((directory(job_id) / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise NotFound(job_id) from None


def update(job_id: str, **changes: Any) -> dict[str, Any]:
    with _lock:
        job = get(job_id)
        job.update(changes)
        _write(job)
        return job


def claim(job_id: str) -> bool:
    """Queue the job unless it is already queued or running."""
    with _lock:
        if get(job_id)["status"] in ACTIVE:
            return False
        update(job_id, status="queued", stage="queued", progress=0, error=None)
        return True


def list_jobs() -> list[dict[str, Any]]:
    jobs = []
    for path in root().iterdir():
        if _ID.match(path.name):
            try:
                jobs.append(get(path.name))
            except NotFound:
                continue
    return sorted(jobs, key=lambda job: job["created_at"], reverse=True)


def delete(job_id: str) -> None:
    with _lock:
        get(job_id)
        shutil.rmtree(directory(job_id), ignore_errors=True)


def fail_interrupted() -> None:
    """After a restart nothing is running any more; finished stages stay reusable."""
    for job in list_jobs():
        if job["status"] in ACTIVE:
            update(job["id"], status="failed", error={"code": "interrupted", "detail": ""})
