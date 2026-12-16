"""Gateway API với bộ đếm rate limit chọn theo REDIS_URL, qua lifespan thật."""

import asyncio
import os
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis import Redis as SyncRedis

from src.core.config import get_settings
from src.gateway.rate_limit import (
    RedisSlidingWindowRateLimiter,
    SlidingWindowRateLimiter,
    create_rate_limiter,
)
from src.main import app
from tests.fixtures.g1_integration_preview import configure_demo

REDIS_URL = os.environ.get("P135_TEST_REDIS_URL")
UNREACHABLE = "redis://127.0.0.1:1/0"
BODY = {"model": "auto", "messages": [{"role": "user", "content": "Synthetic prompt"}]}


@pytest.fixture
def settings_env(monkeypatch):
    def apply(redis_url, limit=2):
        monkeypatch.setenv("GATEWAY_RATE_LIMIT_PER_MINUTE", str(limit))
        monkeypatch.setenv("REDIS_URL", redis_url)
        get_settings.cache_clear()

    yield apply
    get_settings.cache_clear()


def start(monkeypatch):
    """Một "tiến trình" backend mới: state trống rồi chạy lifespan."""
    monkeypatch.setattr(app, "dependency_overrides", {})
    monkeypatch.setattr(app, "state", FastAPI().state)
    provider = configure_demo(app, capture=True)
    return provider, TestClient(app)


def app_key(client):
    session = client.post(
        "/api/v1/auth/login", json={"email": "engineer.a@example.test", "password": "engineer-a-pass"},
    ).json()
    dashboard = {"Authorization": f"Bearer {session['access_token']}"}
    application = client.post("/api/v1/applications", json={"name": "Rate limit"}, headers=dashboard).json()
    key = client.post(f"/api/v1/applications/{application['id']}/keys", json={"name": "k"}, headers=dashboard).json()
    return application["id"], {"Authorization": f"Bearer {key['key']}"}


def call(client, headers):
    return client.post("/v1/chat/completions", headers=headers, json=BODY)


@pytest.mark.parametrize(("redis_url", "backend"), [
    ("", SlidingWindowRateLimiter), (UNREACHABLE, RedisSlidingWindowRateLimiter),
])
def test_gateway_limits_with_and_without_a_reachable_redis(monkeypatch, settings_env, redis_url, backend):
    settings_env(redis_url)
    provider, test_client = start(monkeypatch)
    with test_client as client:
        assert type(app.state.gateway_rate_limiter) is backend
        _, headers = app_key(client)
        assert [call(client, headers).status_code for _ in range(2)] == [200, 200]
        limited = call(client, headers)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
        assert 1 <= int(limited.headers["Retry-After"]) <= 60
        assert len(provider.calls) == 2
    assert getattr(app.state, "gateway_rate_limiter", None) is None  # đóng cùng lifespan


def test_requests_without_a_valid_key_do_not_use_the_budget(monkeypatch, settings_env):
    settings_env(UNREACHABLE, limit=1)
    _, test_client = start(monkeypatch)
    with test_client as client:
        _, headers = app_key(client)
        assert call(client, {"Authorization": "Bearer gw_invalid"}).status_code == 401
        assert call(client, headers).status_code == 200
        assert call(client, headers).status_code == 429


@pytest.mark.skipif(not REDIS_URL, reason="P135_TEST_REDIS_URL is not set")
def test_gateway_budget_in_redis_is_shared_with_another_process(monkeypatch, settings_env):
    settings_env(REDIS_URL)
    environment = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(
        "src.main.create_rate_limiter",
        lambda limit, url, **_: create_rate_limiter(limit, url, environment=environment),
    )
    _, test_client = start(monkeypatch)
    app_id = None
    try:
        with test_client as client:
            app_id, headers = app_key(client)
            # Hai lượt do tiến trình khác ghi vào Redis.
            other = create_rate_limiter(2, REDIS_URL, environment=environment)

            async def use_budget():
                try:
                    return [await other.check(app_id) for _ in range(2)]
                finally:
                    await other.aclose()

            assert asyncio.run(use_budget()) == [None, None]
            limited = call(client, headers)
            assert limited.status_code == 429, limited.text
            assert 1 <= int(limited.headers["Retry-After"]) <= 60
    finally:
        cleaner = SyncRedis.from_url(REDIS_URL)
        cleaner.delete(f"p135:gateway-rate:{environment}:{app_id}")
        cleaner.close()
