"""Token nội bộ giữa hai service (FR-013-20..23)."""

import base64
import importlib.util
import json
import time
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from src.config import Settings
from src.services.internal_auth import (
    AI_SERVICE,
    HEADER,
    ROUTER,
    InternalAuthError,
    InternalUser,
    TokenSigner,
    TokenVerifier,
    new_key_pair,
    require_production_keys,
)
from src.services.smart_routing.irt_router import IrtRouterClient

SIGNING, PUBLIC = new_key_pair("gateway-1")
OTHER_SIGNING, OTHER_PUBLIC = new_key_pair("gateway-2")


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def private_key(entry: str) -> Ed25519PrivateKey:
    raw = entry.split(":", 1)[1]
    return Ed25519PrivateKey.from_private_bytes(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


def claims(**changes) -> dict:
    now = int(time.time())
    return {"aud": AI_SERVICE, "iat": now, "exp": now + 30, **changes}


def token(payload: dict, *, kid: str | None = "gateway-1", key=None, algorithm: str = "EdDSA") -> str:
    headers = {"kid": kid} if kid is not None else None
    return jwt.encode(payload, key or private_key(SIGNING), algorithm=algorithm, headers=headers)


@pytest.fixture
def verifier() -> TokenVerifier:
    return TokenVerifier(PUBLIC, AI_SERVICE)


def test_signed_token_names_the_caller_and_expires_within_a_minute(verifier):
    signed = TokenSigner(SIGNING).sign(AI_SERVICE)

    caller = verifier.verify(signed)

    assert caller.kid == "gateway-1" and caller.user is None
    payload = jwt.decode(signed, options={"verify_signature": False})
    assert 0 < payload["exp"] - payload["iat"] <= 60


def test_token_carries_the_user_a_request_acts_for(verifier):
    user = InternalUser(id="usr-1", role="ai_engineer", app_ids=("app-a", "app-b"))

    assert verifier.verify(TokenSigner(SIGNING).sign(AI_SERVICE, user=user)).user == user


@pytest.mark.parametrize("value", [None, "", "not-a-token", "a.b.c"])
def test_missing_or_malformed_token_is_rejected(verifier, value):
    with pytest.raises(InternalAuthError):
        verifier.verify(value)


# `iat` và `exp` là số giây so với lúc test chạy. Tính sẵn lúc nạp file thì test chạy muộn 5 phút sẽ thấy token đã có hiệu lực.
@pytest.mark.parametrize("changes", [
    {"iat": -120, "exp": -60},
    {"iat": 300, "exp": 330},
    {"exp": 3600},
    {"aud": ROUTER},
    {"role": "platform_admin"},
    {"sub": "usr-1", "role": "ai_engineer", "apps": "app-a"},
], ids=["expired", "not-yet-valid", "too-long", "wrong-audience", "role-without-user", "apps-not-a-list"])
def test_invalid_claims_are_rejected(verifier, changes):
    now = int(time.time())
    changes = {name: now + value if name in ("iat", "exp") else value for name, value in changes.items()}

    with pytest.raises(InternalAuthError):
        verifier.verify(token(claims(**changes)))


@pytest.mark.parametrize("missing", ["aud", "iat", "exp"])
def test_required_claims_cannot_be_left_out(verifier, missing):
    payload = claims()
    del payload[missing]

    with pytest.raises(InternalAuthError):
        verifier.verify(token(payload))


def test_wrong_signature_and_unknown_kid_are_rejected(verifier):
    forged = token(claims(), key=private_key(OTHER_SIGNING))
    for value in (forged, token(claims(), kid="gateway-9"), token(claims(), kid=None)):
        with pytest.raises(InternalAuthError):
            verifier.verify(value)


def test_only_eddsa_is_accepted(verifier):
    # Kẻ tấn công biết khóa công khai: thử dùng nó làm khóa HMAC, hoặc bỏ hẳn chữ ký.
    public = PUBLIC.split(":", 1)[1]
    hmac_token = token(claims(), key=public.ljust(32, "x"), algorithm="HS256")
    header, body = b64(json.dumps({"alg": "none", "kid": "gateway-1"}).encode()), b64(json.dumps(claims()).encode())

    for value in (hmac_token, f"{header}.{body}."):
        with pytest.raises(InternalAuthError):
            verifier.verify(value)


def test_several_public_keys_allow_rotation():
    both = TokenVerifier(f"{PUBLIC}, {OTHER_PUBLIC}", AI_SERVICE)
    after = TokenVerifier(OTHER_PUBLIC, AI_SERVICE)

    assert both.verify(TokenSigner(SIGNING).sign(AI_SERVICE)).kid == "gateway-1"
    assert both.verify(TokenSigner(OTHER_SIGNING).sign(AI_SERVICE)).kid == "gateway-2"
    with pytest.raises(InternalAuthError):
        after.verify(TokenSigner(SIGNING).sign(AI_SERVICE))


@pytest.mark.parametrize("value", [
    "gateway-1", "gateway-1:", ":abc", "gateway-1:not base64!", "gateway-1:c2hvcnQ", f"{PUBLIC},{PUBLIC}",
])
def test_bad_key_configuration_is_reported_without_the_value(value):
    with pytest.raises(RuntimeError) as error:
        TokenVerifier(value, AI_SERVICE)
    assert "INTERNAL_AUTH_PUBLIC_KEYS" in str(error.value)
    assert value not in str(error.value)


def test_verifier_without_keys_rejects_everything():
    with pytest.raises(InternalAuthError):
        TokenVerifier("", AI_SERVICE).verify(TokenSigner(SIGNING).sign(AI_SERVICE))


def settings(**changes) -> Settings:
    values = {"app_env": "production", "internal_auth_signing_key": SIGNING, "internal_auth_public_keys": OTHER_PUBLIC}
    return Settings(_env_file=None, **{**values, **changes})


def test_production_needs_both_keys():
    require_production_keys(settings())
    for name in ("internal_auth_signing_key", "internal_auth_public_keys"):
        with pytest.raises(RuntimeError, match=name.upper()):
            require_production_keys(settings(**{name: ""}))
        require_production_keys(settings(app_env="development", **{name: ""}))


def test_backend_does_not_start_in_production_without_keys(monkeypatch):
    from src import main

    configured = settings(
        internal_auth_signing_key="", auth_secret="prod-test-secret-with-at-least-32-chars",
        database_url="postgresql://127.0.0.1:1/unused", cors_origins="https://dashboard.example.test",
    )
    monkeypatch.setattr(main, "get_settings", lambda: configured)

    with pytest.raises(RuntimeError, match="INTERNAL_AUTH_SIGNING_KEY"), TestClient(main.app):
        pass


@pytest.fixture(scope="module")
def router_auth():
    # Router là gói cài riêng và cần torch. File kiểm tra token của nó chỉ cần PyJWT nên nạp thẳng được.
    path = Path(__file__).parents[2] / "router/src/irt_router/service/auth.py"
    spec = importlib.util.spec_from_file_location("router_service_auth", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_router_accepts_every_call_of_the_backend_client(router_auth):
    keys, seen = router_auth.parse_public_keys(PUBLIC), {}

    def handler(request: httpx.Request) -> httpx.Response:
        header = dict(request.headers.raw)[HEADER.encode()]
        seen[request.url.path] = router_auth.verify(header.decode(), keys)
        assert request.url.path != "/route" or request.headers["x-irt-deadline-unix-ms"] == "5"
        return httpx.Response(200, json={
            "order_cheap_to_expensive": ["m"], "models": [{"name": "m", "api_model": "m"}], "model": "m", "P": {"m": 1},
        })

    signer = TokenSigner.from_settings(settings())
    client = IrtRouterClient("http://router.test", transport=httpx.MockTransport(handler), signer=signer)
    try:
        await client.catalog()
        await client.decide([], ["m"], deadline_unix_ms=5)
        await client.report_latency({"model": "m", "latency_s": 1})
    finally:
        await client.aclose()

    assert seen == dict.fromkeys(("/health", "/models", "/route", "/latency"), "gateway-1")


def test_backend_without_a_key_sends_no_token():
    assert TokenSigner.from_settings(settings(internal_auth_signing_key=" ")) is None


def test_settings_never_print_the_signing_key():
    assert SIGNING.split(":", 1)[1] not in repr(settings())
