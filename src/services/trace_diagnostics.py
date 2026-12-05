"""Read-only diagnostics from the existing, app-scoped F04 metadata."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from src.models.observability import (
    DEFAULT_RETENTION_DAYS,
    DiagnosticCategory,
    DiagnosticCounts,
    DiagnosticGroup,
    DiagnosticStage,
    DiagnosticStatus,
    DiagnosticWindow,
    RequestTrace,
    TraceDiagnosticReport,
)
from src.services.observability import ProviderLookup, TraceQuery, TraceStore
from src.services.observability_access import CallerContext, read_scope

_MAX_TRACES = 5_000


@dataclass
class Samples:
    calls: Counter[tuple[DiagnosticStage, str]] = field(default_factory=Counter)
    requests: int = 0
    events: dict[tuple[DiagnosticCategory, DiagnosticStage, str | None, str], list[tuple[str, bool]]] = field(
        default_factory=lambda: defaultdict(list)
    )


def _collect(traces: tuple[RequestTrace, ...]) -> Samples:
    samples = Samples()
    for trace in traces:
        if trace.status == "cancelled":
            continue
        samples.requests += 1
        if trace.error_code == "SAFETY_BLOCKED":
            samples.events["safety", "guardrail", None, "SAFETY_BLOCKED"].append((trace.id, False))
        for flag in trace.safety_flags:
            samples.events["safety", "guardrail", None, flag].append((trace.id, False))

        billable_calls = trace.billable_calls
        if any(call.error_code == "SIMULATED_TIMEOUT" for call in billable_calls):
            samples.events["simulation", "unknown", None, "SIMULATED_TIMEOUT"].append((trace.id, False))
            continue
        request_signal = trace.error_code
        if trace.status == "error" and request_signal is None and not any(
            call.status in ("error", "timeout") for call in billable_calls
        ):
            request_signal = "UNCLASSIFIED_REQUEST_FAILURE"
        if request_signal and request_signal != "SAFETY_BLOCKED":
            samples.events["request", "unknown", None, request_signal].append((trace.id, False))
        if trace.cache == "hit":
            continue

        recovery_at = next((
            call.attempt_number for call in trace.attempts[1:]
            if trace.status == "success" and trace.fallback_used and call.status == "success"
        ), None)
        calls = [("classifier", call) for call in trace.auxiliary_calls]
        calls.extend((
            ("primary" if i == 0 else "fallback" if trace.fallback_used else "unknown", call)
            for i, call in enumerate(trace.attempts)
        ))
        for stage, call in calls:
            if call.status == "cancelled":
                continue
            samples.calls[stage, call.model_id] += 1
            if call.status in ("error", "timeout"):
                signal = call.error_code or "UNCLASSIFIED_ATTEMPT_FAILURE"
                recovered = (
                    recovery_at is not None and stage in ("primary", "fallback") and call.attempt_number < recovery_at
                )
                samples.events["provider", stage, call.model_id, signal].append((trace.id, recovered))
    return samples


def _status(current: DiagnosticCounts, baseline: DiagnosticCounts, complete: bool) -> DiagnosticStatus:
    if not complete:
        return "incomplete_data"
    if min(current.denominator, baseline.denominator) < 20:
        return "insufficient_sample"
    observed = current.events * baseline.denominator
    previous = baseline.events * current.denominator
    if (
        current.events >= 3 and observed >= 2 * previous
        and (observed - previous) * 20 >= current.denominator * baseline.denominator
    ):
        return "increased"
    return "below_threshold"


def trace_diagnostics(
    store: TraceStore,
    caller: CallerContext | None,
    application_id: str,
    end: datetime,
    window_hours: int,
    *,
    now: datetime,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    provider_lookup: ProviderLookup = lambda _: {},
) -> TraceDiagnosticReport:
    scope = read_scope(caller, application_id)
    duration = timedelta(hours=window_hours)
    boundary = end - duration
    cutoff = now - timedelta(days=retention_days)

    def load(start: datetime, stop: datetime) -> tuple[DiagnosticWindow, Samples]:
        read_start, read_end = max(start, cutoff), min(stop, now)
        rows = store.snapshot(scope, TraceQuery(
            start=read_start, end=read_end, limit=_MAX_TRACES + 1, recorded_before=now,
        )) if read_start < read_end else ()
        truncated = len(rows) > _MAX_TRACES
        rows = rows[:_MAX_TRACES]
        window = DiagnosticWindow(
            start=start, end=stop, traces_read=len(rows), truncated=truncated,
            complete=not truncated and start >= cutoff and stop <= now,
        )
        return window, _collect(rows)

    current_window, current = load(boundary, end)
    baseline_window, baseline = load(boundary - duration, boundary)
    complete = current_window.complete and baseline_window.complete
    groups = []
    keys = current.events.keys() | baseline.events.keys()
    providers = provider_lookup({key[2] for key in keys if key[2] is not None})
    for key in keys:
        category, stage, model_id, signal = key
        records = current.events.get(key, ())
        recent = DiagnosticCounts(
            events=len(records), denominator=current.requests if model_id is None else current.calls[stage, model_id],
        )
        prior = DiagnosticCounts(
            events=len(baseline.events.get(key, ())),
            denominator=baseline.requests if model_id is None else baseline.calls[stage, model_id],
        )
        distinct = tuple(dict.fromkeys(trace_id for trace_id, _ in records))
        provider_id, provider_name = providers.get(model_id, (None, None))
        delta_pp = None
        if complete and recent.rate is not None and prior.rate is not None:
            delta_pp = round((recent.rate - prior.rate) * 100, 2)
        groups.append(DiagnosticGroup(
            category=category, stage=stage, model_id=model_id, signal=signal,
            provider_id=provider_id, provider_name=provider_name,
            denominator_kind="attempt" if model_id is not None else "request",
            current=recent, baseline=prior, delta_pp=delta_pp,
            affected_requests=len(distinct), recovered_requests=len({ref for ref, recovered in records if recovered}),
            status=_status(recent, prior, complete), trace_ids=distinct[:5],
        ))
    groups.sort(key=lambda group: (
        group.status != "increased", -group.current.events, group.category, group.stage,
        group.model_id or "", group.signal,
    ))
    return TraceDiagnosticReport(application_id=application_id, current=current_window, baseline=baseline_window, groups=groups)
