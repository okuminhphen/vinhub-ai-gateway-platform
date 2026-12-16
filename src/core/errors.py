"""Envelope lỗi dùng chung của Management API (Contracts 2.1)."""

from __future__ import annotations

import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

CODE_BY_STATUS = {
    400: "VALIDATION_ERROR",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "SCHEMA_VALIDATION_ERROR",
    429: "RATE_LIMIT_EXCEEDED",
    502: "PROVIDER_ERROR",
    503: "NO_ROUTE",
    504: "GATEWAY_TIMEOUT",
}

_MESSAGES = {
    "UNAUTHORIZED": "Authentication required or invalid credentials",
    "FORBIDDEN": "Operation not permitted",
    "NOT_FOUND": "Resource not found",
    "CONFLICT": "Conflict with current state",
    "SCHEMA_VALIDATION_ERROR": "Request schema is invalid",
    "VALIDATION_ERROR": "Request is not valid",
    "INTERNAL_ERROR": "Internal error",
}


class ApiError(Exception):
    def __init__(
        self, status: int, code: str | None = None, message: str | None = None, details=None,
        *, request_id: str | None = None, headers: dict[str, str] | None = None,
    ):
        self.status = status
        self.headers = headers or {}
        self.code = code or CODE_BY_STATUS.get(status, "INTERNAL_ERROR")
        self.message = message or _MESSAGES.get(self.code, "Request failed")
        self.details = details
        self.request_id = request_id


def new_request_id() -> str:
    return f"req_{uuid.uuid4().hex}"


def error_response(
    status: int, code: str, message: str, details=None, request_id: str | None = None,
    *, cache_metadata: dict[str, str | None] | None = None,
):
    rid = request_id or new_request_id()
    content = {"error": {"code": code, "message": message, "details": details}, "request_id": rid}
    headers = {"x-request-id": rid}
    if cache_metadata and (cache_status := cache_metadata.get("cache")):
        content["gateway_metadata"] = cache_metadata
        headers["x-gateway-cache"] = cache_status
    return JSONResponse(status_code=status, content=content, headers=headers)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError):
        response = error_response(exc.status, exc.code, exc.message, exc.details, exc.request_id)
        response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        # Chỉ trả loc/msg — không echo input (có thể chứa mật khẩu hoặc key)
        details = [{"loc": [str(p) for p in e["loc"]], "msg": e["msg"]} for e in exc.errors()]
        return error_response(422, "SCHEMA_VALIDATION_ERROR", _MESSAGES["SCHEMA_VALIDATION_ERROR"], details)
