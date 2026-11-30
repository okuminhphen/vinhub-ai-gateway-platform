"""F02 — hash mật khẩu (scrypt) và access token ký HMAC-SHA256, chỉ dùng thư viện chuẩn."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time

DEFAULT_TTL_SECONDS = 60 * 60


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        candidate = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(candidate, _unb64(digest))
    except (ValueError, TypeError):
        return False


def _sign(secret: str, payload: str) -> str:
    return _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())


def create_token(
    user_id: str, secret: str, ttl_seconds: int = DEFAULT_TTL_SECONDS, now: float | None = None, *, version: int = 0,
) -> str:
    """`version` là token_version của user lúc cấp; tăng version phía server thu hồi mọi token cũ."""
    issued = int(now if now is not None else time.time())
    payload = _b64(json.dumps({"sub": user_id, "exp": issued + ttl_seconds, "ver": version}).encode())
    return f"{payload}.{_sign(secret, payload)}"


def verify_token_claims(token: str, secret: str, now: float | None = None) -> tuple[str, int] | None:
    """Trả (user_id, token_version) nếu chữ ký đúng và chưa hết hạn, ngược lại None.

    Token cấp trước khi có `ver` được coi là version 0.
    """
    try:
        payload, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(secret, payload)):
            return None
        claims = json.loads(_unb64(payload))
        if claims["exp"] <= (now if now is not None else time.time()):
            return None
        version = claims.get("ver", 0)
        if not isinstance(version, int) or isinstance(version, bool):
            return None
        return str(claims["sub"]), version
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def verify_token(token: str, secret: str, now: float | None = None) -> str | None:
    """Trả user_id nếu token hợp lệ và chưa hết hạn, ngược lại None. Không kiểm tra thu hồi."""
    claims = verify_token_claims(token, secret, now)
    return claims[0] if claims else None


def hash_gateway_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode()).hexdigest()
