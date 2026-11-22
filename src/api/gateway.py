"""OpenAI-compatible HTTP endpoints with F02 application-key authentication."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import OperationalError
from pydantic import Field, StrictBool

from src.api.deps import get_store
from src.api.errors import ApiError, new_request_id
from src.models.f02 import CallerContext, PlaygroundRequest
from src.services.applications import ApplicationStore
from src.services.gateway import Gateway
from src.services.playground import RoutingError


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
                response = _error(error.status, error.code, error.message)
            except OperationalError:
                response = _error(503, "SERVICE_UNAVAILABLE", "The database is unavailable")
            response.headers["x-request-id"] = request.state.request_id
            return response

        return route


def _error(status: int, code: str, message: str) -> JSONResponse:
    error_type = "server_error" if status >= 500 else "invalid_request_error"
    if status == 429:
        error_type = "rate_limit_error"
    return JSONResponse({"error": {"message": message, "type": error_type, "code": code}}, status_code=status)


class CompletionRequest(PlaygroundRequest):
    model: str = Field(min_length=1, max_length=128)
    stream: StrictBool = False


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
    if body.stream:
        raise ApiError(400, "STREAM_NOT_SUPPORTED", "Streaming is not supported")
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
            "x-fallback-used": str(result["gateway_metadata"]["fallback_used"]).lower(),
        },
    )
