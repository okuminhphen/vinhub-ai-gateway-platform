"""F04: lượt gọi classifier là lượt gọi phụ, tính vào chi phí request mà không đổi chuỗi fallback."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.gateway.prompt_classifier import ClassifierOutputError, LLMClassification, PromptClassifier
from src.gateway.service import Gateway
from src.models.f02 import CallerContext as GatewayCaller
from src.models.f02 import ChatMessage
from src.models.observability import ModelPrice, RequestAttempt, RequestTrace, RoutingMetadata, TokenUsage
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion, RoutingTrace
from src.observability.access import CallerContext
from src.observability.adapters.langfuse_telemetry import (
    LangfuseSettings,
    LangfuseTelemetryExporter,
    LangfuseTracePayload,
)
from src.observability.service import (
    InMemoryTraceStore,
    VersionedPricing,
    classifier_call,
    classifier_model_identifier,
    metrics_by_model,
    metrics_summary,
    request_history,
)

T0 = datetime(2026, 1, 1, tzinfo=UTC)
CLASSIFIER_ID = classifier_model_identifier("gpt-5.4-nano")
ADMIN = CallerContext(role="platform_admin")
# 100 + 50 token ở 0,5/1,5 USD mỗi 1M token.
ANSWER_COST = Decimal("0.000125")
# 1000 + 20 token ở 0,2/1,25 USD mỗi 1M token.
CLASSIFIER_COST = Decimal("0.000225")


class Provider:
    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        return ProviderCompletion("ok", usage=TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150))


class Classifier:
    model = "gpt-5.4-nano"

    async def classify(self, prompt: str) -> LLMClassification:
        usage = TokenUsage(prompt_tokens=1000, completion_tokens=20, total_tokens=1020)
        return LLMClassification(task_type="general", difficulty="easy", confidence=0.9, usage=usage)


class Sink:
    def __init__(self) -> None:
        self.payloads: list[LangfuseTracePayload] = []

    def send(self, payload: LangfuseTracePayload) -> None:
        self.payloads.append(payload)

    def close(self) -> None:
        pass


def _policy() -> PolicySnapshot:
    return PolicySnapshot(
        version="policy_v1", app_id="app_001",
        models=(ModelCandidate("model_fast", "prov", True, 5000, 0.5),),
        routes={difficulty: ("model_fast",) for difficulty in ("easy", "medium", "hard")},
        uncertain_difficulty="hard", max_latency_ms=15000, max_cost_units=10.0, allow_external_egress=True,
    )


def _pricing(*, with_classifier: bool) -> VersionedPricing:
    prices = [ModelPrice(id=1, model_id="model_fast", effective_from=T0,
                         input_usd_per_million=Decimal("0.5"), output_usd_per_million=Decimal("1.5"))]
    if with_classifier:
        prices.append(ModelPrice(model_id=CLASSIFIER_ID, effective_from=T0,
                                 input_usd_per_million=Decimal("0.2"), output_usd_per_million=Decimal("1.25")))
    return VersionedPricing(prices)


async def _route(*, classifier: PromptClassifier | None, classifier_price: bool, sink: Sink | None = None):
    store = InMemoryTraceStore()
    pricing = _pricing(with_classifier=classifier_price)
    telemetry = LangfuseTelemetryExporter(LangfuseSettings(enabled=True), sink=sink) if sink else None
    gateway = Gateway({"app_001": _policy()}, {"prov": Provider()}, store, pricing,
                      classifier=classifier, telemetry=telemetry)
    caller = GatewayCaller(user_id="usr_1", role="ai_engineer", application_id="app_001", source="dashboard")
    result = await gateway.route(caller, [ChatMessage(role="user", content="Convert 2 hours")], 0.0,
                                 request_id="req_cls_1")
    if telemetry:
        telemetry.flush(timeout=3.0)
        telemetry.close()
    return store, pricing, result


@pytest.mark.asyncio
async def test_classifier_cost_joins_request_cost_without_touching_fallback_chain():
    sink = Sink()
    store, pricing, result = await _route(classifier=Classifier(), classifier_price=True, sink=sink)
    (trace,) = store.snapshot(None)

    (call,) = trace.auxiliary_calls
    assert call.model_id == CLASSIFIER_ID and call.status == "success"
    assert call.estimated_cost_usd == CLASSIFIER_COST
    assert [attempt.model_id for attempt in trace.attempts] == ["model_fast"]
    assert trace.routing.selected_model == trace.routing.actual_model == "model_fast"
    assert trace.routing.fallback_models == () and trace.fallback_used is False
    assert trace.estimated_cost_usd == ANSWER_COST + CLASSIFIER_COST
    # Token trả về client vẫn là token của câu trả lời.
    assert result["usage"]["total_tokens"] == 150

    summary = metrics_summary(store, ADMIN, pricing)
    assert summary.total_requests == 1 and summary.fallback_count == 0
    assert summary.total_cost_usd == ANSWER_COST + CLASSIFIER_COST
    assert summary.total_tokens == 150 + 1020
    by_model = {row.model_id: row for row in metrics_by_model(store, ADMIN, pricing)}
    assert by_model[CLASSIFIER_ID].total_cost_usd == CLASSIFIER_COST
    assert by_model["model_fast"].total_cost_usd == ANSWER_COST
    history = request_history(store, ADMIN, pricing, model_id=CLASSIFIER_ID)
    assert [item.id for item in history.items] == ["req_cls_1"]

    (payload,) = sink.payloads
    classifier_obs = next(obs for obs in payload.observations if obs.name == "classifier")
    assert classifier_obs.cost_details == {"total": float(CLASSIFIER_COST)}
    assert payload.metadata["estimated_cost_usd"] == str(ANSWER_COST + CLASSIFIER_COST)


@pytest.mark.asyncio
@pytest.mark.parametrize("reports_usage", [True, False])
async def test_gateway_keeps_usage_from_rejected_classifier_schema(reports_usage):
    usage = TokenUsage(prompt_tokens=1000, completion_tokens=20, total_tokens=1020) if reports_usage else None

    class InvalidClassifier:
        model = "gpt-5.4-nano"

        async def classify(self, prompt: str) -> LLMClassification:
            raise ClassifierOutputError("invalid schema", usage=usage)

    store, pricing, _ = await _route(classifier=InvalidClassifier(), classifier_price=True)

    (trace,) = store.snapshot(None)
    (call,) = trace.auxiliary_calls
    assert (call.status, call.error_code, call.usage) == ("error", "PROVIDER_ERROR", usage)
    assert trace.status == "success"
    assert trace.attempts[0].estimated_cost_usd == ANSWER_COST
    assert call.estimated_cost_usd == (CLASSIFIER_COST if reports_usage else None)
    assert trace.estimated_cost_usd == (ANSWER_COST + CLASSIFIER_COST if reports_usage else None)
    assert metrics_summary(store, ADMIN, pricing).coverage.cost_requests.available == int(reports_usage)


@pytest.mark.asyncio
async def test_unpriced_classifier_marks_request_cost_incomplete_instead_of_zero():
    store, pricing, _ = await _route(classifier=Classifier(), classifier_price=False)
    (trace,) = store.snapshot(None)
    assert trace.auxiliary_calls[0].estimated_cost_usd is None
    assert trace.estimated_cost_usd is None

    summary = metrics_summary(store, ADMIN, pricing)
    assert summary.coverage.cost_requests.available == 0
    assert (summary.coverage.cost_attempts.available, summary.coverage.cost_attempts.total) == (1, 2)


@pytest.mark.asyncio
async def test_request_without_classifier_has_no_auxiliary_call():
    store, pricing, _ = await _route(classifier=None, classifier_price=True)
    (trace,) = store.snapshot(None)
    assert trace.auxiliary_calls == ()
    assert trace.estimated_cost_usd == ANSWER_COST
    assert [row.model_id for row in metrics_by_model(store, ADMIN, pricing)] == ["model_fast"]


def _routing_trace(status: str | None, usage: TokenUsage | None = None) -> RoutingTrace:
    return RoutingTrace(
        request_id="req_1", app_id="app_001", policy_version="policy_v1", difficulty="hard",
        difficulty_source="policy_uncertain", attempts=(), skipped=(), cost_units_spent=0.0, final_status="success",
        classifier_started_ms=5.0, classifier_ended_ms=4005.0, classifier_status=status,
        classifier_model="gpt-5.4-nano", classifier_usage=usage,
    )


def test_classifier_call_maps_timeout_and_skips_calls_never_sent():
    call = classifier_call(_routing_trace("timeout"), created_at=T0, started_ms=0.0)
    assert call is not None
    assert (call.status, call.error_code, call.usage, call.latency_ms) == ("timeout", "ATTEMPT_TIMEOUT", None, 4000)
    assert call.dispatched_at == datetime(2026, 1, 1, 0, 0, 0, 5000, tzinfo=UTC)
    assert classifier_call(_routing_trace("skipped"), created_at=T0, started_ms=0.0) is None
    assert classifier_call(_routing_trace(None), created_at=T0, started_ms=0.0) is None


def test_trace_rejects_auxiliary_calls_out_of_sequence():
    call = RequestAttempt(model_id=CLASSIFIER_ID, attempt_number=2, dispatched_at=T0, status="success")
    with pytest.raises(ValidationError):
        RequestTrace(id="req_1", application_id="app_001", created_at=T0, status="success", auxiliary_calls=(call,))



def test_cache_hit_trace_rejects_classifier_call():
    values = {
        "id": "req_hit", "application_id": "app_001", "created_at": T0, "status": "success",
        "routing": RoutingMetadata(selected_model="model_fast", actual_model="model_fast", policy_version="policy_v1"),
        "cache": "hit", "cache_source_request_id": "req_source", "estimated_cost_usd": Decimal(0),
    }
    hit = RequestTrace(**values)
    assert VersionedPricing(()).price_trace(hit).estimated_cost_usd == 0
    assert hit.billable_calls == ()
    call = RequestAttempt(model_id=CLASSIFIER_ID, attempt_number=1, dispatched_at=T0, status="success")
    with pytest.raises(ValidationError, match="Invalid cache hit trace"):
        RequestTrace(**values, auxiliary_calls=(call,))
