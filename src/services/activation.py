"""Kích hoạt / khôi phục policy production (F03-09, F03-10).

Toàn bộ chuỗi kiểm tra + đổi active + audit chạy trong một lock của store: hai
Admin xác nhận cùng lúc sẽ nối tiếp nhau và để lại chuỗi lịch sử nhất quán
(`previous_version` của lần sau = `version` của lần trước).

Bằng chứng hồi quy lấy qua `GateEvidenceProvider`. Mặc định chưa có F05 thật
nên provider rỗng → mọi kích hoạt bị từ chối `EVIDENCE_MISSING` (an toàn).
"""

from __future__ import annotations

from typing import Protocol

from src.models.policy import (
    ActivateRequest,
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
    def get_report(self, evaluation_run_id: str) -> GateReport | None: ...


class UnconfiguredGateProvider:
    def get_report(self, evaluation_run_id: str) -> None:
        return None


class FixtureGateProvider:
    """Báo cáo giả lập cho dev/test; điều kiện phát hành dùng kết quả F05 thật."""

    def __init__(self, reports: list[GateReport] | None = None):
        self._reports = {r.evaluation_run_id: r for r in reports or []}

    def add(self, report: GateReport) -> None:
        self._reports[report.evaluation_run_id] = report

    def get_report(self, evaluation_run_id: str) -> GateReport | None:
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

    def activate(self, actor: Actor, policy_id: str, req: ActivateRequest) -> ActivationRecord:
        require_admin(actor)
        with self.store.lock:
            meta = self.store.policies.get(policy_id)
            if meta is None or req.version not in meta.versions:
                raise not_found("phiên bản policy")
            target = self.store.versions[req.version]

            if not req.confirm:
                raise conflict("CONFIRMATION_REQUIRED", "Cần Admin xác nhận để kích hoạt.")
            if self.store.active_version == target.version:
                raise conflict("ALREADY_ACTIVE", "Phiên bản này đang là policy active.")

            result = self.policies.check_snapshot(target.snapshot)
            if not result.valid:
                raise PolicyError(
                    400,
                    "VALIDATION_ERROR",
                    "Policy không hợp lệ với catalog hiện tại.",
                    {"issues": [i.model_dump() for i in result.issues]},
                )

            self._check_evidence(target.snapshot, req.evaluation_run_id)

            previous = self.store.active_version
            prev_seq = self.store.versions[previous].seq if previous else None
            action = "rollback" if prev_seq is not None and target.seq < prev_seq else "activate"
            record = ActivationRecord(
                id=self.store.next_id("activation"),
                action=action,
                policy_id=policy_id,
                version=target.version,
                previous_version=previous,
                actor_id=actor.id,
                evaluation_run_id=req.evaluation_run_id,
                created_at=self.store.now(),
            )
            self.store.active_version = target.version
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

    def _check_evidence(self, snapshot: PolicySnapshot, run_id: str) -> None:
        def fail(reason: str, message: str) -> PolicyError:
            return conflict(reason, message, evaluation_run_id=run_id)

        report = self.gate.get_report(run_id)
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

    # ── điểm đọc cho F01 / F05 ──
    def get_active_snapshot(self) -> PolicySnapshot | None:
        """Snapshot ổn định cho F01; request giữ bản này suốt lượt xử lý."""
        with self.store.lock:
            version = self.store.active_version
            return self.store.versions[version].snapshot.model_copy(deep=True) if version else None

    def get_candidate_snapshot(self, version: str) -> PolicySnapshot:
        """Snapshot ứng viên cho F05 chạy hồi quy (không cần là active)."""
        with self.store.lock:
            record: PolicyVersion | None = self.store.versions.get(version)
            if record is None:
                raise not_found("phiên bản policy")
            return record.snapshot.model_copy(deep=True)

    def history(self, actor: Actor) -> list[ActivationRecord]:
        require_admin(actor)
        with self.store.lock:
            return [r.model_copy(deep=True) for r in self.store.activations]
