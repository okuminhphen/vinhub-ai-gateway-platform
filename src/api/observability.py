"""F04 management API. Auth and storage are supplied by server dependencies."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Protocol
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StrictBool,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from src.api.deps import get_current_user, get_readable_app_ids
from src.config import get_settings
from src.db import is_postgres, open_postgres
from src.models.f02 import User
from src.models.observability import (
    Alert,
    AlertThreshold,
    AlertThresholdConfig,
    AlertThresholdPatch,
    AlertWindow,
    AttemptError,
    AttemptStatus,
    Identifier,
    MetricsSummary,
    ModelMetrics,
    QualityScore,
    RequestError,
    RequestHistoryPage,
    RequestStatus,
    RequestTrace,
    SafetyFlag,
    TraceDiagnosticReport,
)
from src.services.alert_delivery import Channel, configured_destinations
from src.services.observability import (
    InvalidCursorError,
    ProviderLookup,
    TraceStore,
    VersionedPricing,
    get_trace,
    metrics_by_model,
    metrics_summary,
    request_history,
)
from src.services.observability_access import (
    AppScope,
    CallerContext,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    read_scope,
    require_admin,
)
from src.services.trace_diagnostics import trace_diagnostics


class SourcesUnavailableError(RuntimeError):
    pass


class ObservabilityRoute(APIRoute):
    def get_route_handler(self) -> Callable:
        handle = super().get_route_handler()

        async def route(request: Request) -> Response:
            try:
                return await handle(request)
            except UnauthorizedError:
                return _error(401, "UNAUTHORIZED", "Authentication required or invalid credentials")
            except ForbiddenError:
                return _error(403, "FORBIDDEN", "Operation requires Platform Admin")
            except NotFoundError:
                return _error(404, "NOT_FOUND", "Resource not found")
            except (RequestValidationError, InvalidCursorError):
                return _error(422, "SCHEMA_VALIDATION_ERROR", "Invalid request parameters")
            except SourcesUnavailableError:
                return _error(503, "SERVICE_UNAVAILABLE", "Observability data is unavailable")

        return route


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": None}, "request_id": uuid4().hex},
    )


router = APIRouter(tags=["Observability"], route_class=ObservabilityRoute)


class AlertMonitorPort(Protocol):
    def create(self, config: AlertThresholdConfig) -> AlertThreshold: ...

    def update(self, threshold_id: str, patch: AlertThresholdPatch) -> AlertThreshold: ...

    def list_thresholds(self) -> tuple[AlertThreshold, ...]: ...

    def list_alerts(
        self,
        caller: CallerContext | None,
        application_id: str | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[Alert, ...]: ...

    def evaluate(self) -> tuple[Alert, ...]: ...


@dataclass(frozen=True)
class ObservabilitySources:
    store: TraceStore
    pricing: VersionedPricing
    application_exists: Callable[[str], bool]
    quality: tuple[QualityScore, ...] | Callable[[AppScope], Iterable[QualityScore]] = ()
    alerts: AlertMonitorPort | None = None
    provider_lookup: ProviderLookup = lambda _: {}


def get_caller(
    user: Annotated[User, Depends(get_current_user)],
    app_ids: Annotated[frozenset[str], Depends(get_readable_app_ids)],
) -> CallerContext:
    return CallerContext(role=user.role, application_ids=app_ids)


def get_sources(request: Request, caller: Annotated[CallerContext | None, Depends(get_caller)]) -> ObservabilitySources:
    if caller is None:
        raise UnauthorizedError
    sources = getattr(request.app.state, "observability_sources", None)
    if sources is None:
        raise SourcesUnavailableError
    return sources


_datetime = TypeAdapter(AwareDatetime)


class WindowFilters(BaseModel):
    application_id: Identifier | None = None
    start: AwareDatetime | None = Field(default=None, alias="from")
    end: AwareDatetime | None = Field(default=None, alias="to")

    @field_validator("start", "end", mode="before")
    @classmethod
    def parse_utc_boundary(cls, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Expected an ISO date or datetime")
        if "T" not in value:
            parsed = date.fromisoformat(value)
            return datetime.combine(parsed, time.min, UTC)
        try:
            return _datetime.validate_python(value).astimezone(UTC)
        except (ValidationError, OverflowError):
            raise ValueError("Expected an ISO datetime with a timezone") from None

    @model_validator(mode="after")
    def check_window(self) -> "WindowFilters":
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError("from must be earlier than to")
        return self


class MetricsFilters(WindowFilters):
    model_id: Identifier | None = None


class SummaryFilters(MetricsFilters):
    compare_model_id: Identifier | None = None


class HistoryFilters(MetricsFilters):
    status: RequestStatus | None = None
    fallback_used: bool | None = None
    error_code: RequestError | None = None
    attempt_status: AttemptStatus | None = None
    attempt_error_code: AttemptError | None = None
    safety_flag: SafetyFlag | None = None
    limit: int = Field(default=25, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=512)


Caller = Annotated[CallerContext | None, Depends(get_caller)]
Sources = Annotated[ObservabilitySources, Depends(get_sources)]


def _check_application(sources: ObservabilitySources, application_id: str | None) -> None:
    if application_id is not None and not sources.application_exists(application_id):
        raise NotFoundError


class TraceDiagnosticFilters(BaseModel):
    application_id: Identifier
    end: AwareDatetime
    window_hours: AlertWindow = 1

    @field_validator("window_hours", mode="before")
    @classmethod
    def parse_window_hours(cls, value: object) -> object:
        if isinstance(value, str) and value in {"1", "24"}:
            return int(value)
        return value

    @field_validator("end", mode="before")
    @classmethod
    def check_end(cls, value: object) -> datetime:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("Expected an ISO datetime with a timezone")
        end = _datetime.validate_python(value)
        try:
            end = end.astimezone(UTC)
            end - timedelta(days=2)
        except OverflowError:
            raise ValueError("Window is outside the supported UTC range") from None
        return end


@router.get("/metrics/trace-diagnostics")
def diagnostics(
    caller: Caller, sources: Sources, filters: Annotated[TraceDiagnosticFilters, Query()],
) -> TraceDiagnosticReport:
    read_scope(caller, filters.application_id)
    _check_application(sources, filters.application_id)
    return trace_diagnostics(
        sources.store, caller, filters.application_id, filters.end, filters.window_hours,
        now=datetime.now(UTC), retention_days=get_settings().f04_retention_days,
        provider_lookup=sources.provider_lookup,
    )


@router.get("/metrics/summary")
def summary(caller: Caller, sources: Sources, filters: Annotated[SummaryFilters, Query()]) -> MetricsSummary:
    _check_application(sources, filters.application_id)
    return metrics_summary(
        sources.store, caller, sources.pricing, provider_lookup=sources.provider_lookup, **filters.model_dump(),
    )


@router.get("/metrics/by-model")
def by_model(caller: Caller, sources: Sources, filters: Annotated[MetricsFilters, Query()]) -> list[ModelMetrics]:
    _check_application(sources, filters.application_id)
    quality = (
        sources.quality(read_scope(caller, filters.application_id))
        if callable(sources.quality)
        else sources.quality
    )
    return metrics_by_model(sources.store, caller, sources.pricing, quality=quality, **filters.model_dump())


@router.get("/requests")
def history(caller: Caller, sources: Sources, filters: Annotated[HistoryFilters, Query()]) -> RequestHistoryPage:
    _check_application(sources, filters.application_id)
    return request_history(sources.store, caller, sources.pricing, **filters.model_dump())


@router.get("/requests/{request_id}")
def trace_detail(request_id: Identifier, caller: Caller, sources: Sources) -> RequestTrace:
    return get_trace(sources.store, caller, sources.pricing, request_id)


def authorize_admin(caller: Caller) -> None:
    require_admin(caller)


def get_alert_monitor(sources: Sources) -> AlertMonitorPort:
    if sources.alerts is None:
        raise SourcesUnavailableError
    return sources.alerts


Alerts = Annotated[AlertMonitorPort, Depends(get_alert_monitor)]


@router.get("/admin/alert-thresholds", dependencies=[Depends(authorize_admin)])
def list_alert_thresholds(monitor: Alerts) -> tuple[AlertThreshold, ...]:
    return monitor.list_thresholds()


@router.post("/admin/alert-thresholds", dependencies=[Depends(authorize_admin)], status_code=201)
def create_alert_threshold(config: AlertThresholdConfig, sources: Sources, monitor: Alerts) -> AlertThreshold:
    _check_application(sources, config.application_id)
    return monitor.create(config)


@router.patch("/admin/alert-thresholds/{threshold_id}", dependencies=[Depends(authorize_admin)])
def update_alert_threshold(threshold_id: Identifier, patch: AlertThresholdPatch, monitor: Alerts) -> AlertThreshold:
    return monitor.update(threshold_id, patch)


@router.post("/admin/alerts/evaluate", dependencies=[Depends(authorize_admin)])
def evaluate_alerts(monitor: Alerts) -> tuple[Alert, ...]:
    return monitor.evaluate()


@router.get("/alerts")
def list_alerts(
    caller: Caller,
    sources: Sources,
    monitor: Alerts,
    filters: Annotated[WindowFilters, Query()],
) -> tuple[Alert, ...]:
    _check_application(sources, filters.application_id)
    return monitor.list_alerts(caller, **filters.model_dump())


class AlertDestinationInput(BaseModel):
    model_config = {"extra": "forbid"}
    channel: Channel
    destination_ref: Identifier
    enabled: StrictBool


def _delivery_url(application_id: str, readable: frozenset[str]) -> str:
    if application_id not in readable:
        raise NotFoundError
    url = get_settings().database_url
    if not is_postgres(url):
        raise SourcesUnavailableError
    return url


@router.get("/admin/applications/{application_id}/alert-deliveries", dependencies=[Depends(authorize_admin)])
def list_deliveries(
    application_id: Identifier, response: Response, readable: Annotated[frozenset[str], Depends(get_readable_app_ids)],
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with open_postgres(_delivery_url(application_id, readable)) as conn:
        rows = conn.execute("""
            SELECT alert_id, channel, status, attempts, error_code
            FROM f04_alert_deliveries WHERE application_id = %s
            ORDER BY next_at DESC, alert_id DESC LIMIT 200
        """, (application_id,)).fetchall()
    return {"items": rows}


@router.get("/admin/applications/{application_id}/alert-destinations", dependencies=[Depends(authorize_admin)])
def read_destinations(
    application_id: Identifier, response: Response, readable: Annotated[frozenset[str], Depends(get_readable_app_ids)],
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with open_postgres(_delivery_url(application_id, readable)) as conn:
        enabled = {(row["channel"], row["destination_ref"]) for row in conn.execute("""
            SELECT channel, destination_ref FROM f04_alert_destinations WHERE application_id = %s
        """, (application_id,))}
    return {"items": [{"channel": channel, "destination_ref": ref, "enabled": (channel, ref) in enabled}
                      for channel in ("email", "slack") for ref in sorted(configured_destinations(channel))]}


@router.patch("/admin/applications/{application_id}/alert-destinations", dependencies=[Depends(authorize_admin)])
def set_destination(
    application_id: Identifier, body: AlertDestinationInput, response: Response,
    readable: Annotated[frozenset[str], Depends(get_readable_app_ids)],
    user: Annotated[User, Depends(get_current_user)],
) -> AlertDestinationInput:
    response.headers["Cache-Control"] = "no-store"
    url = _delivery_url(application_id, readable)
    if body.destination_ref not in configured_destinations(body.channel):
        raise NotFoundError
    with open_postgres(url) as conn:
        if body.enabled:
            conn.execute("""
                INSERT INTO f04_alert_destinations (application_id, channel, destination_ref, actor_id)
                VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING
            """, (application_id, body.channel, body.destination_ref, user.id))
        else:
            conn.execute("""
                DELETE FROM f04_alert_destinations WHERE application_id = %s AND channel = %s AND destination_ref = %s
            """, (application_id, body.channel, body.destination_ref))
            conn.execute("""
                UPDATE f04_alert_deliveries SET status = 'failed', error_code = 'DESTINATION_DISABLED'
                WHERE application_id = %s AND channel = %s AND destination_ref = %s
                    AND status IN ('pending', 'retry_wait')
            """, (application_id, body.channel, body.destination_ref))
    return body
