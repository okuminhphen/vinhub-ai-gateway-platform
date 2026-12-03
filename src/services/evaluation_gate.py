"""Held-out regression checks and the read-only evidence port consumed by F03."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil
from typing import Literal, Protocol
from uuid import uuid4

from src.models.evaluation import (
    STRATEGIES,
    CaseResult,
    EvaluationModel,
    GateBinding,
    GateCheck,
    GateEvaluation,
    GateEvidence,
    GateReason,
    Report,
    Run,
    RunRequest,
    content_hash,
)
from src.services.evaluation_repository import EvaluationValidationError
from src.services.observability_access import NotFoundError


class GateRejectedError(ValueError):
    def __init__(self, reason_code: GateReason):
        self.reason_code = reason_code
        super().__init__(reason_code)


class GateRunMetadata(EvaluationModel):
    """The fields F03 needs to validate a run, without its held-out cases or answers."""

    run_id: str
    actor_id: str
    request: RunRequest
    status: Literal["pending", "running", "completed", "failed"]
    execution_mode: Literal["fixture", "live", "imported_benchmark"]
    production_approved: bool
    binding: GateBinding
    f03_config_hash: str | None
    report: Report | None

    @classmethod
    def from_run(cls, run: Run) -> "GateRunMetadata":
        config_hash = json.loads(run.candidate.effective_config).get("f03_config_hash")
        return cls(
            run_id=run.run_id, actor_id=run.actor_id, request=run.request, status=run.status, execution_mode=run.execution_mode,
            production_approved=run.production_approved, binding=binding_for_run(run),
            f03_config_hash=config_hash if isinstance(config_hash, str) else None, report=run.report,
        )


class GateRecordSource(Protocol):
    def gate_record(self, run_id: str) -> tuple[Run | GateRunMetadata, GateEvidence | None]: ...


@dataclass(frozen=True)
class RegressionApproval:
    """Release inputs approved independently of an evaluation run or HTTP request."""

    request: RunRequest
    binding: GateBinding
    f03_config_hash: str

    def permits(self, run: Run | GateRunMetadata) -> bool:
        metadata = GateRunMetadata.from_run(run) if isinstance(run, Run) else run
        return (
            metadata.execution_mode == "live"
            and metadata.request.kind == "regression"
            and metadata.request == self.request
            and metadata.f03_config_hash == self.f03_config_hash
            and metadata.binding == self.binding
        )


def binding_for_run(run: Run) -> GateBinding:
    revision = next(model.revision for model in run.baseline.model_revisions if model.model_id == run.baseline.baseline_model_id)
    return GateBinding(
        policy_id=run.candidate.policy_id, policy_version=run.candidate.policy_version,
        candidate_snapshot_hash=run.candidate.snapshot_hash, scope=run.scope,
        baseline_model_id=run.baseline.baseline_model_id, baseline_model_revision=revision,
        baseline_snapshot_hash=run.baseline.snapshot_hash, execution_settings_hash=content_hash(run.settings),
        dataset_id=run.dataset.dataset_id, dataset_version=run.dataset.version,
        dataset_content_hash=run.dataset.content_hash, dataset_split=run.dataset.kind,
        rubric_version=run.rubric.version, rubric_hash=run.rubric.content_hash,
        scorer_version=run.rubric.scorer_version, scorer_type=run.rubric.scorer_type,
        calibration_ref=run.rubric.calibration_ref,
        criteria_version=run.criteria.version if run.criteria else run.request.criteria_version,
        criteria_hash=run.criteria.content_hash if run.criteria else None,
        criteria_approved_at=run.criteria.approved_at if run.criteria else None,
    )


def _incompatibilities(run: Run, rows: tuple[CaseResult, ...], report: Report) -> list[GateReason]:
    reasons: list[GateReason] = []
    if run.dataset.kind != "held_out" or run.dataset.status != "published":
        reasons.append("DATASET_MISMATCH")
    if run.started_at is None:
        reasons.append("RUN_NOT_COMPLETED")
    if (run.criteria is None or run.criteria.status != "approved" or run.criteria.approved_at is None
            or run.criteria.approved_at >= (run.started_at or run.created_at)):
        reasons.append("UNAPPROVED_CRITERIA")
    if run.rubric.status != "approved" or (run.rubric.scorer_type == "judge" and not run.rubric.calibration_ref):
        reasons.append("SCORER_MISMATCH")
    scope = set(run.scope) & set(run.baseline.scope) & set(run.candidate.scope)
    if scope != {"global"} and any(case.application_id not in scope for case in run.dataset.cases):
        reasons.append("SCOPE_MISMATCH")
    expected = {(run.run_id, case.case_id, strategy, repetition)
                for case in run.dataset.cases for strategy in STRATEGIES for repetition in range(1, run.request.repetitions+1)}
    if len(rows) != len(expected) or {row.key for row in rows} != expected:
        reasons.append("SNAPSHOT_MISMATCH")
    cases = {case.case_id: case for case in run.dataset.cases}
    for row in rows:
        case = cases.get(row.case_id)
        if case is None or row.input_hash != case.input_hash or row.application_id != case.application_id:
            reasons.append("SNAPSHOT_MISMATCH")
        if (row.rubric_hash != run.rubric.content_hash or row.rubric_version != run.rubric.version
                or row.scorer_version != run.rubric.scorer_version):
            reasons.append("SCORER_MISMATCH")
        snapshot = run.baseline if row.strategy == "fixed_model" else run.candidate
        models = {model.model_id: model.revision for model in snapshot.model_revisions}
        if row.actual_model is not None and models.get(row.actual_model) != row.actual_model_revision:
            reasons.append("SNAPSHOT_MISMATCH")
    if (report.run_id != run.run_id or report.dataset_hash != run.dataset.content_hash
            or report.candidate_snapshot_hash != run.candidate.snapshot_hash
            or report.baseline_snapshot_hash != run.baseline.snapshot_hash
            or report.rubric_hash != run.rubric.content_hash or set(report.scope) != set(run.scope)):
        reasons.append("SNAPSHOT_MISMATCH")
    return list(dict.fromkeys(reasons))


def _metrics(run: Run, rows: tuple[CaseResult, ...]) -> dict:
    candidate = [row for row in rows if row.strategy == "intelligent_router"]
    baseline = {(row.case_id, row.repetition): row for row in rows if row.strategy == "fixed_model"}
    quality = [(row.case_id, row.quality.value) for row in candidate if row.quality.value is not None]
    deltas = []
    for row in candidate:
        left = baseline.get((row.case_id, row.repetition))
        if (left is not None and left.quality.value is not None and row.quality.value is not None
                and left.quality.source == row.quality.source):
            deltas.append((row.case_id, row.quality.value-left.quality.value))
    costs = [(row.case_id, row.cost.value) for row in candidate
             if row.cost.value is not None and row.cost_calls.available == row.cost_calls.expected]
    latency = [(row.case_id, row.latency.value) for row in candidate if row.latency.value is not None]
    safety = [(row.case_id, Decimal(row.safety_violations)) for row in candidate
              if row.safety_violations is not None and row.safety_source is not None]
    ordered_latency = sorted(value for _, value in latency)
    def average(pairs):
        return sum((value for _, value in pairs), Decimal(0)) / len(pairs) if pairs else None
    expected_latency_source = {"fixture": "fixture", "live": "gateway", "imported_benchmark": "imported"}[run.execution_mode]
    return {
        "quality_score": (average(quality), quality, "score_0_1", run.rubric.scorer_version,
                          all(row.quality.source == run.rubric.scorer_version for row in candidate)),
        "quality_delta": (average(deltas), deltas, "score_delta", run.rubric.scorer_version, True),
        "total_cost_usd": (sum((value for _, value in costs), Decimal(0)) if costs else None, costs, "usd", "versioned_prices", True),
        "p95_latency_ms": (ordered_latency[ceil(.95*len(latency))-1] if latency else None, latency, "ms", expected_latency_source,
                           all(row.latency.source == expected_latency_source for row in candidate)),
        "success_rate": (Decimal(sum(row.outcome == "success" for row in candidate)) / len(candidate) if candidate else None,
                         [(row.case_id, Decimal(int(row.outcome == "success"))) for row in candidate], "ratio", run.execution_mode, True),
        "safety_violations": (sum((value for _, value in safety), Decimal(0)) if safety else None, safety, "count", "execution_safety", True),
    }


def evaluate_gate(run: Run, rows: tuple[CaseResult, ...], report: Report) -> GateEvidence:
    """Compute checks from frozen case measurements, never a client-supplied PASS."""
    if run.request.kind != "regression":
        raise EvaluationValidationError("Gate evidence requires regression")
    reasons = _incompatibilities(run, rows, report)
    metrics = _metrics(run, rows)
    checks = []
    if run.criteria is not None:
        for criterion in run.criteria.required_checks:
            value, samples, unit, source, compatible = metrics[criterion.metric]
            available, expected = len(samples), run.expected_pairs
            missing = value is None or available != expected
            small = len({case_id for case_id, _ in samples}) < run.criteria.min_samples
            reason = ("INCOMPATIBLE_SOURCE" if reasons or not compatible else
                      "MISSING_METRIC" if missing else "INSUFFICIENT_SAMPLES" if small else None)
            matches = value is not None and (
                value >= criterion.threshold if criterion.comparator == "ge" else
                value <= criterion.threshold if criterion.comparator == "le" else value == criterion.threshold
            )
            status = "insufficient_data" if reason else "pass" if matches else "fail"
            # A witnessed safety violation remains a violation even if another safety sample is absent.
            if (criterion.metric == "safety_violations" and value is not None and not matches
                    and compatible and not reasons):
                status = "fail"
            checks.append(GateCheck(metric=criterion.metric, comparator=criterion.comparator, threshold=criterion.threshold,
                                    value=value, unit=unit, source=source, available=available, expected=expected,
                                    status=status, reason_code=reason))
    status = "fail" if any(check.status == "fail" for check in checks) else (
        "pass" if len(checks) == 6 and all(check.status == "pass" for check in checks) and not reasons else "insufficient_data"
    )
    if status == "fail":
        reasons.append("GATE_FAILED")
    if any(check.status == "insufficient_data" for check in checks) or not checks:
        reasons.append("INSUFFICIENT_DATA")
    regression = GateEvaluation(status=status, checks=tuple(checks), reason_codes=tuple(dict.fromkeys(reasons)))
    valid_until = report.completed_at + timedelta(seconds=run.criteria.ttl_seconds) if run.criteria else None
    eligible = (status == "pass" and run.execution_mode == "live" and run.production_approved
                and valid_until is not None and not reasons)
    return GateEvidence(
        evidence_id=f"gate_{uuid4().hex}", evaluation_run_id=run.run_id, report_id=report.report_id,
        binding=binding_for_run(run), execution_mode=run.execution_mode, eligible_for_production=eligible,
        regression=regression, started_at=run.started_at or run.created_at, completed_at=report.completed_at,
        valid_until=valid_until,
    )


class GateResolver:
    def __init__(
        self, repository: GateRecordSource, *, production: bool = True, routing_fingerprint: str | None = None,
    ) -> None:
        self.repository, self.production = repository, production
        self.routing_fingerprint = routing_fingerprint

    def resolve_gate(
        self, evaluation_run_id: str, expected_binding: GateBinding, now_utc: datetime,
        *, approval: RegressionApproval | None = None,
    ) -> GateEvidence:
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise ValueError("Resolver time must include a timezone")
        now_utc = now_utc.astimezone(UTC)
        try:
            run, evidence = self.repository.gate_record(evaluation_run_id)
        except NotFoundError:
            raise GateRejectedError("EVIDENCE_MISSING") from None
        if run.status != "completed" or run.report is None:
            raise GateRejectedError("RUN_NOT_COMPLETED")
        if run.request.kind != "regression":
            raise GateRejectedError("NOT_REGRESSION")
        if evidence is None or evidence.report_id != run.report.report_id:
            raise GateRejectedError("EVIDENCE_MISSING")
        run = GateRunMetadata.from_run(run) if isinstance(run, Run) else run
        if (evidence.evaluation_run_id != run.run_id or evidence.binding != run.binding
                or evidence.regression != run.report.regression or evidence.evidence_id != run.report.evidence_id
                or evidence.completed_at != run.report.completed_at):
            raise GateRejectedError("SNAPSHOT_MISMATCH")
        if run.request.execution_profile == "live_f01_v1":
            recorded = json.loads(run.report.candidate.effective_config).get("f01_runtime_hash")
            if self.routing_fingerprint is None or recorded != self.routing_fingerprint:
                raise GateRejectedError("SNAPSHOT_MISMATCH")
        actual = evidence.binding
        if (actual.criteria_hash is None or actual.criteria_approved_at is None
                or actual.criteria_approved_at >= evidence.started_at
                or actual.criteria_version != expected_binding.criteria_version
                or actual.criteria_hash != expected_binding.criteria_hash
                or actual.criteria_approved_at != expected_binding.criteria_approved_at):
            raise GateRejectedError("UNAPPROVED_CRITERIA")
        comparisons = (
            ("SNAPSHOT_MISMATCH", ("policy_id", "policy_version", "candidate_snapshot_hash", "execution_settings_hash")),
            ("SCOPE_MISMATCH", ("scope",)),
            ("DATASET_MISMATCH", ("dataset_id", "dataset_version", "dataset_content_hash", "dataset_split")),
            ("BASELINE_MISMATCH", ("baseline_model_id", "baseline_model_revision", "baseline_snapshot_hash")),
            ("SCORER_MISMATCH", ("rubric_version", "rubric_hash", "scorer_version", "scorer_type", "calibration_ref")),
        )
        for reason, fields in comparisons:
            if any(getattr(actual, field) != getattr(expected_binding, field) for field in fields):
                raise GateRejectedError(reason)
        if actual.dataset_split != "held_out":
            raise GateRejectedError("DATASET_MISMATCH")
        if evidence.revoked_at is not None:
            raise GateRejectedError("EVIDENCE_REVOKED")
        if evidence.valid_until is None or not evidence.completed_at <= now_utc < evidence.valid_until:
            raise GateRejectedError("EVIDENCE_EXPIRED")
        if evidence.regression.status == "fail":
            raise GateRejectedError("GATE_FAILED")
        if evidence.regression.status != "pass":
            raise GateRejectedError("INSUFFICIENT_DATA")
        if approval is not None and not approval.permits(run):
            raise GateRejectedError("NON_PRODUCTION_SOURCE")
        if self.production and (
            evidence.execution_mode != "live" or run.execution_mode != "live" or run.report.execution_mode != "live"
            or not run.production_approved or not evidence.eligible_for_production or not run.report.eligible_for_production
        ):
            raise GateRejectedError("NON_PRODUCTION_SOURCE")
        return evidence
