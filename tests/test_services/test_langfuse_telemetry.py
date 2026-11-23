"""Tests for Milestone 2: Langfuse staging telemetry exporter, metadata allowlist, and fault isolation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import get_store
from src.api.observability import ObservabilitySources
from src.main import app
from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import ModelPrice, TokenUsage
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.applications import seed_store
from src.services.gateway import Gateway
from src.services.langfuse_telemetry import (
    LangfuseHttpSink,
    LangfuseSettings,
    LangfuseTelemetryExporter,
    LangfuseTracePayload,
    build_langfuse_payload,
)
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.prompt_classifier import LLMClassification
from src.services.prompt_routing import ProviderTimeoutError


class RecordingSink:
    def __init__(self) -> None:
        self.payloads: list[LangfuseTracePayload] = []
        self.closed = False

    def send(self, payload: LangfuseTracePayload) -> None:
        self.payloads.append(payload)

    def close(self) -> None:
        self.closed = True


class FailingSink:
    def __init__(self) -> None:
        self.calls = 0

    def send(self, payload: LangfuseTracePayload) -> None:
        self.calls += 1
        raise httpx.ConnectError("simulated Langfuse staging outage")

    def close(self) -> None:
        pass


class StubClassifier:
    model = "gpt-4o-mini"

    def __init__(self, result: LLMClassification) -> None:
        self.result = result

    async def classify(self, prompt: str) -> LLMClassification:
        return self.result


class FallbackStubProvider:
    def __init__(self, *, fail_first: bool = False) -> None:
        self.fail_first = fail_first
        self.received: list[tuple[str, str]] = []

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        self.received.append((model_id, payload))
        if self.fail_first and model_id == "model_strong":
            raise ProviderTimeoutError("simulated primary timeout")
        return ProviderCompletion(
            "Sensitive reply mentioning reply.user@corp.example and sk-reply-SECRETKEY999",
            usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
        )


def _policy(app_id: str = "app_001") -> PolicySnapshot:
    return PolicySnapshot(
        version="policy_v1",
        app_id=app_id,
        models=(
            ModelCandidate("model_strong", "prov_a", True, 5000, 1.0),
            ModelCandidate("model_fast", "prov_b", True, 5000, 0.5),
        ),
        routes={
            "easy": ("model_fast", "model_strong"),
            "medium": ("model_strong", "model_fast"),
            "hard": ("model_strong", "model_fast"),
        },
        uncertain_difficulty="hard",
        max_latency_ms=15000,
        max_cost_units=10.0,
        allow_external_egress=True,
    )


def _pricing() -> VersionedPricing:
    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    return VersionedPricing((
        ModelPrice(
            id=1, model_id="model_strong", effective_from=t0,
            input_usd_per_million=Decimal("2.0"), output_usd_per_million=Decimal("6.0"),
        ),
        ModelPrice(
            id=2, model_id="model_fast", effective_from=t0,
            input_usd_per_million=Decimal("0.5"), output_usd_per_million=Decimal("1.5"),
        ),
    ))


@pytest.mark.asyncio
async def test_langfuse_fallback_timeline_and_pii_secret_exclusion():
    sink = RecordingSink()
    exporter = LangfuseTelemetryExporter(
        LangfuseSettings(enabled=True, environment="staging"),
        sink=sink,
    )
    traces = InMemoryTraceStore()
    provider = FallbackStubProvider(fail_first=True)
    classifier = StubClassifier(
        LLMClassification(
            task_type="reasoning",
            difficulty="hard",
            confidence=0.92,
            usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
        )
    )
    gateway = Gateway(
        {"app_001": _policy()},
        {"prov_a": provider, "prov_b": provider},
        traces,
        _pricing(),
        classifier=classifier,
        telemetry=exporter,
    )

    pii_email = "alice.secret@corp.example"
    fake_openai_key = "sk-fake-OPENAI-9876543210"
    fake_gw_key = "gw_fakegatewaykey01234567890123456789012345678901"
    fake_gemini_key = "AIzaSyFakeGeminiKey1234567890123456"
    prompt = (
        f"Compare architectures for {pii_email} with {fake_openai_key} "
        f"and {fake_gw_key} and {fake_gemini_key}"
    )
    caller = CallerContext(user_id="usr_1", role="ai_engineer", application_id="app_001", source="dashboard")
    result = await gateway.route(caller, [ChatMessage(role="user", content=prompt)], temperature=0.0, request_id="req_lf_fallback_1")
    exporter.flush(timeout=3.0)
    exporter.close()

    assert result["gateway_metadata"]["request_id"] == "req_lf_fallback_1"
    assert result["gateway_metadata"]["fallback_used"] is True
    assert len(sink.payloads) == 1

    payload = sink.payloads[0]
    assert payload.trace_id == "req_lf_fallback_1"
    assert payload.metadata["gateway_request_id"] == "req_lf_fallback_1"
    assert payload.metadata["application_id"] == "app_001"
    assert payload.metadata["policy_version"] == "policy_v1"
    assert payload.metadata["fallback_used"] is True
    assert payload.metadata["pii_masked_count"] == 4
    assert payload.metadata["attempt_count"] == 2
    assert "fallback" in payload.tags

    # Timeline order: classifier -> routing_decision -> provider_attempt_1 -> provider_attempt_2
    names = [obs.name for obs in payload.observations]
    assert names == ["classifier", "routing_decision", "provider_attempt_1", "provider_attempt_2"]
    cls_obs, route_obs, att1, att2 = payload.observations
    assert cls_obs.model == "gpt-4o-mini"
    assert cls_obs.metadata["task_type"] == "reasoning"
    assert cls_obs.metadata["difficulty"] == "hard"
    assert cls_obs.usage == {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}
    assert route_obs.metadata["selected_model"] == "model_strong"
    assert route_obs.metadata["actual_model"] == "model_fast"
    assert route_obs.metadata["fallback_models"] == ["model_fast"]
    assert att1.model == "model_strong"
    assert att1.metadata["status"] == "timeout"
    assert att1.metadata["error_code"] == "ATTEMPT_TIMEOUT"
    assert att1.metadata["is_fallback"] is False
    assert att2.model == "model_fast"
    assert att2.metadata["status"] == "success"
    assert att2.metadata["is_fallback"] is True
    assert att2.usage == {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}
    assert att2.cost_details is not None and att2.cost_details["total"] > 0
    assert cls_obs.start_time <= cls_obs.end_time <= route_obs.end_time <= att1.start_time <= att2.start_time

    # Verify ZERO leakage of prompt, response, PII, or fake keys in serialized batch
    serialized = json.dumps(payload.to_ingestion_batch())
    for forbidden in (
        pii_email,
        fake_openai_key,
        fake_gw_key,
        fake_gemini_key,
        "Compare architectures",
        "Sensitive reply",
        "reply.user@corp.example",
        "sk-reply-SECRETKEY999",
    ):
        assert forbidden not in serialized


@pytest.mark.asyncio
async def test_langfuse_disabled_toggle_emits_nothing():
    sink = RecordingSink()
    exporter = LangfuseTelemetryExporter(LangfuseSettings(enabled=False), sink=sink)
    assert exporter.enabled is False

    traces = InMemoryTraceStore()
    provider = FallbackStubProvider(fail_first=False)
    gateway = Gateway(
        {"app_001": _policy()},
        {"prov_a": provider, "prov_b": provider},
        traces,
        _pricing(),
        telemetry=exporter,
    )
    caller = CallerContext(user_id="usr_1", role="ai_engineer", application_id="app_001", source="dashboard")
    await gateway.route(caller, [ChatMessage(role="user", content="Convert 2 hours to minutes")], temperature=0.0)
    exporter.flush()
    exporter.close()

    assert sink.payloads == []


def test_gateway_and_f04_survive_langfuse_outage(monkeypatch):
    failing_sink = FailingSink()
    exporter = LangfuseTelemetryExporter(
        LangfuseSettings(enabled=True, environment="staging"),
        sink=failing_sink,
    )
    apps = seed_store()
    engineer = apps.find_user_by_email("engineer.a@example.test")
    own_app = apps.list_apps(engineer)[0]
    traces = InMemoryTraceStore()
    pricing = _pricing()
    provider = FallbackStubProvider(fail_first=True)
    gateway = Gateway(
        {own_app.id: _policy(own_app.id)},
        {"prov_a": provider, "prov_b": provider},
        traces,
        pricing,
        telemetry=exporter,
    )

    monkeypatch.setattr(app, "dependency_overrides", {get_store: lambda: apps})
    monkeypatch.setattr(app, "state", FastAPI().state)
    app.state.gateway = gateway
    app.state.observability_sources = ObservabilitySources(
        traces, pricing, lambda app_id: apps.get_app(app_id) is not None,
    )

    with TestClient(app) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "engineer.a@example.test", "password": "engineer-a-pass"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        resp = client.post(
            f"/api/v1/applications/{own_app.id}/playground",
            headers=headers,
            json={"messages": [{"role": "user", "content": "Compare SQL and NoSQL and evaluate trade-offs"}]},
        )
        assert resp.status_code == 200, resp.text
        request_id = resp.json()["gateway_metadata"]["request_id"]

        exporter.flush(timeout=3.0)
        assert failing_sink.calls == 1
        assert exporter.error_count == 1

        # F04 trace must still be readable despite Langfuse outage
        trace_resp = client.get(f"/api/v1/requests/{request_id}", headers=headers)
        assert trace_resp.status_code == 200, trace_resp.text
        body = trace_resp.json()
        assert body["id"] == request_id
        assert body["status"] == "success"
        assert body["fallback_used"] is True
        assert len(body["attempts"]) == 2
    exporter.close()


def test_langfuse_http_sink_sends_authenticated_ingestion_batch():
    captured: list[tuple[str, str | None, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((str(request.url), request.headers.get("authorization"), json.loads(request.content)))
        return httpx.Response(207, json={"successes": [], "errors": []})

    settings = LangfuseSettings(
        enabled=True,
        public_key="pk-lf-test-pub",
        secret_key="sk-lf-test-sec",
        host="https://langfuse.staging.invalid",
        environment="staging",
    )
    client = httpx.Client(
        auth=(settings.public_key, settings.secret_key),
        transport=httpx.MockTransport(handler),
    )
    sink = LangfuseHttpSink(settings, client=client)

    from src.models.observability import Classification, RequestAttempt, RequestTrace, RoutingMetadata
    from src.models.routing import RoutingAttempt, RoutingTrace

    t0 = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)
    obs_trace = RequestTrace(
        id="req_http_1",
        application_id="app_001",
        created_at=t0,
        status="success",
        classification=Classification(task_type="conversion", difficulty="easy", confidence=0.95),
        routing=RoutingMetadata(
            selected_model="model_fast",
            actual_model="model_fast",
            policy_version="policy_v1",
            reason="Small LLM classification",
        ),
        attempts=(
            RequestAttempt(
                model_id="model_fast",
                attempt_number=1,
                dispatched_at=t0,
                status="success",
                latency_ms=120,
                usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                estimated_cost_usd=Decimal("0.0000125"),
            ),
        ),
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        estimated_cost_usd=Decimal("0.0000125"),
        latency_ms=140,
    )
    rt = RoutingTrace(
        request_id="req_http_1",
        app_id="app_001",
        policy_version="policy_v1",
        difficulty="easy",
        difficulty_source="llm",
        attempts=(RoutingAttempt(1, "model_fast", "prov_b", 10.0, 130.0, 0.5, "success"),),
        skipped=(),
        cost_units_spent=0.5,
        final_status="success",
        task_type="conversion",
        confidence=0.95,
        classifier_started_ms=0.0,
        classifier_ended_ms=8.0,
        classifier_status="success",
        classifier_model="gpt-4o-mini",
        decision_at_ms=10.0,
        selected_route=("model_fast", "model_strong"),
    )
    payload = build_langfuse_payload(obs_trace, rt, started_ms=0.0, environment="staging")
    sink.send(payload)
    sink.close()

    assert len(captured) == 1
    url, auth_header, body = captured[0]
    assert url == "https://langfuse.staging.invalid/api/public/ingestion"
    assert auth_header is not None and auth_header.startswith("Basic ")
    assert [ev["type"] for ev in body["batch"]] == ["trace-create", "generation-create", "span-create", "generation-create"]
    assert body["batch"][0]["body"]["id"] == "req_http_1"
    assert "sk-lf-test-sec" not in json.dumps(body)
