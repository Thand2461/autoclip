"""Which AI writes the script: ChatGPT, Claude or Gemini from the app's model settings, or Antigravity on this computer."""
from __future__ import annotations

import base64
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import requests

from backend.core.path_utils import get_data_directory

from . import antigravity
from .errors import EditError

# In order of preference: a ChatGPT plan before an API key that is billed separately.
PROVIDERS = {"chatgpt": ("chatgpt_subscription", "openai"), "claude": ("anthropic",), "gemini": ("gemini",)}


def _choice():
    return get_data_directory() / "script-writer.json"


def uses_antigravity() -> bool:
    try:
        return json.loads(_choice().read_text(encoding="utf-8")).get("writer") == "antigravity"
    except (OSError, ValueError, AttributeError):
        return False


def _has_access(connection: Any) -> bool:
    if connection.provider != "chatgpt_subscription":
        return bool(connection.api_key)
    from backend.services import chatgpt_siwc
    return bool(chatgpt_siwc.get_status(connection.id).get("connected"))


def _connection(settings: Any, writer: str) -> Any:
    from backend.services.ai_model_settings import endpoint_provider_ready
    current = settings.analysis.connection_id if settings.analysis else None
    ready = [c for c in settings.connections if c.provider in PROVIDERS[writer] and c.validation_status != "failed"
             and endpoint_provider_ready(c) and _has_access(c)]
    ready.sort(key=lambda c: (c.id != current, PROVIDERS[writer].index(c.provider)))
    return ready[0] if ready else None


def current() -> str | None:
    """Name to show for the AI that writes the script, or None when none is set up."""
    if uses_antigravity():
        return "Antigravity"
    from backend.core.llm_manager import get_llm_manager
    manager = get_llm_manager()
    manager._reload_if_settings_changed()
    if not manager.current_provider:
        return None
    info = manager.get_current_provider_info() or {}
    return str(info.get("model") or info.get("display_name") or "AI")


def ask(prompt: str, text: str, check: Callable[[], None] = lambda: None) -> str:
    """One answer from the chosen AI."""
    if uses_antigravity():
        return antigravity.ask(f"{prompt}\n{text}", check)
    from backend.core.llm_manager import get_llm_manager
    return get_llm_manager().call_with_retry(prompt, text)


def search_web(prompt: str, text: str, check: Callable[[], None] = lambda: None) -> tuple[str, list[str]] | None:
    """(answer, addresses of the pages that were found) from an AI that can search. None when the chosen one has no search the app may use."""
    from backend.services import ai_model_settings, chatgpt_siwc
    settings = ai_model_settings.load()
    if uses_antigravity() or not settings or not settings.analysis:
        return None
    connection = ai_model_settings.connection_for(settings, settings.analysis)
    endpoint = ai_model_settings.chat_endpoint(connection, settings.analysis.model)
    base, model, question = endpoint["base_url"], endpoint["model"], f"{prompt}\n{text}"
    from backend.core import anthropic_transport
    check()
    if anthropic_transport.is_official_anthropic(connection.provider, base):
        return _claude_search(base, endpoint["api_key"], model, question, check)
    if connection.provider == "chatgpt_subscription":
        return _openai_search(base, chatgpt_siwc.ensure_access_token(connection.id, force_refresh=False), model, question, check)
    if connection.provider == "openai" and urlsplit(base).hostname == "api.openai.com":
        return _openai_search(base, endpoint["api_key"], model, question, check)
    return None


def _claude_search(base: str, key: str, model: str, question: str, check: Callable[[], None]) -> tuple[str, list[str]]:
    from backend.core import anthropic_transport
    url, headers, body = anthropic_transport.request(base, key, {"model": model, "messages": [{"role": "user", "content": question}], "max_tokens": 16000})
    body["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 10}]
    found, text = [], ""
    for _ in range(4):  # a long search pauses, and goes on when its own answer is sent back
        check()
        response = requests.post(url, headers=headers, json=body, timeout=(15, 600), auth=anthropic_transport.native_auth)
        response.raise_for_status()
        data = response.json()
        for block in data.get("content") or []:
            if block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
                found += [item["url"] for item in block["content"] if item.get("url")]
            elif block.get("type") == "text":
                text += block.get("text") or ""
        if data.get("stop_reason") != "pause_turn":
            break
        body["messages"] = [*body["messages"], {"role": "assistant", "content": data["content"]}]
    return text, found


def _openai_search(base: str, token: str, model: str, question: str, check: Callable[[], None]) -> tuple[str, list[str]]:
    body = {"model": model, "input": [{"role": "user", "content": question}], "tools": [{"type": "web_search"}], "include": ["web_search_call.action.sources"],
            "store": False, "stream": True}
    found, text, done = [], "", False
    with requests.post(f"{base.rstrip('/')}/responses", headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}, json=body,
                       timeout=(15, 600), stream=True, allow_redirects=False) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            check()
            if not line.startswith(b"data:") or line[5:].strip() in (b"", b"[DONE]"):
                continue
            event = json.loads(line[5:])
            if event.get("type") == "response.output_item.done":
                item = event.get("item") or {}
                action = item.get("action") or {}
                found += [source["url"] for source in action.get("sources") or [] if source.get("url")] + [action["url"]] * bool(action.get("url"))
                for part in item.get("content") or []:
                    text += part.get("text") or ""
                    found += [note["url"] for note in part.get("annotations") or [] if note.get("url")]
            done = done or event.get("type") == "response.completed"
    if not done:
        raise RuntimeError("the search was not finished")
    return text, [url.split("?utm_source=openai")[0].split("&utm_source=openai")[0] for url in found]


def look(prompt: str, pictures: list[bytes], check: Callable[[], None] = lambda: None) -> Any:
    """The JSON answer of the chosen AI to a question about JPEG pictures."""
    if uses_antigravity():
        return parse(antigravity.ask(prompt, check, pictures))
    from backend.services.studio import vision_settings
    from backend.services.studio.intelligence import vision_call
    check()
    content = [{"type": "text", "text": prompt}, *({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(picture).decode()}"}} for picture in pictures)]
    return vision_call(content, {**vision_settings.effective(), "max_tokens": 12000}, allow_frame_stepdown=False)


def parse(reply: str) -> Any:
    from backend.utils.llm_client import LLMClient
    return LLMClient().parse_json_response(reply)


def overview() -> dict[str, Any]:
    from backend.services import ai_model_settings
    settings = ai_model_settings.for_editing()
    name = current()
    active = "antigravity" if uses_antigravity() else None
    if name and not active and settings.analysis:
        provider = next((c.provider for c in settings.connections if c.id == settings.analysis.connection_id), None)
        active = next((writer for writer, providers in PROVIDERS.items() if provider in providers), None)
    rows = [{"id": writer, "state": "ready" if _connection(settings, writer) else "missing"} for writer in PROVIDERS]
    return {"active": active, "name": name, "writers": [*rows, {"id": "antigravity", "state": antigravity.state()}]}


def _model(connection: Any) -> str:
    from backend.core.model_catalog import is_image_model
    from backend.core.provider_presets import get_provider
    preset = get_provider(connection.provider)
    allowed = connection.enabled_model_ids
    wanted = preset.default_model if preset else ""
    if allowed and wanted not in allowed:
        wanted = next((model for model in allowed if not is_image_model(model)), wanted)
    return wanted


def choose(writer: str) -> None:
    from backend.services import ai_model_settings
    if writer == "antigravity":
        state = antigravity.state()
        if state != "ready":
            raise EditError(f"antigravity_{state}")
        _choice().write_text(json.dumps({"writer": writer}), encoding="utf-8")
        return
    settings = ai_model_settings.for_editing()
    connection = _connection(settings, writer)
    if connection is None:
        raise EditError("writer_not_connected")
    if not settings.analysis or settings.analysis.connection_id != connection.id:
        changes: dict[str, Any] = {"analysis": ai_model_settings.Assignment(connection_id=connection.id, model=_model(connection), model_source="preset")}
        if settings.cover and settings.cover_follows_analysis:
            # Covers follow the main AI. A ChatGPT plan makes no pictures, so they fall back to the local design.
            changes["cover"] = None
            changes["cover_enabled"] = False
        ai_model_settings.save(settings.model_copy(update=changes), edited_fields=set(changes))
    _choice().unlink(missing_ok=True)
