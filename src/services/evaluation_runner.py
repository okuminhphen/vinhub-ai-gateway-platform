"""Paired fixture benchmark orchestration with injected execution/scoring/clock."""

from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import uuid4

from src.models.evaluation import (
    STRATEGIES,
    BaselineSnapshot,
    CandidateSnapshot,
    CaseResult,
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionSettings,
    Measurement,
    QualityMeasurement,
    RubricVersion,
    Run,
    RunRequest,
    content_hash,
)
from src.models.observability import ModelPrice
from src.services.evaluation_datasets import sanitize_text
from src.services.evaluation_gate import evaluate_gate
from src.services.evaluation_reports import build_report, price_execution, price_hash
from src.services.evaluation_repository import EvaluationRepository, EvaluationValidationError
from src.services.evaluation_scoring import Scorer
from src.services.observability_access import NotFoundError


class ExecutionPort(Protocol):
    def execute(self, request: ExecutionRequest) -> ExecutionOutcome: ...


class EvaluationRunner:
    def __init__(
        self, repository: EvaluationRepository, executor: ExecutionPort, scorer: Scorer,
        *, baseline: BaselineSnapshot, candidate: CandidateSnapshot, rubric: RubricVersion,
        prices: tuple[ModelPrice, ...], scope: tuple[str, ...], clock: Callable[[], datetime],
        profile: str = "fixture_v1", max_repetitions: int = 10,
        settings: ExecutionSettings | None = None,
        execution_mode: str = "fixture",
    ) -> None:
        self.repository, self.executor, self.scorer = repository, executor, scorer
        self.baseline, self.candidate, self.rubric = baseline, candidate, rubric
        self.prices, self.scope, self.clock = prices, scope, clock
        self.profile, self.max_repetitions = profile, max_repetitions
        self.settings = settings or ExecutionSettings()
        self.execution_mode = execution_mode

    def submit(self, request: RunRequest, *, actor_id: str, idempotency_key: str | None = None) -> Run:
        body_hash = content_hash(request)
        existing = self.repository.existing_run(actor_id, idempotency_key, body_hash)
        if existing:
            return existing
        dataset = self.repository.dataset(request.dataset_id, request.dataset_version)
        try:
            rubric = self.repository.config("rubric", request.rubric_version)
            criteria = self.repository.config("criteria", request.criteria_version) if request.criteria_version else None
        except NotFoundError:
            raise EvaluationValidationError("Unknown evaluation configuration") from None
        if (dataset.status != "published"
                or request.execution_profile != self.profile or request.repetitions > self.max_repetitions
                or request.baseline_model_id != self.baseline.baseline_model_id
                or (request.policy_id, request.policy_version) != (self.candidate.policy_id, self.candidate.policy_version)
                or not isinstance(rubric, RubricVersion) or rubric.status != "approved" or rubric.scorer_type != "rule"):
            raise EvaluationValidationError("Unsupported benchmark configuration")
        if request.kind == "benchmark":
            if dataset.kind != "development" or criteria is not None:
                raise EvaluationValidationError("Benchmark requires a development split")
        elif (dataset.kind != "held_out" or criteria is None or criteria.status != "approved"
              or criteria.approved_at is None or criteria.approved_at >= self.clock()):
            raise EvaluationValidationError("Regression requires held-out and approved criteria")
        allowed = set(self.scope) & set(self.baseline.scope) & set(self.candidate.scope)
        if any(case.application_id not in allowed for case in dataset.cases):
            raise EvaluationValidationError("Dataset applications exceed the resolved scope")
        run = Run(
            run_id=f"eval_{uuid4().hex}", actor_id=actor_id, request=request, execution_mode=self.execution_mode,
            scope=self.scope, dataset=dataset, baseline=self.baseline, candidate=self.candidate,
            rubric=rubric, criteria=criteria, prices=self.prices, settings=self.settings, created_at=self.clock(),
        )
        return self.repository.create_run(run, idempotency_key, body_hash)

    def _execute(self, run: Run, case, strategy: str, repetition: int) -> CaseResult:
        request_id = f"ereq_{uuid4().hex}"
        dispatched = self.repository.mark_dispatch(run.run_id, case.case_id, strategy, repetition)
        if not dispatched:
            outcome = ExecutionOutcome(outcome="error", safe_error_code="UNRESOLVED_DISPATCH")
        else:
            request = ExecutionRequest(
                request_id=request_id, run_id=run.run_id, case_id=case.case_id, application_id=case.application_id,
                messages=tuple(message.model_copy(update={"content": sanitize_text(message.content)}) for message in case.messages),
                input_hash=case.input_hash, strategy=strategy, repetition=repetition,
                snapshot=run.baseline if strategy == "fixed_model" else run.candidate,
                settings=run.settings, rubric_hash=run.rubric.content_hash,
            )
            try:
                outcome = ExecutionOutcome.model_validate(self.executor.execute(request))
                bound = {binding.model_id for binding in request.snapshot.model_revisions}
                if any(call.model_id not in bound for call in outcome.attempts + outcome.auxiliary_calls) or (
                    outcome.actual_model is not None and outcome.actual_model not in bound
                ):
                    raise ValueError("Unbound model returned")
            except Exception:
                # A dispatched call may have been billed, even when no telemetry arrived.
                outcome = ExecutionOutcome(outcome="error", safe_error_code="PROVIDER_ERROR")
        response = sanitize_text(outcome.response)[:20_000] if outcome.response is not None else None
        try:
            quality = self.scorer.score(case, response if outcome.outcome == "success" else None, run.rubric)
        except Exception:
            quality = QualityMeasurement(value=None, source=run.rubric.scorer_version, reason="SCORER_ERROR")
        cost, calls, attempts, auxiliary = price_execution(outcome, run.prices)
        latency = Measurement(value=outcome.latency_ms, source=outcome.latency_source, unit="ms",
                              reason="NOT_MEASURED" if outcome.latency_ms is None else None)
        error = outcome.safe_error_code
        if outcome.outcome == "timeout":
            error = "GATEWAY_TIMEOUT"
        elif outcome.outcome == "cancelled":
            error = "CANCELLED"
        elif outcome.outcome == "error" and error is None:
            error = "PROVIDER_ERROR"
        return CaseResult(
            run_id=run.run_id, case_id=case.case_id, application_id=case.application_id, strategy=strategy,
            repetition=repetition, request_id=request_id, input_hash=case.input_hash,
            rubric_version=run.rubric.version, rubric_hash=run.rubric.content_hash, scorer_version=run.rubric.scorer_version,
            outcome=outcome.outcome, actual_model=outcome.actual_model,
            actual_model_revision=next((binding.revision for binding in (
                run.baseline if strategy == "fixed_model" else run.candidate
            ).model_revisions if binding.model_id == outcome.actual_model), None), response=response,
            attempts=attempts, auxiliary_calls=auxiliary, quality=quality, cost=cost, latency=latency,
            cost_calls=calls, price_snapshot_hash=price_hash(run.prices), safe_error_code=error,
            safety_violations=outcome.safety_violations, safety_source=outcome.safety_source,
        )

    def work(self, run_id: str) -> bool:
        if not self.repository.claim(run_id):
            return False
        try:
            run = self.repository.run(run_id)
            existing = {row.key for row in self.repository.results(run_id)}
            for case in run.dataset.cases:
                for repetition in range(1, run.request.repetitions+1):
                    for strategy in STRATEGIES:
                        key = run_id, case.case_id, strategy, repetition
                        if key not in existing:
                            self.repository.save_result(self._execute(run, case, strategy, repetition))
            try:
                report = build_report(run, self.repository.results(run_id), self.clock())
            except ValueError:
                self.repository.fail(run_id)
                return False
            evidence = evaluate_gate(run, self.repository.results(run_id), report) if run.request.kind == "regression" else None
            if evidence is not None:
                report = report.model_copy(update={"regression": evidence.regression, "evidence_id": evidence.evidence_id,
                                                   "valid_until": evidence.valid_until,
                                                   "eligible_for_production": evidence.eligible_for_production})
            self.repository.complete(run_id, report, evidence)
            return True
        finally:
            self.repository.release(run_id)
