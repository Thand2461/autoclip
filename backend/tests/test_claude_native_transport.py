"""Claude connections speak the native Messages API on every route the app uses."""
import io
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import httpx
import pytest
import requests

from backend.core import anthropic_transport, image_providers
from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.llm_manager import LLMManager
from backend.core.llm_providers import AnthropicProvider
from backend.services import ai_model_settings as ai
from backend.services import provider_validation as pv
from backend.services.studio import intelligence

BASE = 'https://api.anthropic.com/v1'
KEY = 'sk-ant-test'
MODEL = 'claude-opus-5-6'
TEXT = '{"title":"Mở đầu","color":"red","events":[]}'


def message(text=TEXT, reason='end_turn'):
    return {'type': 'message', 'content': [{'type': 'thinking', 'thinking': ''}, {'type': 'text', 'text': text}],
            'stop_reason': reason, 'usage': {'input_tokens': 7, 'output_tokens': 3}}


def events(body):
    text = body['content'][1]['text']
    rows = [{'type': 'message_start', 'message': {'usage': {'input_tokens': 7, 'output_tokens': 1}}},
            {'type': 'ping'},
            *({'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': part}} for part in (text[:9], text[9:])),
            {'type': 'message_delta', 'delta': {'stop_reason': body['stop_reason']}, 'usage': {'output_tokens': 3}}, {'type': 'message_stop'}]
    return ''.join(f"event: {row['type']}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n" for row in rows).encode()


@pytest.fixture
def wire(monkeypatch):
    calls, state = [], {'status': 200, 'body': message()}

    def reply(url, headers, body):
        calls.append((urlsplit(str(url)), {k.lower(): v for k, v in headers.items()}, body))
        if body.get('stream') and state['status'] == 200:
            return state.get('raw') or events(state['body'])
        return json.dumps(state['body']).encode()

    monkeypatch.setattr(httpx.HTTPTransport, 'handle_request', lambda self, request: httpx.Response(
        state['status'], content=reply(request.url, request.headers, json.loads(request.content))))

    def send(session, request, **kw):
        response = requests.Response()
        response.status_code, response.url, response.request = state['status'], request.url, request
        response.raw = io.BytesIO(reply(request.url, request.headers, json.loads(request.body)))
        return response
    monkeypatch.setattr(requests.Session, 'send', send)
    monkeypatch.setattr(intelligence.urllib.request, 'urlopen', lambda request, **kw: io.BytesIO(
        reply(request.full_url, dict(request.header_items()), json.loads(request.data))))
    return calls, state


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    connection = ai.Connection(id='claude', name='Claude', provider='anthropic', base_url=BASE, api_key=KEY)
    settings = ai.ModelSettings(connections=[connection], analysis=ai.Assignment(
        connection_id='claude', model=MODEL, model_source='user'), analysis_mode='visual')
    monkeypatch.setattr(ai, 'load', lambda: settings)
    monkeypatch.setattr(LLMManager, '_sync_config_if_needed', lambda self: None)
    return settings


@pytest.mark.parametrize('route', ['probe', 'trial', 'text', 'vision', 'ocr'])
def test_every_route_uses_the_messages_api_with_one_key(route, wire, configured, monkeypatch, tmp_path):
    calls, _ = wire
    connection = configured.connections[0]
    if route in ('probe', 'trial'):
        monkeypatch.setattr(pv, '_get_models', lambda *a: ([MODEL], None, SimpleNamespace(recommended={}, truncated=False, message_key='')))
    if route == 'probe':
        assert pv.validate_connection(connection, MODEL).ok
    elif route == 'trial':
        monkeypatch.setattr(pv, 'TRIAL_GAP_SEC', 0)
        result = pv.validate_connection_with_probe(connection, MODEL, probe_kind='trial')
        assert result.ok and result.trial_passed
    elif route == 'text':
        assert LLMManager(tmp_path / 'settings.json').call_with_retry('sample', temperature=0.2) == TEXT
        assert calls[0][2]['stream'] is True and calls[0][2]['max_tokens'] == anthropic_transport.MAX_TOKENS
    elif route == 'vision':
        assert intelligence.vision_call([{'type': 'text', 'text': 'color'}, {
            'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,aW1hZ2U='}}]) == json.loads(TEXT)
        assert calls[0][2]['messages'][0]['content'][1]['source'] == {'type': 'base64', 'media_type': 'image/png', 'data': 'aW1hZ2U='}
    else:
        from backend.services.cover import verify_endpoint
        assert image_providers.read_image_text(**verify_endpoint(SimpleNamespace(ocr_model='', source='connections')), image=b'image') == TEXT
    assert calls
    for url, headers, body in calls:
        assert (url.hostname, url.path, url.query) == ('api.anthropic.com', '/v1/messages', '')
        assert headers['x-api-key'] == KEY and headers['anthropic-version'] and 'authorization' not in headers
        # Current Claude models answer 400 to sampling options and to OpenAI's JSON mode.
        assert set(body) <= {'model', 'messages', 'system', 'max_tokens', 'stream', 'output_config'}
        assert body['max_tokens'] >= anthropic_transport.MIN_TOKENS


def test_wrong_key_is_reported_as_a_key_problem(wire, configured, monkeypatch):
    wire[1].update(status=401, body={'type': 'error', 'error': {'type': 'authentication_error', 'message': 'invalid x-api-key'}})
    monkeypatch.setattr(pv, '_get_models', lambda *a: ([MODEL], None, SimpleNamespace(recommended={}, truncated=False, message_key='')))
    result = pv.validate_connection(configured.connections[0], MODEL)
    assert not result.ok and result.error_type == 'invalid_key'


def test_refusal_and_broken_stream_are_not_taken_for_an_answer(wire):
    provider = AnthropicProvider(api_key=KEY, model_name=MODEL, base_url=BASE)
    wire[1]['body'] = message('', 'refusal')
    with pytest.raises(ModelResponseInvalid):
        anthropic_transport.completion(wire[1]['body'])
    with pytest.raises(RuntimeError):
        provider.call('sample')
    wire[1]['raw'] = b'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"half"}}\n\n'
    with pytest.raises(RuntimeError) as broken:
        provider.call('sample')
    assert broken.value.body == 'connection error'


def test_cut_off_answer_is_marked(wire):
    wire[1]['body'] = message(reason='max_tokens')
    answer = AnthropicProvider(api_key=KEY, model_name=MODEL, base_url=BASE).call('sample')
    assert answer.finish_reason == 'length' and answer.usage['total_tokens'] == 10


@pytest.mark.parametrize('model,accepted', [('claude-opus-5-6', True), ('claude-sonnet-4-6', True), ('claude-haiku-4-5', False),
                                            ('claude-opus-4-20250514', False), ('claude-opus-6', True)])
def test_effort_is_only_sent_to_models_that_take_it(model, accepted):
    body = anthropic_transport.request(BASE, KEY, {'model': model, 'messages': [{'role': 'user', 'content': 'hi'}], 'max_tokens': 16})[2]
    assert ('output_config' in body) is accepted
