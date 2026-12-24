"""Endpoint nội bộ cho Gateway Go (specs/013-go-gateway). Nginx không mở /internal/ ra ngoài."""

from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response

from src.api.errors import ApiError
from src.config import get_settings
from src.models.internal_gateway import GatewayConfig
from src.services.active_gateway import ActivePolicyGateway
from src.services.internal_auth import AI_SERVICE, InternalAuthError, TokenVerifier

_verifier = lru_cache(maxsize=4)(TokenVerifier)


def require_internal_caller(x_internal_token: Annotated[str | None, Header()] = None) -> None:
    settings = get_settings()
    verifier = _verifier(settings.internal_auth_public_keys, AI_SERVICE)
    if not verifier.configured and settings.app_env == "development":
        return
    try:
        verifier.verify(x_internal_token)
    except InternalAuthError:
        raise ApiError(401) from None


router = APIRouter(
    prefix="/internal/v1", tags=["Internal"], include_in_schema=False,
    dependencies=[Depends(require_internal_caller)],
)


@router.get("/gateway-config/{app_id}", response_model=GatewayConfig)
def gateway_config(app_id: str, request: Request, response: Response) -> GatewayConfig:
    gateway = getattr(request.app.state, "gateway", None)
    if not isinstance(gateway, ActivePolicyGateway):
        raise ApiError(503, "NO_ROUTE", "Gateway routing is unavailable")
    config = gateway.gateway_config(app_id)
    if config is None:
        raise ApiError(404, "NO_ROUTE", "No active routing policy for this application")
    response.headers["Cache-Control"] = "no-store"
    return config
