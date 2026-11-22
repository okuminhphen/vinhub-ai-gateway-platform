"""Official endpoints, quota mapping and output checks for F03 probes."""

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
