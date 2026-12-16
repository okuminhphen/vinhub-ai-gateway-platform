"""F02 — repository in-memory + kiểm tra quyền app + vòng đời Gateway key.

Bản đầu dùng bộ nhớ và dữ liệu seed. Giữ nguyên các phương thức công khai khi chuyển sang PostgreSQL.
Quy tắc: tài nguyên ngoài phạm vi người gọi luôn là NOT FOUND (trả None), không lộ sự tồn tại.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime
from typing import Literal, Protocol

from src.applications.auth import hash_gateway_key, hash_password, verify_password
from src.models.f02 import (
    ApiKey,
    Application,
    ApplicationMember,
    AuditEvent,
    CallerContext,
    Role,
    User,
    UserStatus,
    utcnow,
)

Permission = Literal["read", "manage", "playground"]
PERMISSION_FIELD = {"read": "can_read", "manage": "can_manage", "playground": "can_use_playground"}


class ApplicationNameConflictError(ValueError):
    pass


class ApplicationStore(Protocol):
    def upsert_user(self, email: str, password: str, role: Role) -> User: ...
    def get_user(self, user_id: str) -> User | None: ...
    def find_user_by_email(self, email: str) -> User | None: ...
    def set_user_status(self, user_id: str, status: UserStatus) -> User | None: ...
    def revoke_sessions(self, user_id: str) -> User | None: ...
    def get_app(self, app_id: str) -> Application | None: ...
    def get_app_for(self, user: User, app_id: str, permission: Permission) -> Application | None: ...
    def list_apps(self, user: User) -> list[Application]: ...
    def name_taken(self, name: str, owner_id: str, exclude_id: str | None = None) -> bool: ...
    def create_app(self, user: User, name: str, description: str | None) -> Application: ...
    def update_app(self, app: Application, **changes) -> Application: ...
    def get_key(self, key_id: str) -> ApiKey | None: ...
    def create_key(self, app: Application, name: str, expires_at: datetime | None = None) -> tuple[ApiKey, str]: ...
    def list_keys(self, app_id: str) -> list[ApiKey]: ...
    def revoke_key(self, key: ApiKey) -> ApiKey: ...
    def resolve_key(self, raw_key: str, *, include_disabled: bool = False) -> CallerContext | None: ...
    def record_audit(self, event: AuditEvent) -> None: ...
    def list_audit(self, limit: int, before: tuple[datetime, str] | None = None) -> list[AuditEvent]: ...


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def new_user(email: str, password: str, role: Role) -> User:
    return User(id=_new_id("usr"), email=email.strip().lower(), role=role, password_hash=hash_password(password))


def new_application(
    user: User, name: str, description: str | None, *, allow_external_egress: bool = False,
) -> Application:
    return Application(
        id=_new_id("app"), owner_id=user.id, name=name.strip(), description=description,
        allow_external_egress=allow_external_egress,
    )


def issue_key(app: Application, name: str, expires_at: datetime | None = None) -> tuple[ApiKey, str]:
    raw = "gw_" + secrets.token_urlsafe(32)
    return ApiKey(
        id=_new_id("key"), application_id=app.id, name=name.strip(), key_hash=hash_gateway_key(raw), prefix=raw[:7],
        expires_at=expires_at,
    ), raw


class AppStore:
    def __init__(self) -> None:
        self.users: dict[str, User] = {}
        self.apps: dict[str, Application] = {}
        self.members: dict[tuple[str, str], ApplicationMember] = {}
        self.keys: dict[str, ApiKey] = {}
        self.audit: list[AuditEvent] = []

    # ---- users ----
    def add_user(self, email: str, password: str, role: Role) -> User:
        user = new_user(email, password, role)
        self.users[user.id] = user
        return user

    def upsert_user(self, email: str, password: str, role: Role) -> User:
        """Tạo hoặc cập nhật user. Đổi mật khẩu thu hồi mọi phiên; giữ nguyên nếu không có gì đổi."""
        normalized = email.strip().lower()
        existing = self.find_user_by_email(normalized)
        if existing is None:
            return self.add_user(normalized, password, role)
        if verify_password(password, existing.password_hash):
            if existing.role == role:
                return existing
            updated = existing.model_copy(update={"role": role})
        else:
            updated = existing.model_copy(update={
                "role": role, "password_hash": hash_password(password), "token_version": existing.token_version + 1,
            })
        self.users[existing.id] = updated
        return updated

    def get_user(self, user_id: str) -> User | None:
        return self.users.get(user_id)

    def find_user_by_email(self, email: str) -> User | None:
        email = email.strip().lower()
        return next((u for u in self.users.values() if u.email == email), None)

    def set_user_status(self, user_id: str, status: UserStatus) -> User | None:
        """Đổi trạng thái tài khoản và thu hồi mọi phiên hiện có của user."""
        user = self.users.get(user_id)
        if user is None:
            return None
        updated = user.model_copy(update={"status": status, "token_version": user.token_version + 1})
        self.users[user_id] = updated
        return updated

    def revoke_sessions(self, user_id: str) -> User | None:
        """Tăng token_version: mọi access token đã cấp cho user hết hiệu lực."""
        user = self.users.get(user_id)
        if user is None:
            return None
        updated = user.model_copy(update={"token_version": user.token_version + 1})
        self.users[user_id] = updated
        return updated

    # ---- permissions ----
    def can(self, user: User, app_id: str, permission: Permission) -> bool:
        if user.role == "platform_admin":
            return app_id in self.apps
        member = self.members.get((app_id, user.id))
        return bool(member and getattr(member, PERMISSION_FIELD[permission]))

    def get_app(self, app_id: str) -> Application | None:
        return self.apps.get(app_id)

    def get_app_for(self, user: User, app_id: str, permission: Permission) -> Application | None:
        """None nếu app không tồn tại HOẶC user không có quyền (cả hai cùng trả 404)."""
        return self.apps.get(app_id) if self.can(user, app_id, permission) else None

    # ---- applications ----
    def list_apps(self, user: User) -> list[Application]:
        apps = [a for a in self.apps.values() if self.can(user, a.id, "read")]
        return sorted(apps, key=lambda a: a.created_at)

    def create_app(
        self, user: User, name: str, description: str | None, *, allow_external_egress: bool = False,
    ) -> Application:
        app = new_application(user, name, description, allow_external_egress=allow_external_egress)
        self.apps[app.id] = app
        # Người tạo nhận đủ quyền trong cùng một thao tác (giao dịch khi chuyển sang DB)
        self.members[(app.id, user.id)] = ApplicationMember(
            application_id=app.id, user_id=user.id, can_read=True, can_manage=True, can_use_playground=True
        )
        return app

    def name_taken(self, name: str, owner_id: str, exclude_id: str | None = None) -> bool:
        wanted = name.strip().lower()
        return any(
            a.owner_id == owner_id and a.id != exclude_id and a.name.lower() == wanted for a in self.apps.values()
        )

    def update_app(self, app: Application, **changes) -> Application:
        updated = app.model_copy(update={k: v for k, v in changes.items() if v is not None})
        self.apps[app.id] = updated
        return updated

    # ---- keys ----
    def create_key(self, app: Application, name: str, expires_at: datetime | None = None) -> tuple[ApiKey, str]:
        key, raw = issue_key(app, name, expires_at)
        self.keys[key.id] = key
        return key, raw  # raw chỉ được trả lại một lần ở lớp API

    def get_key(self, key_id: str) -> ApiKey | None:
        return self.keys.get(key_id)

    def list_keys(self, app_id: str) -> list[ApiKey]:
        return sorted((k for k in self.keys.values() if k.application_id == app_id), key=lambda k: k.created_at)

    def revoke_key(self, key: ApiKey) -> ApiKey:
        if key.revoked_at is None:
            key = key.model_copy(update={"revoked_at": utcnow()})
            self.keys[key.id] = key
        return key

    def resolve_key(self, raw_key: str, *, include_disabled: bool = False) -> CallerContext | None:
        """Gateway dùng hàm này: key hợp lệ + chưa thu hồi + chưa hết hạn + app active → ngữ cảnh app."""
        digest = hash_gateway_key(raw_key)
        key = next((k for k in self.keys.values() if hmac_eq(k.key_hash, digest)), None)
        if key is None or key.revoked_at is not None or key.expired():
            return None
        app = self.apps.get(key.application_id)
        if app is None or (not include_disabled and app.status != "active"):
            return None
        return CallerContext(application_id=app.id, key_id=key.id, source="gateway_key")

    # ---- audit ----
    def record_audit(self, event: AuditEvent) -> None:
        self.audit.append(event)

    def list_audit(self, limit: int, before: tuple[datetime, str] | None = None) -> list[AuditEvent]:
        """Mới nhất trước; `before` là (occurred_at, id) của mục cuối trang trước."""
        events = sorted(self.audit, key=lambda e: (e.occurred_at, e.id), reverse=True)
        if before is not None:
            events = [e for e in events if (e.occurred_at, e.id) < before]
        return events[:limit]


def hmac_eq(a: str, b: str) -> bool:
    return secrets.compare_digest(a, b)


def seed_store() -> AppStore:
    """Dữ liệu thử cho dev/test: 1 Admin, 2 Engineer, mỗi Engineer 1 app. Mật khẩu chỉ dùng cục bộ."""
    store = AppStore()
    store.add_user("admin@example.test", "admin-pass-123", "platform_admin")
    eng_a = store.add_user("engineer.a@example.test", "engineer-a-pass", "ai_engineer")
    eng_b = store.add_user("engineer.b@example.test", "engineer-b-pass", "ai_engineer")
    store.create_app(eng_a, "IT Helpdesk", "Internal IT support application")
    store.create_app(eng_b, "HR Assistant", "Internal HR assistant")
    return store


def bootstrap_env_users(store: AppStore, settings) -> AppStore:
    """Nạp tối đa 2 tài khoản (admin + engineer) từ biến môi trường nếu đủ email và password.

    Hoạt động ở cả local lẫn production mà không ghi đè các user khác trong store/DB.
    """
    candidates = (
        (settings.auth_admin_email, settings.auth_admin_password, "platform_admin"),
        (settings.auth_engineer_email, settings.auth_engineer_password, "ai_engineer"),
    )
    for email, password, role in candidates:
        if email and email.strip() and password:
            store.upsert_user(email, password, role)
    return store
