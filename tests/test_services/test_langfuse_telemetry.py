"""Tests for Milestone 2: Langfuse OTLP v4 staging exporter, metadata allowlist, and fault isolation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.applications.deps import get_store
from src.applications.service import seed_store
from src.gateway.prompt_classifier import LLMClassification
from src.gateway.prompt_routing import ProviderTimeoutError
from src.gateway.service import Gateway
from src.main import app
from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import (
    Classification,
    ModelPrice,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    TokenUsage,
)
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion, RoutingAttempt, RoutingTrace
from src.observability.adapters.langfuse_telemetry import (
    LANGFUSE_INGESTION_VERSION,
    LangfuseIngestRejectedError,
    LangfuseOtlpHttpSink,
    LangfuseSettings,
    LangfuseTelemetryExporter,
    LangfuseTracePayload,
    build_langfuse_payload,
)
from src.observability.api import ObservabilitySources
from src.observability.service import InMemoryTraceStore, VersionedPricing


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


def _span_attrs(span: dict) -> dict[str, object]:
    out: dict[str, object] = {}
    for attr in span["attributes"]:
        val = attr["value"]
        if "stringValue" in val:
            out[attr["key"]] = val["stringValue"]
        elif "boolValue" in val:
            out[attr["key"]] = val["boolValue"]
        elif "intValue" in val:
            out[attr["key"]] = int(val["intValue"])
        elif "doubleValue" in val:
            out[attr["key"]] = val["doubleValue"]
        elif "arrayValue" in val:
            out[attr["key"]] = [next(iter(item.values())) for item in val["arrayValue"]["values"]]
    return out


def _sample_payload() -> LangfuseTracePayload:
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
    return build_langfuse_payload(obs_trace, rt, started_ms=0.0, environment="staging")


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
    result = await gateway.route(
        caller,
        [ChatMessage(role="user", content=prompt)],
        temperature=0.0,
        request_id="req_lf_fallback_1",
    )
    exporter.flush(timeout=3.0)
    exporter.close()

    assert result["gateway_metadata"]["request_id"] == "req_lf_fallback_1"
    assert result["gateway_metadata"]["fallback_used"] is True
    assert len(sink.payloads) == 1

    payload = sink.payloads[0]
    assert payload.trace_id == "req_lf_fallback_1"
    assert len(payload.otlp_trace_id) == 32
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

    # Verify OTLP span tree, request_id correlation, and ZERO prompt/response/PII/secret leakage
    otlp = payload.to_otlp_payload()
    spans = otlp["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert [span["name"] for span in spans] == [
        "gateway.route",
        "classifier",
        "routing_decision",
        "provider_attempt_1",
        "provider_attempt_2",
    ]
    root_attrs = _span_attrs(spans[0])
    expected_tags = ["env:staging", "app:app_001", "status:success", "fallback"]
    assert root_attrs["langfuse.trace.metadata.gateway_request_id"] == "req_lf_fallback_1"
    assert root_attrs["langfuse.environment"] == "staging"
    assert root_attrs["langfuse.trace.tags"] == expected_tags
    for span in spans[1:]:
        assert span["traceId"] == spans[0]["traceId"]
        assert span["parentSpanId"] == spans[0]["spanId"]
        attrs = _span_attrs(span)
        assert attrs["langfuse.environment"] == "staging"
        assert attrs["langfuse.trace.tags"] == expected_tags
        assert attrs["langfuse.observation.metadata.gateway_request_id"] == "req_lf_fallback_1"
        assert attrs["langfuse.observation.metadata.application_id"] == "app_001"
        assert attrs["langfuse.observation.metadata.environment"] == "staging"
        assert attrs["langfuse.observation.metadata.tags"] == expected_tags
        assert "langfuse.observation.input" not in attrs
        assert "langfuse.observation.output" not in attrs

    serialized = json.dumps(otlp)
    for forbidden in (
        pii_email,
        fake_openai_key,
        fake_gw_key,
        fake_gemini_key,
        "Compare architectures",
        "Sensitive reply",
        "reply.user@corp.example",
        "sk-reply-SECRETKEY999",
        "langfuse.trace.input",
        "langfuse.trace.output",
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


def test_langfuse_otlp_http_sink_sends_authenticated_v4_trace():
    captured: list[tuple[str, str | None, str | None, dict]] = []
    responses = iter([
        httpx.Response(200, json={"partialSuccess": {}}),
        httpx.Response(200, json={"partialSuccess": {"rejectedSpans": "0"}}),
        httpx.Response(200, json={"partialSuccess": {"rejectedSpans": 0}}),
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((
            str(request.url),
            request.headers.get("authorization"),
            request.headers.get("x-langfuse-ingestion-version"),
            json.loads(request.content),
        ))
        return next(responses)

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
    sink = LangfuseOtlpHttpSink(settings, client=client)
    payload = _sample_payload()
    sink.send(payload)
    sink.send(payload)
    sink.send(payload)
    sink.close()

    assert len(captured) == 3
    url, auth_header, version_header, body = captured[0]
    assert url == "https://langfuse.staging.invalid/api/public/otel/v1/traces"
    assert auth_header is not None and auth_header.startswith("Basic ")
    assert version_header == LANGFUSE_INGESTION_VERSION
    spans = body["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert [span["name"] for span in spans] == ["gateway.route", "classifier", "routing_decision", "provider_attempt_1"]
    assert len(spans[0]["traceId"]) == 32
    assert _span_attrs(spans[0])["langfuse.trace.metadata.gateway_request_id"] == "req_http_1"
    for child in spans[1:]:
        child_attrs = _span_attrs(child)
        assert child_attrs["langfuse.environment"] == "staging"
        assert child_attrs["langfuse.trace.tags"] == ["env:staging", "app:app_001", "status:success"]
        assert child_attrs["langfuse.observation.metadata.application_id"] == "app_001"
        assert child_attrs["langfuse.observation.metadata.environment"] == "staging"
        assert child_attrs["langfuse.observation.metadata.tags"] == ["env:staging", "app:app_001", "status:success"]
    assert "sk-lf-test-sec" not in json.dumps(body)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>Sign in</html>", headers={"Content-Type": "text/html"}),
        httpx.Response(200, json=["unexpected"]),
        httpx.Response(200, json={"partialSuccess": "invalid"}),
        httpx.Response(204),
    ],
    ids=["html-login", "json-array", "malformed-partial-success", "no-content"],
)
def test_langfuse_rejects_non_otlp_success_responses(response):
    settings = LangfuseSettings(host="https://langfuse.staging.invalid")
    with httpx.Client(transport=httpx.MockTransport(lambda _: response)) as client:
        with pytest.raises(LangfuseIngestRejectedError):
            LangfuseOtlpHttpSink(settings, client=client).send(_sample_payload())


@pytest.mark.parametrize(
    ("status_code", "response_body", "response_headers"),
    [
        (302, {"message": "Redirect to login"}, {"Location": "https://langfuse.staging.invalid/auth/sign-in"}),
        (400, {"message": "Invalid OTLP trace payload"}, {}),
        (401, {"message": "Unauthorized"}, {}),
        (200, {"partialSuccess": {"rejectedSpans": 2, "errorMessage": "dropped"}}, {}),
        (200, {"partialSuccess": {"rejectedSpans": "2", "errorMessage": "dropped"}}, {}),
    ],
)
def test_langfuse_otlp_ingest_rejection_raises_and_is_isolated_from_gateway_and_f04(
    monkeypatch, status_code: int, response_body: dict, response_headers: dict[str, str]
):
    settings = LangfuseSettings(
        enabled=True,
        public_key="pk-lf-test-pub",
        secret_key="sk-lf-test-sec",
        host="https://langfuse.staging.invalid",
        environment="staging",
    )

    def reject_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=response_body, headers=response_headers)

    # 1. Direct sink rejects HTTP 4xx and partialSuccess.rejectedSpans > 0
    direct_client = httpx.Client(
        auth=(settings.public_key, settings.secret_key),
        transport=httpx.MockTransport(reject_handler),
    )
    direct_sink = LangfuseOtlpHttpSink(settings, client=direct_client)
    with pytest.raises(LangfuseIngestRejectedError):
        direct_sink.send(_sample_payload())
    direct_sink.close()

    # 2. End-to-end Playground + F04 remain completely unaffected when Langfuse rejects spans
    client_for_exporter = httpx.Client(
        auth=(settings.public_key, settings.secret_key),
        transport=httpx.MockTransport(reject_handler),
    )
    exporter = LangfuseTelemetryExporter(settings, sink=LangfuseOtlpHttpSink(settings, client=client_for_exporter))
    apps = seed_store()
    engineer = apps.find_user_by_email("engineer.a@example.test")
    own_app = apps.list_apps(engineer)[0]
    traces = InMemoryTraceStore()
    pricing = _pricing()
    provider = FallbackStubProvider(fail_first=False)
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
            json={"messages": [{"role": "user", "content": "Convert 2 hours to minutes"}]},
        )
        assert resp.status_code == 200, resp.text
        request_id = resp.json()["gateway_metadata"]["request_id"]

        exporter.flush(timeout=3.0)
        assert exporter.exported_count == 0
        assert exporter.error_count == 1

        trace_resp = client.get(f"/api/v1/requests/{request_id}", headers=headers)
        assert trace_resp.status_code == 200
        assert trace_resp.json()["id"] == request_id
        assert trace_resp.json()["status"] == "success"
    exporter.close()
    client_for_exporter.close()
