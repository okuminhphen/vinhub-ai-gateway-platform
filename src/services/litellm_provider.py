"""LiteLLM dispatch for explicitly bound catalog models."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from httpx import TimeoutException
from openai import APITimeoutError

from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.prompt_routing import ProviderOutputError, ProviderTimeoutError
from src.services.provider_credentials import managed_reference

# F03 owns pricing. LiteLLM can use its bundled parameter metadata without fetching it at import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

OPENAI_ENDPOINT = "https://api.openai.com/v1"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1"

Vendor = Literal["openai", "gemini", "groq"]
_MODEL_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_VENDOR_ENDPOINTS: dict[Vendor, str] = {"openai": OPENAI_ENDPOINT, "gemini": GEMINI_ENDPOINT, "groq": GROQ_ENDPOINT}


def official_vendor(endpoint: str, secret_ref: str, model_name: str) -> Vendor | None:
    """Bind a credential only to its own official provider endpoint."""
    if len(model_name) > 200:
        return None
    managed = managed_reference(secret_ref)
    if endpoint == GROQ_ENDPOINT and (managed or secret_ref == "GROQ_API_KEY"):
        return "groq" if re.fullmatch(rf"{_MODEL_SEGMENT}(?:/{_MODEL_SEGMENT})?", model_name) else None
    if not re.fullmatch(_MODEL_SEGMENT, model_name):
        return None
    if endpoint == OPENAI_ENDPOINT and (managed or secret_ref == "OPENAI_API_KEY"):
        return "openai"
    if endpoint == GEMINI_ENDPOINT and (managed or secret_ref == "GEMINI_API_KEY"):
        return "gemini"
    return None


def input_token_bound(messages: list[dict[str, str]]) -> int:
    # UTF-8 bytes conservatively bound text tokens; reserve message and response framing as well.
    return 64 + sum(32 + len(message["content"].encode("utf-8")) for message in messages)


@dataclass(frozen=True)
class ModelBinding:
    vendor: Vendor
    model_name: str
    api_key: str = field(repr=False)
    max_output_tokens: int
    timeout_seconds: float
    max_input_tokens: int
    # None giữ mặc định theo dòng model.
    reasoning_effort: str | None = None


def default_reasoning_effort(model_name: str) -> str:
    # gpt-5.1 trở đi từ chối "minimal".
    return "low" if re.match(r"gpt-5\.\d", model_name) else "minimal"


class LiteLLMProvider:
    def __init__(self, bindings: Mapping[str, ModelBinding]):
        self._bindings = dict(bindings)

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        import litellm

        binding = self._bindings[model_id]
        body = json.loads(payload)
        messages = body["messages"]
        if input_token_bound(messages) > binding.max_input_tokens:
            raise ValueError("Prepared input exceeds the token reservation")

        openai_reasoning = binding.vendor == "openai" and binding.model_name.startswith(("gpt-5", "o"))
        gemini_reasoning = binding.vendor == "gemini" and binding.model_name.startswith("gemini-3")
        token_parameter = "max_completion_tokens" if openai_reasoning or binding.vendor == "groq" else "max_tokens"
        options = {token_parameter: binding.max_output_tokens}
        if binding.reasoning_effort is not None:
            options["reasoning_effort"] = binding.reasoning_effort
        elif binding.vendor == "groq" and binding.model_name.startswith("qwen/"):
            options["reasoning_effort"] = "none"
        elif openai_reasoning or gemini_reasoning:
            options["reasoning_effort"] = default_reasoning_effort(binding.model_name)
        temperature = body.get("temperature")
        if temperature is not None and not openai_reasoning:
            if binding.vendor != "gemini" or "temperature" in (
                litellm.get_supported_openai_params(model=f"gemini/{binding.model_name}") or ()
            ):
                options["temperature"] = temperature

        # Keep the API version in the explicit Gemini base URL sent to LiteLLM.
        base_url = _VENDOR_ENDPOINTS[binding.vendor]
        try:
            result = await litellm.acompletion(
                model=f"{binding.vendor}/{binding.model_name}", messages=messages, api_base=base_url,
                api_key=binding.api_key, timeout=binding.timeout_seconds, num_retries=0, max_retries=0,
                stream=False, **{"no-log": True}, **options,
            )
        except (litellm.RateLimitError, litellm.ServiceUnavailableError):
            raise ProviderTimeoutError(
                usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            ) from None
        except (APITimeoutError, TimeoutException, litellm.Timeout):
            raise ProviderTimeoutError from None

        usage = _usage(result.usage)
        choice = result.choices[0] if result.choices else None
        reason = choice.finish_reason if choice else None
        answer = choice.message.content if choice else None
        if not isinstance(answer, str) or not answer.strip():
            code = "output_token_limit" if reason == "length" else "empty_completion"
            raise ProviderOutputError(code, usage)
        if reason not in ("stop", "length", "content_filter"):
            raise ValueError("Unexpected provider finish reason")
        return ProviderCompletion(answer, usage, reason)


def _usage(raw) -> TokenUsage | None:
    if raw is None or raw.prompt_tokens is None or raw.completion_tokens is None:
        return None
    return TokenUsage(
        prompt_tokens=raw.prompt_tokens,
        completion_tokens=raw.completion_tokens,
        total_tokens=raw.prompt_tokens + raw.completion_tokens,
    )
