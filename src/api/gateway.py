"""OpenAI-compatible HTTP endpoints with F02 application-key authentication."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import OperationalError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from src.api.deps import get_store
from src.api.errors import ApiError, new_request_id
from src.config import get_settings
from src.models.f02 import CallerContext, ChatMessage, PlaygroundRequest
from src.services.applications import ApplicationStore
from src.services.gateway import Gateway
from src.services.playground import RoutingError
from src.services.rate_limit import create_rate_limiter


class GatewayRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def route(request: Request):
            request.state.request_id = new_request_id()
            try:
                response = await handle(request)
            except RequestValidationError:
                response = _error(422, "SCHEMA_VALIDATION_ERROR", "Request schema is invalid")
            except (ApiError, RoutingError) as error:
                cache_metadata = error.cache_metadata if isinstance(error, RoutingError) else None
                response = _error(
                    error.status, error.code, error.message, cache_metadata,
                    details=getattr(error, "details", None),
                )
                if retry_after := getattr(error, "retry_after", None):
                    response.headers["Retry-After"] = str(retry_after)
            except OperationalError:
                response = _error(503, "SERVICE_UNAVAILABLE", "The database is unavailable")
            response.headers["x-request-id"] = request.state.request_id
            return response

        return route


def _error(
    status: int, code: str, message: str, cache_metadata: dict[str, str | None] | None = None,
    *, param: str | None = None, details: dict | None = None,
) -> JSONResponse:
    error_type = "server_error" if status >= 500 else "invalid_request_error"
    if status == 429:
        error_type = "rate_limit_error"
    body = {"error": {"message": message, "type": error_type, "code": code}}
    if param is not None:
        body["error"]["param"] = param
    if details is not None:
        body["error"]["details"] = details
    headers = {}
    if cache_metadata and (cache_status := cache_metadata.get("cache")):
        body["gateway_metadata"] = cache_metadata
        headers["x-gateway-cache"] = cache_status
    return JSONResponse(body, status_code=status, headers=headers)


class CompletionMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant", "tool", "function"]
    content: str | list[object] | None = None
    tool_calls: list[dict[str, object]] | None = None
    function_call: dict[str, object] | None = None
    tool_call_id: str | None = None
    name: str | None = None

    @model_validator(mode="after")
    def validate_tool_fields(self) -> Self:
        has_tool_call = bool(self.tool_calls) or self.function_call is not None
        if has_tool_call and self.role != "assistant":
            raise ValueError("Only assistant messages can contain tool calls")
        if self.tool_call_id is not None and self.role != "tool":
            raise ValueError("Only tool messages can contain a tool_call_id")
        if self.content is None and not has_tool_call:
            raise ValueError("Message content is required unless the assistant makes a tool call")
        return self

    def unsupported_field(self) -> str | None:
        if self.role in ("tool", "function"):
            return "role"
        if self.tool_calls:
            return "tool_calls"
        if self.function_call is not None:
            return "function_call"
        if self.name is not None:
            return "name"
        if isinstance(self.content, list):
            return "content"
        return None


class CompletionResponseFormat(BaseModel):
    model_config = ConfigDict(extra="allow")
    type: Literal["text", "json_object", "json_schema"]


class CompletionRequest(PlaygroundRequest):
    messages: list[CompletionMessage] = Field(min_length=1)
    model: str = Field(min_length=1, max_length=128)
    stream: StrictBool = False
    max_tokens: int | None = Field(default=None, strict=True, ge=1)
    max_completion_tokens: int | None = Field(default=None, strict=True, ge=1)
    tools: list[dict[str, object]] | None = None
    tool_choice: Literal["none", "auto", "required"] | dict[str, object] | None = None
    parallel_tool_calls: StrictBool | None = None
    functions: list[dict[str, object]] | None = None
    function_call: Literal["none", "auto"] | dict[str, object] | None = None
    response_format: CompletionResponseFormat | None = None

    def unsupported_parameter(self) -> str | None:
        if self.tools:
            return "tools"
        for param in ("tool_choice", "parallel_tool_calls", "functions", "function_call"):
            if getattr(self, param) is not None:
                return param
        if self.response_format is not None and (self.response_format.type != "text" or self.response_format.model_extra):
            return "response_format"

        for index, message in enumerate(self.messages):
            if field := message.unsupported_field():
                return f"messages[{index}].{field}"
        return None


def gateway_caller(
    request: Request,
    store: Annotated[ApplicationStore, Depends(get_store)],
    authorization: Annotated[str | None, Header()] = None,
) -> CallerContext:
    scheme, _, key = (authorization or "").partition(" ")
    if request.method == "POST" and scheme.lower() == "bearer" and key and getattr(store, "policy_cache", None):
        caller = store.authorize_chat(key)
        if caller is None:
            raise ApiError(401)
        return caller
    caller = store.resolve_key(key, include_disabled=True) if scheme.lower() == "bearer" and key else None
    if caller is None:
        raise ApiError(401)
    application = store.get_app(caller.application_id)
    if application is None or application.status != "active":
        raise ApiError(403)
    return caller


class RateLimitExceededError(ApiError):
    def __init__(self, retry_after: int):
        super().__init__(429, "RATE_LIMIT_EXCEEDED", "Too many requests for this application; retry later")
        self.retry_after = retry_after


async def enforce_rate_limit(request: Request, caller: CallerContext) -> None:
    limiter = getattr(request.app.state, "gateway_rate_limiter", None)
    if limiter is None:  # app chạy không qua lifespan
        settings = get_settings()
        limiter = create_rate_limiter(
            settings.gateway_rate_limit_per_minute, settings.redis_url, environment=settings.app_env,
        )
        request.app.state.gateway_rate_limiter = limiter
    retry_after = await limiter.check(caller.application_id)
    if retry_after is not None:
        raise RateLimitExceededError(retry_after)


def get_gateway(request: Request) -> Gateway:
    gateway = getattr(request.app.state, "gateway", None)
    if gateway is None:
        raise ApiError(503, "NO_ROUTE", "Gateway routing is unavailable")
    return gateway


router = APIRouter(tags=["Gateway"], route_class=GatewayRoute)
Caller = Annotated[CallerContext, Depends(gateway_caller)]


@router.get("/v1/models")
async def models(request: Request, caller: Caller):
    model_ids = await get_gateway(request).models(caller)
    created = int(datetime.now(UTC).timestamp())
    return {
        "object": "list",
        "data": [
            {"id": model_id, "object": "model", "created": created, "owned_by": "gateway"}
            for model_id in ("auto", *model_ids)
        ],
    }


@router.post("/v1/chat/completions")
async def completions(request: Request, body: CompletionRequest, caller: Caller):
    await enforce_rate_limit(request, caller)
    if body.stream:
        raise ApiError(400, "STREAM_NOT_SUPPORTED", "Streaming is not supported")
    if param := body.unsupported_parameter():
        return _error(400, "UNSUPPORTED_PARAMETER", f"'{param}' is not supported by this gateway", param=param)
    if request.headers.get("X-Gateway-Cache", "").strip().lower() == "bypass":
        caller = caller.model_copy(update={"bypass_response_cache": True})
    token_limit = min((value for value in (body.max_tokens, body.max_completion_tokens) if value is not None), default=None)
    result = await get_gateway(request).route(
        caller,
        [ChatMessage(role=message.role, content=message.content) for message in body.messages],
        body.temperature,
        model=body.model,
        request_id=request.state.request_id,
        **({"max_output_tokens": token_limit} if token_limit is not None else {}),
    )
    return JSONResponse(
        result,
        headers={
            "x-routed-model": result["model"],
            "x-gateway-cache": result["gateway_metadata"].get("cache") or "bypass",
            "x-fallback-used": str(result["gateway_metadata"]["fallback_used"]).lower(),
        },
    )
