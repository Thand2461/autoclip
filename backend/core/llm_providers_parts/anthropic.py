"""Claude over the native Messages API, streamed so long answers do not hit the read timeout."""
from typing import Any, List

from backend.core import anthropic_transport
from backend.core.failure_attribution import ProviderTransportError
from backend.core.failure_logging import failure_logger
from backend.core.llm_providers_parts.base import (
    LLMProvider,
    LLMResponse,
    ModelInfo,
    ProviderType,
    _catalog_model_infos,
)
from backend.core.llm_providers_parts.http_and_guards import (
    LLM_CONNECT_TIMEOUT_SEC,
    LLM_READ_TIMEOUT_SEC,
)
from backend.core.llm_retry import retry_after_from_error
from backend.core.llm_telemetry import log_safe_exception, sanitize_exception_text
from backend.core.upstream_errors import http_error_parts

logger = failure_logger("backend.core.llm_providers")


class AnthropicProvider(LLMProvider):
    """Anthropic Claude"""

    def __init__(self, api_key: str, model_name: str = "claude-opus-5-6", **kwargs):
        super().__init__(api_key, model_name, **kwargs)
        self.base_url = kwargs.get("base_url") or f"https://{anthropic_transport.HOST}/v1"

    def call(self, prompt: str, input_data: Any = None, **kwargs) -> LLMResponse:
        import requests

        from backend.core import llm_providers as lp
        from backend.core.job_budget import (
            clip_job_read_timeout,
            promote_if_budget_spent,
        )
        from backend.core.llm_stream import budget_watch

        model = self.request_model()
        try:
            url, headers, body = anthropic_transport.request(self.base_url, self.api_key, {
                "model": model,
                "messages": [{"role": "user", "content": self._build_full_input(prompt, input_data)}],
                "max_tokens": kwargs.get("max_tokens"),
                "max_completion_tokens": kwargs.get("max_completion_tokens"),
            })
            body["stream"] = True
            timeout = clip_job_read_timeout(LLM_READ_TIMEOUT_SEC)

            def send(session) -> dict:
                with session.post(url, headers=headers, json=body, auth=anthropic_transport.native_auth, stream=True,
                                  timeout=(min(LLM_CONNECT_TIMEOUT_SEC, timeout), timeout)) as response, budget_watch(response):
                    if response.status_code >= 400:
                        _ = response.content  # keep the error body after the connection closes
                        response.raise_for_status()
                    return anthropic_transport.completion(anthropic_transport.collect(response.iter_lines()))

            with requests.Session() as session:
                try:
                    result = send(session)
                except requests.exceptions.RequestException as first:
                    if isinstance(first, requests.HTTPError) or not lp._should_retry_direct_without_proxy(first, self.base_url):
                        raise
                    session.trust_env = False
                    try:
                        result = send(session)
                    except requests.HTTPError:
                        raise
                    except requests.exceptions.RequestException:
                        raise first from None
            choice = result["choices"][0]
            return LLMResponse(content=choice["message"]["content"], model=model, usage=result["usage"], finish_reason=choice["finish_reason"])
        except Exception as e:
            promote_if_budget_spent(e)
            if isinstance(e, requests.exceptions.RequestException):
                status, error_body = http_error_parts(e)
                timed_out = isinstance(e, requests.Timeout)
                transport = ProviderTransportError(type(e).__name__, http_status=status, timed_out=timed_out)
                transport.body = error_body if status is not None else "timeout" if timed_out else "connection error"
                transport.retry_after = retry_after_from_error(e)
                e = transport
            logger.error(f"Claude调用失败: {sanitize_exception_text(e)}")
            raise log_safe_exception(e) from None

    def test_connection(self) -> bool:
        try:
            return bool(self.call("Reply OK.", max_tokens=16).content.strip())
        except Exception as e:
            logger.error(f"Claude连接测试失败: {sanitize_exception_text(e)}")
            return False

    def get_available_models(self) -> List[ModelInfo]:
        return _catalog_model_infos(ProviderType.ANTHROPIC)
