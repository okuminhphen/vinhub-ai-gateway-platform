"""LiteLLM dispatch for explicitly bound catalog models."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Literal

import httpx
import httpx2
from openai import APIConnectionError, APITimeoutError

from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion, ProviderErrorKind
from src.services.prompt_routing import ProviderCallError, ProviderOutputError, ProviderTimeoutError
from src.services.provider_credentials import managed_reference

# F03 owns pricing. LiteLLM can use its bundled parameter metadata without fetching it at import.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

OPENAI_ENDPOINT = "https://api.openai.com/v1"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1"
# Điểm cuối tương thích OpenAI (chat/completions) của các hãng mà router IRT chọn được,
# giống router/configs/providers.yaml. Mỗi hãng một key riêng.
ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1"
DEEPSEEK_ENDPOINT = "https://api.deepseek.com/v1"
DASHSCOPE_ENDPOINT = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"

# SDK dùng httpx hoặc httpx2 tuỳ đường gọi nên nhận lỗi của cả hai.
_TIMEOUT_ERRORS = (APITimeoutError, httpx.TimeoutException, httpx2.TimeoutException)
_TRANSPORT_ERRORS = (httpx.TransportError, httpx2.TransportError, ConnectionError)
_HTTP_STATUS_ERRORS = (httpx.HTTPStatusError, httpx2.HTTPStatusError)

Vendor = Literal["openai", "gemini", "groq", "anthropic", "deepseek", "alibaba"]
_MODEL_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
_VENDOR_ENDPOINTS: dict[Vendor, str] = {
    "openai": OPENAI_ENDPOINT, "gemini": GEMINI_ENDPOINT, "groq": GROQ_ENDPOINT,
    "anthropic": ANTHROPIC_ENDPOINT, "deepseek": DEEPSEEK_ENDPOINT, "alibaba": DASHSCOPE_ENDPOINT,
}
# Hãng gọi qua điểm cuối tương thích OpenAI: LiteLLM dùng tiền tố openai/ với api_base của hãng.
OPENAI_COMPATIBLE_VENDORS: frozenset[Vendor] = frozenset({"anthropic", "deepseek", "alibaba"})
_COMPATIBLE_ENDPOINTS: dict[str, Vendor] = {
    ANTHROPIC_ENDPOINT: "anthropic", DEEPSEEK_ENDPOINT: "deepseek", DASHSCOPE_ENDPOINT: "alibaba",
}
_COMPATIBLE_KEYS: dict[Vendor, str] = {
    "anthropic": "ANTHROPIC_API_KEY", "deepseek": "DEEPSEEK_API_KEY", "alibaba": "DASHSCOPE_API_KEY",
}
_VENDOR_KEYS: dict[Vendor, str] = {
    "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", **_COMPATIBLE_KEYS,
}


def official_connections() -> dict[Vendor, dict[str, str]]:
    """Endpoint chính thức và biến key của từng hãng; form provider trên dashboard phải khớp bảng này."""
    return {vendor: {"base_url": endpoint, "secret_ref": _VENDOR_KEYS[vendor]}
            for vendor, endpoint in _VENDOR_ENDPOINTS.items()}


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
    vendor = _COMPATIBLE_ENDPOINTS.get(endpoint)
    if vendor is not None and (managed or secret_ref == _COMPATIBLE_KEYS[vendor]):
        return vendor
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


OPENAI_LUNA_MODEL = "gpt-6-luna"


def openai_reasoning_model(model_name: str) -> bool:
    return model_name == OPENAI_LUNA_MODEL or model_name.startswith(("gpt-5", "o"))


def default_reasoning_effort(model_name: str) -> str:
    # gpt-5.1 trở đi từ chối "minimal".
    if model_name == OPENAI_LUNA_MODEL:
        return "none"
    return "low" if re.match(r"gpt-5\.\d", model_name) else "minimal"


def normalize_openai_reasoning_effort(model_name: str, effort: str) -> str:
    """OpenAI gpt-5/gpt-5-mini/gpt-5-nano reject reasoning_effort='none'; map to model default ('minimal')."""
    if effort == "none" and not (model_name == OPENAI_LUNA_MODEL or re.match(r"gpt-5\.[1-9]", model_name)):
        return default_reasoning_effort(model_name)
    return effort


def groq_reasoning_effort(model_name: str) -> str | None:
    if model_name.startswith("openai/gpt-oss"):
        return "low"
    if model_name.startswith("qwen/"):
        return "none"
    return None


def _causes(error: BaseException) -> Iterator[BaseException]:
    """Ngoại lệ và chuỗi nguyên nhân của nó, từ ngoài vào trong."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def classify_error(error: Exception) -> tuple[ProviderErrorKind, int | None]:
    """Quy ngoại lệ khi gọi LiteLLM về loại lỗi công khai và mã HTTP của provider.

    LiteLLM gắn mã 500 hoặc 422 cho cả lỗi kết nối lẫn lỗi xử lý nội bộ, nên ưu
    tiên nguyên nhân gốc: lỗi đường truyền, rồi mã HTTP mà provider thực trả.
    """
    import litellm

    chain = list(_causes(error))
    # Lớp timeout kế thừa lớp lỗi kết nối nên phải xét trước. LiteLLM quy HTTP 408 và 504 vào đây.
    if any(isinstance(item, _TIMEOUT_ERRORS + (litellm.Timeout,)) for item in chain):
        return "timeout", None
    if isinstance(error, litellm.ContentPolicyViolationError):
        return "content", 400
    if any(isinstance(item, _TRANSPORT_ERRORS) for item in chain):
        return "connection", None
    status = next((item.response.status_code for item in chain if isinstance(item, _HTTP_STATUS_ERRORS)), None)
    if status is None:
        # Có nguyên nhân bên trong mà không phải lỗi mạng hay HTTP: lỗi xử lý nội bộ, không đoán loại.
        if len(chain) > 1:
            return "unknown", None
        if isinstance(error, APIConnectionError):
            return "connection", None
        status = getattr(error, "status_code", None)
    if not isinstance(status, int):
        return "unknown", None
    # 402: tài khoản provider hết số dư (DeepSeek). Coi như hết hạn mức, giống 429 insufficient_quota của OpenAI.
    if status in (402, 429):
        return "rate_limited", status
    if 500 <= status < 600:
        return "server_error", status
    if status in (401, 403):
        return "auth", status
    if 400 <= status < 500:
        return "bad_request", status
    return "unknown", status


class LiteLLMProvider:
    def __init__(self, bindings: Mapping[str, ModelBinding], *,
                 observe_usage: Callable[[TokenUsage, int], None] | None = None):
        self._bindings = dict(bindings)
        self._observe_usage = observe_usage

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        import litellm

        binding = self._bindings[model_id]
        body = json.loads(payload)
        messages = body["messages"]
        if input_token_bound(messages) > binding.max_input_tokens:
            raise ValueError("Prepared input exceeds the token reservation")

        openai_reasoning = binding.vendor == "openai" and openai_reasoning_model(binding.model_name)
        # Gemini 3 và 4 mặc định suy nghĩ lâu; đặt mức suy luận thấp để không vượt thời gian chờ mỗi lượt.
        gemini_reasoning = binding.vendor == "gemini" and binding.model_name.startswith(("gemini-3", "gemini-4"))
        token_parameter = "max_completion_tokens" if openai_reasoning or binding.vendor == "groq" else "max_tokens"
        options = {token_parameter: binding.max_output_tokens}
        if binding.reasoning_effort is not None:
            options["reasoning_effort"] = (
                normalize_openai_reasoning_effort(binding.model_name, binding.reasoning_effort)
                if openai_reasoning
                else binding.reasoning_effort
            )
        elif binding.vendor == "groq" and (effort := groq_reasoning_effort(binding.model_name)) is not None:
            options["reasoning_effort"] = effort
        elif openai_reasoning or gemini_reasoning:
            options["reasoning_effort"] = default_reasoning_effort(binding.model_name)
        if binding.vendor == "anthropic":
            # Endpoint tương thích OpenAI của Anthropic bật suy nghĩ mặc định với Claude 5.x, đếm token suy nghĩ
            # vào max_tokens nhưng bỏ phần đó khỏi phản hồi: câu dài trả nội dung rỗng (finish_reason=length).
            # reasoning_effort none/low không tắt được (đo 10/12); chỉ "thinking: disabled" tắt được.
            options.pop("reasoning_effort", None)
            options["extra_body"] = {"thinking": {"type": "disabled"}}
        temperature = body.get("temperature")
        if temperature is not None and not openai_reasoning:
            if binding.vendor != "gemini" or "temperature" in (
                litellm.get_supported_openai_params(model=f"gemini/{binding.model_name}") or ()
            ):
                options["temperature"] = temperature

        # Keep the API version in the explicit Gemini base URL sent to LiteLLM.
        base_url = _VENDOR_ENDPOINTS[binding.vendor]
        prefix = "openai" if binding.vendor in OPENAI_COMPATIBLE_VENDORS else binding.vendor
        try:
            result = await litellm.acompletion(
                model=f"{prefix}/{binding.model_name}", messages=messages, api_base=base_url,
                api_key=binding.api_key, timeout=binding.timeout_seconds, num_retries=0, max_retries=0,
                stream=False, **{"no-log": True}, **options,
            )
        except Exception as error:
            kind, status = classify_error(error)
            if kind == "timeout":
                raise ProviderTimeoutError from None
            if kind == "unknown":
                raise
            # 402, 429 và 503 là lượt bị từ chối trước khi sinh nội dung: ghi usage bằng 0.
            usage = None
            if status in (402, 429, 503):
                usage = TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
            # Bỏ ngoại lệ gốc: nội dung của nó có thể chứa key hoặc dữ liệu của provider.
            raise ProviderCallError(kind, status_code=status, usage=usage) from None

        usage = _usage(result.usage)
        if usage is not None and self._observe_usage is not None:
            details = getattr(result.usage, "completion_tokens_details", None)
            self._observe_usage(usage, getattr(details, "reasoning_tokens", None) or 0)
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
