"""Atomic in-memory storage for evaluation versions and fixture jobs."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Protocol
from uuid import uuid4

from src.models.evaluation import (
    CalibrationApproval,
    CaseResult,
    DatasetVersion,
    EvaluationModel,
    GateEvidence,
    QualityObservation,
    RegressionCriteria,
    Report,
    ReportGrant,
    RubricVersion,
    Run,
)
from src.services.observability_access import NotFoundError

# Claim không có heartbeat quá khoảng này được coi là bỏ dở và worker khác nhận lại.
CLAIM_STALE_AFTER = timedelta(minutes=2)


class EvaluationConflictError(ValueError):
    pass


class EvaluationValidationError(ValueError):
    pass


class EvaluationEgressDeniedError(EvaluationValidationError):
    """The candidate cannot send evaluation requests outside the gateway."""


class EvaluationRepository(Protocol):
    clock: Callable[[], datetime]
    def put_dataset(self, dataset: DatasetVersion) -> DatasetVersion: ...
    def dataset(self, dataset_id: str, version: str) -> DatasetVersion: ...
    def datasets(self) -> tuple[DatasetVersion, ...]: ...
    def publish_dataset(self, dataset_id: str, version: str) -> DatasetVersion: ...
    def put_config(self, kind: str, version: str, config: EvaluationModel) -> None: ...
    def config(self, kind: str, version: str) -> EvaluationModel: ...
    def configs(self, kind: str) -> tuple[EvaluationModel, ...]: ...
    def approve_config(self, kind: str, version: str, *, approved_by: str | None = None) -> EvaluationModel: ...
    def existing_run(self, actor: str, key: str | None, body_hash: str) -> Run | None: ...
    def create_run(self, run: Run, key: str | None, body_hash: str) -> Run: ...
    def run(self, run_id: str) -> Run: ...
    def runs(self, limit: int = 25) -> tuple[Run, ...]: ...
    def claim(self, run_id: str) -> str | None: ...
    def heartbeat(self, run_id: str, owner: str) -> bool: ...
    def release(self, run_id: str, owner: str | None = None) -> None: ...
    def resumable(self, run_id: str) -> bool: ...
    def reopen(self, run_id: str) -> Run: ...
    def mark_dispatch(self, run_id: str, case_id: str, strategy: str, repetition: int) -> bool: ...
    def save_result(self, result: CaseResult) -> CaseResult: ...
    def results(self, run_id: str) -> tuple[CaseResult, ...]: ...
    def complete(self, run_id: str, report: Report, evidence: GateEvidence | None = None) -> Run: ...
    def evidence(self, run_id: str) -> GateEvidence | None: ...
    def gate_record(self, run_id: str) -> tuple[Run, GateEvidence | None]: ...
    def revoke_evidence(self, run_id: str, now: datetime) -> GateEvidence: ...
    def fail(self, run_id: str, *, resumable: bool = False) -> None: ...
    def report_record(self, report_id: str, application_id: str | None = None, require_share: bool = False) -> tuple[Run, tuple[CaseResult, ...]]: ...
    def share_report(self, report_id: str, application_id: str, actor_id: str, now: datetime) -> ReportGrant: ...
    def revoke_report(self, report_id: str, application_id: str, now: datetime) -> None: ...
    def report_grant(self, report_id: str, application_id: str) -> ReportGrant | None: ...
    def existing_quality(self, key: tuple) -> QualityObservation | None: ...
    def publish_quality(self, observation: QualityObservation) -> QualityObservation: ...
    def quality_records(self, app_ids: frozenset[str] | None) -> tuple[QualityObservation, ...]: ...


class InMemoryEvaluationRepository:
    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._datasets: dict[tuple[str, str], DatasetVersion] = {}
        self._configs: dict[tuple[str, str], EvaluationModel] = {}
        self._lock = RLock()
        self.clock = clock
        self._runs: dict[str, Run] = {}
        self._idempotency: dict[tuple[str, str, str], tuple[str, str]] = {}
        self._claims: dict[str, tuple[str, datetime]] = {}  # run_id -> (owner, heartbeat_at)
        self._resumable: set[str] = set()
        self._dispatches: set[tuple[str, str, str, int]] = set()
        self._results: dict[tuple[str, str, str, int], CaseResult] = {}
        self._evidence: dict[str, GateEvidence] = {}
        self._report_runs: dict[str, str] = {}
        self._grants: dict[tuple[str, str], ReportGrant] = {}
        self._quality: dict[tuple, QualityObservation] = {}

    def put_dataset(self, dataset: DatasetVersion) -> DatasetVersion:
        key = dataset.dataset_id, dataset.version
        with self._lock:
            existing = self._datasets.get(key)
            if existing is not None:
                if existing.content_hash != dataset.content_hash:
                    raise EvaluationConflictError("Dataset version already has different content")
                return existing
            if dataset.status != "draft":
                raise EvaluationValidationError("New datasets must be drafts")
            self._datasets[key] = dataset
            return dataset

    def dataset(self, dataset_id: str, version: str) -> DatasetVersion:
        with self._lock:
            item = self._datasets.get((dataset_id, version))
            if item is None:
                raise NotFoundError
            return item

    def datasets(self) -> tuple[DatasetVersion, ...]:
        with self._lock:
            return tuple(self._datasets.values())

    def publish_dataset(
        self, dataset_id: str, version: str, *, before_commit: Callable[[DatasetVersion], None] = lambda _: None,
    ) -> DatasetVersion:
        with self._lock:
            draft = self.dataset(dataset_id, version)
            if draft.status == "published":
                return draft
            if draft.status != "draft":
                raise EvaluationConflictError("Dataset is not a draft")
            opposite = [
                case for dataset in self._datasets.values()
                if dataset.status in {"published", "retired"} and dataset.kind != draft.kind
                for case in dataset.cases
            ]
            inputs = {case.input_hash for case in opposite}
            families = {case.lineage_group for case in opposite}
            if any(case.input_hash in inputs or case.lineage_group in families for case in draft.cases):
                raise EvaluationConflictError("Dataset overlaps the locked opposite split")
            published = draft.model_copy(update={"status": "published", "published_at": self.clock()})
            before_commit(published)
            self._datasets[(dataset_id, version)] = published
            return published

    def put_config(self, kind: str, version: str, config: EvaluationModel) -> None:
        with self._lock:
            key = kind, version
            existing = self._configs.get(key)
            if existing is not None and existing != config:
                raise EvaluationConflictError("Configuration version already exists")
            self._configs[key] = config

    def config(self, kind: str, version: str) -> EvaluationModel:
        with self._lock:
            value = self._configs.get((kind, version))
            if value is None:
                raise NotFoundError
            return value

    def configs(self, kind: str) -> tuple[EvaluationModel, ...]:
        with self._lock:
            return tuple(value for (k, _), value in self._configs.items() if k == kind)

    def approve_config(self, kind: str, version: str, *, approved_by: str | None = None) -> EvaluationModel:
        with self._lock:
            config = self.config(kind, version)
            if not isinstance(config, (RubricVersion, RegressionCriteria)):
                raise EvaluationValidationError("Only rubric and criteria can be approved")
            if config.status == "approved":
                return config
            if config.status != "draft":
                raise EvaluationConflictError("Configuration is not a draft")
            if isinstance(config, RubricVersion) and config.scorer_type == "judge":
                calibration = self._configs.get(("calibration", config.calibration_ref))
                if (not isinstance(calibration, CalibrationApproval) or calibration.scorer_version != config.scorer_version
                        or calibration.approved_at > self.clock()):
                    raise EvaluationValidationError("Approved judge calibration is required")
            approved = config.model_copy(update={
                "status": "approved", "approved_at": self.clock(), "approved_by": approved_by,
            })
            self._configs[kind, version] = approved
            return approved

    def existing_run(self, actor: str, key: str | None, body_hash: str) -> Run | None:
        with self._lock:
            existing = self._idempotency.get((actor, "submit_run", key)) if key else None
            if existing is None:
                return None
            previous_hash, run_id = existing
            if previous_hash != body_hash:
                raise EvaluationConflictError("Idempotency key has a different body")
            return self.run(run_id)

    def create_run(self, run: Run, key: str | None, body_hash: str) -> Run:
        with self._lock:
            existing = self.existing_run(run.actor_id, key, body_hash)
            if existing is not None:
                return existing
            if run.run_id in self._runs:
                raise EvaluationConflictError("Run already exists")
            # Pending run is also the memory job record; both become visible atomically.
            self._runs[run.run_id] = run
            if key:
                self._idempotency[(run.actor_id, "submit_run", key)] = (body_hash, run.run_id)
            return run

    def run(self, run_id: str) -> Run:
        with self._lock:
            if run_id not in self._runs:
                raise NotFoundError
            return self._runs[run_id]

    def runs(self, limit: int = 25) -> tuple[Run, ...]:
        with self._lock:
            ordered = sorted(self._runs.values(), key=lambda r: (r.created_at, r.run_id), reverse=True)
            return tuple(ordered[:limit])

    def _claim_is_live(self, run_id: str) -> bool:
        claim = self._claims.get(run_id)
        return claim is not None and self.clock() - claim[1] <= CLAIM_STALE_AFTER

    def claim(self, run_id: str) -> str | None:
        with self._lock:
            run = self.run(run_id)
            if run.status in {"completed", "failed"} or self._claim_is_live(run_id):
                return None
            owner = uuid4().hex
            self._claims[run_id] = (owner, self.clock())
            self._runs[run_id] = run.model_copy(update={"status": "running", "started_at": run.started_at or self.clock()})
            return owner

    def heartbeat(self, run_id: str, owner: str) -> bool:
        with self._lock:
            claim = self._claims.get(run_id)
            if claim is None or claim[0] != owner:
                return False
            self._claims[run_id] = (owner, self.clock())
            return True

    def release(self, run_id: str, owner: str | None = None) -> None:
        with self._lock:
            claim = self._claims.get(run_id)
            if claim is not None and owner in (None, claim[0]):
                del self._claims[run_id]

    def resumable(self, run_id: str) -> bool:
        with self._lock:
            status = self.run(run_id).status
            if status == "completed":
                return False
            if status == "failed":
                return run_id in self._resumable
            return not self._claim_is_live(run_id)

    def reopen(self, run_id: str) -> Run:
        with self._lock:
            if not self.resumable(run_id):
                raise EvaluationConflictError("Run cannot be resumed")
            run = self.run(run_id)
            if run.status == "failed":
                run = run.model_copy(update={"status": "pending", "safe_error_code": None})
                self._runs[run_id] = run
                self._resumable.discard(run_id)
            return run

    def mark_dispatch(self, run_id: str, case_id: str, strategy: str, repetition: int) -> bool:
        key = run_id, case_id, strategy, repetition
        with self._lock:
            if self.run(run_id).status in {"completed", "failed"}:
                raise EvaluationConflictError("Run is terminal")
            if key in self._dispatches:
                return False
            self._dispatches.add(key)
            return True

    def save_result(self, result: CaseResult) -> CaseResult:
        with self._lock:
            existing = self._results.get(result.key)
            if existing is not None:
                if existing != result:
                    raise EvaluationConflictError("Result is immutable")
                return existing
            if self.run(result.run_id).status != "running":
                raise EvaluationConflictError("Results require a running job")
            self._results[result.key] = result
            return result

    def results(self, run_id: str) -> tuple[CaseResult, ...]:
        with self._lock:
            self.run(run_id)
            return tuple(row for row in self._results.values() if row.run_id == run_id)

    def before_complete(self, report: Report) -> None:
        """Fault-injection boundary before the atomic report/status commit."""

    def before_evidence_commit(self, evidence: GateEvidence) -> None:
        """Fault-injection boundary before report/evidence/status become visible."""

    def complete(self, run_id: str, report: Report, evidence: GateEvidence | None = None) -> Run:
        with self._lock:
            run = self.run(run_id)
            if run.status == "completed":
                if run.report != report or self._evidence.get(run_id) != evidence:
                    raise EvaluationConflictError("Report is immutable")
                return run
            if run.status != "running" or report.run_id != run_id:
                raise EvaluationConflictError("Invalid completion")
            if (run.request.kind == "regression") != (evidence is not None):
                raise EvaluationConflictError("Regression completion requires evidence")
            if evidence is not None and (
                evidence.evaluation_run_id != run_id or evidence.report_id != report.report_id
                or report.evidence_id != evidence.evidence_id or report.regression != evidence.regression
                or report.completed_at != evidence.completed_at or report.valid_until != evidence.valid_until
                or report.eligible_for_production != evidence.eligible_for_production
            ):
                raise EvaluationConflictError("Evidence and report do not match")
            completed = run.model_copy(update={"status": "completed", "report": report, "completed_at": report.completed_at})
            self.before_complete(report)
            if evidence is not None:
                self.before_evidence_commit(evidence)
                self._evidence[run_id] = evidence
            self._runs[run_id] = completed
            self._report_runs[report.report_id] = run_id
            return completed

    def evidence(self, run_id: str) -> GateEvidence | None:
        with self._lock:
            self.run(run_id)
            return self._evidence.get(run_id)

    def gate_record(self, run_id: str) -> tuple[Run, GateEvidence | None]:
        with self._lock:
            return self.run(run_id), self._evidence.get(run_id)

    def revoke_evidence(self, run_id: str, now: datetime) -> GateEvidence:
        with self._lock:
            evidence = self.evidence(run_id)
            if evidence is None:
                raise NotFoundError
            if evidence.revoked_at is not None:
                return evidence
            data = evidence.model_dump(exclude_computed_fields=True)
            revoked = GateEvidence.model_validate({**data, "revoked_at": now})
            self._evidence[run_id] = revoked
            return revoked

    def fail(self, run_id: str, *, resumable: bool = False) -> None:
        with self._lock:
            run = self.run(run_id)
            if run.status not in {"completed", "failed"}:
                self._runs[run_id] = run.model_copy(update={"status": "failed", "safe_error_code": "INVALID_RESULTS"})
                if resumable:
                    self._resumable.add(run_id)

    def report_record(
        self, report_id: str, application_id: str | None = None, require_share: bool = False,
    ) -> tuple[Run, tuple[CaseResult, ...]]:
        with self._lock:
            if require_share:
                grant = self._grants.get((report_id, application_id))
                if grant is None or grant.revoked_at is not None:
                    raise NotFoundError
            run_id = self._report_runs.get(report_id)
            if run_id is None:
                raise NotFoundError
            run = self.run(run_id)
            rows = tuple(row for row in self.results(run_id) if application_id is None or row.application_id == application_id)
            if application_id is not None and not rows:
                raise NotFoundError
            return run, rows

    def report_grant(self, report_id: str, application_id: str) -> ReportGrant | None:
        with self._lock:
            return self._grants.get((report_id, application_id))

    def share_report(self, report_id: str, application_id: str, actor_id: str, now: datetime) -> ReportGrant:
        from uuid import uuid4

        with self._lock:
            self.report_record(report_id, application_id)
            current = self._grants.get((report_id, application_id))
            if current is not None and current.revoked_at is None:
                return current
            grant = ReportGrant(grant_id=f"grant_{uuid4().hex}", report_id=report_id, application_id=application_id,
                                shared_by=actor_id, shared_at=now)
            self._grants[report_id, application_id] = grant
            return grant

    def revoke_report(self, report_id: str, application_id: str, now: datetime) -> None:
        with self._lock:
            self.report_record(report_id, application_id)
            current = self._grants.get((report_id, application_id))
            if current is not None and current.revoked_at is None:
                self._grants[report_id, application_id] = current.model_copy(update={"revoked_at": now})

    def existing_quality(self, key: tuple) -> QualityObservation | None:
        with self._lock:
            observation = self._quality.get(key)
            if observation is None:
                return None
            grant = self._grants.get((observation.report_id, observation.application_id))
            return observation if grant is not None and grant.revoked_at is None and grant.grant_id == observation.grant_id else None

    def publish_quality(self, observation: QualityObservation) -> QualityObservation:
        with self._lock:
            run, _ = self.report_record(observation.report_id, observation.application_id, require_share=True)
            grant = self._grants[observation.report_id, observation.application_id]
            if (run.dataset.kind != "development" or run.status != "completed" or run.run_id != observation.run_id
                    or grant.grant_id != observation.grant_id):
                raise EvaluationConflictError("Publication provenance is no longer valid")
            existing = self._quality.get(observation.publication_key)
            if existing is not None:
                return existing
            self._quality[observation.publication_key] = observation
            return observation

    def quality_records(self, app_ids: frozenset[str] | None) -> tuple[QualityObservation, ...]:
        with self._lock:
            return tuple(observation for observation in self._quality.values()
                         if (app_ids is None or observation.application_id in app_ids)
                         and (grant := self._grants.get((observation.report_id, observation.application_id))) is not None
                         and grant.revoked_at is None and grant.grant_id == observation.grant_id)
