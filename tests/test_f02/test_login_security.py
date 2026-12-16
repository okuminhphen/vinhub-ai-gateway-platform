"""F02 — chống dò mật khẩu, thu hồi phiên phía server và header của response auth."""

import pytest

from src.applications.deps import get_store
from src.core.config import get_settings
from tests.test_f02.conftest import login

ENGINEER = {"email": "engineer.a@example.test", "password": "engineer-a-pass"}
WRONG = {"email": "engineer.a@example.test", "password": "wrong-password"}


@pytest.fixture
def throttle(monkeypatch):
    """Bật lại bộ chặn đăng nhập với ngưỡng nhỏ cho test."""

    def apply(**limits):
        settings = get_settings()
        for name, value in limits.items():
            monkeypatch.setattr(settings, f"auth_{name}", value)

    return apply


def _post_login(client, body, ip="203.0.113.10"):
    return client.post("/api/v1/auth/login", json=body, headers={"X-Forwarded-For": ip})


def test_login_is_limited_per_ip_with_retry_after(client, throttle, monkeypatch):
    throttle(login_per_ip_per_minute=2)
    monkeypatch.setattr(get_settings(), "auth_trust_forwarded_for", True)
    assert _post_login(client, ENGINEER).status_code == 200
    assert _post_login(client, WRONG).status_code == 401
    limited = _post_login(client, ENGINEER)

    assert limited.status_code == 429
    assert limited.json()["error"] == {
        "code": "RATE_LIMIT_EXCEEDED", "message": "Too many login attempts; retry later", "details": None,
    }
    assert 1 <= int(limited.headers["Retry-After"]) <= 60
    assert _post_login(client, ENGINEER, ip="203.0.113.11").status_code == 200


def test_forwarded_for_is_ignored_unless_trusted(client, throttle):
    throttle(login_per_ip_per_minute=1)
    assert _post_login(client, ENGINEER, ip="203.0.113.20").status_code == 200
    assert _post_login(client, ENGINEER, ip="203.0.113.21").status_code == 429


def test_login_is_limited_per_email(client, throttle):
    throttle(login_per_email_per_minute=2)
    for _ in range(2):
        assert _post_login(client, WRONG).status_code == 401
    assert _post_login(client, ENGINEER).status_code == 429
    assert login(client, "engineer.b@example.test", "engineer-b-pass")


def test_consecutive_failures_lock_known_and_unknown_emails_the_same_way(client, throttle):
    throttle(lockout_failures=3, lockout_minutes=15)
    unknown = {"email": "nobody@example.test", "password": "whatever-pass"}
    replies = {}
    for name, body in (("known", WRONG), ("unknown", unknown)):
        statuses = [_post_login(client, body).status_code for _ in range(3)]
        locked = _post_login(client, ENGINEER if name == "known" else unknown)
        replies[name] = (statuses, locked.status_code, locked.json()["error"]["message"])
        assert 15 * 60 - 5 <= int(locked.headers["Retry-After"]) <= 15 * 60

    assert replies["known"] == replies["unknown"] == ([401, 401, 401], 429, "Too many login attempts; retry later")


def test_successful_login_resets_consecutive_failures(client, throttle):
    throttle(lockout_failures=3)
    for _ in range(2):
        assert _post_login(client, WRONG).status_code == 401
    assert _post_login(client, ENGINEER).status_code == 200
    for _ in range(2):
        assert _post_login(client, WRONG).status_code == 401
    assert _post_login(client, ENGINEER).status_code == 200


def test_wrong_password_unknown_email_and_disabled_account_share_one_error(client):
    store = get_store()
    user = store.find_user_by_email(ENGINEER["email"])
    replies = [
        _post_login(client, WRONG).json()["error"],
        _post_login(client, {"email": "nobody@example.test", "password": "x"}).json()["error"],
    ]
    store.set_user_status(user.id, "disabled")
    replies.append(_post_login(client, ENGINEER).json()["error"])
    assert all(reply == replies[0] and reply["code"] == "UNAUTHORIZED" for reply in replies)


def test_logout_revokes_the_token_on_the_server(client):
    headers = login(client, **ENGINEER)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 401
    assert client.get("/api/v1/auth/me", headers=login(client, **ENGINEER)).status_code == 200


def test_disabling_an_account_revokes_tokens_and_blocks_login_until_enabled(client):
    headers = login(client, **ENGINEER)
    store = get_store()
    user = store.find_user_by_email(ENGINEER["email"])

    store.set_user_status(user.id, "disabled")
    assert client.get("/api/v1/applications", headers=headers).status_code == 401
    assert _post_login(client, ENGINEER).status_code == 401

    store.set_user_status(user.id, "active")
    assert client.get("/api/v1/applications", headers=headers).status_code == 401
    assert client.get("/api/v1/applications", headers=login(client, **ENGINEER)).status_code == 200


def test_password_change_revokes_tokens_but_reapplying_the_same_password_does_not(client):
    headers = login(client, **ENGINEER)
    store = get_store()

    store.upsert_user(ENGINEER["email"], ENGINEER["password"], "ai_engineer")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    store.upsert_user(ENGINEER["email"], "a-brand-new-password", "ai_engineer")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    assert login(client, ENGINEER["email"], "a-brand-new-password")


def test_auth_responses_are_not_cached_and_every_response_is_nosniff(client):
    reply = _post_login(client, ENGINEER)
    assert reply.headers["cache-control"] == "no-store"
    assert reply.headers["x-content-type-options"] == "nosniff"
    health = client.get("/health")
    assert health.headers["x-content-type-options"] == "nosniff"
    assert "no-store" not in health.headers.get("cache-control", "")
