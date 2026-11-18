import time

from src.config import get_settings
from src.services.auth import create_token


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
