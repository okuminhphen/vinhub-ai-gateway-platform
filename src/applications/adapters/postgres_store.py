"""Persistent F02 storage. The HTTP and in-memory stores share domain models and key issuance."""

from datetime import datetime

from psycopg import sql
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from src.applications.auth import hash_gateway_key, hash_password, verify_password
from src.applications.service import (
    PERMISSION_FIELD,
    ApplicationNameConflictError,
    Permission,
    issue_key,
    new_application,
    new_user,
)
from src.core.db import open_postgres
from src.gateway.policy_cache import invalidate
from src.models.f02 import ApiKey, Application, AuditEvent, CallerContext, Role, User, UserStatus


class PostgresApplicationStore:
    def __init__(self, url: str):
        self._url = url
        self.policy_cache = None

    def authorize_chat(self, key):
        from src.core.errors import ApiError

        digest = hash_gateway_key(key)

        def lookup():
            with open_postgres(self._url) as conn:
                row = conn.execute('''
                    SELECT k.id, k.application_id, k.expires_at, a.status FROM api_keys k
                    JOIN applications a ON a.id=k.application_id
                    WHERE k.key_hash=%s AND k.revoked_at IS NULL
                    AND (k.expires_at IS NULL OR k.expires_at>statement_timestamp())
                ''', (digest,)).fetchone()
            if not row:
                return None, None
            if row["status"] != "active":
                raise ApiError(403)
            return CallerContext(application_id=row["application_id"], key_id=row["id"], source="gateway_key"), row["expires_at"]

        return self.policy_cache.authenticate(digest, lookup)

    def add_user(self, email: str, password: str, role: Role) -> User:
        user = new_user(email, password, role)
        with open_postgres(self._url) as conn:
            conn.execute("""
                INSERT INTO users (id, email, role, password_hash, created_at)
                VALUES (%(id)s, %(email)s, %(role)s, %(password_hash)s, %(created_at)s)
            """, user.model_dump())
        return user

    def upsert_user(self, email: str, password: str, role: Role) -> User:
        """Tạo hoặc cập nhật user. Đổi mật khẩu thu hồi mọi phiên; giữ nguyên nếu không có gì đổi."""
        user = new_user(email, password, role)
        with open_postgres(self._url) as conn:
            row = conn.execute("""
                INSERT INTO users (id, email, role, password_hash, created_at)
                VALUES (%(id)s, %(email)s, %(role)s, %(password_hash)s, %(created_at)s)
                ON CONFLICT (email) DO NOTHING
                RETURNING *
            """, user.model_dump()).fetchone()
            if row is not None:
                return User.model_validate(row)
            existing = User.model_validate(conn.execute(
                "SELECT * FROM users WHERE email = %s FOR UPDATE", (user.email,),
            ).fetchone())
            if verify_password(password, existing.password_hash):
                if existing.role == role:
                    return existing
                row = conn.execute(
                    "UPDATE users SET role = %s WHERE id = %s RETURNING *", (role, existing.id),
                ).fetchone()
            else:
                row = conn.execute("""
                    UPDATE users SET role = %s, password_hash = %s, token_version = token_version + 1
                    WHERE id = %s RETURNING *
                """, (role, hash_password(password), existing.id)).fetchone()
        return User.model_validate(row)

    def set_user_status(self, user_id: str, status: UserStatus) -> User | None:
        """Đổi trạng thái tài khoản và thu hồi mọi phiên hiện có của user."""
        with open_postgres(self._url) as conn:
            row = conn.execute("""
                UPDATE users SET status = %s, token_version = token_version + 1 WHERE id = %s RETURNING *
            """, (status, user_id)).fetchone()
        return User.model_validate(row) if row else None

    def change_password(self, user_id: str, password: str, event: AuditEvent) -> bool:
        password_hash = hash_password(password)
        with open_postgres(self._url) as conn:
            result = conn.execute(
                "UPDATE users SET password_hash = %s, token_version = token_version + 1 WHERE id = %s",
                (password_hash, user_id),
            )
            if result.rowcount == 0:
                return False
            self._insert_audit(conn, event)
        return True

    def revoke_sessions(self, user_id: str) -> User | None:
        """Tăng token_version: mọi access token đã cấp cho user hết hiệu lực."""
        with open_postgres(self._url) as conn:
            row = conn.execute(
                "UPDATE users SET token_version = token_version + 1 WHERE id = %s RETURNING *", (user_id,),
            ).fetchone()
        return User.model_validate(row) if row else None

    def get_user(self, user_id: str) -> User | None:
        with open_postgres(self._url) as conn:
            row = conn.execute("SELECT * FROM users WHERE id = %s", (user_id,)).fetchone()
        return User.model_validate(row) if row else None

    def find_user_by_email(self, email: str) -> User | None:
        with open_postgres(self._url) as conn:
            row = conn.execute("SELECT * FROM users WHERE email = %s", (email.strip().lower(),)).fetchone()
        return User.model_validate(row) if row else None

    def get_app(self, app_id: str) -> Application | None:
        with open_postgres(self._url) as conn:
            row = conn.execute("SELECT * FROM applications WHERE id = %s", (app_id,)).fetchone()
        return Application.model_validate(row) if row else None

    def get_app_for(self, user: User, app_id: str, permission: Permission) -> Application | None:
        if user.role == "platform_admin":
            return self.get_app(app_id)
        query = sql.SQL("""
            SELECT a.* FROM applications a
            JOIN application_members m ON m.application_id = a.id
            WHERE a.id = %s AND m.user_id = %s AND m.{}
        """).format(sql.Identifier(PERMISSION_FIELD[permission]))
        with open_postgres(self._url) as conn:
            row = conn.execute(query, (app_id, user.id)).fetchone()
        return Application.model_validate(row) if row else None

    def list_apps(self, user: User) -> list[Application]:
        with open_postgres(self._url) as conn:
            if user.role == "platform_admin":
                rows = conn.execute("SELECT * FROM applications ORDER BY created_at, id").fetchall()
            else:
                rows = conn.execute("""
                    SELECT a.* FROM applications a
                    JOIN application_members m ON m.application_id = a.id
                    WHERE m.user_id = %s AND m.can_read
                    ORDER BY a.created_at, a.id
                """, (user.id,)).fetchall()
        return [Application.model_validate(row) for row in rows]

    def name_taken(self, name: str, owner_id: str, exclude_id: str | None = None) -> bool:
        with open_postgres(self._url) as conn:
            return conn.execute("""
                SELECT id FROM applications
                WHERE owner_id = %s AND lower(name) = lower(%s) AND id IS DISTINCT FROM %s
            """, (owner_id, name.strip(), exclude_id)).fetchone() is not None

    def create_app(
        self, user: User, name: str, description: str | None, *, allow_external_egress: bool = False,
    ) -> Application:
        app = new_application(user, name, description, allow_external_egress=allow_external_egress)
        try:
            with open_postgres(self._url) as conn:
                conn.execute("""
                    INSERT INTO applications (id, owner_id, name, description, status, allow_external_egress, created_at)
                    VALUES (%(id)s, %(owner_id)s, %(name)s, %(description)s, %(status)s, %(allow_external_egress)s, %(created_at)s)
                """, app.model_dump())
                conn.execute("""
                    INSERT INTO application_members (application_id, user_id, can_read, can_manage, can_use_playground)
                    VALUES (%s, %s, true, true, true)
                """, (app.id, user.id))
        except UniqueViolation as error:
            if error.diag.constraint_name == "applications_owner_name_idx":
                raise ApplicationNameConflictError from None
            raise
        return app

    def update_app(self, app: Application, **changes) -> Application:
        try:
            with open_postgres(self._url) as conn:
                row = conn.execute("""
                    UPDATE applications
                    SET name = coalesce(%s, name),
                        description = coalesce(%s, description),
                        status = coalesce(%s, status),
                        allow_external_egress = coalesce(%s, allow_external_egress)
                    WHERE id = %s RETURNING *
                """, (
                    changes.get("name"),
                    changes.get("description"),
                    changes.get("status"),
                    changes.get("allow_external_egress"),
                    app.id,
                )).fetchone()
        except UniqueViolation as error:
            if error.diag.constraint_name == "applications_owner_name_idx":
                raise ApplicationNameConflictError from None
            raise
        invalidate(self._url)
        return Application.model_validate(row)

    def get_key(self, key_id: str) -> ApiKey | None:
        with open_postgres(self._url) as conn:
            row = conn.execute("SELECT * FROM api_keys WHERE id = %s", (key_id,)).fetchone()
        return ApiKey.model_validate(row) if row else None

    def create_key(self, app: Application, name: str, expires_at: datetime | None = None) -> tuple[ApiKey, str]:
        key, raw = issue_key(app, name, expires_at)
        with open_postgres(self._url) as conn:
            conn.execute("""
                INSERT INTO api_keys (id, application_id, name, key_hash, prefix, created_at, expires_at)
                VALUES (%(id)s, %(application_id)s, %(name)s, %(key_hash)s, %(prefix)s, %(created_at)s, %(expires_at)s)
            """, key.model_dump())
        return key, raw

    def list_keys(self, app_id: str) -> list[ApiKey]:
        with open_postgres(self._url) as conn:
            rows = conn.execute(
                "SELECT * FROM api_keys WHERE application_id = %s ORDER BY created_at, id", (app_id,)
            ).fetchall()
        return [ApiKey.model_validate(row) for row in rows]

    def revoke_key(self, key: ApiKey) -> ApiKey:
        with open_postgres(self._url) as conn:
            row = conn.execute("""
                UPDATE api_keys SET revoked_at = coalesce(revoked_at, greatest(statement_timestamp(), created_at))
                WHERE id = %s RETURNING *
            """, (key.id,)).fetchone()
        invalidate(self._url)
        return ApiKey.model_validate(row)

    def resolve_key(self, raw_key: str, *, include_disabled: bool = False) -> CallerContext | None:
        with open_postgres(self._url) as conn:
            row = conn.execute("""
                SELECT k.id, k.application_id FROM api_keys k
                JOIN applications a ON a.id = k.application_id
                WHERE k.key_hash = %s AND k.revoked_at IS NULL AND (%s OR a.status = 'active')
                  AND (k.expires_at IS NULL OR k.expires_at > statement_timestamp())
            """, (hash_gateway_key(raw_key), include_disabled)).fetchone()
        if row is None:
            return None
        return CallerContext(application_id=row["application_id"], key_id=row["id"], source="gateway_key")

    def record_audit(self, event: AuditEvent) -> None:
        with open_postgres(self._url) as conn:
            self._insert_audit(conn, event)

    @staticmethod
    def _insert_audit(conn, event: AuditEvent) -> None:
        conn.execute("""
            INSERT INTO f02_audit_events
                (id, occurred_at, actor_id, actor_label, action, target_type, target_id, application_id, details)
            VALUES (%(id)s, %(occurred_at)s, %(actor_id)s, %(actor_label)s, %(action)s, %(target_type)s,
                    %(target_id)s, %(application_id)s, %(details)s)
        """, {**event.model_dump(), "details": Jsonb(event.details)})

    def list_audit(self, limit: int, before: tuple[datetime, str] | None = None) -> list[AuditEvent]:
        with open_postgres(self._url) as conn:
            if before is None:
                rows = conn.execute(
                    "SELECT * FROM f02_audit_events ORDER BY occurred_at DESC, id DESC LIMIT %s", (limit,),
                ).fetchall()
            else:
                rows = conn.execute("""
                    SELECT * FROM f02_audit_events WHERE (occurred_at, id) < (%s, %s)
                    ORDER BY occurred_at DESC, id DESC LIMIT %s
                """, (*before, limit)).fetchall()
        return [AuditEvent.model_validate(row) for row in rows]
