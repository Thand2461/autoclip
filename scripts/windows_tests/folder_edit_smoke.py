"""Against a running app: install Whisper the way the settings page does, then let folder edit
listen to the bundled sample. Without a language model it must stop with ``no_model`` afterwards."""
import sys
import time
from pathlib import Path

import requests

BASE = sys.argv[1].rstrip("/") + "/api/v1"
SAMPLE = Path(__file__).resolve().parents[2] / "backend" / "assets" / "example" / "source.mp4"


def poll(what, read, done, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = read()
        if done(value):
            print(what, "->", str(value)[:300], flush=True)
            return value
        time.sleep(3)
    raise SystemExit(f"{what}: timed out, last {str(value)[:600]}")


def get(path):
    response = requests.get(BASE + path, timeout=60)
    response.raise_for_status()
    return response.json()


requests.post(BASE + "/whisper/install", timeout=60).raise_for_status()
state = poll("whisper runtime", lambda: get("/whisper/runtime-status"), lambda s: s["status"] not in ("installing",), 600)
assert state["status"] == "installed", state
requests.post(BASE + "/whisper-models/download", json={"model": "base"}, timeout=60).raise_for_status()
poll("model", lambda: requests.get(BASE + "/whisper-models/base/status", timeout=60).text, lambda s: '"downloading"' not in s, 600)
assert get("/folder-edits/readiness") == {"writer": None, "listening": True, "weak_model": "base", "pictures": "openverse"}
with SAMPLE.open("rb") as sample:
    job = requests.post(BASE + "/folder-edits", files=[("files", ("sample.mp4", sample))], timeout=300).json()
job = poll("job", lambda: get(f"/folder-edits/{job['id']}"), lambda j: j["status"] in ("done", "failed"), 900)
print([line["text"] for line in job["clips"][0]["lines"] or []][:5])
assert job["error"] == {"code": "no_model", "detail": ""}, job["error"]
assert job["clips"][0]["lines"], "nothing was transcribed"
assert all(line["words"] for line in job["clips"][0]["lines"]), "word times are missing"
