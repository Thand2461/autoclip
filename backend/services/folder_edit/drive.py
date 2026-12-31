"""Read a public Google Drive folder or file link without an API key."""
from __future__ import annotations

import html
import re
from collections.abc import Callable
from pathlib import Path

import requests

from .errors import EditError

_FOLDER = re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/)?folders/|embeddedfolderview\?id=)([\w-]{10,})")
_FILE = re.compile(r"drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:[^#]*&)?id=)([\w-]{10,})")
_ENTRY = re.compile(r'id="entry-([\w-]{10,})".*?<a href="([^"]+)".*?flip-entry-title">([^<]*)<', re.DOTALL)
MAX_FILES = 60


def parse(link: str) -> tuple[str, str]:
    for kind, pattern in (("folder", _FOLDER), ("file", _FILE)):
        match = pattern.search(link or "")
        if match:
            return kind, match.group(1)
    raise EditError("drive_link_invalid")


def list_files(link: str) -> list[tuple[str, str]]:
    """[(file id, name)] of the files directly inside the folder; subfolders are skipped."""
    kind, item = parse(link)
    if kind == "file":
        return [(item, item)]
    try:
        page = requests.get("https://drive.google.com/embeddedfolderview", params={"id": item}, timeout=30)
    except requests.RequestException as exc:
        raise EditError("drive_unreachable") from exc
    if page.status_code != 200:
        raise EditError("drive_not_public")
    files = [(file_id, html.unescape(name)) for file_id, href, name in _ENTRY.findall(page.text) if "/folders/" not in href]
    if not files:
        raise EditError("drive_empty")
    return files[:MAX_FILES]


def download(file_id: str, dest: Path, progress: Callable[[float], None], check: Callable[[], None]) -> None:
    part = dest.with_name(dest.name + ".part")
    try:
        with requests.get(
            "https://drive.usercontent.google.com/download",
            params={"id": file_id, "export": "download", "confirm": "t"}, stream=True, timeout=60,
        ) as response:
            if response.status_code != 200 or "text/html" in response.headers.get("content-type", ""):
                raise EditError("drive_not_public")
            total, done = int(response.headers.get("content-length") or 0), 0
            with part.open("wb") as target:
                for chunk in response.iter_content(1 << 20):
                    check()
                    target.write(chunk)
                    done += len(chunk)
                    if total:
                        progress(done / total)
            if total and done < total:
                raise EditError("drive_unreachable")
        part.replace(dest)
    except requests.RequestException as exc:
        raise EditError("drive_unreachable") from exc
    finally:
        part.unlink(missing_ok=True)
