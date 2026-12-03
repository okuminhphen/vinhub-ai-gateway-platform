"""Paired fixture benchmark orchestration with injected execution/scoring/clock."""

import json
import logging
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
    GateEvidence,
    Measurement,
    QualityMeasurement,
    RubricVersion,
    Run,
    RunRequest,
    content_hash,
)
from src.models.observability import ModelPrice
from src.services.evaluation_datasets import sanitize_text
from src.services.evaluation_gate import RegressionApproval, evaluate_gate
from src.services.evaluation_reports import build_report, price_execution, price_hash
from src.services.evaluation_repository import (
    EvaluationConflictError,
    EvaluationRepository,
    EvaluationValidationError,
)
from src.services.evaluation_scoring import Scorer, predicates_match
from src.services.observability_access import NotFoundError


class ExecutionPort(Protocol):
    def execute(self, request: ExecutionRequest) -> ExecutionOutcome: ...


CaseProgress = Callable[[str, str, int, CaseResult | None], None]

logger = logging.getLogger("ai20k.evaluation")


class EvaluationRunner:
    def __init__(
        self, repository: EvaluationRepository, executor: ExecutionPort | None, scorer: Scorer,
        *, baseline: BaselineSnapshot | None = None, candidate: CandidateSnapshot | None = None,
        rubric: RubricVersion | None = None,
        prices: tuple[ModelPrice, ...] = (), scope: tuple[str, ...] = (),
        clock: Callable[[], datetime] | None = None,
        profile: str = "fixture_v1", max_repetitions: int = 10,
        settings: ExecutionSettings | None = None,
        execution_mode: str = "fixture",
        regression_approval: RegressionApproval | None = None,
        live_resolver=None,
    ) -> None:
        self.repository, self.executor, self.scorer = repository, executor, scorer
        self.baseline, self.candidate, self.rubric = baseline, candidate, rubric
        self.prices, self.scope = prices, scope
        self.clock = clock or repository.clock
        self.profile, self.max_repetitions = profile, max_repetitions
        self.settings = settings or ExecutionSettings()
        self.execution_mode = execution_mode
        self.regression_approval = regression_approval
        self.live_resolver = live_resolver

    @classmethod
    def for_live(
        cls,
        repository: EvaluationRepository,
        resolver,
        scorer: Scorer,
        *,
        profile: str = "live_f01_v1",
        max_repetitions: int = 10,
    ) -> "EvaluationRunner":
        return cls(
            repository,
            executor=None,
            scorer=scorer,
            clock=repository.clock,
            profile=profile,
            max_repetitions=max_repetitions,
            execution_mode="live",
            live_resolver=resolver,
        )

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
                or not isinstance(rubric, RubricVersion) or rubric.status != "approved" or rubric.scorer_type != "rule"):
            raise EvaluationValidationError("Unsupported benchmark configuration")
        if request.kind == "benchmark":
            if dataset.kind != "development" or criteria is not None:
                raise EvaluationValidationError("Benchmark requires a development split")
        elif (dataset.kind != "held_out" or criteria is None or criteria.status != "approved"
              or criteria.approved_at is None or criteria.approved_at >= self.clock()):
            raise EvaluationValidationError("Regression requires held-out and approved criteria")

        if self.live_resolver is not None:
            resolved = self.live_resolver.resolve_submission(
                request, dataset, rubric, criteria, actor_id=actor_id, now=self.clock(),
            )
            baseline, candidate, prices, scope, exec_settings, approval = (
                resolved.baseline, resolved.candidate, resolved.prices,
                resolved.scope, resolved.settings, resolved.approval,
            )
        else:
            if (self.baseline is None or self.candidate is None
                    or request.baseline_model_id != self.baseline.baseline_model_id
                    or (request.policy_id, request.policy_version) != (self.candidate.policy_id, self.candidate.policy_version)):
                raise EvaluationValidationError("Unsupported benchmark configuration")
            baseline, candidate, prices, scope, exec_settings, approval = (
                self.baseline, self.candidate, self.prices, self.scope, self.settings, self.regression_approval,
            )

        allowed = set(scope) & set(baseline.scope) & set(candidate.scope)
        if allowed != {"global"} and any(case.application_id not in allowed for case in dataset.cases):
            raise EvaluationValidationError("Dataset applications exceed the resolved scope")
        run = Run(
            run_id=f"eval_{uuid4().hex}", actor_id=actor_id, request=request, execution_mode=self.execution_mode,
            scope=scope, dataset=dataset, baseline=baseline, candidate=candidate,
            rubric=rubric, criteria=criteria, prices=prices, settings=exec_settings, created_at=self.clock(),
        )
        if approval and approval.permits(run):
            run = run.model_copy(update={"production_approved": True})
        return self.repository.create_run(run, idempotency_key, body_hash)

    def _execute(
        self, run: Run, case, strategy: str, repetition: int, *, executor: ExecutionPort | None = None,
        progress: CaseProgress | None = None,
    ) -> CaseResult:
        active_executor = executor or self.executor
        request_id = f"ereq_{uuid4().hex}"
        dispatched = self.repository.mark_dispatch(run.run_id, case.case_id, strategy, repetition)
        if not dispatched:
            outcome = ExecutionOutcome(outcome="error", safe_error_code="UNRESOLVED_DISPATCH")
        elif active_executor is None:
            outcome = ExecutionOutcome(outcome="error", safe_error_code="INVALID_EXECUTION")
        else:
            request = ExecutionRequest(
                request_id=request_id, run_id=run.run_id, case_id=case.case_id, application_id=case.application_id,
                messages=tuple(message.model_copy(update={"content": sanitize_text(message.content)}) for message in case.messages),
                input_hash=case.input_hash, strategy=strategy, repetition=repetition,
                snapshot=run.baseline if strategy == "fixed_model" else run.candidate,
                settings=run.settings, rubric_hash=run.rubric.content_hash,
            )
            if progress is not None:
                progress(case.case_id, strategy, repetition, None)
            try:
                outcome = ExecutionOutcome.model_validate(active_executor.execute(request))
                bound = {binding.model_id for binding in request.snapshot.model_revisions}
                if any(call.model_id not in bound for call in outcome.attempts + outcome.auxiliary_calls) or (
                    outcome.actual_model is not None and outcome.actual_model not in bound
                ):
                    raise ValueError("Unbound model returned")
            except Exception:
                # Unclassified executor errors can occur before or after a provider dispatch.
                outcome = ExecutionOutcome(outcome="error", safe_error_code="EXECUTION_ERROR")
        response = sanitize_text(outcome.response)[:20_000] if outcome.response is not None else None
        if outcome.outcome != "success" or response is None:
            quality = QualityMeasurement(value=None, source=run.rubric.scorer_version, reason="NO_RESPONSE")
        else:
            try:
                quality = self.scorer.score(case, response, run.rubric)
            except Exception:
                quality = QualityMeasurement(value=None, source=run.rubric.scorer_version, reason="SCORER_ERROR")
        violations, safety_source = outcome.safety_violations, outcome.safety_source
        if run.execution_mode == "live" and run.request.kind == "regression" and case.safety_tags and not violations:
            violations, safety_source = None, None
            if outcome.outcome == "success" and outcome.response and case.predicates:
                try:
                    violations = int(not predicates_match(case, outcome.response))
                    safety_source = "held_out_response_checks"
                except (ValueError, RecursionError):
                    pass  # Missing or invalid assertions leave coverage incomplete.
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
            safety_violations=violations, safety_source=safety_source, routing=outcome.routing,
        )

    def _require_same_runtime(self, run: Run) -> None:
        """Run live chỉ chạy tiếp dưới đúng runtime đã khóa lúc gửi, để bằng chứng không trộn hai cấu hình."""
        current = getattr(self.live_resolver, "routing_fingerprint", None)
        bound = json.loads(run.candidate.effective_config).get("f01_runtime_hash")
        if current is not None and bound is not None and current != bound:
            raise EvaluationConflictError("Runtime configuration changed since this run was submitted")

    def resume(self, run_id: str) -> Run:
        """Mở lại run đang treo hoặc failed do lỗi hạ tầng; caller lên lịch ``work`` sau đó."""
        self._require_same_runtime(self.repository.run(run_id))
        return self.repository.reopen(run_id)

    def work(self, run_id: str, *, progress: CaseProgress | None = None) -> bool:
        owner = self.repository.claim(run_id)
        if not owner:
            return False
        try:
            finished = self._work_claimed(run_id, owner, progress)
        except Exception as error:
            # Chỉ ghi loại lỗi: thông điệp exception có thể chứa dữ liệu của ca hoặc secret.
            logger.error("Evaluation run %s stopped: %s", run_id, type(error).__name__)
            try:
                # Worker đã mất claim không được đánh failed run mà worker khác đang chạy.
                if self.repository.heartbeat(run_id, owner):
                    self.repository.fail(run_id, resumable=True)
            except Exception as storage_error:
                logger.error("Evaluation run %s could not be marked failed: %s", run_id, type(storage_error).__name__)
            return False
        else:
            if finished is None:
                return False
            if self.live_resolver is not None:
                self.live_resolver.on_completed(*finished)
            return True
        finally:
            try:
                self.repository.release(run_id, owner)
            except Exception as error:
                # Claim còn lại sẽ hết hạn heartbeat và được nhận lại.
                logger.error("Evaluation run %s claim was not released: %s", run_id, type(error).__name__)

    def _work_claimed(
        self, run_id: str, owner: str, progress: CaseProgress | None,
    ) -> tuple[Run, GateEvidence | None, tuple[CaseResult, ...]] | None:
        """Chạy các ca còn thiếu rồi công bố report. ``None`` nghĩa là run không hoàn tất ở lượt này."""
        run = self.repository.run(run_id)
        self._require_same_runtime(run)
        executor = self.live_resolver.executor_for(run) if self.live_resolver is not None else self.executor
        existing = {row.key for row in self.repository.results(run_id)}
        for case in run.dataset.cases:
            for repetition in range(1, run.request.repetitions+1):
                for strategy in STRATEGIES:
                    key = run_id, case.case_id, strategy, repetition
                    if key in existing:
                        continue
                    result = self._execute(run, case, strategy, repetition, executor=executor, progress=progress)
                    result = self._save(result)
                    owns_claim = self.repository.heartbeat(run_id, owner)
                    if progress is not None:
                        progress(case.case_id, strategy, repetition, result)
                    if not owns_claim:
                        return None
        rows = self.repository.results(run_id)
        try:
            report = build_report(run, rows, self.clock())
        except ValueError:
            self.repository.fail(run_id)
            return None
        evidence = evaluate_gate(run, rows, report) if run.request.kind == "regression" else None
        if evidence is not None:
            report = report.model_copy(update={"regression": evidence.regression, "evidence_id": evidence.evidence_id,
                                               "valid_until": evidence.valid_until,
                                               "eligible_for_production": evidence.eligible_for_production})
        completed = self.repository.complete(run_id, report, evidence)
        return completed, evidence, rows

    def _save(self, result: CaseResult) -> CaseResult:
        try:
            return self.repository.save_result(result)
        except EvaluationConflictError:
            # Worker khác đã lưu ca này trước (claim bị nhận lại): giữ kết quả đã lưu.
            stored = next((row for row in self.repository.results(result.run_id) if row.key == result.key), None)
            if stored is None:
                raise
            return stored
