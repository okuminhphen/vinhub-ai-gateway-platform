"""Kiểm tra token nội bộ trước mọi endpoint, trừ /health (specs/013-go-gateway, FR-013-20..23).

Bên gọi (Gateway Go, FastAPI) ký JWT EdDSA sống tối đa 60 giây, gửi trong header X-Internal-Token.
Router chỉ giữ khóa công khai. Phía ký: src/services/internal_auth.py ở gốc repo.

    IRT_ROUTER_AUTH_PUBLIC_KEYS  kid:base64url,kid2:base64url
    IRT_ROUTER_AUTH_MODE         enforce (mặc định) trả 401; warn chỉ ghi log, dùng khi bên gọi chưa ký hết
    APP_ENV                      development mới được để trống khóa. Ảnh Docker đặt sẵn production.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import time
from collections.abc import Mapping
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HEADER = b"x-internal-token"
AUDIENCE = "irt-router"
MAX_LIFETIME_S = 60
LEEWAY_S = 5
PUBLIC_PATHS = frozenset({"/health"})
WARNING_INTERVAL_S = 60.0

log = logging.getLogger("uvicorn.error")


class InvalidToken(Exception):
    pass


def parse_public_keys(value: str) -> dict[str, Ed25519PublicKey]:
    keys: dict[str, Ed25519PublicKey] = {}
    for entry in value.split(",") if value.strip() else ():
        kid, _, encoded = (part.strip() for part in entry.partition(":"))
        try:
            raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
        except (binascii.Error, ValueError):
            raw = b""
        if not kid or kid in keys or len(raw) != 32:
            raise RuntimeError("IRT_ROUTER_AUTH_PUBLIC_KEYS phải gồm các mục kid:base64url, khóa Ed25519 32 byte, kid không trùng")
        keys[kid] = Ed25519PublicKey.from_public_bytes(raw)
    return keys


def verify(token: str, keys: Mapping[str, Ed25519PublicKey]) -> str:
    """Trả kid của bên gọi."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        claims = jwt.decode(token, keys[kid], algorithms=["EdDSA"], audience=AUDIENCE, leeway=LEEWAY_S,
                            options={"require": ["aud", "iat", "exp"]})
    except (jwt.PyJWTError, KeyError, TypeError) as exc:
        raise InvalidToken(type(exc).__name__) from None
    if claims["exp"] - claims["iat"] > MAX_LIFETIME_S:
        raise InvalidToken("lifetime")
    return kid


class InternalAuthMiddleware:
    """ASGI thuần: middleware kiểu BaseHTTPMiddleware che mất tín hiệu client ngắt kết nối mà /route cần."""

    def __init__(self, app: Any, *, keys: Mapping[str, Ed25519PublicKey], enforce: bool) -> None:
        self.app, self.keys, self.enforce = app, keys, enforce
        self._warned: dict[str, float] = {}

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and scope["path"] not in PUBLIC_PATHS:
            token = next((value for name, value in scope["headers"] if name == HEADER), b"").decode("latin-1")
            try:
                verify(token, self.keys)
            except InvalidToken as exc:
                if self.enforce:
                    await _unauthorized(send)
                    return
                self._warn(str(exc) if token else "missing")
        await self.app(scope, receive, send)

    def _warn(self, reason: str) -> None:
        now = time.monotonic()
        if now - self._warned.get(reason, -WARNING_INTERVAL_S) >= WARNING_INTERVAL_S:
            self._warned[reason] = now
            log.warning("internal auth: request would be rejected in enforce mode, reason=%s", reason)


async def _unauthorized(send: Any) -> None:
    body = json.dumps({"detail": {"code": "INTERNAL_AUTH_REQUIRED"}}).encode()
    await send({"type": "http.response.start", "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


def install(app: Any, env: Mapping[str, str]) -> None:
    keys = parse_public_keys(env.get("IRT_ROUTER_AUTH_PUBLIC_KEYS", ""))
    mode = env.get("IRT_ROUTER_AUTH_MODE", "").strip() or "enforce"
    if mode not in ("enforce", "warn"):
        raise RuntimeError("IRT_ROUTER_AUTH_MODE chỉ nhận enforce hoặc warn")
    if not keys:
        if (env.get("APP_ENV", "").strip() or "development") != "development":
            raise RuntimeError("Thiếu IRT_ROUTER_AUTH_PUBLIC_KEYS. Chỉ APP_ENV=development được chạy không có khóa.")
        log.warning("internal auth is off: no public key configured in development")
        return
    app.add_middleware(InternalAuthMiddleware, keys=keys, enforce=mode == "enforce")
