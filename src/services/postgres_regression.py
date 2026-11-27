"""PostgreSQL storage for approved F05 profiles and sanitized live evidence."""

from datetime import datetime, timedelta

from psycopg import Connection, sql
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from src.models.evaluation import CaseResult, GateBinding, GateEvidence, Run, RunRequest
from src.models.policy import PolicyVersion
from src.services.evaluation_gate import GateRunMetadata, RegressionApproval
from src.services.evaluation_repository import EvaluationConflictError, EvaluationValidationError
from src.services.observability_access import NotFoundError

_measurements = TypeAdapter(tuple[CaseResult, ...])


class PostgresRegressionStore:
    """Can share the F03 transaction so evidence stays stable while activating."""

    def __init__(self, conn: Connection[DictRow], *, lock_reads: bool = False) -> None:
        self.conn, self.lock_reads = conn, lock_reads

    def approve(self, approval: RegressionApproval) -> None:
        self.conn.execute("""
            INSERT INTO f05_regression_approvals (policy_version, approval)
            VALUES (%s, %s)
            ON CONFLICT (policy_version) DO UPDATE SET approval = EXCLUDED.approval,
                recorded_at = statement_timestamp()
        """, (approval.binding.policy_version, Jsonb({
            "request": approval.request.model_dump(mode="json"),
            "binding": approval.binding.model_dump(mode="json"),
            "f03_config_hash": approval.f03_config_hash,
        })))

    def approval_for(self, candidate: PolicyVersion) -> RegressionApproval | None:
        return self._approval(candidate.version)

    def configured(self) -> bool:
        return self.conn.execute("SELECT 1 FROM f05_regression_approvals LIMIT 1").fetchone() is not None

    def _approval(self, version: str) -> RegressionApproval | None:
        query = sql.SQL("SELECT approval FROM f05_regression_approvals WHERE policy_version = %s {}").format(
            sql.SQL("FOR SHARE" if self.lock_reads else ""),
        )
        row = self.conn.execute(query, (version,)).fetchone()
        if row is None:
            return None
        approval = row["approval"]
        return RegressionApproval(
            RunRequest.model_validate(approval["request"]), GateBinding.model_validate(approval["binding"]),
            approval["f03_config_hash"],
        )

    def save(self, run: Run, evidence: GateEvidence, measurements: tuple[CaseResult, ...]) -> None:
        metadata = GateRunMetadata.from_run(run)
        report = run.report
        approval = self._approval(metadata.binding.policy_version)
        if (
            not approval or not approval.permits(metadata) or not run.production_approved
            or run.status != "completed" or report is None or run.completed_at is None
            or report.evidence_id != evidence.evidence_id or report.report_id != evidence.report_id
            or evidence.evaluation_run_id != run.run_id or evidence.binding != metadata.binding
            or evidence.execution_mode != "live" or report.execution_mode != "live"
            or report.regression != evidence.regression
            or len(measurements) != run.expected_pairs * 2
            or len({row.key for row in measurements}) != len(measurements)
            or any(row.run_id != run.run_id for row in measurements)
        ):
            raise EvaluationValidationError("Completed live regression does not match the approved profile")
        sanitized = tuple(row.model_copy(update={"response": None}) for row in measurements)
        records = (
            metadata.model_dump(mode="json", exclude_computed_fields=True),
            evidence.model_dump(mode="json", exclude_computed_fields=True),
            _measurements.dump_python(sanitized, mode="json", exclude_computed_fields=True),
        )
        created = self.conn.execute("""
            INSERT INTO f05_regression_records
                (run_id, policy_version, metadata, evidence, measurements, retain_until)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO NOTHING RETURNING run_id
        """, (run.run_id, metadata.binding.policy_version, *(Jsonb(value) for value in records),
              run.completed_at + timedelta(days=90))).fetchone()
        if created is None and (self.gate_record(run.run_id) != (metadata, evidence)
                                or self.measurements(run.run_id) != sanitized):
            raise EvaluationConflictError("Regression run already has different evidence")

    def gate_record(self, run_id: str) -> tuple[GateRunMetadata, GateEvidence]:
        query = sql.SQL("""
            SELECT metadata, evidence FROM f05_regression_records
            WHERE run_id = %s AND retain_until > statement_timestamp() {}
        """).format(sql.SQL("FOR SHARE" if self.lock_reads else ""))
        row = self.conn.execute(query, (run_id,)).fetchone()
        if row is None:
            raise NotFoundError
        return GateRunMetadata.model_validate(row["metadata"]), GateEvidence.model_validate(row["evidence"])

    def measurements(self, run_id: str) -> tuple[CaseResult, ...]:
        row = self.conn.execute("""
            SELECT measurements FROM f05_regression_records
            WHERE run_id = %s AND retain_until > statement_timestamp()
        """, (run_id,)).fetchone()
        if row is None:
            raise NotFoundError
        return _measurements.validate_python(row["measurements"])

    def purge(self, now: datetime) -> int:
        return self.conn.execute("DELETE FROM f05_regression_records WHERE retain_until <= %s", (now,)).rowcount
