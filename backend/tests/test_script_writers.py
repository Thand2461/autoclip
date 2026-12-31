"""Choosing the AI that writes the script, and asking Antigravity through its own tool."""
import os
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1.folder_edit import router
from backend.services import ai_model_settings as ai
from backend.services.folder_edit import antigravity, script, writers
from backend.services.folder_edit.errors import Cancelled, EditError

AGY = '''
import json, os, sys, time
sys.stdout.reconfigure(encoding="utf-8"); sys.stdin.reconfigure(encoding="utf-8")
if sys.argv[1:] == ["login", "--status"]:
    sys.exit(int(os.environ.get("AGY_SIGNED_OUT", "0")))
if os.environ.get("AGY_SIGNED_OUT"):
    # What agy 1.6.7 does: the reason on stderr, and a result event as well.
    print(json.dumps({"event": "result", "result": {"status": "ERROR", "response": "", "error": "authentication failed or timed out"}}))
    sys.exit("Error: authentication required. Run 'agy login' or 'agy' to log in, then retry.")
time.sleep(float(os.environ.get("AGY_SLEEP", "0")))
assert "--output-format" in sys.argv and not os.listdir(".")
sent = json.loads(sys.stdin.readline())
print(json.dumps({"event": "init", "init": {"cwd": os.getcwd()}}))
if os.environ.get("AGY_ERROR"):
    print(json.dumps({"event": "result", "result": {"status": "ERROR", "response": "", "error": os.environ["AGY_ERROR"]}}))
    sys.exit(1)
assert "c1:1" in sent["message"]["content"]
answer = "```json\\n" + json.dumps({"title": "Giá", "scenes": [{"lines": ["c1:2", "c1:3"], "headline": "Rẻ"}]}, ensure_ascii=False) + "\\n```"
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": answer}}))
'''


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    monkeypatch.setattr("backend.core.llm_manager._llm_manager", None)
    monkeypatch.setattr(antigravity, "find", lambda: None)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def agy(client, tmp_path, monkeypatch):
    source = tmp_path / "agy.py"
    source.write_text(AGY, encoding="utf-8")
    tool = tmp_path / ("agy.cmd" if os.name == "nt" else "agy")
    tool.write_text(f'@"{sys.executable}" "{source}" %*\n' if os.name == "nt" else f'#!/bin/sh\nexec "{sys.executable}" "{source}" "$@"\n')
    tool.chmod(0o755)
    monkeypatch.setattr(antigravity, "find", lambda: str(tool))


def _connect(*connections, analysis=None):
    ai.save(ai.ModelSettings(connections=[ai.Connection(name=c["id"], validation_status="ok", **c) for c in connections],
                             analysis=ai.Assignment(connection_id=analysis or connections[0]["id"], model="gpt-6-luna")))


CLIPS = [{"id": "c1", "duration": 30.0, "lines": [{"start": i * 10.0, "end": i * 10 + 10.0, "text": f"câu {i}"} for i in range(3)]}]


def test_switching_between_connected_ais(client):
    empty = client.get("/folder-edits/writers").json()
    assert [w["id"] for w in empty["writers"]] == ["chatgpt", "claude", "gemini", "antigravity"]
    assert empty["active"] is None and {w["state"] for w in empty["writers"]} == {"missing"}

    _connect({"id": "a", "provider": "openai", "api_key": "sk-a"}, {"id": "b", "provider": "anthropic", "api_key": "sk-ant-b"})
    assert client.get("/folder-edits/writers").json()["active"] == "chatgpt"
    changed = client.put("/folder-edits/writer", json={"writer": "claude"}).json()
    assert changed["active"] == "claude"
    saved = ai.load()
    assert (saved.analysis.connection_id, saved.analysis.model) == ("b", "claude-opus-5-6")
    assert [c.api_key for c in saved.connections] == ["sk-a", "sk-ant-b"]
    refused = client.put("/folder-edits/writer", json={"writer": "gemini"})
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "writer_not_connected"
    assert client.put("/folder-edits/writer", json={"writer": "deepseek"}).status_code == 422


def test_choosing_the_ai_in_use_keeps_the_chosen_model(client):
    _connect({"id": "a", "provider": "openai", "api_key": "sk-a"})
    ai.save(ai.load().model_copy(update={"analysis": ai.Assignment(connection_id="a", model="gpt-6.1-sol", model_source="user")}))
    client.put("/folder-edits/writer", json={"writer": "chatgpt"})
    assert ai.load().analysis.model == "gpt-6.1-sol"


def test_antigravity_writes_the_script_without_any_model_settings(client, agy):
    chosen = client.put("/folder-edits/writer", json={"writer": "antigravity"}).json()
    assert (chosen["active"], chosen["name"]) == ("antigravity", "Antigravity")
    assert client.get("/folder-edits/readiness").json()["writer"] == "Antigravity"
    written = script.write(CLIPS, {"target_seconds": 20})
    assert (written["title"], written["model"], written["scenes"][0]["headline"]) == ("Giá", "Antigravity", "Rẻ")


def test_choosing_another_ai_stops_using_antigravity(client, agy):
    _connect({"id": "a", "provider": "openai", "api_key": "sk-a"})
    client.put("/folder-edits/writer", json={"writer": "antigravity"})
    assert client.put("/folder-edits/writer", json={"writer": "chatgpt"}).json()["active"] == "chatgpt"
    assert not writers.uses_antigravity()


def test_antigravity_problems_are_explained(client, agy, monkeypatch):
    monkeypatch.setenv("AGY_ERROR", "quota used up")
    with pytest.raises(EditError) as failed:
        antigravity.ask("x")
    assert (failed.value.code, failed.value.detail) == ("antigravity_failed", "quota used up")
    monkeypatch.setenv("AGY_SIGNED_OUT", "1")
    assert client.put("/folder-edits/writer", json={"writer": "antigravity"}).json()["detail"]["code"] == "antigravity_signed_out"
    with pytest.raises(EditError, match="antigravity_signed_out"):
        antigravity.ask("x")
    monkeypatch.setattr(antigravity, "find", lambda: None)
    assert client.put("/folder-edits/writer", json={"writer": "antigravity"}).json()["detail"]["code"] == "antigravity_missing"


def test_stop_ends_antigravity(client, agy, monkeypatch):
    monkeypatch.setenv("AGY_SLEEP", "30")

    def stop():
        raise Cancelled
    started = time.monotonic()
    with pytest.raises(Cancelled):
        antigravity.ask("c1:1", stop)
    assert time.monotonic() - started < 15
