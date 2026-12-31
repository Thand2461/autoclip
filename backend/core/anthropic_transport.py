"""Native Claude (Anthropic Messages API) request and completion envelopes, shared by text and vision callers.

Same shape as ``gemini_transport``: callers keep one OpenAI-style payload and result, only the wire format differs.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

HOST = 'api.anthropic.com'
VERSION = '2023-06-01'
MAX_TOKENS = 32000
# Current models think before they answer and that counts as output, so a tiny cap returns no text at all.
MIN_TOKENS = 2048
SHORT_ANSWER = 8000
_MODEL = re.compile(r'claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?=$|-)')


def is_official_anthropic(provider: str, base_url: str) -> bool:
    return provider == 'anthropic' and urlsplit(base_url).hostname == HOST


def native_headers(api_key: str) -> dict:
    return {'x-api-key': api_key, 'anthropic-version': VERSION, 'Content-Type': 'application/json'}


def native_auth(prepared_request):
    """Prevent requests sessions or netrc from adding a second credential."""
    prepared_request.headers.pop('Authorization', None)
    return prepared_request


def takes_effort(model: str) -> bool:
    """Claude 4.6 and later accept ``output_config.effort``; older ones answer 400."""
    match = _MODEL.search((model or '').lower())
    return bool(match) and (int(match.group(2)), int(match.group(3) or 0)) >= (4, 6)


def _content(content: Any) -> list[dict]:
    if isinstance(content, str):
        return [{'type': 'text', 'text': content}] if content else []
    if not isinstance(content, list):
        raise ValueError('Unsupported Claude message content')
    blocks = []
    for part in content:
        if part.get('type') == 'text':
            blocks.append({'type': 'text', 'text': part['text']})
        elif part.get('type') == 'image_url':
            header, separator, data = part['image_url']['url'].partition(',')
            if not separator or not data or not header.startswith('data:image/') or not header.endswith(';base64'):
                raise ValueError('Claude images must be base64 image data URLs; remote URLs are not fetched')
            blocks.append({'type': 'image', 'source': {'type': 'base64', 'media_type': header[5:-7], 'data': data}})
        else:
            raise ValueError('Unsupported Claude message part')
    return blocks


def request(base_url: str, api_key: str, payload: dict) -> tuple[str, dict, dict]:
    """Sampling and JSON-mode options are left out: current Claude models reject the first and have no plain JSON mode."""
    messages, system = [], []
    for message in payload['messages']:
        blocks = _content(message.get('content', ''))
        if message['role'] == 'system':
            system.extend(blocks)
        elif message['role'] in ('user', 'assistant'):
            if blocks:
                messages.append({'role': message['role'], 'content': blocks})
        else:
            raise ValueError('Unsupported Claude message role')
    if not messages:
        raise ValueError('Claude requires nonempty message content')
    asked = payload.get('max_completion_tokens') or payload.get('max_tokens')
    body: dict = {'model': payload['model'], 'max_tokens': max(int(asked), MIN_TOKENS) if asked else MAX_TOKENS, 'messages': messages}
    if system:
        body['system'] = system
    if asked and int(asked) < SHORT_ANSWER and takes_effort(payload['model']):
        body['output_config'] = {'effort': 'low'}
    root = base_url.rstrip('/').removesuffix('/v1')
    return f'{root}/v1/messages', native_headers(api_key), body


def collect(lines: Iterable[Any]) -> dict:
    """Rebuild the plain response from server-sent events."""
    from backend.core.failure_attribution import ProviderTransportError

    text, usage, reason = [], {}, None
    for line in lines:
        line = line.decode('utf-8') if isinstance(line, bytes) else line
        if not line.startswith('data:'):
            continue
        event = json.loads(line[5:])
        kind = event.get('type')
        if kind == 'error':
            error = event.get('error') or {}
            failure = ProviderTransportError('HTTPStatus', http_status=529 if error.get('type') == 'overloaded_error' else 500)
            failure.body = {'error': error}
            raise failure
        if kind == 'message_start':
            usage.update((event.get('message') or {}).get('usage') or {})
        elif kind == 'content_block_delta' and (event.get('delta') or {}).get('type') == 'text_delta':
            text.append(event['delta'].get('text') or '')
        elif kind == 'message_delta':
            reason = (event.get('delta') or {}).get('stop_reason') or reason
            usage.update(event.get('usage') or {})
    if reason is None:
        failure = ProviderTransportError('ConnectionError')
        failure.body = 'connection error'
        raise failure
    return {'content': [{'type': 'text', 'text': ''.join(text)}], 'stop_reason': reason, 'usage': usage}


def completion(data: dict) -> dict:
    from backend.core.failure_attribution import ModelResponseInvalid
    if not isinstance(data, dict) or not isinstance(data.get('content'), list):
        raise ModelResponseInvalid('Claude returned an invalid response')
    reason = data.get('stop_reason')
    if reason == 'refusal':
        raise ModelResponseInvalid('Claude declined the request (refusal)')
    text = ''.join(block.get('text') or '' for block in data['content'] if block.get('type') == 'text')
    if not text and reason != 'max_tokens':
        raise ModelResponseInvalid('Claude returned empty text')
    usage = data.get('usage') or {}
    sent = sum(usage.get(key) or 0 for key in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens'))
    received = usage.get('output_tokens') or 0
    return {'choices': [{'message': {'content': text}, 'finish_reason': 'length' if reason == 'max_tokens' else 'stop'}],
            'usage': {'prompt_tokens': sent, 'completion_tokens': received, 'total_tokens': sent + received}}
