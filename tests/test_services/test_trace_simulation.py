"""Unit tests for FR-010 quantitative trace simulation & 3D Pareto engine."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.models.observability import (
    ModelPrice,
    QualityScore,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    TokenUsage,
)
from src.models.trace_simulation import SimulationScenarioInput, TraceSimulationRequest
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.observability_access import CallerContext, NotFoundError
from src.services.smart_routing.contracts import SmartRoutingObjective
from src.services.trace_simulation import run_trace_simulation

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def _pricing() -> VersionedPricing:
    effective = NOW - timedelta(days=30)
    return VersionedPricing(
        (
            ModelPrice(
                id=1, model_id="m_cheap", effective_from=effective,
                input_usd_per_million=Decimal("0.20"), output_usd_per_million=Decimal("0.60"),
            ),
            ModelPrice(
                id=2, model_id="m_mid", effective_from=effective,
                input_usd_per_million=Decimal("2.00"), output_usd_per_million=Decimal("6.00"),
            ),
            ModelPrice(
                id=3, model_id="m_strong", effective_from=effective,
                input_usd_per_million=Decimal("10.00"), output_usd_per_million=Decimal("30.00"),
            ),
        )
    )


def _jev_trace(
    req_id: str,
    *,
    app_id: str = "app_a",
    actual_model: str = "m_strong",
    probs: dict[str, float] | None = None,
    prompt_tokens: int = 1000,
    completion_tokens: int = 500,
    latency_ms: int = 1500,
    routing_latency_ms: int = 40,
    status: str = "success",
    cache: str | None = "miss",
    attempt_error: str | None = None,
    offset_hours: int = 1,
) -> RequestTrace:
    ts = NOW - timedelta(hours=offset_hours)
    usage = TokenUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
    )
    probs = probs or {"m_cheap": 0.45, "m_mid": 0.72, "m_strong": 0.92}
    attempts = (
        RequestAttempt(
            model_id=actual_model,
            attempt_number=1,
            dispatched_at=ts,
            status="success" if status == "success" else ("timeout" if attempt_error in ("ATTEMPT_TIMEOUT", "SIMULATED_TIMEOUT") else "error"),
            latency_ms=latency_ms,
            usage=usage if status == "success" else None,
            error_code=attempt_error,
        ),
    )
    aux = (
        RequestAttempt(
            model_id="jev-router",
            attempt_number=1,
            dispatched_at=ts,
            status="success",
            latency_ms=routing_latency_ms,
            estimated_cost_usd=Decimal("0.00005"),
        ),
    )
    return RequestTrace(
        id=req_id,
        application_id=app_id,
        created_at=ts,
        status=status,
        routing=RoutingMetadata(
            selected_model=actual_model,
            actual_model=actual_model if status == "success" else None,
            policy_version="pol_v1",
            reason="Dynamic Jev smart routing",
        ),
        attempts=() if cache == "hit" else attempts,
        auxiliary_calls=() if cache == "hit" else aux,
        usage=None if cache == "hit" else (usage if status == "success" else None),
        estimated_cost_usd=Decimal("0") if cache == "hit" else None,
        latency_ms=15 if cache == "hit" else latency_ms,
        cache=cache,
        cache_source_request_id="req_src" if cache == "hit" else None,
        routing_decision={
            "strategy": "dynamic_jev_routing:balanced",
            "selected_model": actual_model,
            "routing_latency_ms": routing_latency_ms,
            "decision": {
                "source": "jev",
                "selection_probability": probs.get(actual_model, 0.9),
                "candidate_probabilities": probs,
                "candidate_count": len(probs),
                "eligible_models": list(probs.keys()),
            },
        },
    )


def _seed_store() -> InMemoryTraceStore:
    store = InMemoryTraceStore()
    # Observe all 3 models with realistic distinct latencies & costs
    for i in range(4):
        store.save(_jev_trace(
            f"req_strong_{i}", actual_model="m_strong",
            probs={"m_cheap": 0.40, "m_mid": 0.70, "m_strong": 0.95},
            latency_ms=1800 + i * 100, offset_hours=i + 1,
        ))
    for i in range(4):
        store.save(_jev_trace(
            f"req_mid_{i}", actual_model="m_mid",
            probs={"m_cheap": 0.65, "m_mid": 0.85, "m_strong": 0.88},
            latency_ms=800 + i * 50, offset_hours=i + 5,
        ))
    for i in range(4):
        store.save(_jev_trace(
            f"req_cheap_{i}", actual_model="m_cheap",
            probs={"m_cheap": 0.82, "m_mid": 0.84, "m_strong": 0.85},
            latency_ms=300 + i * 25, offset_hours=i + 9,
        ))
    # Add traces that MUST be excluded from counterfactual
    store.save(_jev_trace("req_cache_hit", actual_model="m_cheap", cache="hit", offset_hours=2))
    store.save(_jev_trace("req_sim_to", actual_model="m_strong", status="error", attempt_error="SIMULATED_TIMEOUT", offset_hours=2))
    store.save(_jev_trace("req_cancelled", actual_model="m_mid", status="cancelled", offset_hours=2))
    return store


def test_simulation_presets_rerank_and_compute_pareto_with_f05_quality():
    store = _seed_store()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())
    quality = (
        QualityScore(application_id="app_a", model_id="m_cheap", score=0.72, source="bench_v1"),
        QualityScore(application_id="app_a", model_id="m_mid", score=0.86, source="bench_v1"),
        QualityScore(application_id="app_a", model_id="m_strong", score=0.95, source="bench_v1"),
    )

    resp = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(application_id="app_a", include_default_presets=True),
        quality=quality,
        now=NOW,
    )

    assert resp.scanned_traces == 15
    assert resp.eligible_traces == 12
    assert resp.excluded_trace_counts.cache_hit == 1
    assert resp.excluded_trace_counts.simulated_timeout == 1
    assert resp.excluded_trace_counts.cancelled == 1
    assert resp.pareto_quality_axis == "f05_quality_score"

    by_id = {pt.scenario_id: pt for pt in resp.points}
    assert by_id["baseline"].metrics.measurement_mode == "measured"
    assert by_id["preset_cost"].metrics.measurement_mode == "estimated"
    assert by_id["preset_quality"].metrics.measurement_mode == "estimated"

    # Cost-optimized should be strictly cheaper than quality-optimized
    assert by_id["preset_cost"].metrics.total_cost_usd < by_id["preset_quality"].metrics.total_cost_usd
    # Quality-optimized should achieve >= F05 quality than cost-optimized
    assert by_id["preset_quality"].metrics.quality_score >= by_id["preset_cost"].metrics.quality_score
    # At least one frontier point exists and delta_vs_baseline is populated for non-baseline points
    assert any(pt.status == "frontier" for pt in resp.points)
    assert by_id["baseline"].delta_vs_baseline is None
    assert by_id["preset_cost"].delta_vs_baseline is not None
    assert by_id["preset_cost"].delta_vs_baseline.cost_delta_pct is not None


def test_simulation_falls_back_to_expected_suitability_without_fabricating_quality():
    store = _seed_store()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())

    resp = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(application_id="app_a", include_default_presets=True),
        quality=(),
        now=NOW,
    )

    assert resp.pareto_quality_axis == "expected_suitability"
    for pt in resp.points:
        assert pt.metrics.quality_score is None
        assert pt.metrics.quality_source is None
        assert pt.metrics.expected_suitability is not None


def test_simulation_excludes_dominated_and_no_route_scenarios():
    store = _seed_store()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())
    quality = (
        QualityScore(application_id="app_a", model_id="m_cheap", score=0.90, source="bench_v1"),
        QualityScore(application_id="app_a", model_id="m_mid", score=0.80, source="bench_v1"),
        QualityScore(application_id="app_a", model_id="m_strong", score=0.95, source="bench_v1"),
    )
    # m_cheap beats m_mid on ALL 3 axes: cheaper, faster, AND higher quality (0.90 > 0.80)
    scenarios = (
        SimulationScenarioInput(id="fix_cheap", name="Fixed Cheap", kind="fixed_model", fixed_model_id="m_cheap"),
        SimulationScenarioInput(id="fix_mid", name="Fixed Mid", kind="fixed_model", fixed_model_id="m_mid"),
        SimulationScenarioInput(
            id="impossible_cap",
            name="Too Tight Cost Cap",
            kind="smart_routing",
            objective=SmartRoutingObjective(
                strategy="cost_optimized",
                max_estimated_cost_usd=Decimal("0.000001"),
            ),
        ),
    )

    resp = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(
            application_id="app_a",
            include_default_presets=False,
            scenarios=scenarios,
        ),
        quality=quality,
        now=NOW,
    )

    by_id = {pt.scenario_id: pt for pt in resp.points}
    assert by_id["fix_cheap"].status == "frontier"
    assert by_id["fix_mid"].status == "dominated"
    assert "fix_cheap" in by_id["fix_mid"].dominated_by
    assert by_id["impossible_cap"].status == "excluded"
    assert "NO_ELIGIBLE_ROUTE" in by_id["impossible_cap"].exclusions
    assert by_id["impossible_cap"].metrics.no_route_count == 12


def test_simulation_enforces_engineer_app_scope():
    store = _seed_store()
    engineer = CallerContext(role="ai_engineer", application_ids=frozenset({"app_b"}))
    with pytest.raises(NotFoundError):
        run_trace_simulation(
            store, engineer, _pricing(),
            TraceSimulationRequest(application_id="app_a"),
            now=NOW,
        )


def test_simulation_excludes_guardrail_blocked_and_explicit_without_breaking_pareto():
    store = _seed_store()
    # Add 10 GUARDRAIL_BLOCKED and 4 explicit-model traces (>50% of traffic!)
    for i in range(10):
        store.save(RequestTrace(
            id=f"req_blocked_{i}", application_id="app_a", created_at=NOW - timedelta(hours=1),
            status="error", error_code="GUARDRAIL_BLOCKED", latency_ms=18, safety_flags=("prompt_injection",),
        ))
    for i in range(4):
        ts = NOW - timedelta(hours=2)
        usage = TokenUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300)
        store.save(RequestTrace(
            id=f"req_explicit_{i}", application_id="app_a", created_at=ts, status="success",
            routing=RoutingMetadata(
                selected_model="m_strong", actual_model="m_strong", policy_version="pol_v1",
                reason="Model specified by caller",
            ),
            attempts=(RequestAttempt(
                model_id="m_strong", attempt_number=1, dispatched_at=ts, status="success",
                latency_ms=1100, usage=usage,
            ),),
            usage=usage, latency_ms=1100,
        ))

    admin = CallerContext(role="platform_admin", application_ids=frozenset())
    resp = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(application_id="app_a", include_default_presets=True),
        now=NOW,
    )
    assert resp.eligible_traces == 12
    assert resp.excluded_trace_counts.guardrail_blocked == 10
    assert resp.excluded_trace_counts.explicit_model == 4
    # Pareto frontier remains intact (not collapsed by blocked traffic!)
    assert any(pt.status == "frontier" for pt in resp.points)


def test_jev_rerank_does_not_pollute_pool_with_unevaluated_catalog_models():
    from src.services.smart_routing.contracts import ModelCapabilityProfile, ModelPricingInfo

    store = _seed_store()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())
    # Ultra-cheap catalog model NOT present in Jev candidate_probabilities
    unevaluated = {
        "m_free_unknown": ModelCapabilityProfile(
            model_id="m_free_unknown", model_name="free", display_name="Free",
            provider_id="p_free", provider="Free",
            pricing=ModelPricingInfo(
                input_per_million_tokens=Decimal("0"), output_per_million_tokens=Decimal("0"),
            ),
        )
    }
    resp = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(application_id="app_a", include_default_presets=True),
        catalog_profiles=unevaluated,
        now=NOW,
    )
    cost_pt = next(p for p in resp.points if p.scenario_id == "preset_cost")
    assert all(entry.model_id != "m_free_unknown" for entry in cost_pt.metrics.model_distribution)
    assert cost_pt.metrics.coverage.suitability.available == resp.eligible_traces
