"""Explicit, app-scoped local demo using server-side provider credentials."""

import json
import logging
from decimal import Decimal

from httpx import AsyncClient, HTTPError, TimeoutException
from openai import APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.config import Settings
from src.db import is_postgres
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.prompt_routing import ProviderTimeoutError

logger = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_PRICE_IN = Decimal("0.30")
GEMINI_PRICE_OUT = Decimal("2.50")


class LiveDemoSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIVE_DEMO_", env_file=".env", extra="ignore")

    enabled: bool = False
    app_id: str = ""
    model: str = "gpt-5-nano"
    quota_confirmed: bool = False
    egress_confirmed: bool = False
    price_in: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    price_out: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    max_cost_usd: Decimal = Field(default=Decimal("0.01"), gt=0, le=Decimal("0.01"), allow_inf_nan=False)
    max_input_tokens: int = Field(default=2048, gt=0, le=2048)
    max_output_tokens: int = Field(default=256, gt=0, le=256)
    attempt_timeout_ms: int = Field(default=15000, gt=0, le=15000)
    request_timeout_ms: int = Field(default=20000, gt=0, le=20000)
    reasoning_effort: str | None = None

    @property
    def reserved_cost(self) -> Decimal:
        return (self.max_input_tokens * self.price_in + self.max_output_tokens * self.price_out) / 1_000_000

    @property
    def gemini_reserved_cost(self) -> Decimal:
        return (self.max_input_tokens * GEMINI_PRICE_IN + self.max_output_tokens * GEMINI_PRICE_OUT) / 1_000_000

    def provider_timeout_ms(self, include_gemini: bool) -> int:
        if not include_gemini:
            return self.attempt_timeout_ms
        # Leave part of the overall deadline for classification and dispatch.
        return min(self.attempt_timeout_ms, max(1, self.request_timeout_ms * 2 // 5))

    @model_validator(mode="after")
    def check_budget(self):
        if self.reserved_cost > self.max_cost_usd:
            raise ValueError("The token limits exceed the local request cost limit")
        if self.attempt_timeout_ms >= self.request_timeout_ms:
            raise ValueError("The request deadline must include time outside the provider attempt")
        if self.reasoning_effort not in (None, "minimal", "low"):
            raise ValueError("The demo supports minimal or low reasoning effort")
        return self


def validate_demo(settings: Settings, config: LiveDemoSettings) -> None:
    if settings.app_env != "development" or not is_postgres(settings.database_url):
        raise ValueError("The local model demo requires development mode and PostgreSQL")
    if (len(settings.auth_secret.strip()) < 32 or settings.auth_secret == "change-me-to-a-long-random-string"
            or not settings.openai_api_key.strip()):
        raise ValueError("Configure a private AUTH_SECRET and server-side OPENAI_API_KEY")
    if not config.app_id or not config.quota_confirmed or not config.egress_confirmed:
        raise ValueError("Confirm the demo application, provider quota and external egress")
    if config.price_in <= 0 or config.price_out <= 0:
        raise ValueError("Confirm both model prices in USD per million tokens")


def validate_input(config: LiveDemoSettings, messages: list[dict]) -> None:
    # UTF-8 bytes conservatively bound BPE tokens for text. Reserve additional
    # framing tokens per message and for the response prefix.
    upper_bound = 64 + sum(32 + len(m["content"].encode("utf-8")) for m in messages)
    if upper_bound > config.max_input_tokens:
        raise ValueError("The local demo input exceeds its token reservation")


class OpenAIDemoProvider:
    def __init__(self, config: LiveDemoSettings, client: AsyncOpenAI):
        self.config = config
        self.client = client

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        body = json.loads(payload)
        validate_input(self.config, body["messages"])
        # The client is constructed with a fixed official URL, max_retries=0 and
        # a finite timeout. Do not forward a client-supplied model or token cap.
        try:
            options = {"reasoning_effort": self.config.reasoning_effort} if self.config.reasoning_effort else {}
            result = await self.client.chat.completions.create(
                model=self.config.model,
                messages=body["messages"],
                max_completion_tokens=self.config.max_output_tokens,
                **options,
            )
        except APITimeoutError:
            raise ProviderTimeoutError from None
        except APIStatusError as error:
            safe_codes = {"insufficient_quota", "model_not_found", "invalid_api_key", "unsupported_parameter",
                          "unsupported_value", "rate_limit_exceeded"}
            code = error.code if error.code in safe_codes else "provider_rejected"
            logger.warning("local_demo provider_status=%s code=%s", error.status_code, code)
            raise ValueError("The provider rejected the local demo request") from None
        choice = result.choices[0]
        if choice.message.content is None or choice.finish_reason not in ("stop", "length", "content_filter"):
            raise ValueError("The provider did not return a text completion")
        usage = None
        if result.usage is not None:
            usage = TokenUsage(
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                total_tokens=result.usage.total_tokens,
            )
        return ProviderCompletion(choice.message.content, usage, choice.finish_reason)


class GeminiDemoProvider:
    def __init__(self, config: LiveDemoSettings, client: AsyncClient):
        self.config = config
        self.client = client

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        messages = json.loads(payload)["messages"]
        validate_input(self.config, messages)
        system_parts = []
        contents = []
        for message in messages:
            part = {"text": message["content"]}
            if message["role"] == "system":
                system_parts.append(part)
            else:
                role = "model" if message["role"] == "assistant" else "user"
                contents.append({"role": role, "parts": [part]})
        body = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": self.config.max_output_tokens,
                "thinkingConfig": {"thinkingLevel": "MINIMAL"},
            },
        }
        if system_parts:
            body["systemInstruction"] = {"parts": system_parts}
        try:
            response = await self.client.post(f"{GEMINI_BASE_URL}/models/{GEMINI_MODEL}:generateContent", json=body)
            response.raise_for_status()
        except TimeoutException:
            raise ProviderTimeoutError from None
        except HTTPError as error:
            if response := getattr(error, "response", None):
                logger.warning("local_demo provider=gemini provider_status=%s", response.status_code)
            raise ValueError("The provider rejected the local demo request") from None

        result = response.json()
        candidates = result.get("candidates") or []
        if not candidates:
            raise ValueError("The provider did not return a text completion")
        candidate = candidates[0]
        finish_reason = {"STOP": "stop", "MAX_TOKENS": "length", "SAFETY": "content_filter"}.get(
            candidate.get("finishReason")
        )
        parts = candidate.get("content", {}).get("parts", ())
        answer = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        if not answer or finish_reason is None:
            raise ValueError("The provider did not return a text completion")
        usage = None
        if counts := result.get("usageMetadata"):
            prompt_tokens = counts["promptTokenCount"]
            completion_tokens = counts.get("candidatesTokenCount", 0) + counts.get("thoughtsTokenCount", 0)
            usage = TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=counts["totalTokenCount"],
            )
        return ProviderCompletion(answer, usage, finish_reason)
