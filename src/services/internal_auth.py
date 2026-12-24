"""Token nội bộ giữa Gateway, FastAPI và router IRT (FR-013-20..23).

Bên gọi ký JWT EdDSA sống tối đa 60 giây bằng khóa riêng Ed25519. Bên nhận chỉ giữ khóa công khai, mỗi bên gọi
một khóa với mã khóa (`kid`) riêng. Token đi trong header riêng để không đụng `Authorization` của ứng dụng.

Khóa trong biến môi trường viết dạng `kid:base64url`. Danh sách khóa công khai cách nhau bằng dấu phẩy, nên đổi
khóa được mà không phải dừng dịch vụ. Sinh một cặp mới: python -m src.services.internal_auth <kid>
"""

import base64
import binascii
import sys
import time
from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from src.config import Settings

HEADER = "X-Internal-Token"
AI_SERVICE = "ai-service"
ROUTER = "irt-router"
MAX_LIFETIME_S = 60
# Đồng hồ hai máy có thể lệch nhau một chút.
LEEWAY_S = 5
_SIGNING_ENV = "INTERNAL_AUTH_SIGNING_KEY"
_PUBLIC_ENV = "INTERNAL_AUTH_PUBLIC_KEYS"


class InternalAuthError(Exception):
    """Token nội bộ thiếu hoặc không hợp lệ."""


@dataclass(frozen=True)
class InternalUser:
    id: str
    role: str
    app_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class InternalCaller:
    kid: str
    user: InternalUser | None = None


def _parse_key(entry: str, env: str) -> tuple[str, bytes]:
    kid, _, encoded = (part.strip() for part in entry.partition(":"))
    try:
        raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if not kid or len(raw) != 32:
        # Không đưa giá trị vào thông báo: đây có thể là khóa riêng.
        raise RuntimeError(f"{env} must contain kid:base64url entries with 32-byte Ed25519 keys")
    return kid, raw


class TokenSigner:
    def __init__(self, signing_key: str):
        self.kid, raw = _parse_key(signing_key, _SIGNING_ENV)
        self._key = Ed25519PrivateKey.from_private_bytes(raw)

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenSigner | None":
        key = settings.internal_auth_signing_key.strip()
        return cls(key) if key else None

    def sign(self, audience: str, *, user: InternalUser | None = None) -> str:
        now = int(time.time())
        claims: dict[str, object] = {"aud": audience, "iat": now, "exp": now + MAX_LIFETIME_S}
        if user is not None:
            claims |= {"sub": user.id, "role": user.role, "apps": list(user.app_ids)}
        return jwt.encode(claims, self._key, algorithm="EdDSA", headers={"kid": self.kid})


class TokenVerifier:
    def __init__(self, public_keys: str, audience: str):
        self._audience = audience
        self._keys: dict[str, Ed25519PublicKey] = {}
        for entry in public_keys.split(",") if public_keys.strip() else ():
            kid, raw = _parse_key(entry, _PUBLIC_ENV)
            if kid in self._keys:
                raise RuntimeError(f"{_PUBLIC_ENV} must not repeat a kid")
            self._keys[kid] = Ed25519PublicKey.from_public_bytes(raw)

    @property
    def configured(self) -> bool:
        return bool(self._keys)

    def verify(self, token: str | None) -> InternalCaller:
        try:
            kid = jwt.get_unverified_header(token or "").get("kid")
            claims = jwt.decode(
                token or "", self._keys[kid], algorithms=["EdDSA"], audience=self._audience, leeway=LEEWAY_S,
                options={"require": ["aud", "iat", "exp"]},
            )
        except (jwt.PyJWTError, KeyError, TypeError) as exc:
            raise InternalAuthError(type(exc).__name__) from None
        if claims["exp"] - claims["iat"] > MAX_LIFETIME_S:
            raise InternalAuthError("lifetime")
        return InternalCaller(kid, _user(claims))


def _user(claims: dict) -> InternalUser | None:
    user_id, role, apps = claims.get("sub"), claims.get("role"), claims.get("apps")
    if user_id is None and role is None and apps is None:
        return None
    if not (isinstance(user_id, str) and user_id and isinstance(role, str) and role
            and isinstance(apps, list) and all(isinstance(app, str) for app in apps)):
        raise InternalAuthError("user_claims")
    return InternalUser(user_id, role, tuple(apps))


def require_production_keys(settings: Settings) -> None:
    """Production phải ký được request gửi đi và kiểm tra được request nhận vào."""
    if settings.app_env != "production":
        return
    for env, value in ((_SIGNING_ENV, settings.internal_auth_signing_key),
                       (_PUBLIC_ENV, settings.internal_auth_public_keys)):
        if not value.strip():
            raise RuntimeError(f"Production requires {env}")


def new_key_pair(kid: str) -> tuple[str, str]:
    """(giá trị cho bên ký, giá trị cho bên nhận)."""
    key = Ed25519PrivateKey.generate()
    private, public = (
        base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        for raw in (key.private_bytes_raw(), key.public_key().public_bytes_raw())
    )
    return f"{kid}:{private}", f"{kid}:{public}"


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].strip() or set(sys.argv[1]) & set(":,"):
        sys.exit("Usage: python -m src.services.internal_auth <kid>")
    signing, public = new_key_pair(sys.argv[1].strip())
    print(f"Caller:   {_SIGNING_ENV}={signing}\nReceiver: {public}")
