"""FR-010: Metadata-only counterfactual trace simulation & 3D Pareto frontier engine.

Evaluates multiple routing strategies (presets + custom weight/model/budget scenarios)
against real F04 RequestTraces with zero external LLM calls:
- Re-ranks candidates directly from recorded `routing_decision.candidate_probabilities`
  using `smart_routing.policy_engine.rank_candidates`.
- Re-prices token usage via `VersionedPricing` (exact `Decimal` arithmetic).
- Estimates latency distribution via token-rank quantile matching on observed model latencies.
- Strictly separates F05 `quality_score` from Jev `expected_suitability`.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil

from src.models.observability import (
    MeasurementCoverage,
    QualityScore,
    RequestTrace,
    TokenUsage,
)
from src.models.trace_simulation import (
    ExcludedTraceCounts,
    ParetoExclusion,
    ParetoQualityAxis,
    ParetoStatus,
    ScenarioCoverage,
    ScenarioDelta,
    ScenarioMetrics,
    SimulatedModelCount,
    SimulatedParetoPoint,
    SimulationScenarioInput,
    TraceSimulationRequest,
    TraceSimulationResponse,
)
from src.services.observability import TraceQuery, TraceStore, VersionedPricing, _answer_attempt
from src.services.observability_access import CallerContext, read_scope
from src.services.smart_routing.candidate_filter import estimate_request_cost_usd
from src.services.smart_routing.contracts import (
    JevDecisionResult,
    ModelCapabilityProfile,
    ModelPerformanceInfo,
    ModelPricingInfo,
    RequestMetadata,
    SmartRoutingObjective,
)
from src.services.smart_routing.policy_engine import rank_candidates

DEFAULT_WINDOW_DAYS = 7
MIN_PARETO_COVERAGE = 0.80

DEFAULT_ASSUMPTIONS: tuple[str, ...] = (
    "Metadata-only counterfactual simulation: zero external LLM calls; prompts and raw outputs are never read.",
    "Counterfactual token cost assumes equivalent prompt and completion token counts across candidate models.",
    "Counterfactual latency uses token-rank quantile matching on historically observed latencies per model.",
    "F05 benchmark quality_score is kept strictly separate from Jev expected_suitability.",
)


@dataclass(frozen=True)
class _ModelStats:
    latencies_ms: tuple[int, ...]
    average_latency_ms: float | None
    p95_latency_ms: int | None
    error_rate: float | None
    timeout_rate: float | None
    sample_count: int


def _percentile(sorted_values: Sequence[int], pct: float) -> int | None:
    if not sorted_values:
        return None
    index = max(0, min(len(sorted_values) - 1, ceil(len(sorted_values) * pct) - 1))
    return sorted_values[index]


def _quantile_value(sorted_values: Sequence[int], quantile: float) -> int | None:
    if not sorted_values:
        return None
    clamped = max(0.0, min(1.0, quantile))
    index = min(len(sorted_values) - 1, int(round(clamped * (len(sorted_values) - 1))))
    return sorted_values[index]


def _has_simulated_timeout(trace: RequestTrace) -> bool:
    return any(attempt.error_code == "SIMULATED_TIMEOUT" for attempt in trace.attempts)


def _extract_jev_probabilities(trace: RequestTrace) -> dict[str, float]:
    rd = trace.routing_decision
    if not isinstance(rd, dict):
        return {}
    decision = rd.get("decision")
    if not isinstance(decision, dict):
        return {}
    raw = decision.get("candidate_probabilities")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, float] = {}
    for model_id, value in raw.items():
        if isinstance(model_id, str) and isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0:
            result[model_id] = float(value)
    return result


def _extract_routing_latency_ms(trace: RequestTrace) -> int:
    rd = trace.routing_decision
    if isinstance(rd, dict) and isinstance(rd.get("routing_latency_ms"), int) and rd["routing_latency_ms"] >= 0:
        return rd["routing_latency_ms"]
    aux = [call.latency_ms for call in trace.auxiliary_calls if call.latency_ms is not None]
    return sum(aux)


def _auxiliary_cost_usd(trace: RequestTrace) -> Decimal | None:
    if not trace.auxiliary_calls:
        return Decimal("0")
    costs = [call.estimated_cost_usd for call in trace.auxiliary_calls if call.estimated_cost_usd is not None]
    return sum(costs, Decimal("0")) if len(costs) == len(trace.auxiliary_calls) else None


def _build_model_stats(traces: Sequence[RequestTrace]) -> dict[str, _ModelStats]:
    latencies: dict[str, list[int]] = defaultdict(list)
    total_attempts: Counter[str] = Counter()
    failed_attempts: Counter[str] = Counter()
    timeout_attempts: Counter[str] = Counter()

    for trace in traces:
        if _has_simulated_timeout(trace):
            continue
        for attempt in trace.attempts:
            total_attempts[attempt.model_id] += 1
            if attempt.status == "success" and attempt.latency_ms is not None:
                latencies[attempt.model_id].append(attempt.latency_ms)
            elif attempt.status == "timeout":
                failed_attempts[attempt.model_id] += 1
                timeout_attempts[attempt.model_id] += 1
            elif attempt.status == "error":
                failed_attempts[attempt.model_id] += 1

    stats: dict[str, _ModelStats] = {}
    all_models = set(total_attempts) | set(latencies)
    for model_id in all_models:
        sorted_lat = tuple(sorted(latencies.get(model_id, ())))
        count = total_attempts[model_id]
        stats[model_id] = _ModelStats(
            latencies_ms=sorted_lat,
            average_latency_ms=(sum(sorted_lat) / len(sorted_lat)) if sorted_lat else None,
            p95_latency_ms=_percentile(sorted_lat, 0.95),
            error_rate=(failed_attempts[model_id] / count) if count else None,
            timeout_rate=(timeout_attempts[model_id] / count) if count else None,
            sample_count=count,
        )
    return stats


def _quality_lookup(quality_scores: Iterable[QualityScore]) -> tuple[dict[tuple[str, str], float], dict[str, float], str | None]:
    by_app_model: dict[tuple[str, str], list[float]] = defaultdict(list)
    by_model: dict[str, list[float]] = defaultdict(list)
    sources: set[str] = set()
    for item in quality_scores:
        clamped = max(0.0, min(1.0, float(item.score)))
        by_app_model[(item.application_id, item.model_id)].append(clamped)
        by_model[item.model_id].append(clamped)
        sources.add(item.source)
    app_map = {key: sum(vals) / len(vals) for key, vals in by_app_model.items()}
    model_map = {key: sum(vals) / len(vals) for key, vals in by_model.items()}
    source_label = sorted(sources)[0] if len(sources) == 1 else ("mixed_f05_quality" if sources else None)
    return app_map, model_map, source_label


def _resolve_model_profiles(
    traces: Sequence[RequestTrace],
    pricing: VersionedPricing,
    model_stats: Mapping[str, _ModelStats],
    quality_by_model: Mapping[str, float],
    catalog_profiles: Mapping[str, ModelCapabilityProfile] | None,
    at: datetime,
) -> dict[str, ModelCapabilityProfile]:
    discovered_ids: set[str] = set(catalog_profiles.keys()) if catalog_profiles else set()
    for trace in traces:
        if trace.routing and trace.routing.selected_model:
            discovered_ids.add(trace.routing.selected_model)
        if trace.routing and trace.routing.actual_model:
            discovered_ids.add(trace.routing.actual_model)
        for attempt in trace.attempts:
            discovered_ids.add(attempt.model_id)
        for model_id in _extract_jev_probabilities(trace):
            discovered_ids.add(model_id)

    sample_usage = TokenUsage(prompt_tokens=1_000_000, completion_tokens=0, total_tokens=1_000_000)
    sample_out = TokenUsage(prompt_tokens=0, completion_tokens=1_000_000, total_tokens=1_000_000)

    resolved: dict[str, ModelCapabilityProfile] = {}
    for model_id in sorted(discovered_ids):
        base = catalog_profiles.get(model_id) if catalog_profiles else None
        st = model_stats.get(model_id)
        price_in = pricing.price_usage(model_id, sample_usage, at)
        price_out = pricing.price_usage(model_id, sample_out, at)

        perf = ModelPerformanceInfo(
            average_latency_ms=st.average_latency_ms if st else (base.performance.average_latency_ms if base else None),
            p95_latency_ms=st.p95_latency_ms if st else (base.performance.p95_latency_ms if base else None),
            success_rate=(1.0 - st.error_rate) if (st and st.error_rate is not None) else (base.performance.success_rate if base else None),
            quality_score=quality_by_model.get(model_id, base.performance.quality_score if base else None),
            sample_count=st.sample_count if st else (base.performance.sample_count if base else 0),
        )
        if base is not None:
            pricing_info = ModelPricingInfo(
                input_per_million_tokens=price_in if price_in is not None else base.pricing.input_per_million_tokens,
                output_per_million_tokens=price_out if price_out is not None else base.pricing.output_per_million_tokens,
            )
            resolved[model_id] = base.model_copy(update={"pricing": pricing_info, "performance": perf})
        else:
            resolved[model_id] = ModelCapabilityProfile(
                model_id=model_id,
                model_name=model_id,
                display_name=model_id,
                provider_id="unknown",
                provider="unknown",
                pricing=ModelPricingInfo(
                    input_per_million_tokens=price_in,
                    output_per_million_tokens=price_out,
                ),
                performance=perf,
            )
    return resolved


def _default_presets(traces: Sequence[RequestTrace], available_models: Sequence[str]) -> list[SimulationScenarioInput]:
    presets: list[SimulationScenarioInput] = [
        SimulationScenarioInput(id="baseline", name="Current Policy (Observed Baseline)", kind="baseline"),
        SimulationScenarioInput(
            id="preset_balanced",
            name="Balanced Smart Routing (0.70 / 0.20 / 0.10)",
            kind="smart_routing",
            objective=SmartRoutingObjective(strategy="balanced", suitability_weight=0.70, cost_weight=0.20, latency_weight=0.10),
        ),
        SimulationScenarioInput(
            id="preset_cost",
            name="Cost-Optimized Routing (0.30 / 0.55 / 0.15)",
            kind="smart_routing",
            objective=SmartRoutingObjective(strategy="cost_optimized", suitability_weight=0.30, cost_weight=0.55, latency_weight=0.15),
        ),
        SimulationScenarioInput(
            id="preset_quality",
            name="Quality-Optimized Routing (0.75 / 0.15 / 0.10)",
            kind="smart_routing",
            objective=SmartRoutingObjective(strategy="quality_optimized", suitability_weight=0.75, cost_weight=0.15, latency_weight=0.10),
        ),
        SimulationScenarioInput(
            id="preset_latency",
            name="Latency-Optimized Routing (0.30 / 0.15 / 0.55)",
            kind="smart_routing",
            objective=SmartRoutingObjective(strategy="latency_optimized", suitability_weight=0.30, cost_weight=0.15, latency_weight=0.55),
        ),
    ]
    model_freq: Counter[str] = Counter()
    for trace in traces:
        if trace.routing and trace.routing.actual_model:
            model_freq[trace.routing.actual_model] += 1
        for model_id in _extract_jev_probabilities(trace):
            model_freq[model_id] += 1
    top_models = [model_id for model_id, _ in model_freq.most_common(3)]
    if not top_models:
        top_models = list(available_models[:3])
    for index, model_id in enumerate(top_models, 1):
        presets.append(
            SimulationScenarioInput(
                id=f"fixed_{index}",
                name=f"Fixed Model · {model_id}",
                kind="fixed_model",
                fixed_model_id=model_id,
            )
        )
    return presets


def _trace_usage_and_dispatch(trace: RequestTrace) -> tuple[TokenUsage | None, datetime]:
    answer = _answer_attempt(trace, trace.attempts)
    if answer is not None and answer.usage is not None:
        return answer.usage, answer.dispatched_at
    if trace.usage is not None:
        dispatched_at = trace.attempts[-1].dispatched_at if trace.attempts else trace.created_at
        return trace.usage, dispatched_at
    for attempt in reversed(trace.attempts):
        if attempt.usage is not None:
            return attempt.usage, attempt.dispatched_at
    return None, trace.created_at


def _scenario_config_label(scenario: SimulationScenarioInput) -> str:
    if scenario.kind == "baseline":
        return "observed_policy"
    if scenario.kind == "fixed_model":
        return f"fixed:{scenario.fixed_model_id}"
    assert scenario.objective is not None
    w_s, w_c, w_l = scenario.objective.normalized_weights()
    parts = [f"{scenario.objective.strategy} ({w_s:.2f}/{w_c:.2f}/{w_l:.2f})"]
    if scenario.objective.allowed_model_ids:
        parts.append(f"allow={len(scenario.objective.allowed_model_ids)}")
    if scenario.blocked_model_ids:
        parts.append(f"block={len(scenario.blocked_model_ids)}")
    if scenario.objective.max_estimated_cost_usd is not None:
        parts.append(f"cap=${scenario.objective.max_estimated_cost_usd}")
    return " · ".join(parts)


def _select_model_for_trace(
    trace: RequestTrace,
    scenario: SimulationScenarioInput,
    profiles: Mapping[str, ModelCapabilityProfile],
    pricing: VersionedPricing,
    usage: TokenUsage | None,
    dispatched_at: datetime,
) -> tuple[str | None, float | None, bool]:
    """Return (selected_model_id, jev_suitability_prob, used_jev_probs)."""
    jev_probs = _extract_jev_probabilities(trace)
    has_jev = bool(jev_probs)

    if scenario.kind == "baseline":
        actual = trace.routing.actual_model if trace.routing and trace.routing.actual_model else (
            trace.routing.selected_model if trace.routing else None
        )
        suitability = jev_probs.get(actual) if (actual and has_jev) else None
        return actual, suitability, has_jev

    if scenario.kind == "fixed_model":
        model_id = scenario.fixed_model_id
        assert model_id is not None
        if model_id in scenario.blocked_model_ids:
            return None, None, has_jev
        suitability = jev_probs.get(model_id) if has_jev else None
        return model_id, suitability, has_jev

    assert scenario.objective is not None
    objective = scenario.objective
    blocked = set(scenario.blocked_model_ids)
    allowed_models = set(objective.allowed_model_ids)
    allowed_providers = set(objective.allowed_provider_ids)

    req_meta = RequestMetadata(
        request_id=trace.id,
        application_id=trace.application_id,
        input_tokens=usage.prompt_tokens if usage else 256,
        expected_output_tokens=max(1, usage.completion_tokens) if usage else 256,
    )

    candidate_pool: list[ModelCapabilityProfile] = []
    # When Jev probabilities exist, re-rank strictly among Jev-evaluated candidates so
    # un-evaluated catalog models do not receive fabricated 0.0 suitability scores.
    pool_ids = sorted(jev_probs.keys()) if has_jev else sorted(profiles.keys())
    for model_id in pool_ids:
        profile = profiles.get(model_id)
        if profile is None or not profile.enabled or profile.status != "available":
            continue
        if model_id in blocked:
            continue
        if allowed_models and model_id not in allowed_models:
            continue
        if allowed_providers and profile.provider_id not in allowed_providers:
            continue
        if has_jev and objective.min_selection_probability is not None:
            if jev_probs.get(model_id, 0.0) < objective.min_selection_probability:
                continue
        if objective.max_estimated_cost_usd is not None:
            est = pricing.price_usage(model_id, usage, dispatched_at) if usage else estimate_request_cost_usd(profile, req_meta)
            if est is not None and est > objective.max_estimated_cost_usd:
                continue
        candidate_pool.append(profile)

    if not candidate_pool:
        return None, None, has_jev

    jev_result = (
        JevDecisionResult(
            selected_model=max(jev_probs, key=jev_probs.__getitem__),
            selection_probability=max(jev_probs.values()),
            candidate_probabilities=jev_probs,
            status="success",
        )
        if has_jev
        else None
    )
    ranked = rank_candidates(tuple(candidate_pool), req_meta, objective, jev_result=jev_result)
    chosen = ranked[0].profile.model_id
    suitability = jev_probs.get(chosen) if has_jev else None
    return chosen, suitability, has_jev


def _simulate_scenario(
    scenario: SimulationScenarioInput,
    eligible_traces: Sequence[RequestTrace],
    token_quantiles: Mapping[str, float],
    profiles: Mapping[str, ModelCapabilityProfile],
    model_stats: Mapping[str, _ModelStats],
    pricing: VersionedPricing,
    quality_by_app_model: Mapping[tuple[str, str], float],
    quality_by_model: Mapping[str, float],
    quality_source: str | None,
) -> ScenarioMetrics:
    total = len(eligible_traces)
    costs: list[Decimal] = []
    latencies: list[int] = []
    qualities: list[float] = []
    suitabilities: list[float] = []
    error_probs: list[float] = []
    fallback_probs: list[float] = []
    model_counts: Counter[str] = Counter()
    no_route_count = 0
    jev_count = 0

    for trace in eligible_traces:
        usage, dispatched_at = _trace_usage_and_dispatch(trace)
        chosen, suitability, used_jev = _select_model_for_trace(
            trace, scenario, profiles, pricing, usage, dispatched_at,
        )
        if used_jev:
            jev_count += 1
        if chosen is None:
            no_route_count += 1
            error_probs.append(1.0)
            continue

        model_counts[chosen] += 1
        actual_model = trace.routing.actual_model if trace.routing else None
        same_as_actual = chosen == actual_model and trace.status == "success"

        # 1. Cost estimation
        if scenario.kind == "baseline":
            if trace.estimated_cost_usd is not None:
                costs.append(trace.estimated_cost_usd)
        elif same_as_actual and trace.estimated_cost_usd is not None:
            if scenario.kind == "fixed_model":
                aux = _auxiliary_cost_usd(trace)
                costs.append(max(Decimal("0"), trace.estimated_cost_usd - aux) if aux is not None else trace.estimated_cost_usd)
            else:
                costs.append(trace.estimated_cost_usd)
        elif usage is not None:
            model_cost = pricing.price_usage(chosen, usage, dispatched_at)
            if model_cost is not None:
                if scenario.kind == "smart_routing":
                    aux = _auxiliary_cost_usd(trace)
                    if aux is not None:
                        costs.append(model_cost + aux)
                else:
                    costs.append(model_cost)

        # 2. Latency estimation
        if scenario.kind == "baseline":
            if trace.latency_ms is not None:
                latencies.append(trace.latency_ms)
        elif same_as_actual and trace.latency_ms is not None:
            if scenario.kind == "fixed_model":
                latencies.append(max(0, trace.latency_ms - _extract_routing_latency_ms(trace)))
            else:
                latencies.append(trace.latency_ms)
        else:
            st = model_stats.get(chosen)
            q = token_quantiles.get(trace.id, 0.5)
            est_lat = _quantile_value(st.latencies_ms, q) if (st and st.latencies_ms) else None
            if est_lat is None:
                profile = profiles.get(chosen)
                if profile and profile.performance.average_latency_ms is not None:
                    est_lat = int(round(profile.performance.average_latency_ms))
            if est_lat is not None:
                if scenario.kind == "smart_routing":
                    est_lat += _extract_routing_latency_ms(trace)
                latencies.append(est_lat)

        # 3. Quality (F05) and Suitability (Jev) kept strictly separate
        q_score = quality_by_app_model.get((trace.application_id, chosen))
        if q_score is None:
            q_score = quality_by_model.get(chosen)
        if q_score is not None:
            qualities.append(q_score)
        if suitability is not None:
            suitabilities.append(suitability)

        # 4. Reliability / Fallback Risk
        if scenario.kind == "baseline":
            error_probs.append(1.0 if trace.status == "error" else 0.0)
            fallback_probs.append(1.0 if trace.fallback_used else 0.0)
        else:
            st = model_stats.get(chosen)
            if st and st.error_rate is not None:
                error_probs.append(st.error_rate)
                fallback_probs.append(st.error_rate if scenario.kind == "smart_routing" else 0.0)
            else:
                error_probs.append(0.0)
                fallback_probs.append(0.0)

    sorted_lat = sorted(latencies)
    total_cost = sum(costs, Decimal("0")) if costs else None
    avg_cost = (total_cost / Decimal(len(costs))) if (total_cost is not None and costs) else None
    routed_total = sum(model_counts.values())

    distribution = tuple(
        SimulatedModelCount(
            model_id=model_id,
            request_count=count,
            share=round(count / routed_total, 4) if routed_total else 0.0,
        )
        for model_id, count in model_counts.most_common()
    )

    return ScenarioMetrics(
        total_cost_usd=total_cost,
        average_cost_usd=avg_cost,
        average_latency_ms=round(sum(sorted_lat) / len(sorted_lat), 2) if sorted_lat else None,
        p50_latency_ms=_percentile(sorted_lat, 0.50),
        p95_latency_ms=_percentile(sorted_lat, 0.95),
        quality_score=round(sum(qualities) / len(qualities), 4) if qualities else None,
        quality_source=quality_source if qualities else None,
        expected_suitability=round(sum(suitabilities) / len(suitabilities), 4) if suitabilities else None,
        estimated_error_rate=round(sum(error_probs) / len(error_probs), 4) if error_probs else None,
        fallback_risk_rate=round(sum(fallback_probs) / len(fallback_probs), 4) if fallback_probs else None,
        no_route_count=no_route_count,
        model_distribution=distribution,
        coverage=ScenarioCoverage(
            cost=MeasurementCoverage(available=len(costs), total=total),
            latency=MeasurementCoverage(available=len(latencies), total=total),
            quality=MeasurementCoverage(available=len(qualities), total=total),
            suitability=MeasurementCoverage(available=len(suitabilities), total=total),
            jev_decisions=MeasurementCoverage(available=jev_count, total=total),
        ),
        measurement_mode="measured" if scenario.kind == "baseline" else "estimated",
    )


def _select_pareto_quality_axis(metrics_list: Sequence[ScenarioMetrics], eligible_traces: int) -> ParetoQualityAxis:
    if eligible_traces == 0:
        return "none"
    f05_ready = sum(
        1 for m in metrics_list
        if m.quality_score is not None and m.coverage.quality.available / eligible_traces >= MIN_PARETO_COVERAGE
    )
    if f05_ready >= 2:
        return "f05_quality_score"
    suit_ready = sum(
        1 for m in metrics_list
        if m.expected_suitability is not None and m.coverage.suitability.available / eligible_traces >= MIN_PARETO_COVERAGE
    )
    if suit_ready >= 2:
        return "expected_suitability"
    return "none"


def _pareto_exclusions(
    metrics: ScenarioMetrics,
    quality_axis: ParetoQualityAxis,
    eligible_traces: int,
) -> tuple[ParetoExclusion, ...]:
    exclusions: list[ParetoExclusion] = []
    if metrics.no_route_count > 0:
        exclusions.append("NO_ELIGIBLE_ROUTE")

    quality_val = (
        metrics.quality_score if quality_axis == "f05_quality_score"
        else metrics.expected_suitability if quality_axis == "expected_suitability"
        else None
    )
    if metrics.total_cost_usd is None or metrics.p95_latency_ms is None or quality_val is None:
        exclusions.append("MISSING_METRIC")

    if eligible_traces == 0:
        exclusions.append("INCOMPLETE_COVERAGE")
    else:
        quality_cov = (
            metrics.coverage.quality.available if quality_axis == "f05_quality_score"
            else metrics.coverage.suitability.available if quality_axis == "expected_suitability"
            else 0
        )
        if (
            metrics.coverage.cost.available / eligible_traces < MIN_PARETO_COVERAGE
            or metrics.coverage.latency.available / eligible_traces < MIN_PARETO_COVERAGE
            or quality_cov / eligible_traces < MIN_PARETO_COVERAGE
        ):
            exclusions.append("INCOMPLETE_COVERAGE")

    return tuple(dict.fromkeys(exclusions))


def _pareto_vector(metrics: ScenarioMetrics, quality_axis: ParetoQualityAxis) -> tuple[Decimal, int, float]:
    assert metrics.total_cost_usd is not None and metrics.p95_latency_ms is not None
    quality_val = metrics.quality_score if quality_axis == "f05_quality_score" else metrics.expected_suitability
    assert quality_val is not None
    return (metrics.total_cost_usd, metrics.p95_latency_ms, -quality_val)


def _dominates(a: tuple[Decimal, int, float], b: tuple[Decimal, int, float]) -> bool:
    return a[0] <= b[0] and a[1] <= b[1] and a[2] <= b[2] and a != b


def _compute_delta(metrics: ScenarioMetrics, baseline: ScenarioMetrics | None) -> ScenarioDelta | None:
    if baseline is None:
        return None
    cost_delta_usd = (
        metrics.total_cost_usd - baseline.total_cost_usd
        if (metrics.total_cost_usd is not None and baseline.total_cost_usd is not None)
        else None
    )
    cost_delta_pct = (
        round(float(cost_delta_usd / baseline.total_cost_usd) * 100.0, 2)
        if (cost_delta_usd is not None and baseline.total_cost_usd and baseline.total_cost_usd > 0)
        else None
    )
    p95_delta = (
        metrics.p95_latency_ms - baseline.p95_latency_ms
        if (metrics.p95_latency_ms is not None and baseline.p95_latency_ms is not None)
        else None
    )
    quality_delta = (
        round(metrics.quality_score - baseline.quality_score, 4)
        if (metrics.quality_score is not None and baseline.quality_score is not None)
        else None
    )
    suit_delta = (
        round(metrics.expected_suitability - baseline.expected_suitability, 4)
        if (metrics.expected_suitability is not None and baseline.expected_suitability is not None)
        else None
    )
    err_delta = (
        round(metrics.estimated_error_rate - baseline.estimated_error_rate, 4)
        if (metrics.estimated_error_rate is not None and baseline.estimated_error_rate is not None)
        else None
    )
    return ScenarioDelta(
        cost_delta_usd=cost_delta_usd,
        cost_delta_pct=cost_delta_pct,
        p95_latency_delta_ms=p95_delta,
        quality_delta=quality_delta,
        suitability_delta=suit_delta,
        error_rate_delta=err_delta,
    )


def run_trace_simulation(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    request: TraceSimulationRequest,
    *,
    quality: Iterable[QualityScore] = (),
    catalog_profiles: Mapping[str, ModelCapabilityProfile] | None = None,
    now: datetime | None = None,
) -> TraceSimulationResponse:
    """Run counterfactual multi-scenario simulation and 3D Pareto ranking on scoped F04 traces."""
    scope = read_scope(caller, request.application_id)
    window_end = (request.end or now or datetime.now(UTC)).astimezone(UTC)
    window_start = (request.start or (window_end - timedelta(days=DEFAULT_WINDOW_DAYS))).astimezone(UTC)

    raw_traces = store.snapshot(
        scope,
        TraceQuery(start=window_start, end=window_end, limit=request.sample_limit + 1),
    )
    truncated = len(raw_traces) > request.sample_limit
    raw_traces = raw_traces[: request.sample_limit]
    if request.policy_version is not None:
        raw_traces = tuple(
            trace for trace in raw_traces
            if trace.routing and trace.routing.policy_version == request.policy_version
        )

    resolved_pricing = pricing.resolve()
    priced_traces = tuple(resolved_pricing.price_trace(trace) for trace in raw_traces)

    # Filter counterfactual-eligible traces while keeping transparent exclusion counts.
    eligible: list[RequestTrace] = []
    cache_hits = 0
    sim_timeouts = 0
    cancelled = 0
    guardrail_blocked = 0
    explicit_model = 0
    missing_usage = 0

    for trace in priced_traces:
        if trace.cache == "hit":
            cache_hits += 1
            continue
        if trace.status == "cancelled":
            cancelled += 1
            continue
        if _has_simulated_timeout(trace):
            sim_timeouts += 1
            continue
        if trace.error_code in ("GUARDRAIL_BLOCKED", "SAFETY_BLOCKED"):
            guardrail_blocked += 1
            continue
        if trace.routing and trace.routing.difficulty_source == "explicit":
            explicit_model += 1
            continue
        usage, _ = _trace_usage_and_dispatch(trace)
        if usage is None:
            missing_usage += 1
            continue
        eligible.append(trace)

    # Compute token-size rank quantile for each eligible trace (for realistic latency tail estimation).
    token_sizes = [
        (trace.id, usage.total_tokens if (usage := _trace_usage_and_dispatch(trace)[0]) is not None else -1)
        for trace in eligible
    ]
    sized = sorted((item for item in token_sizes if item[1] >= 0), key=lambda item: item[1])
    token_quantiles: dict[str, float] = {}
    if sized:
        denom = max(1, len(sized) - 1)
        for idx, (trace_id, _) in enumerate(sized):
            token_quantiles[trace_id] = idx / denom

    model_stats = _build_model_stats(priced_traces)
    quality_by_app_model, quality_by_model, quality_source = _quality_lookup(quality)
    profiles = _resolve_model_profiles(
        priced_traces, resolved_pricing, model_stats, quality_by_model, catalog_profiles, window_end,
    )
    available_models = tuple(sorted(profiles.keys()))

    scenarios: list[SimulationScenarioInput] = []
    seen_ids: set[str] = set()
    if request.include_default_presets:
        for preset in _default_presets(eligible, available_models):
            scenarios.append(preset)
            seen_ids.add(preset.id)
    for custom in request.scenarios:
        if custom.id not in seen_ids:
            scenarios.append(custom)
            seen_ids.add(custom.id)
    if not any(item.kind == "baseline" for item in scenarios):
        scenarios.insert(0, SimulationScenarioInput(id="baseline", name="Current Policy (Observed Baseline)", kind="baseline"))

    evaluated: list[tuple[SimulationScenarioInput, ScenarioMetrics]] = [
        (
            scenario,
            _simulate_scenario(
                scenario,
                eligible,
                token_quantiles,
                profiles,
                model_stats,
                resolved_pricing,
                quality_by_app_model,
                quality_by_model,
                quality_source,
            ),
        )
        for scenario in scenarios
    ]

    baseline_metrics = next((metrics for sc, metrics in evaluated if sc.kind == "baseline"), None)
    quality_axis = _select_pareto_quality_axis([metrics for _, metrics in evaluated], len(eligible))

    preliminary: list[tuple[SimulationScenarioInput, ScenarioMetrics, tuple[ParetoExclusion, ...]]] = [
        (scenario, metrics, _pareto_exclusions(metrics, quality_axis, len(eligible)))
        for scenario, metrics in evaluated
    ]

    eligible_vectors: dict[str, tuple[Decimal, int, float]] = {
        scenario.id: _pareto_vector(metrics, quality_axis)
        for scenario, metrics, exclusions in preliminary
        if not exclusions
    }

    points: list[SimulatedParetoPoint] = []
    for scenario, metrics, exclusions in preliminary:
        if exclusions:
            status: ParetoStatus = "excluded"
            dominated_by: tuple[str, ...] = ()
        else:
            vec = eligible_vectors[scenario.id]
            dominators = tuple(
                other_id for other_id, other_vec in eligible_vectors.items()
                if other_id != scenario.id and _dominates(other_vec, vec)
            )
            status = "dominated" if dominators else "frontier"
            dominated_by = dominators

        points.append(
            SimulatedParetoPoint(
                scenario_id=scenario.id,
                name=scenario.name,
                kind=scenario.kind,
                is_baseline=scenario.kind == "baseline",
                configuration=_scenario_config_label(scenario),
                objective=scenario.objective,
                fixed_model_id=scenario.fixed_model_id,
                blocked_model_ids=scenario.blocked_model_ids,
                metrics=metrics,
                delta_vs_baseline=None if scenario.kind == "baseline" else _compute_delta(metrics, baseline_metrics),
                status=status,
                dominated_by=dominated_by,
                exclusions=exclusions,
            )
        )

    return TraceSimulationResponse(
        application_id=request.application_id,
        window_start=window_start,
        window_end=window_end,
        policy_version=request.policy_version,
        scanned_traces=len(priced_traces),
        eligible_traces=len(eligible),
        excluded_trace_counts=ExcludedTraceCounts(
            cache_hit=cache_hits,
            simulated_timeout=sim_timeouts,
            cancelled=cancelled,
            guardrail_blocked=guardrail_blocked,
            explicit_model=explicit_model,
            missing_usage=missing_usage,
        ),
        truncated=truncated,
        pareto_quality_axis=quality_axis,
        assumptions=DEFAULT_ASSUMPTIONS,
        available_models=available_models,
        points=tuple(points),
    )
