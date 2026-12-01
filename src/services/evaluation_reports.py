"""F05 accounting adapter and immutable benchmark summaries."""

import base64
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from math import ceil
from typing import Literal

from pydantic import ValidationError

from src.models.evaluation import (
    STRATEGIES,
    CaseReference,
    CaseResult,
    Coverage,
    DifficultyModelCount,
    ExecutionOutcome,
    Measurement,
    MetricSource,
    ModelCount,
    ParetoComparison,
    ParetoExclusion,
    ParetoPoint,
    ParetoReference,
    Report,
    ReportFilters,
    ReportGroup,
    ReportInsight,
    ReportProjection,
    Run,
    StrategySummary,
    SummaryCoverage,
    content_hash,
)
from src.models.observability import ModelPrice, RequestTrace
from src.services.evaluation_repository import EvaluationConflictError, EvaluationRepository, EvaluationValidationError
from src.services.observability import VersionedPricing
from src.services.observability_access import CallerContext, NotFoundError, read_scope, require_admin


def price_execution(outcome: ExecutionOutcome, prices: tuple[ModelPrice, ...]) -> tuple:
    calls = outcome.attempts + outcome.auxiliary_calls
    trace = RequestTrace(
        id="eval_accounting", application_id="eval", created_at=calls[0].dispatched_at if calls else datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        status="success" if outcome.outcome == "success" else "error",
        attempts=tuple(call.model_copy(update={"attempt_number": index}) for index, call in enumerate(calls, 1)),
    )
    priced = VersionedPricing(prices).price_trace(trace).attempts
    # Restore the separate attempt numbering after the accounting-only concatenation.
    priced = tuple(new.model_copy(update={"attempt_number": old.attempt_number}) for new, old in zip(priced, calls, strict=True))
    available = sum(call.estimated_cost_usd is not None for call in priced)
    expected = len(calls) + int(not outcome.billing_complete)
    complete = outcome.billing_complete and available == len(calls)
    cost = sum((call.estimated_cost_usd for call in priced), Decimal(0)) if complete else None
    return (
        Measurement(value=cost, source="versioned_prices", reason=None if complete else "INCOMPLETE_BILLING"),
        Coverage(available=available, expected=expected),
        priced[:len(outcome.attempts)], priced[len(outcome.attempts):],
    )


def price_hash(prices: tuple[ModelPrice, ...]) -> str:
    return content_hash(list(prices))


def _summary(run: Run, strategy: str, rows: tuple[CaseResult, ...]) -> StrategySummary:
    rows = tuple(row for row in rows if row.strategy == strategy)
    quality = [float(row.quality.value) for row in rows if row.quality.value is not None]
    latency = sorted(int(row.latency.value) for row in rows if row.latency.value is not None)
    costs = [call.estimated_cost_usd for row in rows for call in row.attempts + row.auxiliary_calls
             if call.estimated_cost_usd is not None]
    # Known zero-call executions contribute a measured zero.
    if not costs:
        costs = [row.cost.value for row in rows if row.cost.value is not None]
    successful = sum(row.outcome == "success" for row in rows)
    distribution = Counter(row.actual_model for row in rows if row.outcome == "success" and row.actual_model is not None)
    by_difficulty = Counter(
        (row.routing.difficulty, row.routing.selected_model) for row in rows
        if row.routing is not None and row.routing.difficulty is not None and row.routing.selected_model is not None
    )
    judge = [row.judge_cost_usd for row in rows if row.judge_cost_usd is not None]
    n = len(rows)
    return StrategySummary(
        strategy=strategy, quality_score=sum(quality) / len(quality) if quality else None,
        total_cost_usd=sum(costs, Decimal(0)) if costs else None,
        average_latency_ms=sum(latency) / len(latency) if latency else None,
        p50_latency_ms=latency[ceil(.5 * len(latency))-1] if latency else None,
        p95_latency_ms=latency[ceil(.95 * len(latency))-1] if latency else None,
        success_rate=successful / n if n else None, total_cases=n, successful_cases=successful, failed_cases=n-successful,
        zero_score_cases=sum(score == 0 for score in quality) if quality else None,
        execution_errors=dict(Counter(row.safe_error_code for row in rows if row.safe_error_code is not None)),
        routing_distribution=tuple(ModelCount(model_id=model, count=count) for model, count in sorted(distribution.items())),
        routing_distribution_by_difficulty=tuple(
            DifficultyModelCount(difficulty=difficulty, model_id=model, count=count)
            for (difficulty, model), count in sorted(by_difficulty.items())
        ) if any(row.routing is not None and row.routing.difficulty is not None for row in rows) else None,
        source=MetricSource(execution=run.execution_mode, quality=run.rubric.version,
                            latency="mixed" if len({row.latency.source for row in rows}) > 1 else rows[0].latency.source if rows else "not_measured"),
        coverage=SummaryCoverage(
            quality=Coverage(available=len(quality), expected=n), cost=Coverage(available=sum(row.cost.value is not None for row in rows), expected=n),
            latency=Coverage(available=len(latency), expected=n),
            cost_calls=Coverage(available=sum(row.cost_calls.available for row in rows), expected=sum(row.cost_calls.expected for row in rows)),
        ), judge_cost_usd=sum(judge, Decimal(0)) if judge else None,
    )


GroupBy = Literal["task_type", "difficulty", "actual_model"]


class ReportCursorError(ValueError):
    pass


@dataclass(frozen=True)
class CasePage:
    items: tuple[dict, ...]
    next_cursor: str | None


def _reference(row: CaseResult) -> CaseReference:
    return CaseReference(case_id=row.case_id, strategy=row.strategy, repetition=row.repetition, request_id=row.request_id)


def _case_view(run: Run, row: CaseResult) -> dict:
    hidden = {"response", "input_hash"} if run.dataset.kind == "held_out" else set()
    case = next(case for case in run.dataset.cases if case.case_id == row.case_id)
    return {**row.model_dump(mode="json", exclude=hidden), "task_type": case.task_type, "difficulty": case.difficulty}


def _filtered(run: Run, rows: tuple[CaseResult, ...], filters: ReportFilters) -> tuple[CaseResult, ...]:
    cases = {case.case_id: case for case in run.dataset.cases}
    return tuple(row for row in rows
                 if (filters.task_type is None or cases[row.case_id].task_type == filters.task_type)
                 and (filters.difficulty is None or cases[row.case_id].difficulty == filters.difficulty)
                 and (filters.model_id is None or row.actual_model == filters.model_id)
                 and (filters.outcome is None or row.outcome == filters.outcome)
                 and (filters.strategy is None or row.strategy == filters.strategy))


def _group_reports(run: Run, rows: tuple[CaseResult, ...], group_by: GroupBy) -> tuple[ReportGroup, ...]:
    cases = {case.case_id: case for case in run.dataset.cases}
    values = {getattr(cases[row.case_id], group_by) for row in rows} if group_by != "actual_model" else (
        {row.actual_model for row in rows} | {call.model_id for row in rows for call in row.attempts + row.auxiliary_calls}
    )
    groups = []
    for strategy in STRATEGIES:
        strategy_rows = tuple(row for row in rows if row.strategy == strategy)
        for value in sorted(values, key=lambda item: item or ""):
            final = tuple(row for row in strategy_rows if (row.actual_model if group_by == "actual_model" else getattr(cases[row.case_id], group_by)) == value)
            related = tuple(row for row in strategy_rows if row in final or (group_by == "actual_model" and any(
                call.model_id == value for call in row.attempts + row.auxiliary_calls)))
            if not related:
                continue
            calls = tuple(call for row in related for call in row.attempts + row.auxiliary_calls
                          if group_by != "actual_model" or call.model_id == value)
            known = [call.estimated_cost_usd for call in calls if call.estimated_cost_usd is not None]
            summary = _summary(run, strategy, final)
            if group_by == "actual_model":
                coverage = summary.coverage.model_copy(update={"cost": Coverage(available=0, expected=0), "cost_calls": Coverage(available=0, expected=0)})
                summary = summary.model_copy(update={"total_cost_usd": None, "coverage": coverage})
            groups.append(ReportGroup(
                group_by=group_by, value=value, strategy=strategy, response_metrics=summary,
                attempt_cost_usd=sum(known, Decimal(0)) if known else None,
                attempt_cost_coverage=Coverage(available=len(known), expected=len(calls)),
                case_refs=tuple(_reference(row) for row in related),
            ))
    return tuple(groups)


def _insights(groups: tuple[ReportGroup, ...], rows: tuple[CaseResult, ...]) -> tuple[ReportInsight, ...]:
    lookup = {(row.case_id, row.strategy, row.repetition): row for row in rows}
    result = []
    for strategy in STRATEGIES:
        options = [group for group in groups if group.strategy == strategy]
        for kind in ("highest_measured_cost", "highest_measured_latency", "lowest_measured_quality"):
            candidates = []
            for group in options:
                metric = group.response_metrics
                value = group.attempt_cost_usd if kind == "highest_measured_cost" else (
                    metric.p95_latency_ms if kind == "highest_measured_latency" else metric.quality_score)
                coverage = group.attempt_cost_coverage if kind == "highest_measured_cost" else (
                    metric.coverage.latency if kind == "highest_measured_latency" else metric.coverage.quality)
                supporting = []
                for ref in group.case_refs:
                    row = lookup[ref.case_id, ref.strategy, ref.repetition]
                    if kind == "highest_measured_cost":
                        measured = any(call.estimated_cost_usd is not None and (
                            group.group_by != "actual_model" or call.model_id == group.value
                        ) for call in row.attempts + row.auxiliary_calls)
                    else:
                        measured = (group.group_by != "actual_model" or row.actual_model == group.value) and getattr(
                            row, "latency" if kind == "highest_measured_latency" else "quality").value is not None
                    if measured:
                        supporting.append(ref)
                refs = tuple(supporting)
                if value is not None and refs:
                    candidates.append((Decimal(str(value)), group.value or "", group, coverage, refs))
            if candidates:
                selected = sorted(candidates, key=lambda item: (item[0], item[1]), reverse=kind != "lowest_measured_quality")[0]
                value, _, group, coverage, refs = selected
                result.append(ReportInsight(kind=kind, group_value=group.value, strategy=strategy, value=value, coverage=coverage, case_refs=refs))
    return tuple(result)


def _pareto_conditions(run: Run, app_ids: tuple[str, ...]) -> tuple:
    return (
        app_ids, run.dataset.kind, run.dataset.dataset_id, run.dataset.version, run.dataset.content_hash,
        run.rubric.version, run.rubric.content_hash, run.rubric.scorer_version, run.execution_mode,
        run.request.execution_profile, run.settings, run.request.repetitions, run.report.price_snapshot_hash,
    )


def _pareto_source(summary: StrategySummary, rows: tuple[CaseResult, ...]) -> tuple:
    costs = tuple(sorted({row.cost.source for row in rows if row.strategy == summary.strategy}))
    return summary.source.execution, summary.source.quality, summary.source.latency, costs


def _pareto_exclusions(summary: StrategySummary, compatible: bool) -> tuple[ParetoExclusion, ...]:
    exclusions: list[ParetoExclusion] = []
    if not compatible:
        exclusions.append("INCOMPATIBLE_BENCHMARK")
    if any(value is None for value in (summary.total_cost_usd, summary.p95_latency_ms, summary.quality_score)):
        exclusions.append("MISSING_METRIC")
    counts = (summary.coverage.cost, summary.coverage.latency, summary.coverage.quality)
    calls = summary.coverage.cost_calls
    if (
        summary.total_cases == 0
        or any(metric.available != summary.total_cases or metric.expected != summary.total_cases for metric in counts)
        or calls.available != calls.expected
    ):
        exclusions.append("INCOMPLETE_COVERAGE")
    if summary.failed_cases or summary.execution_errors:
        exclusions.append("EXECUTION_ERROR")
    return tuple(exclusions)


def _pareto_vector(point: ParetoPoint) -> tuple[Decimal, int, float]:
    row = point.summary
    assert row.total_cost_usd is not None and row.p95_latency_ms is not None and row.quality_score is not None
    return row.total_cost_usd, row.p95_latency_ms, -row.quality_score


def mark_dominated(points: tuple[ParetoPoint, ...]) -> tuple[ParetoPoint, ...]:
    eligible = [(point, _pareto_vector(point)) for point in points if point.status == "frontier"]
    dominated = {}
    for point, vector in eligible:
        dominating_point = next((other for other, comparison in eligible
                          if comparison != vector and all(a <= b for a, b in zip(comparison, vector, strict=True))), None)
        if dominating_point is not None:
            dominated[point.report_id, point.strategy] = ParetoReference(
                report_id=dominating_point.report_id, strategy=dominating_point.strategy,
            )
    return tuple(
        point.model_copy(update={"status": "dominated", "dominated_by": by})
        if (by := dominated.get((point.report_id, point.strategy))) else point for point in points
    )


class ReportService:
    def __init__(self, repository: EvaluationRepository, clock: Callable[[], datetime], *, allow_heldout_share: bool = False):
        self.repository, self.clock = repository, clock
        self.allow_heldout_share = allow_heldout_share

    def _access(self, caller: CallerContext | None, report_id: str, application_id: str | None):
        read_scope(caller, application_id)
        if application_id is None:
            require_admin(caller)
        return self.repository.report_record(report_id, application_id, require_share=caller.role != "platform_admin")

    def pareto(
        self, caller: CallerContext, report_id: str, compare: tuple[str, ...], *, application_id: str | None = None,
    ) -> ParetoComparison:
        anchor, anchor_rows = self._access(caller, report_id, application_id)
        if anchor.request.kind != "benchmark":
            raise EvaluationValidationError("Pareto requires a benchmark report")

        def scope(run: Run) -> tuple[str, ...]:
            return (application_id,) if application_id else tuple(sorted(run.scope))

        app_ids = scope(anchor)
        anchor_conditions = _pareto_conditions(anchor, app_ids)
        anchor_sources = [_pareto_source(_summary(anchor, strategy, anchor_rows), anchor_rows) for strategy in STRATEGIES]
        source = next((item for item in anchor_sources if item[2] not in {"mixed", "not_measured"}), None)

        candidates = [(anchor, anchor_rows)]
        for candidate_id in dict.fromkeys(compare):
            if candidate_id == report_id:
                continue
            try:
                candidate, rows = self._access(caller, candidate_id, application_id)
            except NotFoundError:
                continue
            if candidate.request.kind == "benchmark":
                candidates.append((candidate, rows))

        points = []
        for run, rows in candidates:
            report = run.report
            conditions_match = _pareto_conditions(run, scope(run)) == anchor_conditions
            for strategy in STRATEGIES:
                summary = _summary(run, strategy, rows)
                compatible = conditions_match and source is not None and _pareto_source(summary, rows) == source
                exclusions = _pareto_exclusions(summary, compatible)
                fixed = strategy == "fixed_model"
                points.append(ParetoPoint(
                    report_id=report.report_id, run_id=run.run_id, strategy=strategy, completed_at=run.completed_at,
                    configuration=run.baseline.baseline_model_id if fixed else run.candidate.policy_version,
                    snapshot_hash=report.baseline_snapshot_hash if fixed else report.candidate_snapshot_hash,
                    summary=summary, status="excluded" if exclusions else "frontier", exclusions=exclusions,
                ))
        return ParetoComparison(report_id=report_id, application_ids=app_ids, points=mark_dominated(tuple(points)))

    def share(self, caller, report_id, application_id, *, actor_id):
        require_admin(caller)
        run, _ = self.repository.report_record(report_id, application_id)
        if run.dataset.kind == "held_out" and not self.allow_heldout_share:
            raise EvaluationConflictError("Held-out sharing requires an approved policy")
        return self.repository.share_report(report_id, application_id, actor_id, self.clock())

    def revoke(self, caller, report_id, application_id):
        require_admin(caller)
        self.repository.revoke_report(report_id, application_id, self.clock())

    def query(self, caller, report_id, *, application_id=None, filters=None, group_by: GroupBy = "task_type") -> ReportProjection:
        run, allowed = self._access(caller, report_id, application_id)
        if group_by not in {"task_type", "difficulty", "actual_model"}:
            raise EvaluationValidationError("Unknown report grouping")
        filters = filters or ReportFilters()
        rows = _filtered(run, allowed, filters)
        groups = _group_reports(run, rows, group_by)
        lookup = {(row.case_id, row.strategy, row.repetition): row for row in rows}
        expected = {(row.case_id, row.repetition) for row in rows}
        deltas = []
        for case_id, repetition in expected:
            left, right = (lookup.get((case_id, strategy, repetition)) for strategy in STRATEGIES)
            if (left is not None and right is not None and left.quality.value is not None and right.quality.value is not None
                    and left.rubric_hash == right.rubric_hash and left.quality.source == right.quality.source):
                deltas.append(float(right.quality.value-left.quality.value))
        return ReportProjection(
            report_id=report_id, run_id=run.run_id, kind=run.request.kind, completed_at=run.completed_at,
            application_ids=(application_id,) if application_id else tuple(sorted({row.application_id for row in allowed})),
            is_app_projection=application_id is not None, dataset_id=run.dataset.dataset_id, dataset_version=run.dataset.version,
            rubric_version=run.rubric.version, rubric_hash=run.rubric.content_hash, filters=filters,
            results=tuple(_summary(run, strategy, rows) for strategy in STRATEGIES), groups=groups, insights=_insights(groups, rows),
            quality_delta=sum(deltas)/len(deltas) if deltas else None, paired_quality=Coverage(available=len(deltas), expected=len(expected)),
        )

    def cases(self, caller, report_id, *, application_id=None, filters=None, limit=25, cursor=None) -> CasePage:
        run, allowed = self._access(caller, report_id, application_id)
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ReportCursorError("Invalid page size")
        def position(row):
            return row.case_id, row.strategy, row.repetition
        rows = sorted(_filtered(run, allowed, filters or ReportFilters()), key=position, reverse=True)
        if cursor is not None:
            try:
                if not isinstance(cursor, str) or len(cursor) > 512:
                    raise ValueError
                data = json.loads(base64.urlsafe_b64decode(cursor).decode())
                if not isinstance(data, dict) or set(data) != {"created_at", "case_id", "strategy", "repetition"}:
                    raise ValueError
                if data["created_at"] != run.created_at.isoformat():
                    raise ValueError
                ref = CaseReference.model_validate({**{k: v for k, v in data.items() if k != "created_at"}, "request_id": "cursor"})
            except (ValueError, TypeError, UnicodeError, ValidationError):
                raise ReportCursorError("Invalid report cursor") from None
            rows = [row for row in rows if position(row) < (ref.case_id, ref.strategy, ref.repetition)]
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = page[-1]
            data = {"created_at": run.created_at.isoformat(), "case_id": last.case_id, "strategy": last.strategy, "repetition": last.repetition}
            next_cursor = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
        return CasePage(tuple(_case_view(run, row) for row in page), next_cursor)

    def case(self, caller, report_id, case_id, strategy, repetition, *, application_id=None) -> dict:
        run, rows = self._access(caller, report_id, application_id)
        row = next((row for row in rows if (row.case_id, row.strategy, row.repetition) == (case_id, strategy, repetition)), None)
        if row is None:
            raise NotFoundError
        return _case_view(run, row)

    def export(self, caller, report_id, *, application_id=None, filters=None, group_by: GroupBy = "task_type") -> dict:
        run, allowed = self._access(caller, report_id, application_id)
        projection = self.query(caller, report_id, application_id=application_id, filters=filters, group_by=group_by)
        # Recheck share during query and again before materializing case output.
        run, allowed = self._access(caller, report_id, application_id)
        return {"report": projection.model_dump(mode="json"), "cases": [_case_view(run, row) for row in _filtered(run, allowed, filters or ReportFilters())]}


def build_report(run: Run, rows: tuple[CaseResult, ...], completed_at: datetime) -> Report:
    expected_keys = {(run.run_id, case.case_id, strategy, repetition)
                     for case in run.dataset.cases for repetition in range(1, run.request.repetitions+1) for strategy in STRATEGIES}
    if len(rows) != len(expected_keys) or {row.key for row in rows} != expected_keys:
        raise ValueError("Incomplete or duplicate result keys")
    lookup = {(row.case_id, row.strategy, row.repetition): row for row in rows}
    deltas = []
    for case in run.dataset.cases:
        for rep in range(1, run.request.repetitions+1):
            left, right = (lookup[case.case_id, strategy, rep] for strategy in STRATEGIES)
            if left.input_hash != right.input_hash or left.rubric_hash != right.rubric_hash or left.scorer_version != right.scorer_version:
                raise ValueError("Unpaired inputs or scoring revisions")
            if left.quality.value is not None and right.quality.value is not None:
                deltas.append(float(right.quality.value-left.quality.value))
    return Report(
        report_id=f"report_{run.run_id}", run_id=run.run_id, kind=run.request.kind,
        dataset_id=run.dataset.dataset_id, dataset_version=run.dataset.version, dataset_hash=run.dataset.content_hash,
        baseline_snapshot_hash=run.baseline.snapshot_hash, candidate_snapshot_hash=run.candidate.snapshot_hash,
        rubric_hash=run.rubric.content_hash, price_snapshot_hash=price_hash(run.prices),
        baseline=run.baseline, candidate=run.candidate, rubric=run.rubric, criteria=run.criteria,
        execution_settings=run.settings, execution_profile=run.request.execution_profile,
        price_snapshot=run.prices, scope=run.scope,
        policy_id=run.candidate.policy_id, policy_version=run.candidate.policy_version,
        rubric_version=run.rubric.version, criteria_version=run.request.criteria_version,
        completed_at=completed_at, execution_mode=run.execution_mode,
        results=tuple(_summary(run, strategy, rows) for strategy in STRATEGIES),
        quality_delta=sum(deltas)/len(deltas) if deltas else None,
        paired_quality=Coverage(available=len(deltas), expected=run.expected_pairs),
    )
