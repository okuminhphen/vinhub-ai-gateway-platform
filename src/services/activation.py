"""Kích hoạt / khôi phục policy production (F03-09, F03-10).

Toàn bộ chuỗi kiểm tra + đổi active + audit chạy trong một lock của store: hai
Admin xác nhận cùng lúc sẽ nối tiếp nhau và để lại chuỗi lịch sử nhất quán
(`previous_version` của lần sau = `version` của lần trước).

Admin có thể kích hoạt hoặc khôi phục trực tiếp. Nếu caller truyền mã lượt
hồi quy, `GateEvidenceProvider` kiểm tra bằng chứng cho lượt đó.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal, Protocol

from src.models.policy import (
    ActivateRequest,
    ActivationRecord,
    Actor,
    GateReport,
    PolicyAssignment,
    PolicySnapshot,
    PolicyStatus,
    PolicyVersion,
    SharedPolicyDeployment,
    SharedPolicyDeployRequest,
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


def policy_status(version: str, active: str | None, activated: bool, latest: dict | None, now: datetime) -> PolicyStatus:
    if version == active:
        return "active"
    if activated:
        return "superseded"
    if latest is None:
        return "draft"
    if latest["run_status"] in {"pending", "running"}:
        return "evaluating"
    if latest["gate_status"] != "pass":
        return "failed"
    if latest["revoked_at"] or latest["valid_until"] is None or latest["valid_until"] <= now:
        return "expired"
    return "passed"


class ActivationService:
    def __init__(
        self,
        store: PolicyStore,
        policies: PolicyService,
        gate: GateEvidenceProvider | None = None,
        *,
        criteria_approver: Callable[[str], str | None] | None = None,
    ):
        self.store = store
        self.criteria_approver = criteria_approver
        self.policies = policies
        self.gate = gate if gate is not None else UnconfiguredGateProvider()

    def activate(
        self, actor: Actor, policy_id: str, req: ActivateRequest, *, rollback: bool = False,
    ) -> ActivationRecord:
        require_admin(actor)
        with self.store.lock:
            meta = self.store.policies.get(policy_id)
            if meta is None or req.version not in meta.versions:
                raise not_found("phiên bản policy")
            target = self.store.versions[req.version]
            if target.snapshot.scope == "shared":
                raise conflict("SHARED_POLICY_REQUIRES_DEPLOY", "Chọn ứng dụng qua luồng áp dụng policy dùng chung.")

            if not req.confirm:
                raise conflict("CONFIRMATION_REQUIRED", "Cần Admin xác nhận để kích hoạt.")
            scope = target.snapshot.application_id
            previous = self.store.active_for(scope)
            if previous == target.version:
                raise conflict("ALREADY_ACTIVE", "Phiên bản này đang là policy active.")

            self._validate_target(target)

            prev_seq = self.store.versions[previous].seq if previous else None
            action = "rollback" if prev_seq is not None and target.seq < prev_seq else "activate"
            if rollback and action != "rollback":
                raise conflict("NOT_A_PREVIOUS_VERSION", "Chọn phiên bản cũ hơn policy active trong cùng phạm vi.")
            if req.evaluation_run_id is not None:
                report = self.check_release_evidence(target, req.evaluation_run_id)
                if self.criteria_approver and report.criteria_version and self.criteria_approver(report.criteria_version) == actor.id:
                    raise conflict("SECOND_APPROVER_REQUIRED", "Admin xác nhận phải khác người đã duyệt bộ tiêu chí.")
            return self._record_activation(actor, target, scope, previous, action, req.reason, req.evaluation_run_id)

    def deploy(
        self, actor: Actor, policy_id: str, req: SharedPolicyDeployRequest, readable_apps: frozenset[str],
    ) -> SharedPolicyDeployment:
        require_admin(actor)
        if not req.confirm:
            raise conflict("CONFIRMATION_REQUIRED", "Cần Admin xác nhận phiên bản policy.")
        if not readable_apps.issuperset(req.application_ids):
            raise not_found("ứng dụng")
        with self.store.lock:
            target = self.policies.get_version(actor, policy_id, req.version)
            if target.snapshot.scope != "shared":
                raise conflict("POLICY_NOT_SHARED", "Chọn một phiên bản policy dùng chung.")
            self._validate_target(target)

            published_at = target.published_at
            if published_at is None:
                published_at = self.store.now()
                self.store.versions[target.version] = target.model_copy(update={"published_at": published_at})
                self.store.record_audit(
                    actor, "policy.publish", "routing_policy_version", target.version, after={"reason": req.reason},
                )
            previously_used = {record.application_id for record in self.store.activations if record.version == target.version}
            assignments = []
            for app_id in req.application_ids:
                previous = self.store.active_for(app_id)
                if previous != target.version:
                    action = "rollback" if previous and app_id in previously_used else "activate"
                    self._record_activation(actor, target, app_id, previous, action, req.reason)
                    assignments.append(PolicyAssignment(application_id=app_id, action=action, previous_version=previous))
            return SharedPolicyDeployment(version=target.version, published_at=published_at, activations=assignments)

    def _validate_target(self, target: PolicyVersion) -> None:
        result = self.policies.check_snapshot(target.snapshot)
        if not result.valid:
            raise PolicyError(
                400, "VALIDATION_ERROR", "Policy không hợp lệ với catalog hiện tại.",
                {"issues": [issue.model_dump() for issue in result.issues]},
            )
        if not self.policies.matches_catalog(target.snapshot):
            raise conflict("CATALOG_CHANGED", "Catalog đã thay đổi. Hãy lưu và kiểm tra bản nháp mới.")

    def _record_activation(
        self, actor: Actor, target: PolicyVersion, scope: str | None, previous: str | None,
        action: Literal["activate", "rollback"], reason: str, evaluation_run_id: str | None = None,
    ) -> ActivationRecord:
        record = ActivationRecord(
            id=self.store.next_id("activation"), action=action, policy_id=target.policy_id,
            application_id=scope, version=target.version, previous_version=previous,
            actor_id=actor.id, evaluation_run_id=evaluation_run_id, created_at=self.store.now(), reason=reason,
        )
        self.store.set_active(scope, target.version)
        self.store.activations.append(record)
        details = {"active_version": target.version, "evaluation_run_id": evaluation_run_id, "reason": reason}
        if target.snapshot.scope == "shared":
            details["application_id"] = scope
        self.store.record_audit(
            actor, f"policy.{action}", "routing_policy_version", target.version,
            before={"active_version": previous},
            after=details,
        )
        return record.model_copy(deep=True)

    def check_release_evidence(self, target: PolicyVersion, run_id: str) -> GateReport:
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
        return report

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
