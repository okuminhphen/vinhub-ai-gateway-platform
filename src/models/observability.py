"""Metadata-only input for F04-06 through F04-08."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    computed_field,
    field_validator,
    model_validator,
)

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
Usd = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
CacheStatus = Literal["hit", "miss", "bypass"]
CacheBypassReason = Literal["disabled", "egress_denied", "preview", "client", "safety", "pii", "safety_check", "store_unavailable", "experiment"]
RequestStatus = Literal["success", "error", "cancelled"]
AttemptStatus = Literal["success", "timeout", "error", "cancelled"]
RequestError = Literal[
    "PROVIDER_ERROR", "NO_ROUTE", "GATEWAY_TIMEOUT", "INTERNAL_ERROR",
    "OUTPUT_TOKEN_LIMIT", "EMPTY_COMPLETION", "SAFETY_BLOCKED",
]
# SIMULATED_TIMEOUT chỉ xuất hiện khi bật fault injection của demo local.
AttemptError = Literal[
    "PROVIDER_ERROR", "ATTEMPT_TIMEOUT", "SIMULATED_TIMEOUT", "INTERNAL_ERROR", "OUTPUT_TOKEN_LIMIT", "EMPTY_COMPLETION",
    "PROVIDER_RATE_LIMITED", "PROVIDER_SERVER_ERROR", "PROVIDER_CONNECTION_ERROR", "PROVIDER_BAD_REQUEST",
    "PROVIDER_AUTH_ERROR", "PROVIDER_CONTENT_REJECTED",
]
# Allowlist cờ an toàn được phép lưu trong trace. Thêm giá trị mới ở đây và ở nhãn của dashboard.
SafetyFlag = Literal["prompt_injection"]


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


DEFAULT_RETENTION_DAYS = 30

DiagnosticStage = Literal["classifier", "primary", "fallback", "guardrail", "unknown"]
DiagnosticCategory = Literal["provider", "request", "safety", "simulation"]
DiagnosticStatus = Literal["increased", "below_threshold", "insufficient_sample", "incomplete_data"]


class DiagnosticCounts(BaseModel):
    events: NonNegativeInt
    denominator: NonNegativeInt

    @computed_field
    @property
    def rate(self) -> float | None:
        return self.events / self.denominator if self.denominator else None


class DiagnosticWindow(BaseModel):
    start: AwareDatetime
    end: AwareDatetime
    traces_read: NonNegativeInt
    truncated: bool
    complete: bool


class DiagnosticGroup(BaseModel):
    category: DiagnosticCategory
    stage: DiagnosticStage
    model_id: Identifier | None
    provider_id: Identifier | None
    provider_name: str | None
    signal: str
    denominator_kind: Literal["attempt", "request"]
    current: DiagnosticCounts
    baseline: DiagnosticCounts
    delta_pp: float | None
    affected_requests: NonNegativeInt
    recovered_requests: NonNegativeInt
    trace_ids: Annotated[tuple[Identifier, ...], Field(max_length=5)]
    status: DiagnosticStatus


class TraceDiagnosticReport(BaseModel):
    application_id: Identifier
    current: DiagnosticWindow
    baseline: DiagnosticWindow
    groups: list[DiagnosticGroup]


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
    confidence: Annotated[float, Field(ge=0, le=1)] | None


class RoutingMetadata(TraceMetadata):
    selected_model: Identifier
    actual_model: Identifier | None = None
    policy_version: Identifier
    # Only known, pre-reviewed text may enter this field. Extend with the F01 adapter.
    reason: Literal[
        "Hard reasoning task; quality-first policy",
        "Difficulty-based routing",
        "Policy default for uncertain prompt",
        "Model specified by caller",
        "Small LLM classification",
        "Low classifier confidence; policy safe route",
    ] | None = None
    fallback_models: tuple[Identifier, ...] = ()
    difficulty_source: Literal["explicit"] | None = None

    @model_validator(mode="after")
    def restore_explicit_source(self) -> "RoutingMetadata":
        # Trace cũ và cột routing_reason PostgreSQL đã lưu nguyên nhân này.
        if self.reason == "Model specified by caller":
            object.__setattr__(self, "difficulty_source", "explicit")
        return self


class RequestAttempt(TraceMetadata):
    model_id: Identifier
    attempt_number: Annotated[int, Field(strict=True, ge=1)]
    dispatched_at: AwareDatetime
    status: AttemptStatus
    latency_ms: NonNegativeInt | None = None
    usage: TokenUsage | None = None
    estimated_cost_usd: Usd | None = None
    error_code: AttemptError | None = None
    model_price_id: Annotated[int, Field(gt=0)] | None = None


class ExperimentAttribution(TraceMetadata):
    experiment_id: str
    assigned_arm: Literal["A", "B"]
    served_arm: Literal["A", "B"]
    served_policy_version: str
    served_config_hash: str
    mismatch_reason: str | None = None



class RequestTrace(TraceMetadata):
    id: Identifier
    application_id: Identifier
    created_at: AwareDatetime
    status: RequestStatus
    classification: Classification | None = None
    routing: RoutingMetadata | None = None
    attempts: tuple[RequestAttempt, ...] = ()
    # Lượt gọi LLM phụ (classifier) cùng request: tính vào chi phí, không thuộc chuỗi fallback.
    auxiliary_calls: tuple[RequestAttempt, ...] = ()
    usage: TokenUsage | None = None
    estimated_cost_usd: Usd | None = None
    latency_ms: NonNegativeInt | None = None
    fallback_used: bool = False
    pii_masked_count: NonNegativeInt | None = None
    error_code: RequestError | None = None
    cache: CacheStatus | None = None
    cache_bypass_reason: CacheBypassReason | None = None
    cache_source_request_id: Identifier | None = None
    safety_flags: tuple[SafetyFlag, ...] = ()
    experiment: ExperimentAttribution | None = None

    @field_validator("safety_flags")
    @classmethod
    def unique_safety_flags(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(value))

    @model_validator(mode="after")
    def check_attempt_sequence(self) -> "RequestTrace":
        for calls in (self.attempts, self.auxiliary_calls):
            if any(call.attempt_number != index for index, call in enumerate(calls, 1)):
                raise ValueError("Attempts must be ordered consecutively from 1")
        if self.cache == "hit":
            if (
                self.status != "success" or self.usage is not None or self.billable_calls or self.fallback_used
                or self.estimated_cost_usd != 0 or not self.routing or not self.routing.actual_model
                or self.cache_source_request_id in (None, self.id)
            ):
                raise ValueError("Invalid cache hit trace")
        elif self.cache_source_request_id is not None:
            raise ValueError("Only cache hits link to a source trace")
        if (self.cache == "bypass") != (self.cache_bypass_reason is not None):
            raise ValueError("Cache bypass requires a reason")
        return self

    @property
    def billable_calls(self) -> tuple[RequestAttempt, ...]:
        """Mọi lượt gọi model phát sinh chi phí cho request này."""
        return self.attempts + self.auxiliary_calls


class ModelPrice(TraceMetadata):
    id: Annotated[int, Field(gt=0)] | None = None
    model_id: Identifier
    effective_from: AwareDatetime
    effective_to: AwareDatetime | None = None
    input_usd_per_million: Usd
    output_usd_per_million: Usd

    @model_validator(mode="after")
    def check_period(self) -> "ModelPrice":
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("Price end must be after its start")
        return self


class QualityScore(TraceMetadata):
    application_id: Identifier
    model_id: Identifier
    score: Annotated[float, Field(allow_inf_nan=False)]
    source: Identifier
    source_type: Literal["fixture", "live", "imported_benchmark"] | None = None


class MeasurementCoverage(BaseModel):
    available: int
    total: int


class AttemptCoverage(BaseModel):
    tokens: MeasurementCoverage
    cost_attempts: MeasurementCoverage


class MetricsCoverage(AttemptCoverage):
    cost_requests: MeasurementCoverage
    latency: MeasurementCoverage


class MetricsMeasurements(BaseModel):
    total_requests: int
    total_attempts: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    total_cost_usd: Decimal | None
    average_cost_usd: Decimal | None
    average_latency_ms: float | None
    p50_latency_ms: int | None
    p95_latency_ms: int | None
    coverage: MetricsCoverage


class DailyRequests(BaseModel):
    date: date
    total_requests: int


class DailyMetrics(DailyRequests):
    total_cost_usd: Decimal | None
    total_tokens: int | None
    error_rate: float
    p95_latency_ms: int | None
    coverage: MetricsCoverage


class ProviderMetrics(BaseModel):
    provider_id: str | None
    provider_name: str | None
    total_attempts: int
    total_tokens: int | None
    total_cost_usd: Decimal | None
    coverage: AttemptCoverage


class ModelDistributionEntry(BaseModel):
    model_id: str | None
    request_count: int


class CacheLatency(BaseModel):
    p50_latency_ms: int | None
    p95_latency_ms: int | None


class CacheMetrics(BaseModel):
    hits: int
    misses: int
    bypasses: int
    hit_rate: float | None
    hit_latency: CacheLatency
    miss_latency: CacheLatency


class RoutingDistributionEntry(BaseModel):
    difficulty: Literal["easy", "medium", "hard"] | None
    model_id: str | None
    request_count: int


class CostComparison(BaseModel):
    """Ước tính nếu cùng các request chỉ dùng một model; hai tổng tiền tính trên cùng tập request."""

    model_id: str | None
    is_default: bool
    candidate_model_ids: list[str]
    estimated_cost_usd: Decimal | None
    actual_cost_usd: Decimal | None
    coverage: MeasurementCoverage
    estimated: Literal[True] = True
    ignores_output_token_difference: Literal[True] = True


class MetricsSummary(MetricsMeasurements):
    classifier_cost_usd: Decimal | None
    classifier_cost_coverage: MeasurementCoverage
    routing_distribution: list[RoutingDistributionEntry]
    cost_comparison: CostComparison
    cache: CacheMetrics
    successful_requests: int
    error_count: int
    cancelled_count: int
    fallback_count: int
    success_rate: float | None
    error_rate: float | None
    fallback_rate: float | None
    model_distribution: list[ModelDistributionEntry]
    daily_requests: list[DailyRequests]
    daily_metrics: list[DailyMetrics]
    provider_breakdown: list[ProviderMetrics]


class ModelMetrics(MetricsMeasurements):
    model_id: str
    successful_attempts: int
    failed_count: int
    timeout_count: int
    cancelled_count: int
    error_rate: float | None
    quality: list[QualityScore] | None


class RequestHistoryItem(BaseModel):
    id: str
    application_id: str
    created_at: datetime
    status: RequestStatus
    routing: RoutingMetadata | None
    latency_ms: int | None
    estimated_cost_usd: Decimal | None
    fallback_used: bool
    error_code: RequestError | None
    cache: CacheStatus | None = None
    cache_bypass_reason: CacheBypassReason | None = None
    cache_source_request_id: Identifier | None = None


class RequestHistoryPage(BaseModel):
    items: list[RequestHistoryItem]
    next_cursor: str | None


class RequestCursor(TraceMetadata):
    created_at: AwareDatetime
    id: Identifier


AlertMetric = Literal["total_cost_usd", "p95_latency_ms"]
AlertUnit = Literal["USD", "ms"]
PositiveThreshold = Annotated[Decimal, Field(gt=0, allow_inf_nan=False, max_digits=18, decimal_places=8)]


def _require_whole_hours(value: object) -> object:
    if type(value) is not int:
        raise ValueError("Expected a whole number of hours")
    return value


AlertWindow = Annotated[Literal[1, 24], BeforeValidator(_require_whole_hours)]


def alert_unit(metric: AlertMetric) -> AlertUnit:
    return "USD" if metric == "total_cost_usd" else "ms"


class AlertThresholdConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metric: AlertMetric
    threshold: PositiveThreshold
    application_id: Identifier | None = None
    window_hours: AlertWindow = 1
    enabled: StrictBool = True


class AlertThresholdPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    threshold: PositiveThreshold | None = None
    window_hours: AlertWindow | None = None
    enabled: StrictBool | None = None

    @model_validator(mode="after")
    def require_changes(self) -> "AlertThresholdPatch":
        changes = self.model_dump(exclude_unset=True)
        if not changes or None in changes.values():
            raise ValueError("Supply at least one threshold field with a value")
        return self


class AlertThreshold(AlertThresholdConfig):
    id: Identifier
    version: int
    effective_from: AwareDatetime

    @computed_field
    @property
    def unit(self) -> AlertUnit:
        return alert_unit(self.metric)


class Alert(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: Identifier
    threshold_id: Identifier
    threshold_version: int
    metric: AlertMetric
    application_id: Identifier | None
    threshold: PositiveThreshold
    measured_value: Usd
    window_start: AwareDatetime
    window_end: AwareDatetime
    created_at: AwareDatetime

    @computed_field
    @property
    def unit(self) -> AlertUnit:
        return alert_unit(self.metric)
