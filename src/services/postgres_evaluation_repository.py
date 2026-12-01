"""PostgreSQL-backed F05 EvaluationRepository with atomic run/report/evidence commits."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.db import open_postgres
from src.models.evaluation import (
    CalibrationApproval,
    CaseResult,
    DatasetVersion,
    EvaluationModel,
    GateEvidence,
    QualityObservation,
    QualityPublicationPolicy,
    RegressionCriteria,
    Report,
    ReportGrant,
    RubricVersion,
    Run,
)
from src.services.evaluation_repository import (
    CLAIM_STALE_AFTER,
    EvaluationConflictError,
    EvaluationValidationError,
)
from src.services.observability_access import NotFoundError

_CONFIG_MODELS: dict[str, type[EvaluationModel]] = {
    "rubric": RubricVersion,
    "criteria": RegressionCriteria,
    "calibration": CalibrationApproval,
    "quality_policy": QualityPublicationPolicy,
}


def _dump(model: EvaluationModel) -> Jsonb:
    return Jsonb(model.model_dump(mode="json", exclude_computed_fields=True))


def _config_type(kind: str) -> type[EvaluationModel]:
    model_cls = _CONFIG_MODELS.get(kind)
    if model_cls is None:
        raise EvaluationValidationError(f"Unknown configuration kind: {kind}")
    return model_cls


def _pub_key(key: tuple) -> str:
    return json.dumps(list(key), separators=(",", ":"), ensure_ascii=False)


class PostgresEvaluationRepository:
    def __init__(
        self,
        database_url: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._url = database_url
        self.clock = clock

    # ---- datasets ----

    def put_dataset(self, dataset: DatasetVersion) -> DatasetVersion:
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_datasets WHERE dataset_id = %s AND version = %s FOR UPDATE",
                (dataset.dataset_id, dataset.version),
            ).fetchone()
            if row is not None:
                existing = DatasetVersion.model_validate(row["payload"])
                if existing.content_hash != dataset.content_hash:
                    raise EvaluationConflictError("Dataset version already has different content")
                return existing
            if dataset.status != "draft":
                raise EvaluationValidationError("New datasets must be drafts")
            conn.execute(
                """
                INSERT INTO f05_datasets
                    (dataset_id, version, kind, status, content_hash, payload, created_at, published_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    dataset.dataset_id,
                    dataset.version,
                    dataset.kind,
                    dataset.status,
                    dataset.content_hash,
                    _dump(dataset),
                    dataset.created_at,
                    dataset.published_at,
                ),
            )
            return dataset

    def dataset(self, dataset_id: str, version: str) -> DatasetVersion:
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_datasets WHERE dataset_id = %s AND version = %s",
                (dataset_id, version),
            ).fetchone()
            if row is None:
                raise NotFoundError
            return DatasetVersion.model_validate(row["payload"])

    def datasets(self) -> tuple[DatasetVersion, ...]:
        with open_postgres(self._url) as conn:
            rows = conn.execute("SELECT payload FROM f05_datasets ORDER BY created_at DESC, dataset_id, version").fetchall()
            return tuple(DatasetVersion.model_validate(row["payload"]) for row in rows)

    def publish_dataset(
        self,
        dataset_id: str,
        version: str,
        *,
        before_commit: Callable[[DatasetVersion], None] = lambda _: None,
    ) -> DatasetVersion:
        with open_postgres(self._url) as conn:
            # Serialize cross-split publication checks.
            conn.execute("SELECT pg_advisory_xact_lock(135, 501)")
            row = conn.execute(
                "SELECT payload FROM f05_datasets WHERE dataset_id = %s AND version = %s FOR UPDATE",
                (dataset_id, version),
            ).fetchone()
            if row is None:
                raise NotFoundError
            draft = DatasetVersion.model_validate(row["payload"])
            if draft.status == "published":
                return draft
            if draft.status != "draft":
                raise EvaluationConflictError("Dataset is not a draft")
            opposite_rows = conn.execute(
                "SELECT payload FROM f05_datasets WHERE status IN ('published', 'retired') AND kind <> %s",
                (draft.kind,),
            ).fetchall()
            opposite_cases = [
                case
                for opp in opposite_rows
                for case in DatasetVersion.model_validate(opp["payload"]).cases
            ]
            inputs = {case.input_hash for case in opposite_cases}
            families = {case.lineage_group for case in opposite_cases}
            if any(case.input_hash in inputs or case.lineage_group in families for case in draft.cases):
                raise EvaluationConflictError("Dataset overlaps the locked opposite split")
            published = draft.model_copy(update={"status": "published", "published_at": self.clock()})
            before_commit(published)
            conn.execute(
                """
                UPDATE f05_datasets
                SET status = %s, published_at = %s, payload = %s
                WHERE dataset_id = %s AND version = %s
                """,
                (published.status, published.published_at, _dump(published), dataset_id, version),
            )
            return published

    # ---- configs ----

    def put_config(self, kind: str, version: str, config: EvaluationModel) -> None:
        model_cls = _config_type(kind)
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_configs WHERE kind = %s AND version = %s FOR UPDATE",
                (kind, version),
            ).fetchone()
            if row is not None:
                existing = model_cls.model_validate(row["payload"])
                if existing != config:
                    raise EvaluationConflictError("Configuration version already exists")
                return
            status = getattr(config, "status", None)
            conn.execute(
                """
                INSERT INTO f05_configs (kind, version, status, payload)
                VALUES (%s, %s, %s, %s)
                """,
                (kind, version, status, _dump(config)),
            )

    def config(self, kind: str, version: str) -> EvaluationModel:
        model_cls = _config_type(kind)
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_configs WHERE kind = %s AND version = %s",
                (kind, version),
            ).fetchone()
            if row is None:
                raise NotFoundError
            return model_cls.model_validate(row["payload"])

    def configs(self, kind: str) -> tuple[EvaluationModel, ...]:
        model_cls = _config_type(kind)
        with open_postgres(self._url) as conn:
            rows = conn.execute(
                "SELECT payload FROM f05_configs WHERE kind = %s ORDER BY updated_at DESC, version",
                (kind,),
            ).fetchall()
            return tuple(model_cls.model_validate(row["payload"]) for row in rows)

    def approve_config(self, kind: str, version: str, *, approved_by: str | None = None) -> EvaluationModel:
        model_cls = _config_type(kind)
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_configs WHERE kind = %s AND version = %s FOR UPDATE",
                (kind, version),
            ).fetchone()
            if row is None:
                raise NotFoundError
            config = model_cls.model_validate(row["payload"])
            if not isinstance(config, (RubricVersion, RegressionCriteria)):
                raise EvaluationValidationError("Only rubric and criteria can be approved")
            if config.status == "approved":
                return config
            if config.status != "draft":
                raise EvaluationConflictError("Configuration is not a draft")
            if isinstance(config, RubricVersion) and config.scorer_type == "judge":
                cal_row = (
                    conn.execute(
                        "SELECT payload FROM f05_configs WHERE kind = 'calibration' AND version = %s",
                        (config.calibration_ref,),
                    ).fetchone()
                    if config.calibration_ref
                    else None
                )
                calibration = CalibrationApproval.model_validate(cal_row["payload"]) if cal_row else None
                if (
                    calibration is None
                    or calibration.scorer_version != config.scorer_version
                    or calibration.approved_at > self.clock()
                ):
                    raise EvaluationValidationError("Approved judge calibration is required")
            approved = config.model_copy(update={
                "status": "approved", "approved_at": self.clock(), "approved_by": approved_by,
            })
            conn.execute(
                """
                UPDATE f05_configs
                SET status = %s, payload = %s, approved_by = %s, updated_at = statement_timestamp()
                WHERE kind = %s AND version = %s
                """,
                (approved.status, _dump(approved), approved_by, kind, version),
            )
            return approved

    # ---- runs & worker checkpoints ----

    def existing_run(self, actor: str, key: str | None, body_hash: str) -> Run | None:
        if not key:
            return None
        with open_postgres(self._url) as conn:
            return self._existing_run_in(conn, actor, key, body_hash)

    def _existing_run_in(self, conn, actor: str, key: str | None, body_hash: str) -> Run | None:
        if not key:
            return None
        row = conn.execute(
            """
            SELECT body_hash, run_id FROM f05_idempotency
            WHERE actor_id = %s AND operation = 'submit_run' AND idempotency_key = %s
            """,
            (actor, key),
        ).fetchone()
        if row is None:
            return None
        if row["body_hash"] != body_hash:
            raise EvaluationConflictError("Idempotency key has a different body")
        return self._run_in(conn, row["run_id"])

    def _run_in(self, conn, run_id: str, *, for_update: bool = False) -> Run:
        suffix = " FOR UPDATE" if for_update else ""
        row = conn.execute(f"SELECT payload FROM f05_runs WHERE run_id = %s{suffix}", (run_id,)).fetchone()
        if row is None:
            raise NotFoundError
        return Run.model_validate(row["payload"])

    def create_run(self, run: Run, key: str | None, body_hash: str) -> Run:
        with open_postgres(self._url) as conn:
            if key:
                conn.execute("SELECT pg_advisory_xact_lock(135, hashtext(%s))", (f"{run.actor_id}:{key}",))
                existing = self._existing_run_in(conn, run.actor_id, key, body_hash)
                if existing is not None:
                    return existing
            inserted = conn.execute(
                """
                INSERT INTO f05_runs (run_id, actor_id, status, report_id, payload, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (run_id) DO NOTHING RETURNING run_id
                """,
                (
                    run.run_id,
                    run.actor_id,
                    run.status,
                    run.report.report_id if run.report else None,
                    _dump(run),
                    run.created_at,
                ),
            ).fetchone()
            if inserted is None:
                raise EvaluationConflictError("Run already exists")
            if key:
                conn.execute(
                    """
                    INSERT INTO f05_idempotency (actor_id, operation, idempotency_key, body_hash, run_id)
                    VALUES (%s, 'submit_run', %s, %s, %s)
                    """,
                    (run.actor_id, key, body_hash, run.run_id),
                )
            return run

    def run(self, run_id: str) -> Run:
        with open_postgres(self._url) as conn:
            return self._run_in(conn, run_id)

    def runs(self, limit: int = 25) -> tuple[Run, ...]:
        with open_postgres(self._url) as conn:
            rows = conn.execute(
                "SELECT payload FROM f05_runs ORDER BY created_at DESC, run_id DESC LIMIT %s",
                (limit,),
            ).fetchall()
            return tuple(Run.model_validate(row["payload"]) for row in rows)

    def claim(self, run_id: str) -> str | None:
        owner = uuid4().hex
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id, for_update=True)
            if run.status in {"completed", "failed"}:
                return None
            # Heartbeat dùng giờ của database để nhiều tiến trình so cùng một đồng hồ.
            claimed = conn.execute(
                """
                INSERT INTO f05_run_claims (run_id, owner) VALUES (%s, %s)
                ON CONFLICT (run_id) DO UPDATE
                SET owner = EXCLUDED.owner, claimed_at = statement_timestamp(), heartbeat_at = statement_timestamp()
                WHERE f05_run_claims.heartbeat_at < statement_timestamp() - %s
                RETURNING run_id
                """,
                (run_id, owner, CLAIM_STALE_AFTER),
            ).fetchone()
            if claimed is None:
                return None
            updated = run.model_copy(update={"status": "running", "started_at": run.started_at or self.clock()})
            conn.execute(
                "UPDATE f05_runs SET status = 'running', payload = %s WHERE run_id = %s",
                (_dump(updated), run_id),
            )
            return owner

    def heartbeat(self, run_id: str, owner: str) -> bool:
        with open_postgres(self._url) as conn:
            row = conn.execute(
                """
                UPDATE f05_run_claims SET heartbeat_at = statement_timestamp()
                WHERE run_id = %s AND owner = %s RETURNING run_id
                """,
                (run_id, owner),
            ).fetchone()
            return row is not None

    def release(self, run_id: str, owner: str | None = None) -> None:
        with open_postgres(self._url) as conn:
            if owner is None:
                conn.execute("DELETE FROM f05_run_claims WHERE run_id = %s", (run_id,))
            else:
                conn.execute("DELETE FROM f05_run_claims WHERE run_id = %s AND owner = %s", (run_id, owner))

    def _resumable_in(self, conn, run_id: str) -> bool:
        row = conn.execute(
            """
            SELECT r.status, r.resumable, EXISTS (
                SELECT 1 FROM f05_run_claims c
                WHERE c.run_id = r.run_id AND c.heartbeat_at >= statement_timestamp() - %s
            ) AS claim_is_live
            FROM f05_runs r WHERE r.run_id = %s
            """,
            (CLAIM_STALE_AFTER, run_id),
        ).fetchone()
        if row is None:
            raise NotFoundError
        if row["status"] == "completed":
            return False
        if row["status"] == "failed":
            return row["resumable"]
        return not row["claim_is_live"]

    def resumable(self, run_id: str) -> bool:
        with open_postgres(self._url) as conn:
            return self._resumable_in(conn, run_id)

    def reopen(self, run_id: str) -> Run:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id, for_update=True)
            if not self._resumable_in(conn, run_id):
                raise EvaluationConflictError("Run cannot be resumed")
            if run.status == "failed":
                run = run.model_copy(update={"status": "pending", "safe_error_code": None})
                conn.execute(
                    "UPDATE f05_runs SET status = 'pending', resumable = false, payload = %s WHERE run_id = %s",
                    (_dump(run), run_id),
                )
            return run

    def mark_dispatch(self, run_id: str, case_id: str, strategy: str, repetition: int) -> bool:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id)
            if run.status in {"completed", "failed"}:
                raise EvaluationConflictError("Run is terminal")
            row = conn.execute(
                """
                INSERT INTO f05_dispatches (run_id, case_id, strategy, repetition)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (run_id, case_id, strategy, repetition) DO NOTHING RETURNING 1
                """,
                (run_id, case_id, strategy, repetition),
            ).fetchone()
            return row is not None

    def save_result(self, result: CaseResult) -> CaseResult:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, result.run_id)
            row = conn.execute(
                """
                SELECT payload FROM f05_case_results
                WHERE run_id = %s AND case_id = %s AND strategy = %s AND repetition = %s
                """,
                (result.run_id, result.case_id, result.strategy, result.repetition),
            ).fetchone()
            if row is not None:
                existing = CaseResult.model_validate(row["payload"])
                if existing != result:
                    raise EvaluationConflictError("Result is immutable")
                return existing
            if run.status != "running":
                raise EvaluationConflictError("Results require a running job")
            conn.execute(
                """
                INSERT INTO f05_case_results (run_id, case_id, strategy, repetition, application_id, payload)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    result.run_id,
                    result.case_id,
                    result.strategy,
                    result.repetition,
                    result.application_id,
                    _dump(result),
                ),
            )
            return result

    def results(self, run_id: str) -> tuple[CaseResult, ...]:
        with open_postgres(self._url) as conn:
            self._run_in(conn, run_id)
            rows = conn.execute(
                """
                SELECT payload FROM f05_case_results
                WHERE run_id = %s
                ORDER BY case_id, strategy, repetition
                """,
                (run_id,),
            ).fetchall()
            return tuple(CaseResult.model_validate(row["payload"]) for row in rows)

    def before_complete(self, report: Report) -> None:
        """Fault-injection boundary before the atomic report/status commit."""

    def before_evidence_commit(self, evidence: GateEvidence) -> None:
        """Fault-injection boundary before report/evidence/status become visible."""

    def complete(self, run_id: str, report: Report, evidence: GateEvidence | None = None) -> Run:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id, for_update=True)
            if run.status == "completed":
                ev_row = conn.execute("SELECT payload FROM f05_gate_evidence WHERE run_id = %s", (run_id,)).fetchone()
                stored_ev = GateEvidence.model_validate(ev_row["payload"]) if ev_row else None
                if run.report != report or stored_ev != evidence:
                    raise EvaluationConflictError("Report is immutable")
                return run
            if run.status != "running" or report.run_id != run_id:
                raise EvaluationConflictError("Invalid completion")
            if (run.request.kind == "regression") != (evidence is not None):
                raise EvaluationConflictError("Regression completion requires evidence")
            if evidence is not None and (
                evidence.evaluation_run_id != run_id
                or evidence.report_id != report.report_id
                or report.evidence_id != evidence.evidence_id
                or report.regression != evidence.regression
                or report.completed_at != evidence.completed_at
                or report.valid_until != evidence.valid_until
                or report.eligible_for_production != evidence.eligible_for_production
            ):
                raise EvaluationConflictError("Evidence and report do not match")
            completed = run.model_copy(
                update={"status": "completed", "report": report, "completed_at": report.completed_at}
            )
            self.before_complete(report)
            conn.execute(
                """
                UPDATE f05_runs
                SET status = 'completed', report_id = %s, payload = %s
                WHERE run_id = %s
                """,
                (report.report_id, _dump(completed), run_id),
            )
            if evidence is not None:
                self.before_evidence_commit(evidence)
                conn.execute(
                    "INSERT INTO f05_gate_evidence (run_id, payload) VALUES (%s, %s)",
                    (run_id, _dump(evidence)),
                )
            return completed

    def evidence(self, run_id: str) -> GateEvidence | None:
        with open_postgres(self._url) as conn:
            self._run_in(conn, run_id)
            row = conn.execute("SELECT payload FROM f05_gate_evidence WHERE run_id = %s", (run_id,)).fetchone()
            return GateEvidence.model_validate(row["payload"]) if row else None

    def gate_record(self, run_id: str) -> tuple[Run, GateEvidence | None]:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id)
            row = conn.execute("SELECT payload FROM f05_gate_evidence WHERE run_id = %s", (run_id,)).fetchone()
            return run, (GateEvidence.model_validate(row["payload"]) if row else None)

    def revoke_evidence(self, run_id: str, now: datetime) -> GateEvidence:
        with open_postgres(self._url) as conn:
            self._run_in(conn, run_id)
            row = conn.execute(
                "SELECT payload FROM f05_gate_evidence WHERE run_id = %s FOR UPDATE",
                (run_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError
            evidence = GateEvidence.model_validate(row["payload"])
            if evidence.revoked_at is not None:
                return evidence
            data = evidence.model_dump(exclude_computed_fields=True)
            revoked = GateEvidence.model_validate({**data, "revoked_at": now})
            conn.execute(
                "UPDATE f05_gate_evidence SET payload = %s WHERE run_id = %s",
                (_dump(revoked), run_id),
            )
            conn.execute(
                "UPDATE f05_regression_records SET evidence = %s WHERE run_id = %s",
                (_dump(revoked), run_id),
            )
            return revoked

    def fail(self, run_id: str, *, resumable: bool = False) -> None:
        with open_postgres(self._url) as conn:
            run = self._run_in(conn, run_id, for_update=True)
            if run.status not in {"completed", "failed"}:
                failed = run.model_copy(update={"status": "failed", "safe_error_code": "INVALID_RESULTS"})
                conn.execute(
                    "UPDATE f05_runs SET status = 'failed', resumable = %s, payload = %s WHERE run_id = %s",
                    (resumable, _dump(failed), run_id),
                )

    # ---- report grants & projections ----

    def _report_record_in(
        self, conn, report_id: str, application_id: str | None = None, require_share: bool = False,
    ) -> tuple[Run, tuple[CaseResult, ...]]:
        if require_share:
            grant_row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s",
                (report_id, application_id),
            ).fetchone()
            grant = ReportGrant.model_validate(grant_row["payload"]) if grant_row else None
            if grant is None or grant.revoked_at is not None:
                raise NotFoundError
        run_row = conn.execute("SELECT payload FROM f05_runs WHERE report_id = %s", (report_id,)).fetchone()
        if run_row is None:
            raise NotFoundError
        run = Run.model_validate(run_row["payload"])
        if application_id is None:
            result_rows = conn.execute(
                "SELECT payload FROM f05_case_results WHERE run_id = %s ORDER BY case_id, strategy, repetition",
                (run.run_id,),
            ).fetchall()
        else:
            result_rows = conn.execute(
                """
                SELECT payload FROM f05_case_results
                WHERE run_id = %s AND application_id = %s
                ORDER BY case_id, strategy, repetition
                """,
                (run.run_id, application_id),
            ).fetchall()
        rows = tuple(CaseResult.model_validate(row["payload"]) for row in result_rows)
        if application_id is not None and not rows:
            raise NotFoundError
        return run, rows

    def report_record(
        self, report_id: str, application_id: str | None = None, require_share: bool = False,
    ) -> tuple[Run, tuple[CaseResult, ...]]:
        with open_postgres(self._url) as conn:
            return self._report_record_in(conn, report_id, application_id, require_share)

    def report_grant(self, report_id: str, application_id: str) -> ReportGrant | None:
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s",
                (report_id, application_id),
            ).fetchone()
            return ReportGrant.model_validate(row["payload"]) if row else None

    def share_report(self, report_id: str, application_id: str, actor_id: str, now: datetime) -> ReportGrant:
        with open_postgres(self._url) as conn:
            self._report_record_in(conn, report_id, application_id)
            row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s FOR UPDATE",
                (report_id, application_id),
            ).fetchone()
            current = ReportGrant.model_validate(row["payload"]) if row else None
            if current is not None and current.revoked_at is None:
                return current
            grant = ReportGrant(
                grant_id=f"grant_{uuid4().hex}",
                report_id=report_id,
                application_id=application_id,
                shared_by=actor_id,
                shared_at=now,
            )
            conn.execute(
                """
                INSERT INTO f05_report_grants (report_id, application_id, payload)
                VALUES (%s, %s, %s)
                ON CONFLICT (report_id, application_id) DO UPDATE SET payload = EXCLUDED.payload
                """,
                (report_id, application_id, _dump(grant)),
            )
            return grant

    def revoke_report(self, report_id: str, application_id: str, now: datetime) -> None:
        with open_postgres(self._url) as conn:
            self._report_record_in(conn, report_id, application_id)
            row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s FOR UPDATE",
                (report_id, application_id),
            ).fetchone()
            current = ReportGrant.model_validate(row["payload"]) if row else None
            if current is not None and current.revoked_at is None:
                revoked = current.model_copy(update={"revoked_at": now})
                conn.execute(
                    "UPDATE f05_report_grants SET payload = %s WHERE report_id = %s AND application_id = %s",
                    (_dump(revoked), report_id, application_id),
                )

    # ---- quality observations ----

    def existing_quality(self, key: tuple) -> QualityObservation | None:
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "SELECT payload FROM f05_quality_observations WHERE publication_key = %s",
                (_pub_key(key),),
            ).fetchone()
            if row is None:
                return None
            observation = QualityObservation.model_validate(row["payload"])
            grant_row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s",
                (observation.report_id, observation.application_id),
            ).fetchone()
            grant = ReportGrant.model_validate(grant_row["payload"]) if grant_row else None
            if grant is not None and grant.revoked_at is None and grant.grant_id == observation.grant_id:
                return observation
            return None

    def publish_quality(self, observation: QualityObservation) -> QualityObservation:
        with open_postgres(self._url) as conn:
            grant_row = conn.execute(
                "SELECT payload FROM f05_report_grants WHERE report_id = %s AND application_id = %s FOR UPDATE",
                (observation.report_id, observation.application_id),
            ).fetchone()
            if grant_row is None:
                raise NotFoundError
            grant = ReportGrant.model_validate(grant_row["payload"])
            run, _ = self._report_record_in(conn, observation.report_id, observation.application_id, require_share=True)
            if (
                run.request.kind != "benchmark"
                or run.dataset.kind != "development"
                or run.execution_mode != "live"
                or run.status != "completed"
                or run.run_id != observation.run_id
                or grant.grant_id != observation.grant_id
            ):
                raise EvaluationConflictError("Publication provenance is no longer valid")
            key = _pub_key(observation.publication_key)
            existing_row = conn.execute(
                "SELECT payload FROM f05_quality_observations WHERE publication_key = %s",
                (key,),
            ).fetchone()
            if existing_row is not None:
                return QualityObservation.model_validate(existing_row["payload"])
            conn.execute(
                """
                INSERT INTO f05_quality_observations (publication_key, report_id, application_id, grant_id, payload)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (key, observation.report_id, observation.application_id, observation.grant_id, _dump(observation)),
            )
            return observation

    def quality_records(self, app_ids: frozenset[str] | None) -> tuple[QualityObservation, ...]:
        with open_postgres(self._url) as conn:
            if app_ids is None:
                rows = conn.execute(
                    """
                    SELECT q.payload, g.payload AS grant_payload
                    FROM f05_quality_observations q
                    JOIN f05_report_grants g
                      ON g.report_id = q.report_id AND g.application_id = q.application_id
                    """
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT q.payload, g.payload AS grant_payload
                    FROM f05_quality_observations q
                    JOIN f05_report_grants g
                      ON g.report_id = q.report_id AND g.application_id = q.application_id
                    WHERE q.application_id = ANY(%s)
                    """,
                    (list(app_ids),),
                ).fetchall()
            valid: list[QualityObservation] = []
            for row in rows:
                observation = QualityObservation.model_validate(row["payload"])
                grant = ReportGrant.model_validate(row["grant_payload"])
                if grant.revoked_at is None and grant.grant_id == observation.grant_id:
                    valid.append(observation)
            return tuple(valid)
