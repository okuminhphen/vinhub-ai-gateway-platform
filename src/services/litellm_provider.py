"""LiteLLM dispatch for explicitly bound OpenAI and Gemini catalog models."""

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

# F03 owns pricing. LiteLLM can use its bundled parameter metadata without fetching it at import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

OPENAI_ENDPOINT = "https://api.openai.com/v1"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"

Vendor = Literal["openai", "gemini"]
_SAFE_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}")


def official_vendor(endpoint: str, secret_ref: str, model_name: str) -> Vendor | None:
    """Bind a credential only to its own official provider endpoint."""
    if not _SAFE_MODEL_NAME.fullmatch(model_name):
        return None
    if endpoint == OPENAI_ENDPOINT and secret_ref == "OPENAI_API_KEY":
        return "openai"
    if endpoint == GEMINI_ENDPOINT and secret_ref == "GEMINI_API_KEY":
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
        options = {"max_completion_tokens" if openai_reasoning else "max_tokens": binding.max_output_tokens}
        if openai_reasoning or gemini_reasoning:
            options["reasoning_effort"] = "minimal"
        if not openai_reasoning and body.get("temperature") is not None:
            options["temperature"] = body["temperature"]

        # Keep the API version in the explicit Gemini base URL sent to LiteLLM.
        base_url = OPENAI_ENDPOINT if binding.vendor == "openai" else GEMINI_ENDPOINT
        try:
            result = await litellm.acompletion(
                model=f"{binding.vendor}/{binding.model_name}", messages=messages, api_base=base_url,
                api_key=binding.api_key, timeout=binding.timeout_seconds, num_retries=0, max_retries=0,
                stream=False, **{"no-log": True}, **options,
            )
        except (APITimeoutError, TimeoutException):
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
