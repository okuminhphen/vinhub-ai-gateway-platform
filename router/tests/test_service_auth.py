"""Router chỉ nhận request có token nội bộ hợp lệ, trừ /health."""

import base64
import logging
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from irt_router.service import app as service

KEY = Ed25519PrivateKey.generate()
OTHER = Ed25519PrivateKey.generate()
ENDPOINTS = [
    ("POST", "/route"), ("POST", "/latency"), ("GET", "/models"), ("GET", "/modes"),
    ("POST", "/admin/reload"), ("POST", "/admin/registry"), ("GET", "/openapi.json"), ("GET", "/docs"), ("GET", "/khac"),
]


def public(kid, key):
    return f"{kid}:{base64.urlsafe_b64encode(key.public_key().public_bytes_raw()).rstrip(b'=').decode()}"


def token(key=KEY, kid="gateway", **changes):
    now = int(time.time())
    return jwt.encode({"aud": "irt-router", "iat": now, "exp": now + 60, **changes}, key, algorithm="EdDSA",
                      headers={"kid": kid})


class FakeService:
    policies = {"default_mode": "can_bang", "modes": {}}

    def __init__(self, cfg):
        pass

    def health(self):
        return {"status": "ok"}


@pytest.fixture
def client(monkeypatch):
    def build(**env):
        for name in ("APP_ENV", "IRT_ROUTER_AUTH_PUBLIC_KEYS", "IRT_ROUTER_AUTH_MODE"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(service, "RouterService", FakeService)
        return TestClient(service.create_app({}))

    return build


def configured(client, **env):
    return client(APP_ENV="production", IRT_ROUTER_AUTH_PUBLIC_KEYS=public("gateway", KEY), **env)


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
def test_every_endpoint_except_health_needs_a_token(client, method, path):
    http = configured(client)

    response = http.request(method, path, json={})

    assert response.status_code == 401
    assert response.json() == {"detail": {"code": "INTERNAL_AUTH_REQUIRED"}}
    assert http.get("/health").json() == {"status": "ok"}


def test_valid_token_reaches_the_endpoint(client):
    http = configured(client)

    assert http.get("/modes", headers={"X-Internal-Token": token()}).json()["default_mode"] == "can_bang"


@pytest.mark.parametrize("value", [
    "", "a.b.c", token(OTHER), token(kid="unknown"), token(aud="ai-service"),
    token(iat=int(time.time()) - 120, exp=int(time.time()) - 60), token(exp=int(time.time()) + 3600),
    jwt.encode({"aud": "irt-router", "iat": int(time.time()), "exp": int(time.time()) + 60}, "x" * 32,
               algorithm="HS256", headers={"kid": "gateway"}),
], ids=["empty", "malformed", "signature", "kid", "audience", "expired", "lifetime", "algorithm"])
def test_invalid_token_is_rejected(client, value):
    assert configured(client).get("/modes", headers={"X-Internal-Token": value}).status_code == 401


def test_two_callers_have_their_own_key(client):
    http = client(APP_ENV="production", IRT_ROUTER_AUTH_PUBLIC_KEYS=f"{public('gateway', KEY)},{public('fastapi', OTHER)}")

    for value in (token(), token(OTHER, "fastapi")):
        assert http.get("/modes", headers={"X-Internal-Token": value}).status_code == 200
    assert http.get("/modes", headers={"X-Internal-Token": token(OTHER, "gateway")}).status_code == 401


def test_warn_mode_lets_the_request_through_and_logs_once_per_reason(client, caplog):
    http = configured(client, IRT_ROUTER_AUTH_MODE="warn")

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        assert [http.get("/modes").status_code for _ in range(3)] == [200, 200, 200]
        assert http.get("/modes", headers={"X-Internal-Token": token(OTHER)}).status_code == 200

    assert [record.args for record in caplog.records] == [("missing",), ("InvalidSignatureError",)]


@pytest.mark.parametrize("mode", ["enforce", "warn"])
def test_keys_may_only_be_missing_in_development(client, mode):
    assert client(IRT_ROUTER_AUTH_MODE=mode).get("/modes").status_code == 200
    assert client(APP_ENV="development", IRT_ROUTER_AUTH_MODE=mode).get("/modes").status_code == 200
    for env in ("production", "test"):
        with pytest.raises(RuntimeError, match="IRT_ROUTER_AUTH_PUBLIC_KEYS"):
            client(APP_ENV=env, IRT_ROUTER_AUTH_MODE=mode)


def test_bad_configuration_stops_the_service(client):
    with pytest.raises(RuntimeError, match="IRT_ROUTER_AUTH_MODE"):
        configured(client, IRT_ROUTER_AUTH_MODE="off")
    with pytest.raises(RuntimeError, match="IRT_ROUTER_AUTH_PUBLIC_KEYS"):
        client(APP_ENV="production", IRT_ROUTER_AUTH_PUBLIC_KEYS="gateway:abc")
