"""Explicit, app-scoped local demo using server-side provider credentials."""

import asyncio
import json
import logging
from collections.abc import Mapping
from contextvars import ContextVar
from decimal import Decimal

from httpx import AsyncClient, HTTPError, TimeoutException
from openai import APIStatusError, APITimeoutError, AsyncOpenAI
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.config import Settings
from src.core.db import is_postgres
from src.gateway.prompt_routing import ModelProvider, ProviderTimeoutError
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion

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
    # Model mạnh cho nhãn medium/hard. Để trống thì giữ demo một model như trước.
    hard_model: str = ""
    hard_price_in: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    hard_price_out: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    # gpt-5 models can spend a 256-token cap on reasoning alone, so the hard model gets its own cap.
    hard_max_output_tokens: int = Field(default=1536, gt=0, le=2048)
    # Small LLM classifier (F01-02 → F01-04). Để trống thì router dùng rubric.
    classifier_model: str = ""
    classifier_timeout_ms: int = Field(default=3000, gt=0, le=5000)
    # USD / 1M token của classifier, để chi phí request trên F04 gồm cả lượt phân loại.
    classifier_price_in: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    classifier_price_out: Decimal = Field(default=Decimal(0), ge=0, allow_inf_nan=False)
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    # Chỉ cho demo: prompt có FAULT_TAG làm lượt đầu báo timeout giả lập để minh hoạ fallback.
    fault_injection: bool = False
    fault_delay_ms: int = Field(default=1500, ge=0, le=5000)

    @property
    def reserved_cost(self) -> Decimal:
        return (self.max_input_tokens * self.price_in + self.max_output_tokens * self.price_out) / 1_000_000

    @property
    def hard_reserved_cost(self) -> Decimal:
        return (
            self.max_input_tokens * self.hard_price_in + self.hard_max_output_tokens * self.hard_price_out
        ) / 1_000_000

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
        if self.hard_model:
            if self.hard_model == self.model:
                raise ValueError("The hard model must differ from the default model")
            if self.reserved_cost + self.hard_reserved_cost > self.max_cost_usd:
                raise ValueError("The request cost limit must cover both OpenAI attempts")
        if self.classifier_timeout_ms >= self.request_timeout_ms:
            raise ValueError("The classifier timeout must leave time for the model attempt")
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
    if config.hard_model and (config.hard_price_in <= 0 or config.hard_price_out <= 0):
        raise ValueError("Confirm both hard model prices in USD per million tokens")
    if config.classifier_model and (config.classifier_price_in <= 0 or config.classifier_price_out <= 0):
        raise ValueError("Confirm both classifier prices in USD per million tokens")


def validate_input(config: LiveDemoSettings, messages: list[dict]) -> None:
    # UTF-8 bytes conservatively bound BPE tokens for text. Reserve additional
    # framing tokens per message and for the response prefix.
    upper_bound = 64 + sum(32 + len(m["content"].encode("utf-8")) for m in messages)
    if upper_bound > config.max_input_tokens:
        raise ValueError("The local demo input exceeds its token reservation")


class OpenAIDemoProvider:
    def __init__(self, config: LiveDemoSettings, client: AsyncOpenAI, model_names: Mapping[str, str] | None = None):
        self.config = config
        self.client = client
        # Catalog model ID → tên model OpenAI. Chỉ model đã nạp trong catalog mới được gọi.
        self.model_names = dict(model_names or {})

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        body = json.loads(payload)
        validate_input(self.config, body["messages"])
        # Only use the configured model and let callers lower the configured token cap.
        model = self.model_names.get(model_id, self.config.model)
        hard = bool(self.config.hard_model) and model == self.config.hard_model
        configured_cap = self.config.hard_max_output_tokens if hard else self.config.max_output_tokens
        try:
            options = {"reasoning_effort": self.config.reasoning_effort} if self.config.reasoning_effort else {}
            result = await self.client.chat.completions.create(
                model=model,
                messages=body["messages"],
                max_completion_tokens=min(configured_cap, body.get("max_output_tokens", configured_cap)),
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
        if not choice.message.content.strip():
            # Reasoning can use the whole output cap and leave no visible text. Never publish a blank answer.
            logger.warning("local_demo empty_completion finish_reason=%s", choice.finish_reason)
            raise ValueError("The provider returned no visible text")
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
        request = json.loads(payload)
        messages = request["messages"]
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
                "maxOutputTokens": min(self.config.max_output_tokens, request.get("max_output_tokens", self.config.max_output_tokens)),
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


# Thẻ trong prompt để bật timeout giả lập ở lượt đầu. Chỉ có tác dụng khi LIVE_DEMO_FAULT_INJECTION=true.
FAULT_TAG = "[simulate-timeout]"
_FAULT_STATE: ContextVar[dict | None] = ContextVar("local_demo_fault_state", default=None)


def arm_fault(armed: bool) -> object:
    """Gắn trạng thái fault injection cho request hiện tại; trả token để reset."""
    return _FAULT_STATE.set({"armed": armed, "fired": False})


def reset_fault(token: object) -> None:
    _FAULT_STATE.reset(token)


def fault_fired() -> bool:
    state = _FAULT_STATE.get()
    return bool(state and state["fired"])


class FaultInjectingProvider:
    """Bọc provider thật: lượt đầu của request đã gắn thẻ báo timeout sau fault_delay_ms.

    Lượt fallback sau đó gọi provider thật. Dict trạng thái được chia sẻ giữa
    các task con nên chỉ đúng một lượt bị ép timeout cho mỗi request.
    """

    def __init__(self, inner: ModelProvider, delay_ms: int):
        self.inner = inner
        self.delay_ms = delay_ms

    async def invoke(self, model_id: str, payload: str):
        state = _FAULT_STATE.get()
        if state and state["armed"] and not state["fired"]:
            state["fired"] = True
            await asyncio.sleep(self.delay_ms / 1000)
            logger.info("local_demo simulated_timeout model=%s", model_id)
            raise ProviderTimeoutError
        return await self.inner.invoke(model_id, payload)
