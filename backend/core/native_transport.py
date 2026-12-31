"""Which official endpoints speak their own protocol instead of OpenAI chat completions."""
from __future__ import annotations

from types import ModuleType

from backend.core import anthropic_transport, gemini_transport


def native_transport(provider: str, base_url: str) -> ModuleType | None:
    if gemini_transport.is_official_gemini(provider, base_url):
        return gemini_transport
    if anthropic_transport.is_official_anthropic(provider, base_url):
        return anthropic_transport
    return None
