from datetime import timedelta

import pytest

from src.models.observability import RequestAttempt, RequestTrace, RoutingMetadata
from src.services.observability import InMemoryTraceStore
from src.services.observability_access import CallerContext
from src.services.trace_diagnostics import trace_diagnostics
from tests.fixtures.trace_analysis import END, incident_trace, seed_gemini_incident

CALLER = CallerContext(role="ai_engineer", application_ids=frozenset({"app_001"}))


def test_gemini_increase_counts_provider_attempts_and_recovered_requests():
    store = InMemoryTraceStore(clock=lambda: END)
    seed_gemini_incident(store)
    report = trace_diagnostics(store, CALLER, "app_001", END, 1, now=END,
                               provider_lookup=lambda _: {"model_gemini": ("gemini", "Gemini")})
    group = next(g for g in report.groups if g.signal == "PROVIDER_RATE_LIMITED")
    assert (group.stage, group.provider_id, group.model_id, group.status) == (
        "primary", "gemini", "model_gemini", "increased",
    )
    assert (group.current.events, group.current.denominator) == (8, 20)
    assert (group.baseline.events, group.baseline.denominator, group.delta_pp) == (0, 20, 40)
    assert (group.affected_requests, group.recovered_requests) == (8, 8)
    assert group.trace_ids == tuple(f"current_{i}" for i in range(5))


def test_safety_simulation_cache_and_cancelled_traffic_do_not_pollute_provider_counts():
    store = InMemoryTraceStore(clock=lambda: END)
    at = END - timedelta(minutes=30)
    store.save(incident_trace("true_429", at, error="PROVIDER_RATE_LIMITED"))
    store.save(incident_trace("fault_test", at, error="SIMULATED_TIMEOUT", recovered=True))
    store.save(incident_trace("cancel", at).model_copy(update={"status": "cancelled"}))
    store.save(RequestTrace(
        id="cached", application_id="app_001", created_at=at, status="success",
        cache="hit", cache_source_request_id="earlier_success", estimated_cost_usd=0,
        routing=RoutingMetadata(selected_model="model_gemini", actual_model="model_gemini", policy_version="fixture"),
    ))
    store.save(RequestTrace(id="guard", application_id="app_001", created_at=at,
                            status="error", error_code="SAFETY_BLOCKED", safety_flags=("prompt_injection",)))
    groups = {g.signal: g for g in trace_diagnostics(store, CALLER, "app_001", END, 1, now=END).groups}
    assert groups["PROVIDER_RATE_LIMITED"].current.denominator == 1
    assert groups["PROVIDER_RATE_LIMITED"].status == "insufficient_sample"
    assert groups["SIMULATED_TIMEOUT"].category == "simulation"
    assert groups["SAFETY_BLOCKED"].stage == "guardrail"
    assert groups["SAFETY_BLOCKED"].current.denominator == 4


def test_counts_multiple_classifier_failures_once_per_request_and_does_not_guess_missing_stage():
    at = END - timedelta(minutes=20)
    store = InMemoryTraceStore(clock=lambda: END)
    attempt = RequestAttempt(attempt_number=1, model_id="classifier_lite", dispatched_at=at,
                             status="timeout", error_code="ATTEMPT_TIMEOUT")
    store.save(RequestTrace(id="r", application_id="app_001", created_at=at, status="error", error_code="NO_ROUTE",
                            auxiliary_calls=(attempt, attempt.model_copy(update={"attempt_number": 2}))))
    store.save(RequestTrace(id="legacy", application_id="app_001", created_at=at, status="error"))
    report = trace_diagnostics(store, CALLER, "app_001", END, 1, now=END)
    timeout = next(g for g in report.groups if g.signal == "ATTEMPT_TIMEOUT")
    assert (timeout.stage, timeout.current.events, timeout.affected_requests) == ("classifier", 2, 1)
    assert next(g for g in report.groups if g.signal == "NO_ROUTE").stage == "unknown"
    legacy = next(g for g in report.groups if g.signal == "UNCLASSIFIED_REQUEST_FAILURE")
    assert (legacy.stage, legacy.trace_ids) == ("unknown", ("legacy",))


@pytest.mark.parametrize(("baseline_errors", "current_errors", "expected"), [
    (2, 3, "below_threshold"), (2, 4, "increased"), (15, 20, "below_threshold"), (0, 2, "below_threshold"),
])
def test_threshold_uses_both_relative_increase_and_percentage_points(baseline_errors, current_errors, expected):
    store = InMemoryTraceStore(clock=lambda: END)
    for label, offset, errors in (("past", 90, baseline_errors), ("now", 30, current_errors)):
        for i in range(20):
            store.save(incident_trace(
                f"{label}_{i}", END - timedelta(minutes=offset, seconds=i),
                error="PROVIDER_RATE_LIMITED" if i < errors else None,
            ))
    assert trace_diagnostics(store, CALLER, "app_001", END, 1, now=END).groups[0].status == expected


def test_reports_incomplete_coverage_when_truncated(monkeypatch):
    store = InMemoryTraceStore(clock=lambda: END)
    seed_gemini_incident(store)
    monkeypatch.setattr("src.services.trace_diagnostics._MAX_TRACES", 10)
    report = trace_diagnostics(store, CALLER, "app_001", END, 1, now=END)
    group = next(g for g in report.groups if g.signal == "PROVIDER_RATE_LIMITED")
    assert not report.current.complete
    assert report.current.truncated
    assert group.status == "incomplete_data"
    assert group.delta_pp is None


def test_excludes_expired_traces_even_before_the_purge_job_runs():
    cutoff = END - timedelta(minutes=30)
    now = cutoff + timedelta(days=30)
    store = InMemoryTraceStore(clock=lambda: END)
    for trace_id, timestamp in (("expired", cutoff - timedelta(seconds=1)), ("retained", cutoff)):
        store.save(incident_trace(trace_id, timestamp, error="PROVIDER_RATE_LIMITED"))

    report = trace_diagnostics(store, CALLER, "app_001", END, 1, now=now)
    assert report.current.traces_read == 1
    assert not report.current.complete
    assert not report.current.truncated
    assert report.baseline.traces_read == 0
    assert len(report.groups) == 1
    assert report.groups[0].trace_ids == ("retained",)
    assert report.groups[0].status == "incomplete_data"
    assert report.groups[0].delta_pp is None
