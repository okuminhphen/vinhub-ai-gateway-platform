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
from src.services.postgres_applications import PostgresApplicationStore


@contextmanager
def running_backend(url: str, auth_secret: str, *, app_factory: str | None = None):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {**os.environ, "APP_ENV": "production", "DATABASE_URL": url, "AUTH_SECRET": auth_secret}
    with subprocess.Popen(
        [sys.executable, "-m", "uvicorn", *(["--factory", app_factory] if app_factory else ["src.main:app"]),
         "--host", "127.0.0.1", "--port", str(port)],
        env=env,
    ) as server, httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=3) as client:
        try:
            deadline = time.monotonic() + 20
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
