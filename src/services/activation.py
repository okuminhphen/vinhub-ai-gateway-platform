"""Kích hoạt / khôi phục policy production (F03-09, F03-10).

Toàn bộ chuỗi kiểm tra + đổi active + audit chạy trong một lock của store: hai
Admin xác nhận cùng lúc sẽ nối tiếp nhau và để lại chuỗi lịch sử nhất quán
(`previous_version` của lần sau = `version` của lần trước).

Bằng chứng hồi quy lấy qua `GateEvidenceProvider`. Mặc định chưa có F05 thật
nên provider rỗng → mọi kích hoạt bị từ chối `EVIDENCE_MISSING` (an toàn).
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from src.models.policy import (
    ActivateRequest,
    ActivationReadiness,
    ActivationRecord,
    Actor,
    GateReport,
    PolicySnapshot,
    PolicyVersion,
)
from src.services.policy import PolicyService
from src.services.policy_store import (
    PolicyError,
    PolicyStore,
    conflict,
    not_found,
    require_admin,
)


class GateEvidenceProvider(Protocol):
    """Server-owned source. Production must verify the full F05 binding and revocation."""

    def get_report(self, evaluation_run_id: str, *, candidate: PolicyVersion, now: datetime) -> GateReport | None: ...


class UnconfiguredGateProvider:
    def get_report(self, evaluation_run_id: str, *, candidate: PolicyVersion, now: datetime) -> None:
        return None


class FixtureGateProvider:
    """Báo cáo giả lập cho dev/test; điều kiện phát hành dùng kết quả F05 thật."""

    def __init__(self, reports: list[GateReport] | None = None):
        self._reports = {r.evaluation_run_id: r for r in reports or []}

    def add(self, report: GateReport) -> None:
        self._reports[report.evaluation_run_id] = report

    def get_report(self, evaluation_run_id: str, *, candidate: PolicyVersion, now: datetime) -> GateReport | None:
        report = self._reports.get(evaluation_run_id)
        return report.model_copy(deep=True) if report else None


class ActivationService:
    def __init__(
        self,
        store: PolicyStore,
        policies: PolicyService,
        gate: GateEvidenceProvider | None = None,
    ):
        self.store = store
        self.policies = policies
        self.gate = gate if gate is not None else UnconfiguredGateProvider()

    def readiness(
        self, actor: Actor, policy_id: str, version: str, run_id: str | None,
    ) -> ActivationReadiness:
        require_admin(actor)
        with self.store.lock:
            target = self._target(policy_id, version)
            try:
                self._check_candidate(target)
                if run_id is None:
                    raise conflict("REGRESSION_REQUIRED", "Chạy hồi quy hoặc nhập mã lượt chạy của phiên bản này.")
                if isinstance(self.gate, UnconfiguredGateProvider):
                    raise conflict("GATE_UNAVAILABLE", "Chưa cấu hình nguồn bằng chứng hồi quy production.")
                valid_until = self._check_evidence(target, run_id)
            except PolicyError as error:
                if error.status not in {400, 409}:
                    raise
                details = error.details or {}
                return ActivationReadiness(
                    ready=False, reason=details.get("reason", error.code),
                    message=error.message, issues=details.get("issues", []),
                )
            return ActivationReadiness(
                ready=True, message="Đủ điều kiện kích hoạt. Xác nhận để áp dụng phiên bản.",
                valid_until=valid_until,
            )

    def _target(self, policy_id: str, version: str) -> PolicyVersion:
        meta = self.store.policies.get(policy_id)
        if meta is None or version not in meta.versions:
            raise not_found("phiên bản policy")
        return self.store.versions[version]

    def _check_candidate(self, target: PolicyVersion) -> str | None:
        previous = self.store.active_for(target.snapshot.application_id)
        if previous == target.version:
            raise conflict("ALREADY_ACTIVE", "Phiên bản này đang là policy active.")
        result = self.policies.check_snapshot(target.snapshot)
        if not result.valid:
            raise PolicyError(
                400,
                "VALIDATION_ERROR",
                "Policy không hợp lệ với catalog hiện tại.",
                {"issues": [i.model_dump() for i in result.issues]},
            )
        if not self.policies.matches_catalog(target.snapshot):
            raise conflict("CATALOG_CHANGED", "Catalog đã thay đổi. Hãy lưu draft mới và chạy lại regression.")
        return previous

    def activate(
        self, actor: Actor, policy_id: str, req: ActivateRequest, *, rollback: bool = False,
    ) -> ActivationRecord:
        require_admin(actor)
        with self.store.lock:
            target = self._target(policy_id, req.version)
            if not req.confirm:
                raise conflict("CONFIRMATION_REQUIRED", "Cần Admin xác nhận để kích hoạt.")
            scope = target.snapshot.application_id
            previous = self._check_candidate(target)

            prev_seq = self.store.versions[previous].seq if previous else None
            action = "rollback" if prev_seq is not None and target.seq < prev_seq else "activate"
            if rollback and action != "rollback":
                raise conflict("NOT_A_PREVIOUS_VERSION", "Chọn phiên bản cũ hơn policy active trong cùng phạm vi.")
            self._check_evidence(target, req.evaluation_run_id)
            record = ActivationRecord(
                id=self.store.next_id("activation"),
                action=action,
                policy_id=policy_id,
                application_id=scope,
                version=target.version,
                previous_version=previous,
                actor_id=actor.id,
                evaluation_run_id=req.evaluation_run_id,
                created_at=self.store.now(),
            )
            self.store.set_active(scope, target.version)
            self.store.activations.append(record)
            self.store.record_audit(
                actor, f"policy.{action}", "routing_policy_version", target.version,
                before={"active_version": previous},
                after={
                    "active_version": target.version,
                    "evaluation_run_id": req.evaluation_run_id,
                },
            )
            return record.model_copy(deep=True)

    def _check_evidence(self, target: PolicyVersion, run_id: str) -> datetime:
        def fail(reason: str, message: str) -> PolicyError:
            return conflict(reason, message, evaluation_run_id=run_id)

        snapshot = target.snapshot
        report = self.gate.get_report(run_id, candidate=target, now=self.store.now())
        if report is None or report.evaluation_run_id != run_id:
            raise fail("EVIDENCE_MISSING", "Chưa có báo cáo hồi quy cho lần chạy này.")
        if report.policy_version != snapshot.version or report.config_hash != snapshot.config_hash:
            raise fail("EVIDENCE_VERSION_MISMATCH", "Báo cáo thuộc phiên bản/cấu hình khác.")
        if report.run_status != "completed":
            raise fail("EVIDENCE_RUN_INCOMPLETE", "Lần chạy hồi quy chưa hoàn tất.")
        if report.kind != "regression":
            raise fail("EVIDENCE_NOT_REGRESSION", "Chỉ báo cáo regression mới cấp bằng chứng.")
        if not report.held_out or not report.dataset_version:
            raise fail("EVIDENCE_NOT_HELD_OUT", "Bằng chứng phải dùng tập held-out có phiên bản.")
        if not report.criteria_version:
            raise fail("EVIDENCE_CRITERIA_MISSING", "Thiếu phiên bản bộ tiêu chí.")
        if report.valid_until is None or report.valid_until <= self.store.now():
            raise fail("EVIDENCE_EXPIRED", "Bằng chứng đã hết hiệu lực.")
        if report.status == "fail":
            raise fail("EVIDENCE_FAILED", "Hồi quy không đạt (FAIL).")
        if report.status != "pass":
            raise fail("EVIDENCE_INSUFFICIENT", "Hồi quy thiếu dữ liệu (insufficient_data).")
        return report.valid_until

    # ── điểm đọc cho F01 / F05 ──
    def get_active_snapshot(self, application_id: str | None = None) -> PolicySnapshot | None:
        """Snapshot ổn định cho F01; request giữ bản này suốt lượt xử lý."""
        record = self.get_active_version(application_id)
        return record.snapshot if record else None

    def get_active_version(self, application_id: str | None = None) -> PolicyVersion | None:
        with self.store.lock:
            version = self.store.active_for(application_id) or self.store.active_for(None)
            return self.store.versions[version].model_copy(deep=True) if version else None

    def get_candidate_snapshot(self, version: str, *, policy_id: str | None = None) -> PolicySnapshot:
        """Snapshot ứng viên cho F05 chạy hồi quy (không cần là active)."""
        with self.store.lock:
            record: PolicyVersion | None = self.store.versions.get(version)
            if record is None or (policy_id is not None and record.policy_id != policy_id):
                raise not_found("phiên bản policy")
            return record.snapshot.model_copy(deep=True)

    def history(self, actor: Actor) -> list[ActivationRecord]:
        require_admin(actor)
        with self.store.lock:
            return [r.model_copy(deep=True) for r in self.store.activations]
