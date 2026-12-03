"""OpenAI-compatible HTTP endpoints with F02 application-key authentication."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import OperationalError
from pydantic import BaseModel, ConfigDict, Field, StrictBool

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
                response = _error(error.status, error.code, error.message, cache_metadata)
                if retry_after := getattr(error, "retry_after", None):
                    response.headers["Retry-After"] = str(retry_after)
            except OperationalError:
                response = _error(503, "SERVICE_UNAVAILABLE", "The database is unavailable")
            response.headers["x-request-id"] = request.state.request_id
            return response

        return route


def _error(
    status: int, code: str, message: str, cache_metadata: dict[str, str | None] | None = None,
) -> JSONResponse:
    error_type = "server_error" if status >= 500 else "invalid_request_error"
    if status == 429:
        error_type = "rate_limit_error"
    body = {"error": {"message": message, "type": error_type, "code": code}}
    headers = {}
    if cache_metadata and (cache_status := cache_metadata.get("cache")):
        body["gateway_metadata"] = cache_metadata
        headers["x-gateway-cache"] = cache_status
    return JSONResponse(body, status_code=status, headers=headers)


class CompletionRequest(PlaygroundRequest):
    model: str = Field(min_length=1, max_length=128)
    stream: StrictBool = False


class RouteRequest(BaseModel):
    """POST /v1/route: chỉ hội thoại và provider mà người gọi có key. Không nhận key provider."""

    model_config = ConfigDict(extra="forbid")
    messages: list[ChatMessage] = Field(min_length=1)
    providers: list[Literal["openai", "gemini"]] | None = Field(default=None, min_length=1, max_length=2)


def gateway_caller(
    store: Annotated[ApplicationStore, Depends(get_store)],
    authorization: Annotated[str | None, Header()] = None,
) -> CallerContext:
    scheme, _, key = (authorization or "").partition(" ")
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
    if request.headers.get("X-Gateway-Cache", "").strip().lower() == "bypass":
        caller = caller.model_copy(update={"bypass_response_cache": True})
    result = await get_gateway(request).route(
        caller,
        body.messages,
        body.temperature,
        model=body.model,
        request_id=request.state.request_id,
    )
    return JSONResponse(
        result,
        headers={
            "x-routed-model": result["model"],
            "x-gateway-cache": result["gateway_metadata"].get("cache") or "bypass",
            "x-fallback-used": str(result["gateway_metadata"]["fallback_used"]).lower(),
        },
    )


@router.post("/v1/route")
async def route_only(request: Request, body: RouteRequest, caller: Caller):
    """Chọn model theo policy mà không gọi model; người gọi tự gọi provider bằng key của họ."""
    await enforce_rate_limit(request, caller)
    result = await get_gateway(request).decide(
        caller,
        body.messages,
        providers=frozenset(body.providers) if body.providers else None,
        request_id=request.state.request_id,
    )
    return JSONResponse(result, headers={"x-routed-model": result["model"]})
