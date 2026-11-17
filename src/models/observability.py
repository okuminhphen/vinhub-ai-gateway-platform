"""Metadata-only input for F04-06 through F04-08."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
Usd = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
RequestStatus = Literal["success", "error", "cancelled"]
AttemptStatus = Literal["success", "timeout", "error", "cancelled"]
RequestError = Literal["PROVIDER_ERROR", "NO_ROUTE", "GATEWAY_TIMEOUT", "INTERNAL_ERROR"]
AttemptError = Literal["PROVIDER_ERROR", "ATTEMPT_TIMEOUT", "INTERNAL_ERROR"]


class TraceMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, hide_input_in_errors=True)

    @field_validator("created_at", "dispatched_at", "effective_from", "effective_to", mode="before", check_fields=False)
    @classmethod
    def require_datetime(cls, value: object) -> object:
        if value is None or isinstance(value, datetime):
            return value
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("Expected an ISO datetime with a timezone")
        return value

    @field_validator("created_at", "dispatched_at", "effective_from", "effective_to", check_fields=False)
    @classmethod
    def normalize_to_utc(cls, value: datetime | None) -> datetime | None:
        try:
            return value.astimezone(UTC) if value is not None else None
        except OverflowError:
            raise ValueError("Timestamp is outside the supported UTC range") from None


class TokenUsage(TraceMetadata):
    prompt_tokens: NonNegativeInt
    completion_tokens: NonNegativeInt
    total_tokens: NonNegativeInt

    @model_validator(mode="after")
    def check_total(self) -> "TokenUsage":
        if self.total_tokens != self.prompt_tokens + self.completion_tokens:
            raise ValueError("Total tokens must equal prompt plus completion tokens")
        return self


class Classification(TraceMetadata):
    task_type: Identifier
    difficulty: Literal["easy", "medium", "hard"]
    confidence: Annotated[float, Field(ge=0, le=1)]


class RoutingMetadata(TraceMetadata):
    selected_model: Identifier
    actual_model: Identifier | None = None
    policy_version: Identifier
    # Only known, pre-reviewed text may enter this field. Extend with the F01 adapter.
    reason: Literal["Hard reasoning task; quality-first policy"] | None = None
    fallback_models: tuple[Identifier, ...] = ()


class RequestAttempt(TraceMetadata):
    model_id: Identifier
    attempt_number: Annotated[int, Field(strict=True, ge=1)]
    dispatched_at: AwareDatetime
    status: AttemptStatus
    latency_ms: NonNegativeInt | None = None
    usage: TokenUsage | None = None
    estimated_cost_usd: Usd | None = None
    error_code: AttemptError | None = None


class RequestTrace(TraceMetadata):
    id: Identifier
    application_id: Identifier
    created_at: AwareDatetime
    status: RequestStatus
    classification: Classification | None = None
    routing: RoutingMetadata | None = None
    attempts: tuple[RequestAttempt, ...] = ()
    usage: TokenUsage | None = None
    estimated_cost_usd: Usd | None = None
    latency_ms: NonNegativeInt | None = None
    fallback_used: bool = False
    pii_masked_count: NonNegativeInt | None = None
    error_code: RequestError | None = None

    @model_validator(mode="after")
    def check_attempt_sequence(self) -> "RequestTrace":
        if any(attempt.attempt_number != index for index, attempt in enumerate(self.attempts, 1)):
            raise ValueError("Attempts must be ordered consecutively from 1")
        return self
