"""F02 — chống dò mật khẩu ở POST /api/v1/auth/login.

Ba bộ đếm cửa sổ trượt dùng lại `rate_limit.py` (Redis khi có REDIS_URL, Redis lỗi thì tạm đếm
trong bộ nhớ):

- số lượt đăng nhập mỗi phút theo IP;
- số lượt đăng nhập mỗi phút theo email;
- số lần sai liên tiếp theo email trong M phút. Đủ N lần thì email bị khoá tạm đến khi lần sai
  cũ nhất ra khỏi cửa sổ. Đăng nhập đúng xoá bộ đếm này.

Email đếm theo giá trị đã chuẩn hoá, kể cả email không tồn tại, nên phản hồi không cho biết
tài khoản có tồn tại hay không. Khoá Redis dùng SHA-256 của email để không lưu email thô.
"""

from __future__ import annotations

import hashlib

from src.services.rate_limit import RateLimiter, create_rate_limiter

REDIS_PREFIX = "p135:login"


def _email_key(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()


class LoginGuard:
    def __init__(self, per_ip: RateLimiter, per_email: RateLimiter, failures: RateLimiter):
        self.per_ip = per_ip
        self.per_email = per_email
        self.failures = failures

    @classmethod
    def from_settings(cls, settings) -> LoginGuard:
        def limiter(name: str, limit: int, window_seconds: float) -> RateLimiter:
            return create_rate_limiter(
                limit, settings.redis_url, environment=settings.app_env,
                window_seconds=window_seconds, prefix=f"{REDIS_PREFIX}:{name}",
            )

        return cls(
            limiter("ip", settings.auth_login_per_ip_per_minute, 60),
            limiter("email", settings.auth_login_per_email_per_minute, 60),
            limiter("failures", settings.auth_lockout_failures, settings.auth_lockout_minutes * 60),
        )

    async def admit(self, ip: str, email: str) -> int | None:
        """Ghi nhận một lượt đăng nhập. Trả số giây phải chờ nếu bị chặn, ngược lại None."""
        key = _email_key(email)
        waits = [
            await self.per_ip.check(ip),
            await self.per_email.check(key),
            await self.failures.peek(key),
        ]
        blocked = [wait for wait in waits if wait is not None]
        return max(blocked) if blocked else None

    async def failed(self, email: str) -> None:
        await self.failures.check(_email_key(email))

    async def succeeded(self, email: str) -> None:
        await self.failures.reset(_email_key(email))

    async def aclose(self) -> None:
        for limiter in (self.per_ip, self.per_email, self.failures):
            await limiter.aclose()
