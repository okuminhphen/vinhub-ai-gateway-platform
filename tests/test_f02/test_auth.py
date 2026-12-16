import time

from fastapi.testclient import TestClient

from src.applications.auth import create_token
from src.applications.deps import reset_store
from src.applications.service import AppStore, bootstrap_env_users
from src.core.config import Settings, get_settings
from src.main import app


def test_login_success_returns_bearer_token(client):
    r = client.post("/api/v1/auth/login", json={"email": "ENGINEER.A@example.test", "password": "engineer-a-pass"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] == 3600 and body["access_token"]


def test_login_wrong_password_and_unknown_email_same_401(client):
    bad_pw = client.post("/api/v1/auth/login", json={"email": "admin@example.test", "password": "nope"})
    bad_email = client.post("/api/v1/auth/login", json={"email": "x@example.test", "password": "nope"})
    assert bad_pw.status_code == bad_email.status_code == 401
    assert bad_pw.json()["error"]["code"] == "UNAUTHORIZED"
    assert bad_pw.json()["error"]["message"] == bad_email.json()["error"]["message"]
    assert "x-request-id" in bad_pw.headers


def test_me_returns_user_and_role(client, admin):
    r = client.get("/api/v1/auth/me", headers=admin)
    assert r.status_code == 200
    assert r.json()["role"] == "platform_admin" and "password" not in r.text


def test_me_without_or_with_bad_token_is_401(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def"}).status_code == 401


def test_expired_token_is_401(client, admin):
    me = client.get("/api/v1/auth/me", headers=admin).json()
    old = create_token(me["id"], get_settings().auth_secret, ttl_seconds=10, now=time.time() - 100)
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old}"})
    assert r.status_code == 401


def test_login_schema_error_does_not_echo_password(client):
    r = client.post("/api/v1/auth/login", json={"email": "a@b.c", "password": "secret-xyz", "extra": 1})
    assert r.status_code == 422 and r.json()["error"]["code"] == "SCHEMA_VALIDATION_ERROR"
    assert "secret-xyz" not in r.text


def test_env_accounts_work_in_production_and_coexist_with_store_users(monkeypatch):
    prod_settings = Settings(
        _env_file=None,
        app_env="production",
        auth_secret="prod-test-secret-with-at-least-32-chars",
        auth_admin_email="prod.admin@p135.local",
        auth_admin_password="prod-admin-secret",
        auth_engineer_email="prod.eng@p135.local",
        auth_engineer_password="prod-eng-secret",
    )
    assert "prod-admin-secret" not in repr(prod_settings)
    assert "prod-eng-secret" not in repr(prod_settings)

    monkeypatch.setattr("src.applications.deps.get_settings", lambda: prod_settings)
    monkeypatch.setattr("src.applications.api.get_settings", lambda: prod_settings)
    reset_store(None)
    try:
        test_client = TestClient(app)

        # Admin tu env dang nhap duoc o production
        r_admin = test_client.post(
            "/api/v1/auth/login",
            json={"email": "prod.admin@p135.local", "password": "prod-admin-secret"},
        )
        assert r_admin.status_code == 200
        me_admin = test_client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {r_admin.json()['access_token']}"}
        )
        assert me_admin.status_code == 200
        assert me_admin.json()["role"] == "platform_admin"

        # Engineer tu env dang nhap duoc o production va tao duoc app
        r_eng = test_client.post(
            "/api/v1/auth/login",
            json={"email": "prod.eng@p135.local", "password": "prod-eng-secret"},
        )
        assert r_eng.status_code == 200
        eng_headers = {"Authorization": f"Bearer {r_eng.json()['access_token']}"}
        me_eng = test_client.get("/api/v1/auth/me", headers=eng_headers)
        assert me_eng.status_code == 200
        assert me_eng.json()["role"] == "ai_engineer"

        # Seeded dev users khong tu dong co o production
        r_dev_seed = test_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.test", "password": "admin-pass-123"},
        )
        assert r_dev_seed.status_code == 401
    finally:
        reset_store(None)


def test_bootstrap_env_users_coexists_with_existing_users_and_skips_incomplete():
    store = AppStore()
    db_user = store.add_user("db.engineer@company.com", "db-pass-1", "ai_engineer")
    settings = Settings(
        _env_file=None,
        auth_admin_email="env.admin@p135.local",
        auth_admin_password="env-admin-pass",
        auth_engineer_email="incomplete@p135.local",
        auth_engineer_password=None,
    )

    bootstrap_env_users(store, settings)

    assert store.find_user_by_email("db.engineer@company.com").id == db_user.id
    assert store.find_user_by_email("env.admin@p135.local").role == "platform_admin"
    assert store.find_user_by_email("incomplete@p135.local") is None

    # Upsert khong tao trung email neu trung voi user san co
    settings_override = Settings(
        _env_file=None,
        auth_admin_email="env.admin@p135.local",
        auth_admin_password="new-admin-pass",
    )
    bootstrap_env_users(store, settings_override)
    matching = [u for u in store.users.values() if u.email == "env.admin@p135.local"]
    assert len(matching) == 1
