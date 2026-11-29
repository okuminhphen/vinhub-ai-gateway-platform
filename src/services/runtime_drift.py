"""F03 — đối chiếu cấu hình runtime đang chạy với bằng chứng hồi quy của policy active.

Đổi `.env`, prompt classifier hoặc quy tắc an toàn rồi khởi động lại làm cấu hình
mới chạy ngay, trong khi policy active được duyệt bằng cấu hình cũ. Module này
chỉ đọc và báo cáo: không đổi policy, không chặn request. Kích hoạt và khôi phục
vẫn do `GateResolver` từ chối bằng chứng lệch fingerprint.
"""

from __future__ import annotations

import json
import logging
from typing import Literal

from pydantic import BaseModel

from src.services.evaluation_gate import GateRecordSource
from src.services.observability_access import NotFoundError
from src.services.policy_store import PolicyStore
from src.services.postgres_policy_store import policy_transaction
from src.services.postgres_regression import PostgresRegressionStore

logger = logging.getLogger(__name__)

DriftStatus = Literal["match", "drift", "unverified"]
DriftReason = Literal[
    "FINGERPRINT_MISMATCH", "RUNTIME_UNAVAILABLE", "EVIDENCE_UNAVAILABLE", "FINGERPRINT_NOT_RECORDED",
]


class RuntimeCheck(BaseModel):
    """Kết quả đối chiếu một policy active; application_id=None là scope toàn hệ thống."""

    application_id: str | None
    version: str
    evaluation_run_id: str | None
    status: DriftStatus
    reason: DriftReason | None = None


def _recorded_fingerprint(records: GateRecordSource, run_id: str) -> tuple[str | None, DriftReason | None]:
    try:
        run, _evidence = records.gate_record(run_id)
        if run.report is None:
            return None, "FINGERPRINT_NOT_RECORDED"
        recorded = json.loads(run.report.candidate.effective_config).get("f01_runtime_hash")
    except (NotFoundError, ValueError):  # không còn bản ghi hoặc bản ghi không đọc được
        return None, "EVIDENCE_UNAVAILABLE"
    if not isinstance(recorded, str):
        return None, "FINGERPRINT_NOT_RECORDED"
    return recorded, None


def check_scope(
    store: PolicyStore, application_id: str | None, records: GateRecordSource | None, fingerprint: str | None,
) -> RuntimeCheck | None:
    """Đối chiếu policy active của đúng một scope; None khi scope chưa có policy active."""
    version = store.active_for(application_id)
    if version is None:
        return None
    run_id = next(
        (record.evaluation_run_id for record in reversed(store.activations)
         if record.version == version and record.application_id == application_id),
        None,
    )

    def result(status: DriftStatus, reason: DriftReason | None = None) -> RuntimeCheck:
        return RuntimeCheck(
            application_id=application_id, version=version, evaluation_run_id=run_id, status=status, reason=reason,
        )

    if fingerprint is None:
        return result("unverified", "RUNTIME_UNAVAILABLE")
    if records is None or run_id is None:
        return result("unverified", "EVIDENCE_UNAVAILABLE")
    recorded, reason = _recorded_fingerprint(records, run_id)
    if recorded is None:
        return result("unverified", reason)
    if recorded != fingerprint:
        return result("drift", "FINGERPRINT_MISMATCH")
    return result("match")


def check_active_policies(
    store: PolicyStore, records: GateRecordSource | None, fingerprint: str | None,
) -> list[RuntimeCheck]:
    scopes: list[str | None] = sorted(store.app_active_versions)
    if store.active_version:
        scopes.append(None)
    checks = (check_scope(store, scope, records, fingerprint) for scope in scopes)
    return [check for check in checks if check is not None]


def log_runtime_checks(checks: list[RuntimeCheck]) -> None:
    for check in checks:
        if check.status == "match":
            continue
        level = logging.WARNING if check.status == "drift" else logging.INFO
        logger.log(
            level, "f03 runtime_%s scope=%s policy=%s run=%s reason=%s",
            check.status, check.application_id or "global", check.version, check.evaluation_run_id, check.reason,
        )


def report_startup_drift(database_url: str, fingerprint: str) -> list[RuntimeCheck]:
    """Ghi log lúc khởi động. Lỗi đọc dữ liệu không được chặn backend khởi động."""
    try:
        with policy_transaction(database_url) as store:
            checks = check_active_policies(store, PostgresRegressionStore(store.conn), fingerprint)
    except Exception as error:  # noqa: BLE001 — kiểm tra phụ trợ, chỉ ghi loại lỗi
        logger.warning("f03 runtime_check_failed type=%s", type(error).__name__)
        return []
    log_runtime_checks(checks)
    return checks
