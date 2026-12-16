"""Header bảo mật và CORS của backend."""

from __future__ import annotations

from ipaddress import ip_address
from urllib.parse import urlsplit

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Đúng các method và header mà dashboard gửi (client/src/lib/*.ts). Accept là header an toàn, không cần khai báo.
CORS_ALLOW_METHODS = ["GET", "POST", "PATCH", "DELETE"]
CORS_ALLOW_HEADERS = ["Authorization", "Content-Type", "Idempotency-Key", "X-Gateway-Cache"]
CORS_EXPOSE_HEADERS = ["X-Gateway-Cache", "X-Request-ID", "Retry-After"]

NO_STORE_PREFIXES = ("/api/v1/auth/",)


def parse_cors_origins(value: str) -> list[str]:
    return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def validate_cors_origins(origins: list[str], environment: str) -> None:
    """Production từ chối khởi động khi CORS mở rộng hoặc cho phép origin http công khai."""
    if environment != "production":
        return
    if not origins:
        raise RuntimeError("Production requires CORS_ORIGINS with at least one origin")
    for origin in origins:
        if origin == "*" or "*" in origin:
            raise RuntimeError("Production CORS_ORIGINS must not contain wildcards")
        parts = urlsplit(origin)
        if parts.scheme not in {"https", "http"} or not parts.netloc or parts.path or parts.query:
            raise RuntimeError("Production CORS_ORIGINS must list origins such as https://dashboard.example")
        if parts.scheme == "http" and not _is_loopback(parts.hostname):
            raise RuntimeError("Production CORS_ORIGINS must use https unless the origin is loopback")


class SecurityHeadersMiddleware:
    """Thêm nosniff cho mọi response và Cache-Control: no-store cho response auth."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        no_store = scope["path"].startswith(NO_STORE_PREFIXES)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-content-type-options"]
                headers.append((b"x-content-type-options", b"nosniff"))
                if no_store:
                    headers = [(k, v) for k, v in headers if k.lower() not in {b"cache-control", b"pragma"}]
                    headers += [(b"cache-control", b"no-store"), (b"pragma", b"no-cache")]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
