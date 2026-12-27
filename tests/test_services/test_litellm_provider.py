"""F01's LiteLLM boundary limits token use and routes credentials to their own provider."""

import json
import socket
from importlib import import_module
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import httpx
import httpx2
import pytest
from packaging.requirements import Requirement

from src.services.litellm_provider import (
    GEMINI_ENDPOINT,
    OPENAI_ENDPOINT,
    LiteLLMProvider,
    ModelBinding,
    official_connections,
    official_vendor,
)
from src.services.prompt_classifier import classifier_reasoning_effort
from src.services.prompt_routing import ProviderCallError, ProviderOutputError, ProviderTimeoutError


@pytest.mark.parametrize(("endpoint", "secret_ref", "model", "vendor"), [
    (OPENAI_ENDPOINT, "OPENAI_API_KEY", "gpt-5-mini", "openai"),
    (GEMINI_ENDPOINT, "GEMINI_API_KEY", "gemini-3.5-flash-lite", "gemini"),
    (OPENAI_ENDPOINT, "GEMINI_API_KEY", "gpt-5-mini", None),
    (OPENAI_ENDPOINT, "AUTH_SECRET", "gpt-5-mini", None),
    ("https://api.openai.com.example.test/v1", "OPENAI_API_KEY", "gpt-5-mini", None),
    (GEMINI_ENDPOINT, "GEMINI_API_KEY", "openai/override", None),
    ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "qwen/qwen3.8-27b", "groq"),
    ("https://api.groq.com/openai/v1", "OPENAI_API_KEY", "qwen/qwen3.8-27b", None),
    ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "qwen/../../escape", None),
])
def test_official_binding(endpoint, secret_ref, model, vendor):
    assert official_vendor(endpoint, secret_ref, model) == vendor


@pytest.mark.asyncio
@pytest.mark.parametrize(("vendor", "model", "token_parameter", "endpoint"), [
    ("openai", "gpt-5-mini", "max_completion_tokens", OPENAI_ENDPOINT),
    ("gemini", "gemini-3.5-flash-lite", "max_tokens", GEMINI_ENDPOINT),
    ("groq", "qwen/qwen3.8-27b", "max_completion_tokens", "https://api.groq.com/openai/v1"),
])
async def test_litellm_call_uses_bound_model_caps_and_no_hidden_retries(monkeypatch, vendor, model, token_parameter, endpoint):
    calls = []

    async def complete(**options):
        calls.append(options)
        return SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content="Visible answer"), finish_reason="length"),
        ], usage=SimpleNamespace(prompt_tokens=9, completion_tokens=11))

    monkeypatch.setattr("litellm.acompletion", complete)
    binding = ModelBinding(vendor, model, "synthetic-secret", 1536, 8, 2048)
    adapter = LiteLLMProvider({"model_id": binding})
    payload = json.dumps({"messages": [{"role": "user", "content": "Question"}], "temperature": None})
    response = await adapter.invoke("model_id", payload)
    assert response.content == "Visible answer" and response.finish_reason == "length"
    assert response.usage.total_tokens == 20
    assert calls[0]["model"] == f"{vendor}/{model}"
    assert calls[0][token_parameter] == 1536
    assert calls[0]["api_base"] == endpoint
    assert calls[0]["timeout"] == 8
    assert calls[0]["max_retries"] == calls[0]["num_retries"] == 0
    assert calls[0]["no-log"]

    with pytest.raises(ValueError, match="token reservation"):
        await adapter.invoke("model_id", payload.replace("Question", "a" * 2100))
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("reason", "error"), [("length", "output_token_limit"), ("stop", "empty_completion")])
async def test_no_visible_completion_is_terminal_with_known_usage(monkeypatch, reason, error):
    async def complete(**_options):
        return SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content=None), finish_reason=reason),
        ], usage=SimpleNamespace(prompt_tokens=9, completion_tokens=11))

    monkeypatch.setattr("litellm.acompletion", complete)
    binding = ModelBinding("openai", "gpt-5-mini", "synthetic-secret", 1536, 8, 2048)
    adapter = LiteLLMProvider({"model_id": binding})
    payload = json.dumps({"messages": [{"role": "user", "content": "Question"}]})
    with pytest.raises(ProviderOutputError) as failure:
        await adapter.invoke("model_id", payload)
    assert failure.value.code == error
    assert failure.value.usage.total_tokens == 20



@pytest.mark.asyncio
async def test_gemini_sdk_preserves_api_version_and_output_cap(monkeypatch):
    # Reach LiteLLM's HTTP transformation with synthetic data, without the tokenizer download.
    sdk = import_module("litellm.main")
    monkeypatch.setattr(sdk, "_get_encoding", lambda: SimpleNamespace(encode=lambda text, **_: list(text.encode())))

    def deny_dns(*_args, **_kwargs):
        raise AssertionError("The SDK transport test must not use real network access")

    monkeypatch.setattr(socket, "getaddrinfo", deny_dns)
    calls = []

    def transport(response_type):
        async def send(_client, request, **_kwargs):
            calls.append(request.url.path)
            assert request.url.host == "generativelanguage.googleapis.com"
            assert request.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
            generation = json.loads(request.content)["generationConfig"]
            assert generation["max_output_tokens"] == 256
            assert "temperature" not in generation
            return response_type(200, request=request, json={
                "candidates": [{
                    "content": {"role": "model", "parts": [{"text": "Fixture reply"}]}, "finishReason": "STOP",
                }],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 11,
                                  "thoughtsTokenCount": 7, "totalTokenCount": 27},
            })

        return send

    for client in (httpx, httpx2):
        monkeypatch.setattr(client.AsyncClient, "send", transport(client.Response))

    binding = ModelBinding("gemini", "gemini-3.5-flash-lite", "synthetic-secret", 256, 8, 2048)
    usage_data = []
    adapter = LiteLLMProvider({"gemini_model": binding},
                              observe_usage=lambda usage, thoughts: usage_data.append((usage, thoughts)))
    payload = json.dumps({"messages": [{"role": "user", "content": "Question"}], "temperature": 0})
    response = await adapter.invoke("gemini_model", payload)
    assert response.content == "Fixture reply"
    assert response.usage.total_tokens == 27
    assert response.usage.completion_tokens == 18
    assert usage_data == [(response.usage, 7)]
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("vendor", "model", "override", "expected"), [
    ("openai", "gpt-5-mini", None, "minimal"),
    ("openai", "gpt-5-mini", "none", "minimal"),
    ("openai", "gpt-5-nano", "none", "minimal"),
    ("openai", "gpt-5.4-mini", None, "low"),
    ("openai", "gpt-5.4-mini", "none", "none"),
    ("groq", "openai/gpt-oss-120b", "medium", "medium"),
    ("groq", "openai/gpt-oss-120b", None, "low"),
    ("groq", "openai/gpt-oss-20b", None, "low"),
    ("groq", "qwen/qwen3.8-27b", None, "none"),
    # Gemini 4 (router IRT) mặc định suy nghĩ rất lâu: đo 48 s không đặt so với 2–8 s ở mức thấp.
    ("gemini", "gemini-4-hydrogen", None, "minimal"),
    ("gemini", "gemini-3.5-flash-lite", None, "minimal"),
])
async def test_reasoning_effort_is_one_the_model_accepts(monkeypatch, vendor, model, override, expected):
    calls = []

    async def complete(**options):
        calls.append(options)
        return SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content="Visible answer"), finish_reason="stop"),
        ], usage=None)

    monkeypatch.setattr("litellm.acompletion", complete)
    binding = ModelBinding(vendor, model, "synthetic-secret", 256, 8, 2048, reasoning_effort=override)
    await LiteLLMProvider({"model_id": binding}).invoke(
        "model_id", json.dumps({"messages": [{"role": "user", "content": "Question"}]}))
    assert calls[0].get("reasoning_effort") == expected
    # LiteLLM tự từ chối tham số model không hỗ trợ trước khi gửi: kiểm bằng bảng mapping đi kèm, không dùng mạng.
    if expected is not None and not model.startswith("qwen/"):
        get_params = import_module("litellm.utils").get_optional_params
        get_params(model=model, custom_llm_provider=vendor, reasoning_effort=expected)


@pytest.mark.parametrize(("model", "effort"), [
    ("gpt-5-nano-2025-08-07", "minimal"), ("gpt-5.4-nano-2026-03-17", "none"),
])
def test_classifier_reasoning_effort_matches_the_model_family(model, effort):
    assert classifier_reasoning_effort(model) == effort


def test_catalog_verifier_sets_reasoning_effort_for_openai_and_qwen(monkeypatch):
    from datetime import UTC, datetime
    from decimal import Decimal

    from src.models.policy import Model, ModelPrice, Provider
    from src.services.catalog_verification import CatalogVerifier

    captured = []

    class _FakeResponse:
        is_success = True

        def json(self):
            return {"choices": [{"message": {"content": "OK"}}]}

    def fake_request(_self, _provider, _vendor, _method, _path, _field, *, json=None, **_kwargs):
        captured.append(json)
        return _FakeResponse().json()

    monkeypatch.setattr(CatalogVerifier, "_request", fake_request)
    verifier = CatalogVerifier()
    now = datetime.now(UTC)

    openai_provider = Provider(
        id="p1", name="OpenAI", base_url=OPENAI_ENDPOINT, secret_ref="OPENAI_API_KEY",
        kind="external", status="active", created_at=now, verified_at=now,
    )
    gpt54 = Model(
        id="m1", provider_id="p1", model_name="gpt-5.4-mini", enabled=True, context_limit=4096,
        capabilities={"chat": True, "max_output_tokens": 512},
        prices=[ModelPrice(price_in=Decimal("0.75"), price_out=Decimal("4.50"), effective_from=now)],
        created_at=now,
    )
    verifier.verify_model(openai_provider, gpt54)
    verifier.verify_model(openai_provider, gpt54.model_copy(update={"model_name": "gpt-6-luna"}))

    groq_provider = Provider(
        id="p2", name="Groq", base_url="https://api.groq.com/openai/v1", secret_ref="GROQ_API_KEY",
        kind="external", status="active", created_at=now, verified_at=now,
    )
    qwen = Model(
        id="m2", provider_id="p2", model_name="qwen/qwen3.8-27b", enabled=True, context_limit=4096,
        capabilities={"chat": True, "max_output_tokens": 512},
        prices=[ModelPrice(price_in=Decimal("0.20"), price_out=Decimal("0.60"), effective_from=now)],
        created_at=now,
    )
    verifier.verify_model(groq_provider, qwen)

    assert captured[0]["reasoning_effort"] == "none"
    assert captured[1]["reasoning_effort"] == "none"
    assert captured[1]["max_completion_tokens"] == 512
    assert "max_tokens" not in captured[1]
    assert captured[2]["reasoning_effort"] == "none"


@pytest.mark.asyncio
async def test_litellm_network_timeout_preserves_unknown_usage(monkeypatch):
    from src.services.prompt_routing import ProviderTimeoutError

    async def complete(**_options):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr("litellm.acompletion", complete)
    binding = ModelBinding("openai", "gpt-5.4-mini", "synthetic-secret", 512, 10, 2048)
    adapter = LiteLLMProvider({"m1": binding})
    payload = json.dumps({"messages": [{"role": "user", "content": "Hi"}], "temperature": 0})
    with pytest.raises(ProviderTimeoutError) as failure:
        await adapter.invoke("m1", payload)
    assert failure.value.usage is None


_VENDOR_MODELS = {"openai": "gpt-5-mini", "gemini": "gemini-3.5-flash-lite", "groq": "qwen/qwen3.8-27b"}


def _fake_transport(monkeypatch, behaviour):
    """Cho LiteLLM chạy tới lớp HTTP với phản hồi giả; chặn mọi truy cập mạng thật."""
    sdk = import_module("litellm.main")
    monkeypatch.setattr(sdk, "_get_encoding", lambda: SimpleNamespace(encode=lambda text, **_: list(text.encode())))

    def deny_dns(*_args, **_kwargs):
        raise AssertionError("The SDK transport test must not use real network access")

    monkeypatch.setattr(socket, "getaddrinfo", deny_dns)

    def transport(module):
        async def send(_client, request, **_kwargs):
            return behaviour(module, request)

        return send

    for module in (httpx, httpx2):
        monkeypatch.setattr(module.AsyncClient, "send", transport(module))


@pytest.mark.asyncio
@pytest.mark.parametrize(("vendor", "model"), [
    ("deepseek", "deepseek-v4-flash"), ("gemini", "gemini-3.5-flash-lite"),
])
async def test_missing_usage_keeps_answer_without_reporting_zero(monkeypatch, vendor, model):
    messages = [{"role": "user", "content": "Question"}]

    def response(module, request):
        body = json.loads(request.content)
        if vendor == "gemini":
            assert body["contents"] == [{"role": "user", "parts": [{"text": "Question"}]}]
            return module.Response(200, request=request, json={
                "candidates": [{
                    "content": {"role": "model", "parts": [{"text": "OK"}]}, "finishReason": "STOP",
                }],
            })
        assert body["messages"] == messages
        return module.Response(200, request=request, json={
            "id": "fixture", "object": "chat.completion", "created": 1, "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
        })

    _fake_transport(monkeypatch, response)
    binding = ModelBinding(vendor, model, "synthetic-secret", 256, 8, 2048)
    observed = []
    adapter = LiteLLMProvider({"m1": binding}, observe_usage=lambda usage, thoughts: observed.append(usage))
    result = await adapter.invoke("m1", json.dumps({"messages": messages}))
    assert result.content == "OK" and result.usage is None
    assert observed == []


async def _gemini_body(monkeypatch, model, **options):
    bodies = []

    def response(module, request):
        bodies.append(json.loads(request.content))
        return module.Response(200, request=request, json={
            "candidates": [{
                "content": {"role": "model", "parts": [{"text": "{}"}]}, "finishReason": "STOP",
            }],
            "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 1, "totalTokenCount": 10},
        })

    _fake_transport(monkeypatch, response)
    binding = ModelBinding("gemini", model, "synthetic-secret", 256, 8, 2048)
    payload = json.dumps({"messages": [
        {"role": "system", "content": "Trả lời ngắn gọn."},
        {"role": "user", "content": "Mấy giờ rồi?"},
    ], "temperature": 0.3, **options})
    result = await LiteLLMProvider({"m1": binding}).invoke("m1", payload)
    assert result.content == "{}"
    assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (9, 1)
    [body] = bodies
    return body


@pytest.mark.asyncio
async def test_gemini_tool_keeps_strict_parameter_and_replaces_empty_enum_values(monkeypatch):
    parameters = {"type": "object", "required": ["strict"], "properties": {
        "strict": {"type": "boolean"},
        "unit": {"type": "string", "enum": ["C", ""]},
        "city": {"anyOf": [{"type": "string", "enum": ["", "Huế"]}, {"type": "integer"}]},
    }}
    function = {"name": "get_weather", "strict": True, "parameters": parameters}
    body = await _gemini_body(monkeypatch, "gemini-4-neon", tools=[{"type": "function", "function": function}])
    [declaration] = body["tools"][0]["function_declarations"]
    assert "strict" not in declaration
    assert declaration["parameters"]["required"] == ["strict"]
    properties = declaration["parameters"]["properties"]
    assert properties["strict"] == {"type": "boolean"}
    assert properties["unit"]["enum"] == ["C", None]
    assert properties["city"]["anyOf"][0]["enum"] == [None, "Huế"]


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["gemini-4-neon", "gemini-4-carbon", "gemini-5-test", "gemini-4-hydrogen"])
async def test_gemini_keeps_system_instruction_out_of_contents(monkeypatch, model):
    body = await _gemini_body(monkeypatch, model)
    assert body["system_instruction"] == {"parts": [{"text": "Trả lời ngắn gọn."}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "Mấy giờ rồi?"}]}]


@pytest.mark.asyncio
async def test_gemini_version_does_not_overwrite_known_model(monkeypatch):
    import litellm

    key = "gemini/gemini-4-hydrogen"
    original = litellm.model_cost[key]
    body = await _gemini_body(monkeypatch, "gemini-4-hydrogen-001")
    assert body["system_instruction"] == {"parts": [{"text": "Trả lời ngắn gọn."}]}
    assert litellm.model_cost[key] is original


@pytest.mark.asyncio
@pytest.mark.parametrize("with_tools", [False, True])
async def test_gemini_neon_matches_hydrogen_on_wire(monkeypatch, with_tools):
    schema = {"type": "object", "properties": {"hour": {"type": "integer"}}}
    options = {
        "tools": [{"type": "function", "function": {"name": "get_time"}}],
        "tool_choice": "required",
        "response_format": {"type": "json_schema", "json_schema": {"name": "time", "schema": schema}},
    } if with_tools else {}
    hydrogen = await _gemini_body(monkeypatch, "gemini-4-hydrogen", **options)
    neon = await _gemini_body(monkeypatch, "gemini-4-neon", **options)
    assert neon == hydrogen
    generation = hydrogen["generationConfig"]
    assert generation["thinkingConfig"] == {"includeThoughts": True, "thinkingLevel": "low"}
    assert generation["temperature"] == 0.3
    if with_tools:
        assert hydrogen["tools"][0]["function_declarations"][0]["name"] == "get_time"
        assert generation["response_json_schema"] == schema


async def _failure(vendor):
    model = _VENDOR_MODELS[vendor]
    adapter = LiteLLMProvider({"m1": ModelBinding(vendor, model, "synthetic-secret", 256, 8, 2048)})
    payload = json.dumps({"messages": [{"role": "user", "content": "Question"}]})
    with pytest.raises(Exception) as failure:  # noqa: PT011 — mỗi ca tự kiểm lớp lỗi
        await adapter.invoke("m1", payload)
    return failure.value


def _status_reply(status, message="synthetic upstream detail", code="synthetic", error_type="synthetic"):
    def behaviour(module, request):
        sent = json.loads(request.content)
        assert sent.get("messages") or sent.get("contents")
        body = {"error": {"message": message, "code": code, "type": error_type}}
        return module.Response(status, request=request, json=body)

    return behaviour


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor", sorted(_VENDOR_MODELS))
@pytest.mark.parametrize(("status", "kind"), [
    (402, "rate_limited"), (429, "rate_limited"), (500, "server_error"), (502, "server_error"), (503, "server_error"),
    (529, "server_error"), (400, "bad_request"), (401, "auth"), (403, "auth"), (404, "bad_request"),
    (422, "bad_request"),
])
async def test_provider_http_status_maps_to_public_error_kind(monkeypatch, vendor, status, kind):
    _fake_transport(monkeypatch, _status_reply(status))
    error = await _failure(vendor)
    assert isinstance(error, ProviderCallError)
    assert (error.kind, error.status_code) == (kind, status)
    # Lượt bị từ chối trước khi sinh nội dung có usage bằng 0; lỗi khác để chưa rõ.
    assert (error.usage.total_tokens == 0) if status in (402, 429, 503) else (error.usage is None)
    assert "synthetic" not in str(error) and error.__cause__ is None


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor", sorted(_VENDOR_MODELS))
@pytest.mark.parametrize("failure", ["ConnectError", "ReadError", "RemoteProtocolError"])
async def test_transport_failure_is_a_connection_error(monkeypatch, vendor, failure):
    def behaviour(module, request):
        raise getattr(module, failure)("synthetic transport failure", request=request)

    _fake_transport(monkeypatch, behaviour)
    error = await _failure(vendor)
    assert isinstance(error, ProviderCallError)
    # LiteLLM gắn mã 500 cho lỗi này; không được coi là phản hồi 5xx của provider.
    assert (error.kind, error.status_code, error.usage) == ("connection", None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor", sorted(_VENDOR_MODELS))
@pytest.mark.parametrize("failure", [408, 504, "ReadTimeout"])
async def test_provider_timeouts_stay_timeouts(monkeypatch, vendor, failure):
    def behaviour(module, request):
        if failure == "ReadTimeout":
            raise module.ReadTimeout("synthetic timeout", request=request)
        return _status_reply(failure)(module, request)

    _fake_transport(monkeypatch, behaviour)
    error = await _failure(vendor)
    assert isinstance(error, ProviderTimeoutError) and error.usage is None


@pytest.mark.asyncio
@pytest.mark.parametrize("vendor", sorted(_VENDOR_MODELS))
async def test_local_processing_failure_is_not_given_a_retryable_kind(monkeypatch, vendor):
    def behaviour(_module, _request):
        raise KeyError("synthetic programming error")

    _fake_transport(monkeypatch, behaviour)
    error = await _failure(vendor)
    assert not isinstance(error, ProviderCallError | ProviderTimeoutError)


@pytest.mark.asyncio
async def test_content_policy_rejection_is_a_content_error(monkeypatch):
    message = "Your request was rejected as a result of our safety system. content_policy_violation"
    _fake_transport(monkeypatch, _status_reply(400, message, "content_policy_violation", "invalid_request_error"))
    error = await _failure("groq")
    assert isinstance(error, ProviderCallError) and error.kind == "content"

def test_httpx2_is_a_direct_runtime_requirement():
    lines = (Path(__file__).resolve().parents[2] / "requirements.txt").read_text(encoding="utf-8").splitlines()
    direct = [Requirement(line.partition("#")[0].strip()) for line in lines if line.strip().startswith("httpx2")]
    assert len(direct) == 1 and direct[0].marker is None
    assert version("httpx2") in direct[0].specifier


@pytest.mark.asyncio
async def test_luna_runtime_sends_completion_cap_and_none_effort_on_wire(monkeypatch):
    def response(module, request):
        body = json.loads(request.content)
        assert body["model"] == "gpt-6-luna"
        assert body["max_completion_tokens"] == 256
        assert body["reasoning_effort"] == "none"
        assert "max_tokens" not in body
        assert "temperature" not in body
        return module.Response(200, request=request, json={
            "id": "fixture", "object": "chat.completion", "created": 1, "model": "gpt-6-luna",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11},
        })

    _fake_transport(monkeypatch, response)
    binding = ModelBinding("openai", "gpt-6-luna", "synthetic-secret", 256, 8, 2048)
    payload = json.dumps({"messages": [{"role": "user", "content": "Question"}], "temperature": .1})
    result = await LiteLLMProvider({"luna": binding}).invoke("luna", payload)
    assert result.content == "OK" and result.usage.total_tokens == 11


@pytest.mark.asyncio
@pytest.mark.parametrize(("vendor", "model", "override"), [
    ("anthropic", "claude-haiku-5-5", None),
    ("anthropic", "claude-haiku-5-5", "none"),
    ("deepseek", "deepseek-v4-flash", None),
    ("openai", "gpt-6.2-sol", None),
])
async def test_claude_thinking_is_disabled_only_for_anthropic(monkeypatch, vendor, model, override):
    """Hồi quy 10/12: Haiku 5.5 suy nghĩ ẩn tới hết max_tokens rồi trả nội dung rỗng (OUTPUT_TOKEN_LIMIT)."""
    calls = []

    async def complete(**options):
        calls.append(options)
        return SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(content="Visible answer"), finish_reason="stop"),
        ], usage=None)

    monkeypatch.setattr("litellm.acompletion", complete)
    binding = ModelBinding(vendor, model, "synthetic-secret", 256, 8, 2048, reasoning_effort=override)
    await LiteLLMProvider({"model_id": binding}).invoke(
        "model_id", json.dumps({"messages": [{"role": "user", "content": "Question"}]}))
    if vendor == "anthropic":
        assert calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
        assert "reasoning_effort" not in calls[0]
        assert calls[0]["model"] == f"openai/{model}"
    else:
        assert "extra_body" not in calls[0]


def test_official_connections_list_every_vendor_with_its_own_key():
    connections = official_connections()
    assert set(connections) == {"openai", "gemini", "groq", "anthropic", "deepseek", "alibaba"}
    for vendor, connection in connections.items():
        assert official_vendor(connection["base_url"], connection["secret_ref"], "some-model") == vendor


def test_official_connection_key_of_another_vendor_is_refused():
    connections = official_connections()
    anthropic, deepseek = connections["anthropic"], connections["deepseek"]
    assert official_vendor(anthropic["base_url"], deepseek["secret_ref"], "claude-haiku-5-5") is None
    assert official_vendor(deepseek["base_url"], anthropic["secret_ref"], "deepseek-v4-flash") is None
