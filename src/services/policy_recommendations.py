"""FR-011: recommend a single fallback change from one application's F04 history."""

from collections import Counter, defaultdict
from collections.abc import Sequence, Set
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from src.models.observability import RequestTrace
from src.models.policy import PolicyVersion, RoutingRule
from src.models.routing import PolicySnapshot as RoutingPlan
from src.models.routing import RequestBudget
from src.services.active_gateway import _COST_SCALE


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


def recommend_fallback(
    record: PolicyVersion,
    plan: RoutingPlan,
    history: Sequence[RequestTrace],
    verified_model_ids: Set[str],
    objective: Literal["reliability", "cost", "latency"] = "reliability",
) -> FallbackRecommendation | None:
    snapshot = record.snapshot
    if (snapshot.application_id is None or snapshot.application_id != plan.app_id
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
        if not rule.fallback_models:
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
            and model.provider_id != primary.provider_id and wins.get(model.model_id)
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
