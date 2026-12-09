"""Unit tests for FR-010 6-stage automated failure detection, localization & drift."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from src.models.observability import (
    ModelPrice,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    TokenUsage,
)
from src.models.trace_simulation import TraceSimulationRequest
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.observability_access import CallerContext
from src.services.trace_diagnostics import run_trace_diagnostics
from src.services.trace_simulation import run_trace_simulation

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def _pricing() -> VersionedPricing:
    effective = NOW - timedelta(days=60)
    return VersionedPricing(
        (
            ModelPrice(
                id=1, model_id="m_bad", effective_from=effective,
                input_usd_per_million=Decimal("5.00"), output_usd_per_million=Decimal("15.00"),
            ),
            ModelPrice(
                id=2, model_id="m_good", effective_from=effective,
                input_usd_per_million=Decimal("1.00"), output_usd_per_million=Decimal("3.00"),
            ),
        )
    )


def _ok_trace(req_id: str, *, model_id: str, ts: datetime, latency_ms: int = 400, tokens: int = 500) -> RequestTrace:
    usage = TokenUsage(prompt_tokens=tokens, completion_tokens=tokens, total_tokens=tokens * 2)
    return RequestTrace(
        id=req_id,
        application_id="app_a",
        created_at=ts,
        status="success",
        routing=RoutingMetadata(selected_model=model_id, actual_model=model_id, policy_version="pol_v1"),
        attempts=(
            RequestAttempt(
                model_id=model_id, attempt_number=1, dispatched_at=ts, status="success",
                latency_ms=latency_ms, usage=usage,
            ),
        ),
        usage=usage,
        latency_ms=latency_ms,
        routing_decision={
            "strategy": "dynamic_jev_routing:balanced",
            "selected_model": model_id,
            "routing_latency_ms": 30,
            "decision": {
                "source": "jev",
                "selection_probability": 0.85,
                "candidate_probabilities": {"m_bad": 0.55, "m_good": 0.85},
                "candidate_count": 2,
                "eligible_models": ["m_bad", "m_good"],
            },
        },
    )


def test_diagnostics_detects_all_six_pipeline_stages_and_roundtrips_suggested_fix():
    store = InMemoryTraceStore()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())

    # Baseline window (8..14 days ago): 12 healthy low-latency requests on m_good
    for i in range(12):
        store.save(_ok_trace(
            f"base_{i}", model_id="m_good",
            ts=NOW - timedelta(days=9, hours=i),
            latency_ms=300, tokens=400,
        ))

    # Current window (0..7 days ago):
    # 1) 12 degraded requests on m_good (latency 300ms -> 1400ms, tokens 400 -> 1200 => latency + cost drift!)
    for i in range(12):
        store.save(_ok_trace(
            f"cur_drift_{i}", model_id="m_good",
            ts=NOW - timedelta(days=1, hours=i),
            latency_ms=1400, tokens=1200,
        ))

    # 2) Stage 1: guardrail_safety
    store.save(RequestTrace(
        id="err_guard_1", application_id="app_a", created_at=NOW - timedelta(hours=3),
        status="error", error_code="GUARDRAIL_BLOCKED", latency_ms=25, safety_flags=("prompt_injection",),
    ))

    # 3) Stage 2: router_jev (deterministic fallback + slow routing)
    store.save(RequestTrace(
        id="err_jev_1", application_id="app_a", created_at=NOW - timedelta(hours=4),
        status="success",
        routing=RoutingMetadata(selected_model="m_good", actual_model="m_good", policy_version="pol_v1"),
        attempts=(RequestAttempt(
            model_id="m_good", attempt_number=1, dispatched_at=NOW - timedelta(hours=4),
            status="success", latency_ms=400,
            usage=TokenUsage(prompt_tokens=200, completion_tokens=200, total_tokens=400),
        ),),
        latency_ms=2600,
        routing_decision={
            "strategy": "dynamic_jev_routing:balanced",
            "selected_model": "m_good",
            "routing_latency_ms": 2200,
            "decision": {
                "source": "deterministic_fallback",
                "selection_probability": None,
                "candidate_probabilities": {},
                "candidate_count": 2,
            },
        },
    ))

    # 4) Stage 3: candidate_filter (NO_ROUTE with excluded_models budget_exceeded)
    store.save(RequestTrace(
        id="err_filter_1", application_id="app_a", created_at=NOW - timedelta(hours=5),
        status="error", error_code="NO_ROUTE", latency_ms=12,
        routing_decision={
            "excluded_models": [{"model_id": "m_bad", "reason": "budget_exceeded"}],
        },
    ))

    # 5) Stage 4 & 5: provider_execution + fallback_budget (primary timeout, fallback skipped despite candidates)
    for j in range(3):
        ts = NOW - timedelta(hours=6 + j)
        store.save(RequestTrace(
            id=f"err_prov_{j}", application_id="app_a", created_at=ts,
            status="error", error_code="NO_ROUTE", latency_ms=4500,
            routing=RoutingMetadata(
                selected_model="m_bad", actual_model=None, policy_version="pol_v1",
                fallback_models=("m_good",),
            ),
            attempts=(RequestAttempt(
                model_id="m_bad", attempt_number=1, dispatched_at=ts, status="timeout",
                latency_ms=4500, error_code="ATTEMPT_TIMEOUT",
                usage=TokenUsage(prompt_tokens=1000, completion_tokens=0, total_tokens=1000),
            ),),
            routing_decision={
                "strategy": "dynamic_jev_routing:balanced",
                "selected_model": "m_bad",
                "routing_latency_ms": 40,
                "decision": {
                    "source": "jev",
                    "selection_probability": 0.7,
                    "candidate_probabilities": {"m_bad": 0.7, "m_good": 0.6},
                    "candidate_count": 2,
                },
            },
        ))

    # Ignored simulated timeout should NOT pollute provider diagnostics
    store.save(RequestTrace(
        id="err_sim_ignored", application_id="app_a", created_at=NOW - timedelta(hours=2),
        status="error", error_code="GATEWAY_TIMEOUT", latency_ms=1000,
        attempts=(RequestAttempt(
            model_id="m_bad", attempt_number=1, dispatched_at=NOW - timedelta(hours=2),
            status="timeout", latency_ms=1000, error_code="SIMULATED_TIMEOUT",
        ),),
    ))

    diag = run_trace_diagnostics(
        store, admin, _pricing(),
        application_id="app_a",
        provider_lookup=lambda ids: {
            "m_bad": ("prov_1", "Provider One"),
            "m_good": ("prov_2", "Provider Two"),
        },
        now=NOW,
    )

    stages_found = {h.stage for h in diag.hotspots}
    assert stages_found == {
        "guardrail_safety",
        "router_jev",
        "candidate_filter",
        "provider_execution",
        "fallback_budget",
        "degradation_drift",
    }
    assert diag.total_wasted_cost_usd > Decimal("0")

    # Verify simulated timeout was excluded from evidence
    for h in diag.hotspots:
        assert "err_sim_ignored" not in h.evidence_trace_ids
        assert len(h.evidence_trace_ids) >= 1

    # Verify provider_execution hotspot links back to evidence and its suggested_fix runs in Simulator
    prov_hs = next(h for h in diag.hotspots if h.stage == "provider_execution")
    assert prov_hs.slice.model_id == "m_bad"
    assert prov_hs.slice.provider_id == "prov_1"
    assert prov_hs.suggested_fix is not None
    assert prov_hs.suggested_fix.simulation_scenario is not None

    sim = run_trace_simulation(
        store, admin, _pricing(),
        TraceSimulationRequest(
            application_id="app_a",
            include_default_presets=False,
            scenarios=(prov_hs.suggested_fix.simulation_scenario,),
        ),
        now=NOW,
    )
    fix_point = next(p for p in sim.points if p.scenario_id == prov_hs.suggested_fix.simulation_scenario.id)
    assert all(entry.model_id != "m_bad" for entry in fix_point.metrics.model_distribution)


def test_diagnostics_skips_drift_when_below_min_samples():
    store = InMemoryTraceStore()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())
    # Only 3 baseline & 3 current traces (< MIN_DRIFT_SAMPLES=10)
    for i in range(3):
        store.save(_ok_trace(f"b_{i}", model_id="m_good", ts=NOW - timedelta(days=9, hours=i), latency_ms=200))
        store.save(_ok_trace(f"c_{i}", model_id="m_good", ts=NOW - timedelta(days=1, hours=i), latency_ms=2500))

    diag = run_trace_diagnostics(store, admin, _pricing(), application_id="app_a", now=NOW)
    assert all(h.stage != "degradation_drift" for h in diag.hotspots)


def test_diagnostics_detects_model_error_rate_drift_when_failed_traces_have_null_actual_model():
    store = InMemoryTraceStore()
    admin = CallerContext(role="platform_admin", application_ids=frozenset())

    # Baseline: 12 successful requests on m_good (0% error rate)
    for i in range(12):
        store.save(_ok_trace(f"base_ok_{i}", model_id="m_good", ts=NOW - timedelta(days=9, hours=i), latency_ms=350))

    # Current: 9 successes + 3 failures where actual_model is None (25% error rate -> +25pp drift!)
    for i in range(9):
        store.save(_ok_trace(f"cur_ok_{i}", model_id="m_good", ts=NOW - timedelta(days=1, hours=i), latency_ms=350))
    for i in range(3):
        ts = NOW - timedelta(hours=i + 1)
        store.save(RequestTrace(
            id=f"cur_fail_{i}", application_id="app_a", created_at=ts,
            status="error", error_code="PROVIDER_ERROR", latency_ms=600,
            routing=RoutingMetadata(selected_model="m_good", actual_model=None, policy_version="pol_v1"),
            attempts=(RequestAttempt(
                model_id="m_good", attempt_number=1, dispatched_at=ts, status="error",
                latency_ms=600, error_code="PROVIDER_SERVER_ERROR",
            ),),
        ))

    diag = run_trace_diagnostics(store, admin, _pricing(), application_id="app_a", now=NOW)
    err_drift = [
        h for h in diag.hotspots
        if h.stage == "degradation_drift" and h.slice.error_code == "DRIFT_ERROR_RATE" and h.slice.model_id == "m_good"
    ]
    assert len(err_drift) == 1
    assert err_drift[0].baseline_value == 0.0
    assert err_drift[0].current_value == 0.25
    assert "cur_fail_0" in err_drift[0].evidence_trace_ids
