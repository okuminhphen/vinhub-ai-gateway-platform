"""Kho dữ liệu trong bộ nhớ cho F03 + lỗi nghiệp vụ + audit.

Vì sao tồn tại: F01 cũng chạy mốc đầu bằng fixture trong bộ nhớ; giữ cùng cách
để test offline. Mọi service dùng chung một `PolicyStore` và một RLock, nên
thao tác kích hoạt (kiểm tra lại bằng chứng → đổi active → ghi audit) là một
đơn vị nguyên tử. Adapter PostgreSQL mở giao dịch trước khi gọi các service.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime

from src.models.guardrail import (
    GuardrailActivationRecord,
    GuardrailPolicyMeta,
    GuardrailPolicyVersion,
)
from src.models.policy import (
    ActivationRecord,
    Actor,
    AuditLog,
    Model,
    PolicyMeta,
    PolicyVersion,
    Provider,
)


class PolicyError(Exception):
    """Lỗi nghiệp vụ → `error.code` + HTTP status theo Contracts §2.1."""

    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def forbidden() -> PolicyError:
    return PolicyError(403, "FORBIDDEN", "Bạn không có quyền thực hiện thao tác này.")


def not_found(what: str) -> PolicyError:
    return PolicyError(404, "NOT_FOUND", f"Không tìm thấy {what}.")


def conflict(reason: str, message: str, **extra: object) -> PolicyError:
    return PolicyError(409, "CONFLICT", message, {"reason": reason, **extra})


def require_admin(actor: Actor) -> None:
    if actor.role != "platform_admin":
        raise forbidden()


class PolicyStore:
    def __init__(self, clock: Callable[[], datetime] | None = None):
        self.lock = threading.RLock()
        self.clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))
        self.providers: dict[str, Provider] = {}
        self.new_provider_credentials: dict[str, tuple[str, bytes]] = {}
        self.models: dict[str, Model] = {}
        self.policies: dict[str, PolicyMeta] = {}
        self.versions: dict[str, PolicyVersion] = {}
        self.active_version: str | None = None  # một policy active cho toàn hệ thống
        self.app_active_versions: dict[str, str] = {}
        self.activations: list[ActivationRecord] = []
        self.guardrail_policies: dict[str, GuardrailPolicyMeta] = {}
        self.guardrail_versions: dict[str, GuardrailPolicyVersion] = {}
        self.guardrail_active_versions: dict[tuple[str, str], str] = {}
        self.guardrail_activations: list[GuardrailActivationRecord] = []
        self.audit: list[AuditLog] = []
        self._counters: dict[str, int] = {}

    def guardrail_active_for(self, application_id: str, policy_id: str) -> str | None:
        return self.guardrail_active_versions.get((application_id, policy_id))

    def set_guardrail_active(self, application_id: str, policy_id: str, version: str | None) -> None:
        binding = (application_id, policy_id)
        if version is None:
            self.guardrail_active_versions.pop(binding, None)
        else:
            self.guardrail_active_versions[binding] = version

    def now(self) -> datetime:
        return self.clock()

    def next_number(self, prefix: str) -> int:
        with self.lock:
            self._counters[prefix] = self._counters.get(prefix, 0) + 1
            return self._counters[prefix]

    def next_id(self, prefix: str) -> str:
        return f"{prefix}_{self.next_number(prefix):03d}"

    def active_for(self, application_id: str | None) -> str | None:
        return self.active_version if application_id is None else self.app_active_versions.get(application_id)

    def set_active(self, application_id: str | None, version: str) -> None:
        if application_id is None:
            self.active_version = version
        else:
            self.app_active_versions[application_id] = version

    def audit_history(self, limit: int) -> list[AuditLog]:
        with self.lock:
            return [row.model_copy(deep=True) for row in self.audit[-limit:][::-1]]

    def record_audit(
        self,
        actor: Actor,
        action: str,
        entity_type: str,
        entity_id: str,
        before: dict | None = None,
        after: dict | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            id=self.next_id("audit"),
            actor_id=actor.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before=before,
            after=after,
            created_at=self.now(),
        )
        self.audit.append(entry)
        return entry
