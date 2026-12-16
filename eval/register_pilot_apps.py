"""Đăng ký hai app nghiên cứu cố định trên PostgreSQL development, không cấp key."""

import argparse

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.applications.audit import audit_event
from src.applications.service import new_application
from src.core.config import get_settings
from src.core.db import is_postgres, open_postgres
from src.models.f02 import User

PILOT_APPS = {
    "pilot_it_helpdesk": "Router benchmark · IT Helpdesk",
    "pilot_cskh": "Router benchmark · CSKH",
}


def register(url: str, admin_id: str) -> dict[str, str]:
    changes = {}
    with open_postgres(url) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = %s FOR SHARE", (admin_id,)).fetchone()
        if row is None or row["role"] != "platform_admin" or row["status"] != "active":
            raise ValueError("Cần ID của một Admin đang hoạt động")
        admin = User.model_validate(row)
        for app_id, name in PILOT_APPS.items():
            app = new_application(admin, name, "Dữ liệu tổng hợp cho benchmark định tuyến").model_dump()
            created = conn.execute("""
                INSERT INTO applications (id, owner_id, name, description, status, created_at)
                VALUES (%(id)s, %(owner_id)s, %(name)s, %(description)s, %(status)s, %(created_at)s)
                ON CONFLICT (id) DO NOTHING RETURNING id
            """, {**app, "id": app_id}).fetchone()
            if created is None:
                existing = conn.execute(
                    "SELECT owner_id, status FROM applications WHERE id = %s FOR SHARE", (app_id,),
                ).fetchone()
                if existing is None or existing["owner_id"] != admin.id or existing["status"] != "active":
                    raise ValueError(f"App {app_id} có owner hoặc trạng thái khác dự kiến")
                changes[app_id] = "đã có"
                continue
            conn.execute("""
                INSERT INTO application_members (application_id, user_id, can_read, can_manage, can_use_playground)
                VALUES (%s, %s, true, true, true)
            """, (app_id, admin.id))
            PostgresApplicationStore._insert_audit(conn, audit_event(
                admin, "application.create", "application", app_id, application_id=app_id,
                details={"source": "eval.register_pilot_apps"},
            ))
            changes[app_id] = "đã tạo"
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admin-id", required=True)
    args = parser.parse_args(argv)
    settings = get_settings()
    if settings.app_env != "development" or not is_postgres(settings.database_url):
        parser.error("Chỉ dùng với APP_ENV=development và PostgreSQL")
    try:
        changes = register(settings.database_url, args.admin_id)
    except ValueError as error:
        print(error)
        return 1
    for app_id, status in changes.items():
        print(f"{app_id} · {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
