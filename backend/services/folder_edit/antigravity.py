"""Ask Google Antigravity to write the script, through its own command line tool.

Google allows other programs to run the unmodified ``agy`` tool in headless mode under the signed-in person's plan. It
does not allow taking the sign-in out of the tool or using it as a general model service, so this module never reads
Antigravity's credentials and only the script writer uses it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from .errors import EditError

TIMEOUT = 600
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find() -> str | None:
    """The installer's folder is only on PATH for programs started after it ran, so look there too."""
    found = shutil.which("agy")
    if found:
        return found
    places = [Path.home() / ".local/bin/agy"]
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        places.insert(0, Path(os.environ["LOCALAPPDATA"]) / "agy/bin/agy.exe")
    return next((str(place) for place in places if place.is_file()), None)


def state() -> str:
    """``missing``, ``signed_out`` or ``ready``."""
    tool = find()
    if not tool:
        return "missing"
    try:
        result = subprocess.run([tool, "login", "--status"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20, creationflags=_FLAGS)
    except (OSError, subprocess.TimeoutExpired):
        return "signed_out"
    return "ready" if result.returncode == 0 else "signed_out"


def _answer(output: str) -> str:
    result = None
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
    if result is None:
        raise EditError("antigravity_failed")
    if result.get("status") != "SUCCESS" or not str(result.get("response") or "").strip():
        error = result.get("error")
        detail = error.get("message") if isinstance(error, dict) else error
        raise EditError("antigravity_failed", str(detail or "")[:300])
    return str(result["response"])


def ask(text: str, check: Callable[[], None] = lambda: None, pictures: list[bytes] | None = None) -> str:
    """One question, one answer. It runs in an empty folder, or one with only the pictures the question is about."""
    tool = find()
    if not tool:
        raise EditError("antigravity_missing")
    # The transcript goes through stdin: a Windows command line holds only 32,000 characters.
    names = [f"sheet-{n}.jpg" for n in range(1, len(pictures or []) + 1)]
    if names:  # its input takes only text, but it may open files of the folder it works in
        text = f"{text}\nCác ảnh nằm trong thư mục đang làm việc: {', '.join(names)}. Hãy mở và xem từng ảnh trước khi trả lời. Không tạo hay sửa tệp nào."
    message = json.dumps({"event": "user", "message": {"content": text}}) + "\n"
    command = [tool, "--input-format", "stream-json", "--output-format", "stream-json", "--print-timeout", f"{TIMEOUT}s"]
    with tempfile.TemporaryDirectory(prefix="script-", ignore_cleanup_errors=True) as folder:
        for name, picture in zip(names, pictures or [], strict=True):
            (Path(folder) / name).write_bytes(picture)
        try:
            process = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding="utf-8", errors="replace", creationflags=_FLAGS)
        except OSError as exc:
            raise EditError("antigravity_failed", type(exc).__name__) from exc
        deadline = time.monotonic() + TIMEOUT + 30
        try:
            while True:
                try:
                    output, problem = process.communicate(message, timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    check()
                    if time.monotonic() > deadline:
                        raise EditError("antigravity_failed", "timeout") from None
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    if process.returncode and "authentication" in problem.lower():
        raise EditError("antigravity_signed_out")
    if process.returncode and '"result"' not in output:
        raise EditError("antigravity_failed", problem.strip()[-300:])
    return _answer(output)
