"""LiteLLM dispatch for explicitly bound catalog models."""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from threading import Lock
from typing import Any, Literal

import httpx
import httpx2
from openai import APIConnectionError, APITimeoutError

from src.models.f02 import ToolCall
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion, ProviderErrorKind
from src.services.prompt_routing import ProviderCallError, ProviderOutputError, ProviderTimeoutError, is_json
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


OPTION_KEYS = ("tools", "tool_choice", "parallel_tool_calls", "response_format")
# Câu hướng dẫn mà Gateway tự thêm khi hãng không có tham số tương ứng; ngắn hơn mức dành sẵn này.
_INSTRUCTION_BYTES = 384


def message_bytes(message: Mapping[str, Any]) -> int:
    size = len((message["content"] or "").encode("utf-8")) + len(message.get("tool_call_id") or "")
    if calls := message.get("tool_calls"):
        size += len(json.dumps(calls, ensure_ascii=False).encode("utf-8"))
    return size


def options_bytes(options: Mapping[str, Any]) -> int:
    fields = {key: options[key] for key in OPTION_KEYS if options.get(key) is not None}
    if not fields:
        return 0
    return _INSTRUCTION_BYTES + len(json.dumps(fields, ensure_ascii=False).encode("utf-8"))


def input_token_bound(messages: list[dict[str, Any]], options: Mapping[str, Any] | None = None) -> int:
    # UTF-8 bytes conservatively bound text tokens; reserve message and response framing as well.
    return 64 + sum(32 + message_bytes(message) for message in messages) + options_bytes(options or {})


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
_GEMINI_REGISTRATION_LOCK = Lock()


def _register_gemini_model(model: str) -> None:
    """LiteLLM gộp lời nhắc hệ thống vào tin nhắn người dùng nếu chưa biết model."""
    import litellm

    with _GEMINI_REGISTRATION_LOCK:
        if model in litellm.model_cost:
            return
        # register_model có thể bỏ hậu tố phiên bản như -001 rồi ghi đè model gốc.
        if litellm.utils.cached_cost_map_key(model, "gemini") in litellm.model_cost:
            return
        litellm.register_model({model: {
            "litellm_provider": "gemini", "mode": "chat", "supports_system_messages": True,
        }})


def _gemini_schema(node: Any, old: str, new: str) -> None:
    """Đổi tên thuộc tính tạm thời vì LiteLLM xóa khóa strict ở mọi cấp."""
    if isinstance(node, list):
        for item in node:
            _gemini_schema(item, old, new)
    elif isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict) and old in properties:
            properties[new] = properties.pop(old)
        # LiteLLM bỏ sót enum dưới anyOf.
        if isinstance(node.get("enum"), list):
            node["enum"] = [None if value == "" else value for value in node["enum"]]
        for value in node.values():
            _gemini_schema(value, old, new)


def _gemini_client(timeout: float, tools: list[dict[str, Any]]) -> Any:
    """Giữ kết nối dùng chung của LiteLLM, chỉ điều chỉnh dữ liệu của lượt này."""
    from litellm import LlmProviders
    from litellm.llms.custom_httpx.http_handler import AsyncHTTPHandler, get_async_httpx_client

    shared = get_async_httpx_client(LlmProviders.VERTEX_AI, params={"timeout": timeout})
    alias = f"strict_{uuid.uuid4().hex}"
    for tool in tools:
        function = tool["function"]
        function.pop("strict", None)
        _gemini_schema(function.get("parameters"), "strict", alias)

    class GeminiClient(AsyncHTTPHandler):
        def __init__(self):
            self.client = shared.client

        async def post(self, url, **kwargs):
            _gemini_schema(kwargs["json"].get("tools"), alias, "strict")
            response = await shared.post(url, **kwargs)
            # LiteLLM bỏ cả câu trả lời nếu thiếu usageMetadata. Object rỗng cho ra cặp 0, 0.
            try:
                body = response.json()
            except ValueError:
                return response
            if isinstance(body, dict) and "candidates" in body and body.get("usageMetadata") is None:
                body["usageMetadata"] = {}
                return httpx.Response(response.status_code, request=response.request, json=body)
            return response

    return GeminiClient()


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


def _anthropic_thinking(model_name: str) -> dict[str, Any]:
    """Cách giảm suy nghĩ mà từng model Claude chấp nhận; gửi sai kiểu thì API trả 400 (đo 15/12)."""
    if model_name.startswith("claude-sonnet-5-5"):
        return {"thinking": {"type": "between_tools"}}
    if model_name.startswith("claude-opus-5-5"):
        # Opus 5.5 không cho tắt, và điểm cuối tương thích OpenAI không nhận "adaptive": để mặc định.
        return {}
    return {"thinking": {"type": "disabled"}}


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


_SIGNATURE = "__thought__"


def _with_short_ids(messages: list[dict[str, Any]], *, keep_signature: bool) -> list[dict[str, Any]]:
    """Đặt lại ID tool call cho từng request.

    Một hội thoại có thể qua nhiều hãng: ID của Gemini chứa chữ ký dài mà hãng khác từ chối, và ID do client
    gửi lên không cần rời Gateway. Chỉ Gemini cần lại chữ ký của chính nó.
    """
    count, current, prepared = 0, {}, []
    for message in messages:
        if calls := message.get("tool_calls"):
            current, renamed = {}, []
            for call in calls:
                count += 1
                signature = call["id"].partition(_SIGNATURE)[2]
                current[call["id"]] = f"call_{count}" + (
                    f"{_SIGNATURE}{signature}" if keep_signature and signature else ""
                )
                renamed.append(call | {"id": current[call["id"]]})
            message = message | {"tool_calls": renamed}
        elif message.get("tool_call_id"):
            message = message | {"tool_call_id": current.get(message["tool_call_id"], message["tool_call_id"])}
        prepared.append(message)
    return prepared


def _tool_options(binding: ModelBinding, body: Mapping[str, Any]) -> tuple[dict[str, Any], str | None]:
    """tools và tool_choice theo luật của từng hãng, kèm câu hướng dẫn thay cho kiểu ép gọi không được nhận."""
    tools = body.get("tools")
    if not tools:
        return {}, None
    options: dict[str, Any] = {"tools": tools}
    if (parallel := body.get("parallel_tool_calls")) is not None:
        options["parallel_tool_calls"] = parallel
    choice = body.get("tool_choice")
    forced = choice["function"]["name"] if isinstance(choice, dict) else None
    if choice == "required" and len(tools) == 1:
        forced = tools[0]["function"]["name"]
    instruction = None
    # Claude Opus và Sonnet 5.5 trả 400 khi bị ép gọi tool; Qwen không có "required".
    if binding.vendor == "anthropic" and "haiku" not in binding.model_name and (forced or choice == "required"):
        choice = "auto"
        instruction = f"You must call the tool {forced} now." if forced else "You must call at least one tool now."
    elif binding.vendor == "alibaba" and choice == "required":
        if forced:
            choice = {"type": "function", "function": {"name": forced}}
        else:
            choice, instruction = "auto", "You must call at least one tool now."
    if choice is not None:
        options["tool_choice"] = choice
    return options, instruction


def _output_options(
    binding: ModelBinding, body: Mapping[str, Any], messages: list[dict[str, Any]],
) -> tuple[dict[str, Any], str | None]:
    """response_format theo luật của từng hãng, kèm câu hướng dẫn khi hãng không nhận schema hoặc json_object."""
    output = body.get("response_format")
    if not output:
        return {}, None
    if output["type"] == "json_schema":
        schema = output["json_schema"]
        native = binding.vendor in ("openai", "gemini", "groq") or (
            binding.vendor == "anthropic" and schema.get("strict") is True
        )
        if native:
            return {"response_format": output}, None
        instruction = (
            "Your final answer must be one JSON object only, without Markdown, that follows this JSON schema: "
            + json.dumps(schema.get("schema") or {}, ensure_ascii=False)
        )
    else:
        instruction = "Your final answer must be one JSON object only, without Markdown."
        # OpenAI, DeepSeek và Qwen đòi có chữ "json" trong hội thoại khi bật json_object.
        mentioned = any("json" in (message["content"] or "").lower() for message in messages)
        if mentioned and binding.vendor != "anthropic":
            return {"response_format": output}, None
    return ({} if binding.vendor == "anthropic" else {"response_format": {"type": "json_object"}}), instruction


def _strip_fence(text: str) -> str:
    match = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n?\s*```\s*", text, re.DOTALL | re.IGNORECASE)
    return match[1] if match and is_json(match[1]) else text


def _rejects_temperature(binding: ModelBinding) -> bool:
    # GPT 6.x khi suy luận chỉ nhận temperature=1; Claude từ 4.7 trả 400 với temperature dưới 1.
    if binding.vendor == "openai":
        return openai_reasoning_model(binding.model_name) or binding.model_name.startswith("gpt-6")
    return binding.vendor == "anthropic" and not re.match(r"claude-(?:[a-z]+-)?(?:3|4-[0-6](?!\d))", binding.model_name)


def _tool_calls(raw: Any) -> tuple[ToolCall, ...]:
    calls = []
    for item in raw or ():
        fields = getattr(item, "provider_specific_fields", None) or {}
        call_id = item.id or f"call_{uuid.uuid4().hex[:24]}"
        signature = fields.get("thought_signature") if isinstance(fields, dict) else None
        if signature and _SIGNATURE not in call_id:
            call_id += f"{_SIGNATURE}{signature}"
        calls.append(ToolCall(
            id=call_id, function={"name": item.function.name, "arguments": item.function.arguments or "{}"},
        ))
    return tuple(calls)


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
        if input_token_bound(messages, body) > binding.max_input_tokens:
            raise ValueError("Prepared input exceeds the token reservation")
        uses_tools = bool(body.get("tools")) or any(message.get("tool_calls") for message in messages)
        tool_options, tool_instruction = _tool_options(binding, body)
        output_options, output_instruction = _output_options(binding, body, messages)
        if uses_tools:
            messages = _with_short_ids(messages, keep_signature=binding.vendor == "gemini")
        if instruction := " ".join(filter(None, (tool_instruction, output_instruction))):
            messages = [{"role": "system", "content": instruction}, *messages]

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
            # reasoning_effort none/low không tắt được (đo 10/12); phải dùng trường "thinking".
            options.pop("reasoning_effort", None)
            if thinking := _anthropic_thinking(binding.model_name):
                options["extra_body"] = thinking
        if uses_tools and openai_reasoning and re.match(r"gpt-5\.[4-9]", binding.model_name):
            # Chat Completions của dòng này chỉ nhận function tools khi tắt suy luận.
            options["reasoning_effort"] = "none"
        if uses_tools and binding.vendor == "deepseek":
            # Khi suy nghĩ, DeepSeek đòi gửi lại reasoning_content ở mọi lượt sau và không cho ép gọi tool.
            options["extra_body"] = {"thinking": {"type": "disabled"}}
        options |= tool_options | output_options
        if binding.vendor == "openai" and "tool_choice" in options:
            # Model OpenAI chưa có trong danh sách của LiteLLM (gpt-6.2-*) bị coi là không nhận tool_choice, và
            # LiteLLM báo lỗi trước khi gửi. Không dùng drop_params vì nó bỏ tool_choice mà không báo.
            options["allowed_openai_params"] = ["tool_choice"]
        prefix = "openai" if binding.vendor in OPENAI_COMPATIBLE_VENDORS else binding.vendor
        model = f"{prefix}/{binding.model_name}"
        if binding.vendor == "gemini":
            _register_gemini_model(model)
            options["client"] = _gemini_client(binding.timeout_seconds, tool_options.get("tools", []))
        temperature = body.get("temperature")
        if temperature is not None and not _rejects_temperature(binding):
            if binding.vendor != "gemini" or "temperature" in (
                litellm.get_supported_openai_params(model=model) or ()
            ):
                options["temperature"] = temperature

        # Keep the API version in the explicit Gemini base URL sent to LiteLLM.
        base_url = _VENDOR_ENDPOINTS[binding.vendor]
        try:
            result = await litellm.acompletion(
                model=model, messages=messages, api_base=base_url,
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
        calls = _tool_calls(choice.message.tool_calls) if choice and body.get("tools") else ()
        if calls:
            # Hết token giữa chừng để lại đối số dở dang: không đưa cho ứng dụng chạy.
            if reason == "length" and not all(is_json(call.function.arguments) for call in calls):
                raise ProviderOutputError("output_token_limit", usage)
            return ProviderCompletion(answer or "", usage, "tool_calls", calls)
        if not isinstance(answer, str) or not answer.strip():
            code = "output_token_limit" if reason == "length" else "empty_completion"
            raise ProviderOutputError(code, usage)
        if reason not in ("stop", "length", "content_filter"):
            raise ValueError("Unexpected provider finish reason")
        if body.get("response_format"):
            answer = _strip_fence(answer)
        return ProviderCompletion(answer, usage, reason)


def _usage(raw) -> TokenUsage | None:
    if raw is None or raw.prompt_tokens is None or raw.completion_tokens is None:
        return None
    # LiteLLM điền cả hai bằng 0 khi hãng không trả usage.
    if raw.prompt_tokens == raw.completion_tokens == 0:
        return None
    return TokenUsage(
        prompt_tokens=raw.prompt_tokens,
        completion_tokens=raw.completion_tokens,
        total_tokens=raw.prompt_tokens + raw.completion_tokens,
    )
