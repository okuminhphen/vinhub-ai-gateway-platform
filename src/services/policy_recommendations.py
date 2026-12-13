"""FR-011 recommendations from measured, application-scoped F04 history."""

from collections import Counter, defaultdict
from collections.abc import Sequence, Set
from datetime import datetime
from decimal import Decimal
from math import ceil
from typing import Literal

from pydantic import BaseModel, Field

from src.models.observability import RequestTrace
from src.models.policy import PolicyVersion, RoutingRule
from src.models.policy_optimization import Preference
from src.models.routing import PolicySnapshot as RoutingPlan
from src.models.routing import RequestBudget
from src.services.active_gateway import _COST_SCALE
from src.services.smart_routing.contracts import RoutingStrategy, SmartRoutingObjective
from src.services.smart_routing.irt_router import irt_mode_for

_RETRYABLE_ATTEMPTS = {
    "ATTEMPT_TIMEOUT": "timeout",
    "PROVIDER_RATE_LIMITED": "rate_limited",
    "PROVIDER_SERVER_ERROR": "server_error",
    "PROVIDER_CONNECTION_ERROR": "connection",
    "PROVIDER_AUTH_ERROR": "auth",
}


class FallbackRecommendation(BaseModel):
    task_type: str
    difficulty: Literal["easy", "medium", "hard"]
    primary_model: str
    fallback_before: tuple[str, ...]
    fallback_after: tuple[str, ...]
    route_requests: int
    unrecovered_timeouts: int
    timeout_trace_ids: tuple[str, ...]
    candidate_successes: int
    candidate_trace_ids: tuple[str, ...]
    remaining_budget_usd: Decimal
    current_fallback_reservation_usd: Decimal
    proposed_fallback_reservation_usd: Decimal


class SmartRoutingRecommendation(BaseModel):
    signal: Literal["fallback", "latency", "cost", "reliability"]
    smart_routing: SmartRoutingObjective
    max_cost_per_request_usd: Decimal | None
    max_input_tokens: int | None = Field(default=None, exclude_if=lambda value: value is None)
    trace_ids: tuple[str, ...]
    sample_count: int
    candidate_model_id: str | None = None
    observed_p95_ms: int | None = None
    candidate_p95_ms: int | None = None
    observed_mean_cost_usd: Decimal | None = None
    candidate_mean_cost_usd: Decimal | None = None
    error_rate: Decimal | None = None
    remaining_budget_usd: Decimal | None = None
    irt_candidate_pool_changed: bool = Field(default=False, exclude_if=lambda value: not value)


class PolicyRecommendations(BaseModel):
    application_id: str
    window_start: datetime
    window_end: datetime
    status: Literal["no_app_policy", "no_supported_signal", "proposed"]
    policy_id: str | None = None
    policy_version: str | None = None
    config_hash: str | None = None
    scanned_traces: int = 0
    truncated: bool = False
    proposal: FallbackRecommendation | None = None
    smart_routing_proposal: SmartRoutingRecommendation | None = None


def _is_unrecovered_timeout(trace: RequestTrace, rule: RoutingRule) -> bool:
    return (
        trace.status == "error"
        and trace.error_code == "NO_ROUTE"
        and trace.latency_ms is not None
        and len(trace.attempts) == 1
        and trace.attempts[0].model_id == rule.primary_model
        and trace.attempts[0].error_code == "ATTEMPT_TIMEOUT"
        and trace.attempts[0].status == "timeout"
    )


def eligible_trace(trace: RequestTrace, app_id: str, version: str) -> bool:
    routing = trace.routing
    return bool(
        trace.application_id == app_id and routing and routing.policy_version == version
        and routing.difficulty_source != "explicit" and trace.cache != "hit" and not trace.safety_flags
        and trace.status != "cancelled" and trace.experiment is None and all(a.error_code != "SIMULATED_TIMEOUT" for a in trace.attempts)
    )


def irt_trace(trace: RequestTrace) -> bool:
    decision = (trace.routing_decision or {}).get("decision")
    return isinstance(decision, dict) and decision.get("source") == "irt_router"


def percentile95(values: list[int]) -> int | None:
    return sorted(values)[ceil(len(values) * .95) - 1] if values else None


def _mean_cost(rows: Sequence[RequestTrace]) -> Decimal | None:
    costs = [row.estimated_cost_usd for row in rows if row.estimated_cost_usd is not None]
    return sum(costs) / len(costs) if costs else None


def _strategy(objective: SmartRoutingObjective, strategy: RoutingStrategy) -> SmartRoutingObjective:
    changed = objective.model_copy(update={"strategy": strategy})
    suitability, cost, latency = changed.normalized_weights()
    return changed.model_copy(update={
        "suitability_weight": suitability, "cost_weight": cost, "latency_weight": latency,
    })


def recommend_smart_routing(
    record: PolicyVersion, plan: RoutingPlan, history: Sequence[RequestTrace], verified_model_ids: Set[str],
    preferences: Preference, *, irt_mode: str | None = None, min_model_samples: int = 1,
    min_failure_samples: int = 1,
) -> SmartRoutingRecommendation | None:
    objective = record.snapshot.smart_routing
    if (objective is None or record.version != plan.version
            or record.snapshot.application_id not in (None, plan.app_id)):
        return None
    rows = [row for row in history if eligible_trace(row, plan.app_id, record.version)
            and (irt_mode is None or irt_trace(row))]
    if not rows:
        return None
    models = {
        model.model_id: model for model in plan.models
        if (not objective.allowed_model_ids or model.model_id in objective.allowed_model_ids)
        and (not objective.allowed_provider_ids or model.provider_id in objective.allowed_provider_ids)
        and model.model_id not in (plan.blocked_models | plan.unsafe_models)
        and (plan.allow_external_egress or not model.external)
    }
    wins: dict[str, list[RequestTrace]] = defaultdict(list)
    for row in rows:
        actual = row.routing.actual_model
        if (row.status == "success" and actual in models and actual in verified_model_ids
                and any(a.model_id == actual and a.status == "success" for a in row.attempts)):
            wins[actual].append(row)
    p95 = percentile95([row.latency_ms for row in rows if row.latency_ms is not None])
    mean_cost = _mean_cost(rows)
    failures = [row for row in rows if row.status == "error"]
    error_rate = Decimal(len(failures)) / len(rows)
    constraints = record.snapshot.constraints.max_cost_per_request_usd

    def proposal(signal, changed, evidence, **values):
        return SmartRoutingRecommendation(
            signal=signal, smart_routing=changed, max_input_tokens=record.snapshot.constraints.max_input_tokens,
            trace_ids=tuple(dict.fromkeys(row.id for row in evidence)),
            sample_count=len(rows), observed_p95_ms=p95, observed_mean_cost_usd=mean_cost, error_rate=error_rate,
            **({"max_cost_per_request_usd": constraints} | values),
        )

    balanced = _strategy(objective, "balanced")
    if (preferences.objective == "reliability" and objective.strategy in ("cost_optimized", "latency_optimized")
            and len(failures) >= min_failure_samples and error_rate >= Decimal("0.20")
            and (irt_mode is None or irt_mode_for(objective, irt_mode) != irt_mode_for(balanced, irt_mode))):
        return proposal("reliability", balanced, failures[:5] + rows[:5])

    goals = ("cost", "latency") if preferences.objective == "cost" else ("latency", "cost")
    for goal in goals:
        if goal == "latency" and (irt_mode is not None or objective.strategy != "latency_optimized") and p95 is not None:
            if preferences.objective != goal and (preferences.p95_ms is None or p95 <= preferences.p95_ms):
                continue
            measured = {
                model: percentile95(values) for model, samples in wins.items()
                if len(values := [r.latency_ms for r in samples if r.latency_ms is not None]) >= min_model_samples
            }
            if len(measured) > 1:
                fastest = min(measured, key=lambda model: (measured[model], model))
                if measured[fastest] * 10 <= p95 * 9 and measured[fastest] * 10 <= max(measured.values()) * 9:
                    changed = _strategy(objective, "latency_optimized")
                    if irt_mode is not None:
                        # Keep the current mode and remove only models measured to be materially slower.
                        # Keep unmeasured models eligible and never add a model outside the original policy.
                        slower = {model for model, latency in measured.items() if latency * 9 >= measured[fastest] * 10}
                        source_pool = objective.allowed_model_ids
                        allowed = tuple(model for model in source_pool if model not in slower)
                        if not allowed or allowed == source_pool:
                            continue
                        changed = objective.model_copy(update={
                            "allowed_model_ids": allowed,
                            "explicit_fallback_models": tuple(
                                model for model in objective.explicit_fallback_models if model in allowed
                            ),
                        })
                    return proposal(
                        "latency", changed, wins[fastest][:5] + rows[:5],
                        candidate_model_id=fastest, candidate_p95_ms=measured[fastest],
                        irt_candidate_pool_changed=irt_mode is not None,
                    )
        if goal == "cost" and mean_cost is not None:
            limit = preferences.cost_limit_usd
            if preferences.objective != goal and (limit is None or mean_cost <= limit):
                continue
            measured = {
                model: _mean_cost(covered) for model, samples in wins.items()
                if len(covered := [row for row in samples if row.estimated_cost_usd is not None]) >= min_model_samples
            }
            if len(measured) > 1:
                cheapest = min(measured, key=lambda model: (measured[model], model))
                if measured[cheapest] >= mean_cost or measured[cheapest] >= max(measured.values()):
                    continue
                changed = _strategy(objective, "cost_optimized")
                cost_cap = constraints
                if limit is not None:
                    cost_cap = min(value for value in (limit, constraints, objective.max_estimated_cost_usd) if value is not None)
                    changed = changed.model_copy(update={"max_estimated_cost_usd": cost_cap})
                effect = (
                    irt_mode_for(changed, irt_mode) != irt_mode_for(objective, irt_mode)
                    or changed.max_estimated_cost_usd != objective.max_estimated_cost_usd
                    or cost_cap != constraints
                ) if irt_mode is not None else changed != objective or cost_cap != constraints
                if effect:
                    return proposal(
                        "cost", changed, wins[cheapest][:5] + rows[:5], candidate_model_id=cheapest,
                        candidate_mean_cost_usd=measured[cheapest], max_cost_per_request_usd=cost_cap,
                    )

    retryable_failures: dict[str, list[RequestTrace]] = defaultdict(list)
    for row in failures:
        primary = models.get(row.routing.selected_model)
        if primary is None or not row.attempts or row.attempts[0].model_id != primary.model_id:
            continue
        if (_RETRYABLE_ATTEMPTS.get(row.attempts[0].error_code) not in plan.fallback_on
                or any(a.status == "success" for a in row.attempts)):
            continue
        retryable_failures[primary.model_id].append(row)
    for primary_id, primary_failures in retryable_failures.items():
        if len(primary_failures) < min_failure_samples:
            continue
        primary = models[primary_id]
        row = primary_failures[0]
        budget_limit = Decimal(plan.max_cost_units) / _COST_SCALE
        spent = sum(
            (attempt.estimated_cost_usd if attempt.estimated_cost_usd is not None
             else Decimal(models.get(attempt.model_id, primary).cost_units) / _COST_SCALE)
            for attempt in row.attempts
        ) + sum(attempt.estimated_cost_usd or Decimal(0) for attempt in row.auxiliary_calls)
        remaining = budget_limit - spent
        attempted = {attempt.model_id for attempt in row.attempts}
        fallbacks = objective.explicit_fallback_models
        candidates = [
            model for model in wins if len(wins[model]) >= min_model_samples and model not in attempted
            and models[model].provider_id != primary.provider_id
            and Decimal(models[model].cost_units) / _COST_SCALE <= remaining and fallbacks[:1] != (model,)
        ]
        if candidates:
            selected = min(candidates, key=lambda model: (-len(wins[model]), models[model].cost_units, model))
            changed = objective.model_copy(update={
                "explicit_fallback_models": (selected, *(m for m in fallbacks if m != selected)),
            })
            return proposal("fallback", changed, [row, *wins[selected][:5]],
                            candidate_model_id=selected, remaining_budget_usd=remaining)
    return None


def recommend_fallback(
    record: PolicyVersion,
    plan: RoutingPlan,
    history: Sequence[RequestTrace],
    verified_model_ids: Set[str],
    objective: Literal["reliability", "cost", "latency"] = "reliability", *,
    min_model_samples: int = 1, min_failure_samples: int = 1,
) -> FallbackRecommendation | None:
    snapshot = record.snapshot
    if (snapshot.application_id not in (None, plan.app_id)
            or record.version != plan.version or "timeout" not in plan.fallback_on):
        return None

    requests: Counter[RoutingRule] = Counter()
    failures: dict[RoutingRule, list[RequestTrace]] = defaultdict(list)
    wins: dict[str, list[str]] = defaultdict(list)
    timings: dict[str, list[int]] = defaultdict(list)
    for trace in history:
        routing, classification = trace.routing, trace.classification
        if not eligible_trace(trace, plan.app_id, record.version):
            continue
        if trace.status == "success" and routing.actual_model and any(
            a.status == "success" and a.model_id == routing.actual_model for a in trace.attempts
        ):
            wins[routing.actual_model].append(trace.id)
            if trace.latency_ms is not None:
                timings[routing.actual_model].append(trace.latency_ms)
        if classification is None or routing.reason in {
            "Policy default for uncertain prompt", "Low classifier confidence; policy safe route",
        }:
            continue
        rule = snapshot.route(classification.task_type, classification.difficulty)
        if rule and routing.selected_model == rule.primary_model:
            requests[rule] += 1
            if _is_unrecovered_timeout(trace, rule):
                failures[rule].append(trace)

    models = {model.model_id: model for model in plan.models}
    for rule in sorted(failures, key=lambda item: (-len(failures[item]), item.task_type, item.difficulty)):
        if not rule.fallback_models or len(failures[rule]) < min_failure_samples:
            continue
        primary = models.get(rule.primary_model)
        old = models.get(rule.fallback_models[0])
        if primary is None or old is None:
            continue
        budget = RequestBudget.start(0, plan)
        budget.cost_spent += plan.classifier_cost_units
        if budget.check(primary, 0) is not None:
            continue
        budget.charge(primary)
        elapsed = max(trace.latency_ms or 0 for trace in failures[rule])
        if budget.check(old, elapsed) != "insufficient_cost":
            continue
        route = {*plan.route_for(rule.difficulty, rule.task_type), *rule.fallback_models}
        alternatives = [
            model for model in plan.models
            if model.model_id not in route and model.model_id in verified_model_ids
            and model.provider_id != primary.provider_id and len(wins.get(model.model_id, ())) >= min_model_samples
            and budget.check(model, elapsed) is None
        ]
        if not alternatives:
            continue
        def rank(model):
            prior = (-len(wins[model.model_id]), model.cost_units, model.model_id)
            if objective == "cost":
                return (model.cost_units, *prior)
            if objective == "latency":
                values = sorted(timings[model.model_id])
                return (values[(len(values) * 95 - 1) // 100] if values else float("inf"), *prior)
            return prior

        candidate = min(alternatives, key=rank)
        return FallbackRecommendation(
            task_type=rule.task_type, difficulty=rule.difficulty, primary_model=primary.model_id,
            fallback_before=rule.fallback_models, fallback_after=(candidate.model_id, *rule.fallback_models[1:]),
            route_requests=requests[rule], unrecovered_timeouts=len(failures[rule]),
            timeout_trace_ids=tuple(trace.id for trace in failures[rule][:5]),
            candidate_successes=len(wins[candidate.model_id]),
            candidate_trace_ids=tuple(wins[candidate.model_id][:5]),
            remaining_budget_usd=Decimal(str(budget.remaining_cost)) / _COST_SCALE,
            current_fallback_reservation_usd=Decimal(str(old.cost_units)) / _COST_SCALE,
            proposed_fallback_reservation_usd=Decimal(str(candidate.cost_units)) / _COST_SCALE,
        )
    return None
