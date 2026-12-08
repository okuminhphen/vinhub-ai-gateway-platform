"""FR-010: Automated 6-stage failure detection, slice localization & drift diagnostics.

Inspects scoped F04 RequestTraces across the Gateway pipeline:
  1. guardrail_safety   — GUARDRAIL_BLOCKED, SAFETY_BLOCKED, safety_flags (e.g. prompt_injection)
  2. router_jev         — deterministic_fallback, low selection_probability, slow Jev routing
  3. candidate_filter   — NO_ROUTE with excluded_models reasons
  4. provider_execution — failed/timed-out attempts per (provider, model, error_code)
  5. fallback_budget    — unrecovered fallback chain failures or skipped fallbacks
  6. degradation_drift  — recent vs baseline window spikes in error, P95 latency, fallback, or cost
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil

from src.models.observability import RequestAttempt, RequestTrace
from src.models.trace_simulation import (
    FailureHotspot,
    FailureSlice,
    FailureStage,
    Severity,
    SimulationScenarioInput,
    StageSummary,
    SuggestedFix,
    TraceDiagnosticsResponse,
)
from src.services.observability import ProviderLookup, TraceQuery, TraceStore, VersionedPricing
from src.services.observability_access import CallerContext, read_scope
from src.services.smart_routing.contracts import SmartRoutingObjective

ALL_STAGES: tuple[FailureStage, ...] = (
    "guardrail_safety",
    "router_jev",
    "candidate_filter",
    "provider_execution",
    "fallback_budget",
    "degradation_drift",
)

DEFAULT_DIAGNOSTICS_DAYS = 7
MIN_DRIFT_SAMPLES = 10
LOW_JEV_PROB_THRESHOLD = 0.50
SLOW_JEV_LATENCY_MS = 2000
MAX_EVIDENCE_TRACES = 10

_SEVERITY_WEIGHT: dict[Severity, float] = {
    "critical": 4.0,
    "high": 3.0,
    "medium": 2.0,
    "low": 1.0,
}


def _hotspot_id(stage: FailureStage, *parts: str | None) -> str:
    raw = "|".join([stage, *(p or "" for p in parts)])
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"hs_{stage[:4]}_{digest}"


def _safe_identifier(prefix: str, raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "_", raw).strip("_-") or "item"
    return f"{prefix}_{cleaned}"[:64]


def _percentile(values: Sequence[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, ceil(len(ordered) * pct) - 1))
    return ordered[idx]


def _has_simulated_timeout(trace: RequestTrace) -> bool:
    return any(attempt.error_code == "SIMULATED_TIMEOUT" for attempt in trace.attempts)


def _failed_attempt_waste(attempts: Sequence[RequestAttempt]) -> tuple[Decimal, int]:
    cost = Decimal("0")
    latency = 0
    for attempt in attempts:
        if attempt.status in ("error", "timeout") and attempt.error_code != "SIMULATED_TIMEOUT":
            if attempt.estimated_cost_usd is not None:
                cost += attempt.estimated_cost_usd
            if attempt.latency_ms is not None:
                latency += attempt.latency_ms
    return cost, latency


def _severity_for_rate(share: float, *, critical: float = 0.20, high: float = 0.08, medium: float = 0.03) -> Severity:
    if share >= critical:
        return "critical"
    if share >= high:
        return "high"
    if share >= medium:
        return "medium"
    return "low"


def _impact_score(severity: Severity, affected: int, share: float, wasted_cost_usd: Decimal) -> float:
    return round(
        _SEVERITY_WEIGHT[severity] * 25.0
        + min(40.0, share * 100.0)
        + min(20.0, affected * 0.5)
        + min(15.0, float(wasted_cost_usd) * 10.0),
        2,
    )


def _provider_id_of(model_id: str | None, provider_map: dict[str, tuple[str | None, str | None]]) -> str | None:
    if model_id is None:
        return None
    entry = provider_map.get(model_id)
    return entry[0] if entry else None


def _healthy_alternative_model(
    traces: Sequence[RequestTrace],
    exclude_model_id: str | None,
    exclude_provider_id: str | None,
    provider_map: dict[str, tuple[str | None, str | None]],
) -> str | None:
    successes: dict[str, int] = defaultdict(int)
    totals: dict[str, int] = defaultdict(int)
    for trace in traces:
        for attempt in trace.attempts:
            if attempt.error_code == "SIMULATED_TIMEOUT":
                continue
            totals[attempt.model_id] += 1
            if attempt.status == "success":
                successes[attempt.model_id] += 1
    candidates = [
        (successes[mid] / totals[mid], successes[mid], mid)
        for mid in totals
        if mid != exclude_model_id
        and successes[mid] > 0
        and (exclude_provider_id is None or _provider_id_of(mid, provider_map) != exclude_provider_id)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return candidates[0][2]


def run_trace_diagnostics(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    *,
    application_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    policy_version: str | None = None,
    sample_limit: int = 2000,
    provider_lookup: ProviderLookup | None = None,
    now: datetime | None = None,
) -> TraceDiagnosticsResponse:
    """Detect, localize, and rank failure hotspots & performance drift across 6 pipeline stages."""
    scope = read_scope(caller, application_id)
    window_end = (end or now or datetime.now(UTC)).astimezone(UTC)
    window_start = (start or (window_end - timedelta(days=DEFAULT_DIAGNOSTICS_DAYS))).astimezone(UTC)
    window_duration = window_end - window_start
    baseline_end = window_start
    baseline_start = window_start - window_duration

    raw_current = store.snapshot(
        scope, TraceQuery(start=window_start, end=window_end, limit=sample_limit + 1),
    )
    truncated = len(raw_current) > sample_limit
    raw_current = raw_current[:sample_limit]

    raw_baseline = store.snapshot(
        scope, TraceQuery(start=baseline_start, end=baseline_end, limit=sample_limit),
    )

    if policy_version is not None:
        raw_current = tuple(
            t for t in raw_current if t.routing and t.routing.policy_version == policy_version
        )
        raw_baseline = tuple(
            t for t in raw_baseline if t.routing and t.routing.policy_version == policy_version
        )

    resolved_pricing = pricing.resolve()
    current_traces = tuple(
        resolved_pricing.price_trace(t) for t in raw_current if not _has_simulated_timeout(t)
    )
    baseline_traces = tuple(
        resolved_pricing.price_trace(t) for t in raw_baseline if not _has_simulated_timeout(t)
    )

    all_model_ids = {
        attempt.model_id for t in current_traces for attempt in t.attempts
    } | {
        t.routing.selected_model for t in current_traces if t.routing and t.routing.selected_model
    }
    provider_map = provider_lookup(all_model_ids) if (provider_lookup and all_model_ids) else {}

    total_current = len(current_traces)
    overall_error_rate = (
        round(sum(1 for t in current_traces if t.status == "error") / total_current, 4)
        if total_current else None
    )
    overall_fallback_rate = (
        round(sum(1 for t in current_traces if t.fallback_used) / total_current, 4)
        if total_current else None
    )

    hotspots: list[FailureHotspot] = []
    stage_affected_ids: dict[FailureStage, set[str]] = {stage: set() for stage in ALL_STAGES}
    stage_wasted_cost: dict[FailureStage, Decimal] = {stage: Decimal("0") for stage in ALL_STAGES}

    if total_current > 0:
        # ── Stage 1: guardrail_safety ────────────────────────────────────────
        guardrail_groups: dict[tuple[str, str], list[RequestTrace]] = defaultdict(list)
        for trace in current_traces:
            if trace.error_code in ("GUARDRAIL_BLOCKED", "SAFETY_BLOCKED"):
                guardrail_groups[(trace.application_id, trace.error_code)].append(trace)
            elif trace.safety_flags:
                flag = trace.safety_flags[0]
                guardrail_groups[(trace.application_id, f"FLAG:{flag}")].append(trace)

        for (app_id, code), group in guardrail_groups.items():
            share = len(group) / total_current
            sev = _severity_for_rate(share, critical=0.15, high=0.05, medium=0.02)
            wasted_cost = sum((t.estimated_cost_usd or Decimal("0") for t in group if t.status == "error"), Decimal("0"))
            wasted_lat = sum(t.latency_ms or 0 for t in group if t.status == "error")
            for t in group:
                stage_affected_ids["guardrail_safety"].add(t.id)
            stage_wasted_cost["guardrail_safety"] += wasted_cost
            is_flag = code.startswith("FLAG:")
            hotspots.append(
                FailureHotspot(
                    hotspot_id=_hotspot_id("guardrail_safety", app_id, code),
                    stage="guardrail_safety",
                    severity=sev,
                    title=f"Guardrail / Safety {'signal' if is_flag else 'block'}: {code}",
                    summary=(
                        f"{len(group)} requests ({share * 100:.1f}%) in app '{app_id}' triggered {code}."
                    ),
                    slice=FailureSlice(application_id=app_id, error_code=code),
                    affected_requests=len(group),
                    share_of_requests=round(share, 4),
                    wasted_cost_usd=wasted_cost,
                    wasted_latency_ms=wasted_lat,
                    impact_score=_impact_score(sev, len(group), share, wasted_cost),
                    evidence_trace_ids=tuple(t.id for t in group[:MAX_EVIDENCE_TRACES]),
                    suggested_fix=SuggestedFix(
                        label="Review Guardrail Policy & flagged traffic",
                        action_type="review_guardrail",
                        rationale="Verify whether blocked/flagged requests reflect real prompt injection or overly strict guardrail rules.",
                    ),
                )
            )

        # ── Stage 2: router_jev ──────────────────────────────────────────────
        jev_groups: dict[tuple[str, str, str | None], list[RequestTrace]] = defaultdict(list)
        for trace in current_traces:
            rd = trace.routing_decision
            if not isinstance(rd, dict):
                continue
            decision = rd.get("decision") if isinstance(rd.get("decision"), dict) else {}
            source = decision.get("source")
            sel_prob = decision.get("selection_probability")
            r_lat = rd.get("routing_latency_ms")
            pol_ver = trace.routing.policy_version if trace.routing else None
            if source == "deterministic_fallback":
                jev_groups[(trace.application_id, "JEV_DETERMINISTIC_FALLBACK", pol_ver)].append(trace)
            elif isinstance(sel_prob, (int, float)) and float(sel_prob) < LOW_JEV_PROB_THRESHOLD:
                jev_groups[(trace.application_id, "JEV_LOW_SELECTION_PROB", pol_ver)].append(trace)
            if isinstance(r_lat, int) and r_lat >= SLOW_JEV_LATENCY_MS:
                jev_groups[(trace.application_id, "JEV_SLOW_ROUTING", pol_ver)].append(trace)

        for (app_id, issue_code, pol_ver), group in jev_groups.items():
            share = len(group) / total_current
            sev = _severity_for_rate(share, critical=0.25, high=0.10, medium=0.04)
            wasted_lat = sum(
                (t.routing_decision.get("routing_latency_ms", 0) for t in group if isinstance(t.routing_decision, dict)),
                0,
            )
            wasted_cost = sum(
                (c.estimated_cost_usd or Decimal("0") for t in group for c in t.auxiliary_calls),
                Decimal("0"),
            )
            for t in group:
                stage_affected_ids["router_jev"].add(t.id)
            stage_wasted_cost["router_jev"] += wasted_cost
            fix = (
                SuggestedFix(
                    label="Simulate latency-optimized weights",
                    action_type="adjust_weights",
                    rationale="Shift routing objective toward faster candidates to offset elevated Jev decision latency.",
                    simulation_scenario=SimulationScenarioInput(
                        id="fix_jev_latency",
                        name="Fix · Latency-Optimized Routing",
                        kind="smart_routing",
                        objective=SmartRoutingObjective(
                            strategy="latency_optimized",
                            suitability_weight=0.30,
                            cost_weight=0.15,
                            latency_weight=0.55,
                        ),
                    ),
                )
                if issue_code == "JEV_SLOW_ROUTING"
                else SuggestedFix(
                    label="Simulate balanced routing with tighter candidate pool",
                    action_type="adjust_weights",
                    rationale="High fallback or low selection confidence suggests overlapping model descriptions or Jev timeouts.",
                    simulation_scenario=SimulationScenarioInput(
                        id="fix_jev_quality",
                        name="Fix · Quality-First Routing",
                        kind="smart_routing",
                        objective=SmartRoutingObjective(
                            strategy="quality_optimized",
                            suitability_weight=0.75,
                            cost_weight=0.15,
                            latency_weight=0.10,
                        ),
                    ),
                )
            )
            hotspots.append(
                FailureHotspot(
                    hotspot_id=_hotspot_id("router_jev", app_id, issue_code, pol_ver),
                    stage="router_jev",
                    severity=sev,
                    title=f"Smart Router (Jev) issue: {issue_code}",
                    summary=(
                        f"{len(group)} requests ({share * 100:.1f}%) in app '{app_id}' hit {issue_code}"
                        + (f" under policy {pol_ver}." if pol_ver else ".")
                    ),
                    slice=FailureSlice(application_id=app_id, policy_version=pol_ver, error_code=issue_code),
                    affected_requests=len(group),
                    share_of_requests=round(share, 4),
                    wasted_cost_usd=wasted_cost,
                    wasted_latency_ms=wasted_lat,
                    impact_score=_impact_score(sev, len(group), share, wasted_cost),
                    evidence_trace_ids=tuple(t.id for t in group[:MAX_EVIDENCE_TRACES]),
                    suggested_fix=fix,
                )
            )

        # ── Stage 3: candidate_filter ────────────────────────────────────────
        filter_groups: dict[tuple[str, str, str | None], list[RequestTrace]] = defaultdict(list)
        for trace in current_traces:
            if trace.error_code == "NO_ROUTE" and not trace.attempts:
                rd = trace.routing_decision if isinstance(trace.routing_decision, dict) else {}
                excluded = rd.get("excluded_models") if isinstance(rd.get("excluded_models"), list) else []
                reasons = [
                    str(item.get("reason")) for item in excluded
                    if isinstance(item, dict) and item.get("reason")
                ]
                reason = reasons[0] if reasons else "no_eligible_model"
                pol_ver = trace.routing.policy_version if trace.routing else None
                filter_groups[(trace.application_id, reason, pol_ver)].append(trace)

        for (app_id, reason, pol_ver), group in filter_groups.items():
            share = len(group) / total_current
            sev = _severity_for_rate(share, critical=0.10, high=0.04, medium=0.01)
            for t in group:
                stage_affected_ids["candidate_filter"].add(t.id)
            fix = None
            if "budget" in reason.lower() or "cost" in reason.lower():
                fix = SuggestedFix(
                    label="Simulate relaxed cost cap (Cost-Optimized)",
                    action_type="raise_cost_cap",
                    rationale="Candidate filter rejected all models on cost ceiling; test cost-optimized routing without a hard cap.",
                    simulation_scenario=SimulationScenarioInput(
                        id="fix_relax_cap",
                        name="Fix · Cost-Optimized (No Hard Cap)",
                        kind="smart_routing",
                        objective=SmartRoutingObjective(
                            strategy="cost_optimized",
                            suitability_weight=0.30,
                            cost_weight=0.55,
                            latency_weight=0.15,
                            max_estimated_cost_usd=None,
                        ),
                    ),
                )
            hotspots.append(
                FailureHotspot(
                    hotspot_id=_hotspot_id("candidate_filter", app_id, reason, pol_ver),
                    stage="candidate_filter",
                    severity=sev,
                    title=f"Candidate Filter rejected all models ({reason})",
                    summary=(
                        f"{len(group)} requests ({share * 100:.1f}%) in app '{app_id}' ended in NO_ROUTE before dispatch "
                        f"due to '{reason}'."
                    ),
                    slice=FailureSlice(
                        application_id=app_id,
                        policy_version=pol_ver,
                        error_code="NO_ROUTE",
                        exclusion_reason=reason,
                    ),
                    affected_requests=len(group),
                    share_of_requests=round(share, 4),
                    impact_score=_impact_score(sev, len(group), share, Decimal("0")),
                    evidence_trace_ids=tuple(t.id for t in group[:MAX_EVIDENCE_TRACES]),
                    suggested_fix=fix,
                )
            )

        # ── Stage 4: provider_execution ──────────────────────────────────────
        provider_groups: dict[tuple[str, str, str | None, str], list[tuple[RequestTrace, RequestAttempt]]] = defaultdict(list)
        for trace in current_traces:
            for attempt in trace.attempts:
                if attempt.status in ("error", "timeout") and attempt.error_code != "SIMULATED_TIMEOUT":
                    err_code = attempt.error_code or ("ATTEMPT_TIMEOUT" if attempt.status == "timeout" else "PROVIDER_ERROR")
                    prov_id = _provider_id_of(attempt.model_id, provider_map)
                    provider_groups[(trace.application_id, attempt.model_id, prov_id, err_code)].append((trace, attempt))

        for (app_id, model_id, prov_id, err_code), pairs in provider_groups.items():
            unique_traces = list({t.id: t for t, _ in pairs}.values())
            share = len(unique_traces) / total_current
            sev = _severity_for_rate(share, critical=0.15, high=0.06, medium=0.02)
            wasted_cost = sum((a.estimated_cost_usd or Decimal("0") for _, a in pairs), Decimal("0"))
            wasted_lat = sum((a.latency_ms or 0 for _, a in pairs), 0)
            for t in unique_traces:
                stage_affected_ids["provider_execution"].add(t.id)
            stage_wasted_cost["provider_execution"] += wasted_cost

            fix = SuggestedFix(
                label=f"Simulate excluding {model_id}",
                action_type="block_model",
                rationale=(
                    f"Model '{model_id}' produced {len(pairs)} failed/timed-out attempts ({err_code}). "
                    "Test blocking it in the Simulator to quantify cost/latency impact."
                ),
                simulation_scenario=SimulationScenarioInput(
                    id=_safe_identifier("fix_block", model_id),
                    name=f"Fix · Exclude {model_id}",
                    kind="smart_routing",
                    objective=SmartRoutingObjective(
                        strategy="balanced",
                        suitability_weight=0.70,
                        cost_weight=0.20,
                        latency_weight=0.10,
                    ),
                    blocked_model_ids=(model_id,),
                ),
            )
            hotspots.append(
                FailureHotspot(
                    hotspot_id=_hotspot_id("provider_execution", app_id, model_id, prov_id, err_code),
                    stage="provider_execution",
                    severity=sev,
                    title=f"Provider execution failure: {model_id} ({err_code})",
                    summary=(
                        f"{len(unique_traces)} requests ({share * 100:.1f}%) hit {err_code} on '{model_id}', "
                        f"wasting ${wasted_cost:.6f} and {wasted_lat} ms."
                    ),
                    slice=FailureSlice(
                        application_id=app_id,
                        model_id=model_id,
                        provider_id=prov_id,
                        error_code=err_code,
                    ),
                    affected_requests=len(unique_traces),
                    share_of_requests=round(share, 4),
                    wasted_cost_usd=wasted_cost,
                    wasted_latency_ms=wasted_lat,
                    impact_score=_impact_score(sev, len(unique_traces), share, wasted_cost),
                    evidence_trace_ids=tuple(t.id for t in unique_traces[:MAX_EVIDENCE_TRACES]),
                    suggested_fix=fix,
                )
            )

        # ── Stage 5: fallback_budget ─────────────────────────────────────────
        fb_groups: dict[tuple[str, str | None, str], list[RequestTrace]] = defaultdict(list)
        for trace in current_traces:
            if trace.status != "error" or not trace.attempts:
                continue
            primary_model = trace.attempts[0].model_id
            rd = trace.routing_decision if isinstance(trace.routing_decision, dict) else {}
            decision = rd.get("decision") if isinstance(rd.get("decision"), dict) else {}
            candidate_count = decision.get("candidate_count") if isinstance(decision.get("candidate_count"), int) else 0
            has_fallbacks = bool(trace.routing and trace.routing.fallback_models) or candidate_count > 1

            if trace.fallback_used:
                fb_groups[(trace.application_id, primary_model, "FALLBACK_CHAIN_EXHAUSTED")].append(trace)
            elif len(trace.attempts) == 1 and has_fallbacks and trace.attempts[0].status in ("error", "timeout"):
                fb_groups[(trace.application_id, primary_model, "FALLBACK_SKIPPED_BUDGET_OR_DEADLINE")].append(trace)

        for (app_id, primary_model, reason_code), group in fb_groups.items():
            share = len(group) / total_current
            sev = _severity_for_rate(share, critical=0.12, high=0.05, medium=0.02)
            wasted_cost = Decimal("0")
            wasted_lat = 0
            for t in group:
                c, lat = _failed_attempt_waste(t.attempts)
                wasted_cost += c
                wasted_lat += lat
                stage_affected_ids["fallback_budget"].add(t.id)
            stage_wasted_cost["fallback_budget"] += wasted_cost

            prov_id = _provider_id_of(primary_model, provider_map)
            alt_model = _healthy_alternative_model(current_traces, primary_model, prov_id, provider_map)
            fix = (
                SuggestedFix(
                    label=f"Simulate explicit fallback to {alt_model}",
                    action_type="add_fallback",
                    rationale=(
                        f"Primary '{primary_model}' failed without recovery ({reason_code}); "
                        f"'{alt_model}' has healthy observed success in this window."
                    ),
                    simulation_scenario=SimulationScenarioInput(
                        id=_safe_identifier("fix_fb", alt_model),
                        name=f"Fix · Fallback → {alt_model}",
                        kind="smart_routing",
                        objective=SmartRoutingObjective(
                            strategy="balanced",
                            suitability_weight=0.70,
                            cost_weight=0.20,
                            latency_weight=0.10,
                            explicit_fallback_models=(alt_model,),
                        ),
                    ),
                )
                if alt_model
                else None
            )
            hotspots.append(
                FailureHotspot(
                    hotspot_id=_hotspot_id("fallback_budget", app_id, primary_model, reason_code),
                    stage="fallback_budget",
                    severity=sev,
                    title=f"Unrecovered fallback failure on {primary_model or 'unknown'} ({reason_code})",
                    summary=(
                        f"{len(group)} requests ({share * 100:.1f}%) failed after primary '{primary_model}' "
                        f"({reason_code}), wasting ${wasted_cost:.6f}."
                    ),
                    slice=FailureSlice(
                        application_id=app_id,
                        model_id=primary_model,
                        provider_id=prov_id,
                        error_code=reason_code,
                    ),
                    affected_requests=len(group),
                    share_of_requests=round(share, 4),
                    wasted_cost_usd=wasted_cost,
                    wasted_latency_ms=wasted_lat,
                    impact_score=_impact_score(sev, len(group), share, wasted_cost),
                    evidence_trace_ids=tuple(t.id for t in group[:MAX_EVIDENCE_TRACES]),
                    suggested_fix=fix,
                )
            )

        # ── Stage 6: degradation_drift (current vs baseline window) ──────────
        def _drift_model(trace: RequestTrace) -> str | None:
            if trace.routing:
                if trace.routing.actual_model:
                    return trace.routing.actual_model
                if trace.routing.selected_model:
                    return trace.routing.selected_model
            return trace.attempts[0].model_id if trace.attempts else None

        cur_slices: dict[tuple[str, str | None, str | None], list[RequestTrace]] = defaultdict(list)
        base_slices: dict[tuple[str, str | None, str | None], list[RequestTrace]] = defaultdict(list)
        for trace in current_traces:
            key = (
                trace.application_id,
                _drift_model(trace),
                trace.routing.policy_version if trace.routing else None,
            )
            cur_slices[key].append(trace)
        for trace in baseline_traces:
            key = (
                trace.application_id,
                _drift_model(trace),
                trace.routing.policy_version if trace.routing else None,
            )
            base_slices[key].append(trace)

        for slice_key, cur_group in cur_slices.items():
            base_group = base_slices.get(slice_key, [])
            if len(cur_group) < MIN_DRIFT_SAMPLES or len(base_group) < MIN_DRIFT_SAMPLES:
                continue
            app_id, model_id, pol_ver = slice_key
            prov_id = _provider_id_of(model_id, provider_map)
            share = len(cur_group) / total_current

            # 6a. Error rate drift (>= +5pp)
            cur_err = sum(1 for t in cur_group if t.status == "error") / len(cur_group)
            base_err = sum(1 for t in base_group if t.status == "error") / len(base_group)
            if cur_err - base_err >= 0.05:
                sev: Severity = "critical" if (cur_err - base_err) >= 0.15 else "high"
                err_traces = [t for t in cur_group if t.status == "error"]
                for t in err_traces:
                    stage_affected_ids["degradation_drift"].add(t.id)
                hotspots.append(
                    FailureHotspot(
                        hotspot_id=_hotspot_id("degradation_drift", app_id, model_id, pol_ver, "error_rate"),
                        stage="degradation_drift",
                        severity=sev,
                        title=f"Error rate spike on {model_id or app_id}",
                        summary=(
                            f"Error rate rose from {base_err * 100:.1f}% (baseline) to {cur_err * 100:.1f}% "
                            f"across {len(cur_group)} requests."
                        ),
                        slice=FailureSlice(
                            application_id=app_id, model_id=model_id, provider_id=prov_id,
                            policy_version=pol_ver, error_code="DRIFT_ERROR_RATE",
                        ),
                        affected_requests=len(err_traces) or len(cur_group),
                        share_of_requests=round(share, 4),
                        baseline_value=round(base_err, 4),
                        current_value=round(cur_err, 4),
                        metric_unit="ratio",
                        impact_score=_impact_score(sev, len(cur_group), share, Decimal("0")),
                        evidence_trace_ids=tuple(t.id for t in (err_traces or cur_group)[:MAX_EVIDENCE_TRACES]),
                    )
                )

            # 6b. P95 latency drift (>= +35% and >= +500ms)
            cur_lats = [t.latency_ms for t in cur_group if t.latency_ms is not None]
            base_lats = [t.latency_ms for t in base_group if t.latency_ms is not None]
            cur_p95 = _percentile(cur_lats, 0.95)
            base_p95 = _percentile(base_lats, 0.95)
            if cur_p95 is not None and base_p95 is not None and base_p95 > 0:
                if (cur_p95 - base_p95) >= 500 and (cur_p95 / base_p95) >= 1.35:
                    sev = "high" if (cur_p95 / base_p95) >= 1.75 else "medium"
                    slowest = sorted(
                        (t for t in cur_group if t.latency_ms is not None),
                        key=lambda t: -(t.latency_ms or 0),
                    )
                    for t in slowest[:MAX_EVIDENCE_TRACES]:
                        stage_affected_ids["degradation_drift"].add(t.id)
                    hotspots.append(
                        FailureHotspot(
                            hotspot_id=_hotspot_id("degradation_drift", app_id, model_id, pol_ver, "p95_latency"),
                            stage="degradation_drift",
                            severity=sev,
                            title=f"P95 latency degradation on {model_id or app_id}",
                            summary=(
                                f"P95 latency increased from {base_p95} ms to {cur_p95} ms "
                                f"(+{((cur_p95 / base_p95) - 1) * 100:.0f}%)."
                            ),
                            slice=FailureSlice(
                                application_id=app_id, model_id=model_id, provider_id=prov_id,
                                policy_version=pol_ver, error_code="DRIFT_P95_LATENCY",
                            ),
                            affected_requests=len(cur_group),
                            share_of_requests=round(share, 4),
                            baseline_value=float(base_p95),
                            current_value=float(cur_p95),
                            metric_unit="ms",
                            impact_score=_impact_score(sev, len(cur_group), share, Decimal("0")),
                            evidence_trace_ids=tuple(t.id for t in slowest[:MAX_EVIDENCE_TRACES]),
                            suggested_fix=SuggestedFix(
                                label="Simulate latency-optimized routing",
                                action_type="adjust_weights",
                                rationale="Shift smart routing weights toward faster candidates to mitigate P95 degradation.",
                                simulation_scenario=SimulationScenarioInput(
                                    id="fix_drift_latency",
                                    name="Fix · Latency-Optimized Routing",
                                    kind="smart_routing",
                                    objective=SmartRoutingObjective(
                                        strategy="latency_optimized",
                                        suitability_weight=0.30,
                                        cost_weight=0.15,
                                        latency_weight=0.55,
                                    ),
                                ),
                            ),
                        )
                    )

            # 6c. Fallback rate drift (>= +10pp)
            cur_fb = sum(1 for t in cur_group if t.fallback_used) / len(cur_group)
            base_fb = sum(1 for t in base_group if t.fallback_used) / len(base_group)
            if cur_fb - base_fb >= 0.10:
                sev = "high" if (cur_fb - base_fb) >= 0.25 else "medium"
                fb_traces = [t for t in cur_group if t.fallback_used]
                for t in fb_traces:
                    stage_affected_ids["degradation_drift"].add(t.id)
                hotspots.append(
                    FailureHotspot(
                        hotspot_id=_hotspot_id("degradation_drift", app_id, model_id, pol_ver, "fallback_rate"),
                        stage="degradation_drift",
                        severity=sev,
                        title=f"Fallback rate surge on {model_id or app_id}",
                        summary=(
                            f"Fallback rate jumped from {base_fb * 100:.1f}% to {cur_fb * 100:.1f}% "
                            f"across {len(cur_group)} requests."
                        ),
                        slice=FailureSlice(
                            application_id=app_id, model_id=model_id, provider_id=prov_id,
                            policy_version=pol_ver, error_code="DRIFT_FALLBACK_RATE",
                        ),
                        affected_requests=len(fb_traces),
                        share_of_requests=round(len(fb_traces) / total_current, 4),
                        baseline_value=round(base_fb, 4),
                        current_value=round(cur_fb, 4),
                        metric_unit="ratio",
                        impact_score=_impact_score(sev, len(fb_traces), len(fb_traces) / total_current, Decimal("0")),
                        evidence_trace_ids=tuple(t.id for t in fb_traces[:MAX_EVIDENCE_TRACES]),
                    )
                )

            # 6d. Average cost drift (>= +30%)
            cur_costs = [t.estimated_cost_usd for t in cur_group if t.estimated_cost_usd is not None]
            base_costs = [t.estimated_cost_usd for t in base_group if t.estimated_cost_usd is not None]
            if len(cur_costs) >= MIN_DRIFT_SAMPLES and len(base_costs) >= MIN_DRIFT_SAMPLES:
                cur_avg = sum(cur_costs, Decimal("0")) / Decimal(len(cur_costs))
                base_avg = sum(base_costs, Decimal("0")) / Decimal(len(base_costs))
                if base_avg > 0 and (cur_avg / base_avg) >= Decimal("1.30"):
                    sev = "high" if (cur_avg / base_avg) >= Decimal("1.75") else "medium"
                    extra_cost = (cur_avg - base_avg) * Decimal(len(cur_costs))
                    priciest = sorted(
                        (t for t in cur_group if t.estimated_cost_usd is not None),
                        key=lambda t: -(t.estimated_cost_usd or Decimal("0")),
                    )
                    for t in priciest[:MAX_EVIDENCE_TRACES]:
                        stage_affected_ids["degradation_drift"].add(t.id)
                    stage_wasted_cost["degradation_drift"] += extra_cost
                    hotspots.append(
                        FailureHotspot(
                            hotspot_id=_hotspot_id("degradation_drift", app_id, model_id, pol_ver, "avg_cost"),
                            stage="degradation_drift",
                            severity=sev,
                            title=f"Average cost spike on {model_id or app_id}",
                            summary=(
                                f"Average cost per request rose from ${base_avg:.6f} to ${cur_avg:.6f} "
                                f"(+{float((cur_avg / base_avg) - 1) * 100:.0f}%)."
                            ),
                            slice=FailureSlice(
                                application_id=app_id, model_id=model_id, provider_id=prov_id,
                                policy_version=pol_ver, error_code="DRIFT_COST",
                            ),
                            affected_requests=len(cur_costs),
                            share_of_requests=round(share, 4),
                            wasted_cost_usd=extra_cost,
                            baseline_value=float(base_avg),
                            current_value=float(cur_avg),
                            metric_unit="USD",
                            impact_score=_impact_score(sev, len(cur_costs), share, extra_cost),
                            evidence_trace_ids=tuple(t.id for t in priciest[:MAX_EVIDENCE_TRACES]),
                            suggested_fix=SuggestedFix(
                                label="Simulate cost-optimized routing",
                                action_type="adjust_weights",
                                rationale="Rebalance routing weights toward lower-cost models and inspect Pareto trade-off.",
                                simulation_scenario=SimulationScenarioInput(
                                    id="fix_drift_cost",
                                    name="Fix · Cost-Optimized Routing",
                                    kind="smart_routing",
                                    objective=SmartRoutingObjective(
                                        strategy="cost_optimized",
                                        suitability_weight=0.30,
                                        cost_weight=0.55,
                                        latency_weight=0.15,
                                    ),
                                ),
                            ),
                        )
                    )

    hotspots.sort(key=lambda item: (-item.impact_score, -item.affected_requests, item.hotspot_id))
    stage_hotspot_counts = {stage: sum(1 for h in hotspots if h.stage == stage) for stage in ALL_STAGES}
    stage_summaries = tuple(
        StageSummary(
            stage=stage,
            affected_requests=len(stage_affected_ids[stage]),
            share_of_requests=round(len(stage_affected_ids[stage]) / total_current, 4) if total_current else 0.0,
            wasted_cost_usd=stage_wasted_cost[stage],
            hotspot_count=stage_hotspot_counts[stage],
        )
        for stage in ALL_STAGES
    )

    total_wasted = sum(
        (_failed_attempt_waste(t.attempts)[0] for t in current_traces),
        Decimal("0"),
    )

    return TraceDiagnosticsResponse(
        application_id=application_id,
        window_start=window_start,
        window_end=window_end,
        baseline_start=baseline_start,
        baseline_end=baseline_end,
        policy_version=policy_version,
        scanned_traces=total_current,
        baseline_traces=len(baseline_traces),
        overall_error_rate=overall_error_rate,
        overall_fallback_rate=overall_fallback_rate,
        total_wasted_cost_usd=total_wasted,
        stage_summaries=stage_summaries,
        hotspots=tuple(hotspots),
        truncated=truncated,
    )
