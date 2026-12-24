"""Exercise the default app startup and its persistent F02 dependencies."""

import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import httpx

from src.db import migrate, open_postgres
from src.services.auth import hash_gateway_key
from src.services.internal_auth import new_key_pair
from src.services.postgres_applications import PostgresApplicationStore


@contextmanager
def running_backend(url: str, auth_secret: str, *, app_factory: str | None = None):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    signing, public = new_key_pair("test")
    env = {**os.environ, "APP_ENV": "production", "DATABASE_URL": url, "AUTH_SECRET": auth_secret,
           "INTERNAL_AUTH_SIGNING_KEY": signing, "INTERNAL_AUTH_PUBLIC_KEYS": public}
    with subprocess.Popen(
        [sys.executable, "-m", "uvicorn", *(["--factory", app_factory] if app_factory else ["src.main:app"]),
         "--host", "127.0.0.1", "--port", str(port)],
        env=env,
    ) as server, httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=3) as client:
        try:
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    if client.get("/health").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise AssertionError("PostgreSQL backend did not become ready")
            yield client
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def login(client, email):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "synthetic-test-pass"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_f02_app_key_survives_backend_process_restarts(postgres_url):
    auth_secret = secrets.token_urlsafe(32)
    with running_backend(postgres_url, auth_secret) as client:
        # Fresh production-style storage is empty until an operator provisions users.
        assert client.post("/api/v1/auth/login", json={
            "email": "admin@example.test", "password": "admin-pass-123",
        }).status_code == 401
        store = PostgresApplicationStore(postgres_url)
        owner = store.add_user("engineer.a@example.test", "synthetic-test-pass", "ai_engineer")
        other = store.add_user("engineer.b@example.test", "synthetic-test-pass", "ai_engineer")
        store.add_user("admin@example.test", "synthetic-test-pass", "platform_admin")

        session = login(client, owner.email)
        other_session = login(client, other.email)
        admin = login(client, "admin@example.test")
        response = client.post("/api/v1/applications", headers=session, json={"name": "Persistent app"})
        assert response.status_code == 201
        app_id = response.json()["id"]
        app_path = f"/api/v1/applications/{app_id}"
        assert client.get(app_path, headers=other_session).status_code == 404
        assert client.get(app_path, headers=admin).status_code == 200
        assert client.post("/api/v1/applications", headers=session, json={"name": "persistent APP"}).status_code == 409

        response = client.post(f"{app_path}/keys", headers=session, json={"name": "Integration key"})
        assert response.status_code == 201
        key = response.json()
        gateway = {"Authorization": f"Bearer {key['key']}"}
        with open_postgres(postgres_url) as conn:
            row = conn.execute("SELECT * FROM api_keys WHERE id = %s", (key["id"],)).fetchone()
            assert row["application_id"] == app_id and row["key_hash"] == hash_gateway_key(key["key"])
            assert key["key"] not in row.values()

    with running_backend(postgres_url, auth_secret) as client:
        assert client.get(app_path, headers=session).status_code == 200
        assert client.get(app_path, headers=other_session).status_code == 404
        listed = client.get(f"{app_path}/keys", headers=session).json()
        assert listed[0]["id"] == key["id"] and listed[0]["revoked_at"] is None
        assert "key" not in listed[0] and "key_hash" not in listed[0]
        context = PostgresApplicationStore(postgres_url).resolve_key(key["key"])
        assert context is not None and context.application_id == app_id and context.key_id == key["id"]
        # Gateway accepts authentication, then returns NO_ROUTE until F01 is configured.
        assert client.get("/v1/models", headers=gateway).status_code == 503
        assert client.get("/v1/models", headers={"Authorization": "Bearer invalid-key"}).status_code == 401
        assert client.patch(app_path, headers=session, json={"status": "disabled"}).status_code == 200
        assert client.get("/v1/models", headers=gateway).status_code == 403
        assert client.patch(app_path, headers=session, json={"status": "active"}).status_code == 200

        key_path = f"/api/v1/keys/{key['id']}"
        assert client.delete(key_path, headers=other_session).status_code == 404
        assert client.delete(key_path, headers=session).status_code == 204
        revoked_at = client.get(f"{app_path}/keys", headers=session).json()[0]["revoked_at"]
        assert revoked_at

    with running_backend(postgres_url, auth_secret) as client:
        assert client.get("/v1/models", headers=gateway).status_code == 401
        assert client.delete(key_path, headers=session).status_code == 204
        assert client.get(f"{app_path}/keys", headers=session).json()[0]["revoked_at"] == revoked_at


def test_f02_session_revocation_and_account_status_persist(postgres_url):
    migrate(postgres_url)  # mỗi test có schema trống riêng; backend chưa khởi động để tự chạy migration
    store = PostgresApplicationStore(postgres_url)
    user = store.add_user("session.owner@example.test", "synthetic-test-pass", "ai_engineer")
    assert (user.status, user.token_version) == ("active", 0)

    assert store.upsert_user(user.email, "synthetic-test-pass", "ai_engineer").token_version == 0
    assert store.upsert_user(user.email, "a-new-synthetic-pass", "ai_engineer").token_version == 1
    assert store.upsert_user(user.email, "synthetic-test-pass", "ai_engineer").token_version == 2
    assert store.revoke_sessions(user.id).token_version == 3
    disabled = store.set_user_status(user.id, "disabled")
    assert (disabled.status, disabled.token_version) == ("disabled", 4)
    assert store.get_user(user.id).status == "disabled"
    assert store.set_user_status("usr_missing", "active") is None

    store.set_user_status(user.id, "active")
    with running_backend(postgres_url, secrets.token_urlsafe(32)) as client:
        session = login(client, user.email)
        assert client.get("/api/v1/auth/me", headers=session).status_code == 200
        assert client.post("/api/v1/auth/logout", headers=session).status_code == 204
        assert client.get("/api/v1/auth/me", headers=session).status_code == 401
        session = login(client, user.email)
        store.set_user_status(user.id, "disabled")
        assert client.get("/api/v1/auth/me", headers=session).status_code == 401
        assert client.post("/api/v1/auth/login", json={
            "email": user.email, "password": "synthetic-test-pass",
        }).status_code == 401


def test_f02_key_expiry_and_audit_persist(postgres_url):
    from datetime import UTC, datetime, timedelta

    from src.services.f02_audit import audit_event

    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    owner = store.add_user("expiry.owner@example.test", "synthetic-test-pass", "ai_engineer")
    app = store.create_app(owner, "Expiry app", None)
    soon = datetime.now(UTC) + timedelta(seconds=2)
    key, raw = store.create_key(app, "short", soon)
    forever, forever_raw = store.create_key(app, "forever")
    assert store.get_key(key.id).expires_at == soon and forever.expires_at is None
    assert store.resolve_key(raw) is not None
    with open_postgres(postgres_url) as conn:
        conn.execute("UPDATE api_keys SET expires_at = statement_timestamp() WHERE id = %s", (key.id,))
    assert store.resolve_key(raw) is None and store.resolve_key(forever_raw) is not None

    events = [audit_event(owner, "api_key.create", "api_key", key.id, application_id=app.id, details={"name": "short"}),
              audit_event(None, "user.disable", "user", owner.id)]
    # Ép hai sự kiện cùng thời điểm để kiểm thứ tự phụ và cursor PostgreSQL.
    occurred_at = events[0].occurred_at
    for event in events:
        store.record_audit(event.model_copy(update={"occurred_at": occurred_at}))
    first, second = sorted(events, key=lambda event: event.id, reverse=True)
    newest = store.list_audit(1)
    assert [event.id for event in newest] == [first.id]
    older = store.list_audit(10, (newest[0].occurred_at, newest[0].id))
    assert [event.id for event in older] == [second.id]
    disable = next(event for event in [*newest, *older] if event.action == "user.disable")
    assert disable.actor_id is None and disable.actor_label == "cli:manage_user"


def test_f02_reencrypt_rotates_every_credential_or_changes_nothing(postgres_url):
    from cryptography.fernet import Fernet, MultiFernet

    from src.manage_credentials import reencrypt

    old, new, unknown = (Fernet(Fernet.generate_key()) for _ in range(3))
    migrate(postgres_url)
    refs = [f"credential_{secrets.token_hex(16)}" for _ in range(2)]
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            INSERT INTO providers (id, name, base_url, secret_ref, kind, status)
            VALUES ('provider_rotation', 'Rotation fixture', 'https://provider.example.test/v1', %s, 'external', 'active')
        """, (refs[0],))
        for ref in refs:
            conn.execute(
                "INSERT INTO provider_credentials (ref, provider_id, ciphertext, created_at) VALUES (%s, %s, %s, now())",
                (ref, "provider_rotation", old.encrypt(b"synthetic")),
            )

    def stored():
        with open_postgres(postgres_url) as conn:
            return {row["ref"]: bytes(row["ciphertext"]) for row in conn.execute(
                "SELECT ref, ciphertext FROM provider_credentials WHERE ref = ANY(%s)", (refs,)).fetchall()}

    before = stored()
    assert reencrypt(postgres_url, MultiFernet([new]), write=True) == (0, 2)
    assert stored() == before  # key cũ thiếu: không đổi dòng nào
    assert reencrypt(postgres_url, MultiFernet([new, old]), write=True) == (2, 0)
    assert all(new.decrypt(value) == b"synthetic" for value in stored().values())
    assert reencrypt(postgres_url, MultiFernet([unknown]), write=False) == (0, 2)


def test_f02_password_change_revokes_sessions_and_audits(postgres_url):
    from src.services.auth import verify_password
    from src.services.f02_audit import audit_event

    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    user = store.add_user("rotation.admin@example.test", "synthetic-before-pass", "platform_admin")
    event = audit_event(None, "user.change_password", "user", user.id)

    assert store.change_password(user.id, "synthetic-after-pass", event)

    changed = store.get_user(user.id)
    assert changed.token_version == user.token_version + 1
    assert changed.role == user.role and changed.status == user.status
    assert verify_password("synthetic-after-pass", changed.password_hash)
    assert not verify_password("synthetic-before-pass", changed.password_hash)
    assert any(item.id == event.id and item.target_id == user.id for item in store.list_audit(10))
