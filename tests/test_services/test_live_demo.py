import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import APITimeoutError, RateLimitError

from src.core.config import Settings
from src.gateway.live_demo import LiveDemoSettings, OpenAIDemoProvider, validate_demo
from src.models.observability import TokenUsage


def config(**changes):
    values = dict(_env_file=None, app_id="app_demo", model="test-model",
                  price_in="0.15", price_out="0.60")
    return LiveDemoSettings(**(values | changes))


def test_demo_requires_development_postgres_secret_and_confirmations():
    base = dict(_env_file=None, app_env="development", database_url="postgresql://localhost/test",
                auth_secret="s" * 40, openai_api_key="synthetic-key")
    ready = config(quota_confirmed=True, egress_confirmed=True)
    validate_demo(Settings(**base), ready)
    for change in (dict(app_env="production"), dict(database_url="sqlite:///test.db"),
                   dict(openai_api_key=""), dict(auth_secret="short"),
                   dict(auth_secret="change-me-to-a-long-random-string")):
        with pytest.raises(ValueError):
            validate_demo(Settings(**(base | change)), ready)
    with pytest.raises(ValueError):
        validate_demo(Settings(**base), config())


@pytest.mark.parametrize("field,value", [("price_in", "-1"), ("price_out", "NaN"),
                                        ("max_cost_usd", "0.000001"),
                                        ("max_input_tokens", 0)])
def test_demo_rejects_invalid_budget(field, value):
    with pytest.raises(ValueError):
        config(**{field: value})


@pytest.mark.parametrize(("requested", "expected"), [(None, 256), (16, 16), (300, 256)])
async def test_provider_caps_output_and_preserves_usage_without_retries(requested, expected):
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="120 minutes"), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3, total_tokens=13),
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=response))))
    provider = OpenAIDemoProvider(config(), client)
    payload = {"messages": [{"role": "user", "content": "Convert 2 hours"}], "temperature": None}
    if requested is not None:
        payload["max_output_tokens"] = requested
    result = await provider.invoke("model_demo", json.dumps(payload))
    assert result.content == "120 minutes"
    assert result.usage == TokenUsage(prompt_tokens=10, completion_tokens=3, total_tokens=13)
    assert client.chat.completions.create.await_args.kwargs["max_completion_tokens"] == expected
    assert "temperature" not in client.chat.completions.create.await_args.kwargs
    assert client.chat.completions.create.await_count == 1


async def test_provider_rejects_oversized_payload_before_sdk_call():
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock())))
    provider = OpenAIDemoProvider(config(), client)
    with pytest.raises(ValueError):
        await provider.invoke("model_demo", json.dumps({"messages": [{"role": "user", "content": "x" * 3000}]}))
    client.chat.completions.create.assert_not_called()


async def test_provider_timeout_is_typed_and_never_retried():
    from src.gateway.prompt_routing import ProviderTimeoutError
    error = APITimeoutError(request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    create = AsyncMock(side_effect=error)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    with pytest.raises(ProviderTimeoutError):
        await OpenAIDemoProvider(config(), client).invoke(
            "model_demo", json.dumps({"messages": [{"role": "user", "content": "Test"}]})
        )
    assert create.await_count == 1


async def test_provider_quota_failure_logs_only_safe_metadata(caplog):
    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    error = RateLimitError("sensitive provider diagnostic", response=response,
                           body={"code": "insufficient_quota", "message": "synthetic-secret"})
    create = AsyncMock(side_effect=error)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    with pytest.raises(ValueError, match="provider rejected"):
        await OpenAIDemoProvider(config(), client).invoke(
            "model_demo", json.dumps({"messages": [{"role": "user", "content": "Test"}]})
        )
    assert create.await_count == 1
    assert "insufficient_quota" in caplog.text
    assert "synthetic-secret" not in caplog.text and "sensitive provider diagnostic" not in caplog.text


def test_hard_model_must_differ_and_fit_the_request_budget():
    ready = config(hard_model="strong-model", hard_price_in="0.25", hard_price_out="2.00")
    assert ready.hard_reserved_cost > 0
    with pytest.raises(ValueError):
        config(hard_model="test-model", hard_price_in="0.25", hard_price_out="2.00")
    with pytest.raises(ValueError):
        config(hard_model="strong-model", hard_price_in="3", hard_price_out="30")
    with pytest.raises(ValueError):
        config(classifier_timeout_ms=5000, attempt_timeout_ms=4000, request_timeout_ms=5000)


def test_demo_requires_confirmed_hard_model_prices():
    base = Settings(_env_file=None, app_env="development", database_url="postgresql://localhost/test",
                    auth_secret="s" * 40, openai_api_key="synthetic-key")
    with pytest.raises(ValueError, match="hard model prices"):
        validate_demo(base, config(quota_confirmed=True, egress_confirmed=True, hard_model="strong-model"))


def test_demo_requires_classifier_prices_so_request_cost_stays_complete():
    base = Settings(_env_file=None, app_env="development", database_url="postgresql://localhost/test",
                    auth_secret="s" * 40, openai_api_key="synthetic-key")
    ready = {
        "quota_confirmed": True, "egress_confirmed": True, "classifier_model": "gpt-5-nano",
        "price_in": "0.15", "price_out": "0.60",
        "hard_model": "strong-model", "hard_price_in": "0.25", "hard_price_out": "2.00",
    }
    with pytest.raises(ValueError, match="classifier prices"):
        validate_demo(base, config(**ready, classifier_price_in=Decimal("0.05")))
    validate_demo(base, config(**ready, classifier_price_in=Decimal("0.05"), classifier_price_out=Decimal("0.40")))


async def test_provider_calls_the_model_mapped_to_the_catalog_id():
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="OK"), finish_reason="stop")], usage=None,
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=response))))
    provider = OpenAIDemoProvider(config(), client, {"openai-a": "test-model", "openai-b": "strong-model"})
    payload = json.dumps({"messages": [{"role": "user", "content": "Hi"}], "temperature": None})
    await provider.invoke("openai-b", payload)
    assert client.chat.completions.create.await_args.kwargs["model"] == "strong-model"


async def test_fault_injection_times_out_only_the_first_armed_attempt():
    from src.gateway.live_demo import FaultInjectingProvider, arm_fault, fault_fired, reset_fault
    from src.gateway.prompt_routing import ProviderTimeoutError

    inner = SimpleNamespace(invoke=AsyncMock(return_value="real answer"))
    provider = FaultInjectingProvider(inner, delay_ms=0)
    token = arm_fault(True)
    try:
        with pytest.raises(ProviderTimeoutError):
            await provider.invoke("first", "{}")
        assert fault_fired()
        assert await provider.invoke("second", "{}") == "real answer"
    finally:
        reset_fault(token)
    token = arm_fault(False)
    try:
        assert await provider.invoke("first", "{}") == "real answer"
        assert not fault_fired()
    finally:
        reset_fault(token)
    assert [call.args[0] for call in inner.invoke.await_args_list] == ["second", "first"]


def _completion_client(content, finish_reason="stop"):
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)],
        usage=SimpleNamespace(prompt_tokens=22, completion_tokens=256, total_tokens=278),
    )
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=response))))


async def test_hard_model_uses_its_own_output_cap():
    client = _completion_client("Use PostgreSQL.")
    names = {"openai-a": "test-model", "openai-b": "strong-model"}
    hard = config(hard_model="strong-model", hard_price_in="0.25", hard_price_out="2.00")
    provider = OpenAIDemoProvider(hard, client, names)
    payload = json.dumps({"messages": [{"role": "user", "content": "Compare"}], "temperature": None})
    await provider.invoke("openai-b", payload)
    assert client.chat.completions.create.await_args.kwargs["max_completion_tokens"] == 1536
    await provider.invoke("openai-a", payload)
    assert client.chat.completions.create.await_args.kwargs["max_completion_tokens"] == 256


@pytest.mark.parametrize("content", ["", "   "])
async def test_blank_completion_cut_by_reasoning_is_a_provider_error(content):
    # Regression: gpt-5-mini spent the whole 256-token cap on reasoning and the Playground showed a blank answer.
    provider = OpenAIDemoProvider(config(), _completion_client(content, "length"))
    payload = json.dumps({"messages": [{"role": "user", "content": "Compare"}], "temperature": None})
    with pytest.raises(ValueError):
        await provider.invoke("model_demo", payload)
