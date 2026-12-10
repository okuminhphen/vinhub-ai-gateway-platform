"""Official endpoints, quota mapping and output checks for F03 probes."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from src.config import Settings
from src.models.policy import Model, ModelPrice, Provider
from src.services.catalog_verification import CatalogVerifier
from src.services.policy_store import PolicyError

NOW = datetime(2026, 11, 23, tzinfo=UTC)


@pytest.fixture
def provider(monkeypatch):
    settings = Settings(_env_file=None, gemini_api_key="synthetic-gemini-verification")
    monkeypatch.setattr("src.services.catalog_verification.get_settings", lambda: settings)
    return Provider(
        id="gemini", name="Gemini", kind="external", status="active",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        secret_ref="GEMINI_API_KEY", created_at=NOW,
    )


@pytest.mark.parametrize(("status", "payload", "code", "retryable"), [
    (400, {"error": {"details": [{"reason": "API_KEY_INVALID"}]}}, "CREDENTIAL_INVALID", False),
    (403, {"error": {"status": "PERMISSION_DENIED"}}, "PROVIDER_PERMISSION_DENIED", False),
    (429, {"error": {"status": "RESOURCE_EXHAUSTED"}}, "PROVIDER_QUOTA_EXCEEDED", False),
    (429, {"error": {"details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo"}]}},
     "PROVIDER_RATE_LIMITED", True),
    (503, {"error": {"status": "UNAVAILABLE"}}, "PROVIDER_UNAVAILABLE", True),
])
def test_maps_gemini_errors_without_upstream_payload(provider, status, payload, code, retryable):
    verifier = CatalogVerifier(httpx.MockTransport(lambda _: httpx.Response(status, json=payload)))
    with pytest.raises(PolicyError) as failure:
        verifier.verify_provider(provider)
    assert failure.value.code == code
    assert failure.value.details == {"field": "secret_ref", "retryable": retryable}


def test_official_endpoint_check_rejects_mismatch_and_does_not_follow_redirects(provider):
    calls = []

    def upstream(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"Location": "https://untrusted.invalid/elsewhere"})

    verifier = CatalogVerifier(httpx.MockTransport(upstream))
    for changed in (
        {"base_url": "https://generativelanguage.googleapis.com.invalid/v1beta"},
        {"secret_ref": "OPENAI_API_KEY"},
        {"kind": "internal"},
    ):
        with pytest.raises(PolicyError, match="OpenAI"):
            verifier.verify_provider(provider.model_copy(update=changed))
    assert not calls
    with pytest.raises(PolicyError) as redirected:
        verifier.verify_provider(provider)
    assert redirected.value.code == "PROVIDER_UNAVAILABLE"
    assert calls == ["generativelanguage.googleapis.com"]


@pytest.mark.parametrize("recovers", [True, False])
def test_gemini_model_probe_retries_high_demand_once(provider, monkeypatch, recovers):
    calls = []
    delays = []
    monkeypatch.setattr("src.services.catalog_verification.sleep", delays.append, raising=False)

    def upstream(request):
        calls.append(request.url.path)
        if recovers and len(calls) == 2:
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})
        return httpx.Response(503, json={"error": {
            "status": "UNAVAILABLE", "message": "This model is currently experiencing high demand. Synthetic details.",
        }})

    model = Model(
        id="model_gemini", provider_id=provider.id, model_name="gemini-3.6-flash", enabled=True,
        context_limit=1048576, capabilities={"max_output_tokens": 256},
        prices=[ModelPrice(price_in="0.75", price_out="3.75", effective_from=NOW)], created_at=NOW,
    )
    verifier = CatalogVerifier(httpx.MockTransport(upstream))
    if recovers:
        verifier.verify_model(provider, model)
    else:
        with pytest.raises(PolicyError) as rejected:
            verifier.verify_model(provider, model)
        assert rejected.value.code == "PROVIDER_OVERLOADED"
        assert rejected.value.status == 503
        assert rejected.value.details == {"field": "model_name", "retryable": True}
        assert "Synthetic details" not in str(rejected.value)
    assert calls == ["/v1beta/models/gemini-3.6-flash:generateContent"] * 2
    assert delays == [1]


def test_rejects_model_path_segments_and_does_not_verify_gemini_thoughts_only(provider):
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "private thought", "thought": True}]}}],
        })

    verifier = CatalogVerifier(httpx.MockTransport(upstream))
    model = Model(
        id="model_gemini", provider_id=provider.id, model_name="../outside", enabled=True,
        context_limit=8192, capabilities={"max_output_tokens": 1536},
        prices=[ModelPrice(price_in="1", price_out="2", effective_from=NOW)], created_at=NOW,
    )
    with pytest.raises(PolicyError) as invalid:
        verifier.verify_model(provider, model)
    assert invalid.value.code == "MODEL_UNAVAILABLE"
    assert not calls
    with pytest.raises(PolicyError) as empty:
        verifier.verify_model(provider, model.model_copy(update={"model_name": "gemini-3-flash-preview"}))
    assert empty.value.code == "MODEL_PROBE_FAILED"
    assert calls == ["/v1beta/models/gemini-3-flash-preview:generateContent"]


@pytest.mark.parametrize(("model_name", "reasoning_effort"), [
    ("qwen/qwen3.8-27b", "none"),
    ("openai/gpt-oss-120b", "low"),
])
def test_groq_model_listing_and_probe_use_official_endpoint_and_bearer_key(
    provider, monkeypatch, model_name, reasoning_effort,
):
    settings = Settings(_env_file=None, openai_api_key="other-key", groq_api_key="synthetic-groq-key")
    monkeypatch.setattr("src.services.catalog_verification.get_settings", lambda: settings)
    groq = provider.model_copy(update={
        "base_url": "https://api.groq.com/openai/v1", "secret_ref": "GROQ_API_KEY",
    })
    model = Model(
        id="model_groq", provider_id=groq.id, model_name=model_name, enabled=True,
        context_limit=131072, capabilities={"max_output_tokens": 256},
        prices=[ModelPrice(price_in="0.80", price_out="4", effective_from=NOW)], created_at=NOW,
    )
    calls = []

    def upstream(request):
        assert request.url.host == "api.groq.com"
        assert request.headers["authorization"] == "Bearer synthetic-groq-key"
        calls.append(request.url.path)
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": model.model_name}, {"id": "../../outside"}]})
        body = json.loads(request.content)
        assert body["model"] == model.model_name
        assert body["max_completion_tokens"] == 256
        assert body["reasoning_effort"] == reasoning_effort
        assert body["messages"] == [{"role": "user", "content": "Reply with OK only."}]
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    verifier = CatalogVerifier(httpx.MockTransport(upstream))
    verifier.verify_provider(groq)
    assert verifier.available_model_ids(groq) == [model.model_name]
    verifier.verify_model(groq, model)
    assert calls == ["/openai/v1/models", "/openai/v1/models", "/openai/v1/chat/completions"]


@pytest.mark.parametrize("model_name", ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-5.6-luna"])
def test_openai_probe_uses_max_completion_tokens_for_every_model(provider, monkeypatch, model_name):
    """Hồi quy 10/12: gpt-6.2-* trả 400 với max_tokens nên lượt gọi thử luôn báo MODEL_PROBE_FAILED."""
    settings = Settings(_env_file=None, openai_api_key="synthetic-openai-key")
    monkeypatch.setattr("src.services.catalog_verification.get_settings", lambda: settings)
    openai = provider.model_copy(update={"base_url": "https://api.openai.com/v1", "secret_ref": "OPENAI_API_KEY"})
    model = Model(
        id="model_openai", provider_id=openai.id, model_name=model_name, enabled=True,
        context_limit=128000, capabilities={"max_output_tokens": 8192},
        prices=[ModelPrice(price_in="1.75", price_out="14", effective_from=NOW)], created_at=NOW,
    )
    bodies = []

    def upstream(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": model_name}]})
        body = json.loads(request.content)
        bodies.append(body)
        if "max_tokens" in body:
            return httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'max_tokens'"}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    CatalogVerifier(httpx.MockTransport(upstream)).verify_model(openai, model)
    assert bodies[0]["max_completion_tokens"] == 1536
    assert "max_tokens" not in bodies[0]


@pytest.mark.parametrize(("model_name", "level"), [
    ("gemini-4-hydrogen", "LOW"), ("gemini-4-carbon", "LOW"), ("gemini-3.1-flash-lite", "MINIMAL"), ("gemini-3-pro", "LOW"),
])
def test_gemini_probe_caps_thinking_for_gemini_3_and_4(provider, model_name, level):
    """Hồi quy 10/12: Gemini 4 không giới hạn suy luận nên lượt gọi thử quá 8 s (PROVIDER_TIMEOUT)."""
    bodies = []

    def upstream(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})

    model = Model(
        id="model_gemini", provider_id=provider.id, model_name=model_name, enabled=True,
        context_limit=1048576, capabilities={"max_output_tokens": 8192},
        prices=[ModelPrice(price_in="0.3", price_out="2.5", effective_from=NOW)], created_at=NOW,
    )
    CatalogVerifier(httpx.MockTransport(upstream)).verify_model(provider, model)
    assert bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": level}
