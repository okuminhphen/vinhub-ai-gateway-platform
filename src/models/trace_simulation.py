"""Pydantic contracts for FR-010 quantitative trace simulation and failure diagnostics."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from src.models.observability import Identifier, MeasurementCoverage, Usd
from src.services.smart_routing.contracts import SmartRoutingObjective

ScenarioKind = Literal["baseline", "smart_routing", "fixed_model"]
ParetoStatus = Literal["frontier", "dominated", "excluded"]
ParetoExclusion = Literal["MISSING_METRIC", "INCOMPLETE_COVERAGE", "NO_ELIGIBLE_ROUTE"]
ParetoQualityAxis = Literal["f05_quality_score", "expected_suitability", "none"]

FailureStage = Literal[
    "guardrail_safety",
    "router_jev",
    "candidate_filter",
    "provider_execution",
    "fallback_budget",
    "degradation_drift",
]
Severity = Literal["critical", "high", "medium", "low"]
SuggestedActionType = Literal[
    "block_model",
    "add_fallback",
    "adjust_weights",
    "raise_cost_cap",
    "inspect_provider",
    "review_guardrail",
]


class _UtcModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    @field_validator("start", "end", "window_start", "window_end", "baseline_start", "baseline_end", check_fields=False)
    @classmethod
    def _normalize_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


class SimulationScenarioInput(_UtcModel):
    """One candidate routing configuration to evaluate counterfactually on real traces."""

    id: Identifier
    name: str = Field(min_length=1, max_length=120)
    kind: ScenarioKind
    objective: SmartRoutingObjective | None = None
    fixed_model_id: Identifier | None = None
    blocked_model_ids: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def _validate_kind(self) -> SimulationScenarioInput:
        if self.kind == "smart_routing" and self.objective is None:
            raise ValueError("smart_routing scenario requires an objective")
        if self.kind == "fixed_model" and self.fixed_model_id is None:
            raise ValueError("fixed_model scenario requires fixed_model_id")
        if self.kind == "baseline" and (self.objective is not None or self.fixed_model_id is not None):
            raise ValueError("baseline scenario does not accept objective or fixed_model_id")
        return self


class TraceSimulationRequest(_UtcModel):
    """Request payload for running counterfactual policy simulation on F04 traces."""

    application_id: Identifier | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    policy_version: Identifier | None = None
    sample_limit: Annotated[int, Field(ge=1, le=5000)] = 2000
    include_default_presets: bool = True
    scenarios: tuple[SimulationScenarioInput, ...] = Field(default=(), max_length=12)

    @model_validator(mode="after")
    def _validate_window_and_ids(self) -> TraceSimulationRequest:
        if self.start is not None and self.end is not None and self.end <= self.start:
            raise ValueError("end must be after start")
        if self.start is not None and self.end is not None and (self.end - self.start).days > 30:
            raise ValueError("Simulation window cannot exceed 30 days")
        seen = set()
        for scenario in self.scenarios:
            if scenario.id in seen:
                raise ValueError(f"Duplicate scenario id: {scenario.id}")
            seen.add(scenario.id)
        return self


class ExcludedTraceCounts(_UtcModel):
    cache_hit: int = Field(default=0, ge=0)
    simulated_timeout: int = Field(default=0, ge=0)
    cancelled: int = Field(default=0, ge=0)
    guardrail_blocked: int = Field(default=0, ge=0)
    explicit_model: int = Field(default=0, ge=0)
    missing_usage: int = Field(default=0, ge=0)


class ScenarioCoverage(_UtcModel):
    cost: MeasurementCoverage
    latency: MeasurementCoverage
    quality: MeasurementCoverage
    suitability: MeasurementCoverage
    jev_decisions: MeasurementCoverage


class SimulatedModelCount(_UtcModel):
    model_id: str
    request_count: int = Field(ge=0)
    share: float = Field(ge=0, le=1)


class ScenarioMetrics(_UtcModel):
    total_cost_usd: Usd | None = None
    average_cost_usd: Usd | None = None
    average_latency_ms: float | None = Field(default=None, ge=0)
    p50_latency_ms: int | None = Field(default=None, ge=0)
    p95_latency_ms: int | None = Field(default=None, ge=0)
    quality_score: float | None = Field(default=None, ge=0, le=1)
    quality_source: str | None = None
    expected_suitability: float | None = Field(default=None, ge=0, le=1)
    estimated_error_rate: float | None = Field(default=None, ge=0, le=1)
    fallback_risk_rate: float | None = Field(default=None, ge=0, le=1)
    no_route_count: int = Field(default=0, ge=0)
    model_distribution: tuple[SimulatedModelCount, ...] = ()
    coverage: ScenarioCoverage
    measurement_mode: Literal["measured", "estimated"]


class ScenarioDelta(_UtcModel):
    cost_delta_usd: Decimal | None = None
    cost_delta_pct: float | None = None
    p95_latency_delta_ms: int | None = None
    quality_delta: float | None = None
    suitability_delta: float | None = None
    error_rate_delta: float | None = None


class SimulatedParetoPoint(_UtcModel):
    scenario_id: str
    name: str
    kind: ScenarioKind
    is_baseline: bool = False
    configuration: str
    objective: SmartRoutingObjective | None = None
    fixed_model_id: str | None = None
    blocked_model_ids: tuple[str, ...] = ()
    metrics: ScenarioMetrics
    delta_vs_baseline: ScenarioDelta | None = None
    status: ParetoStatus
    dominated_by: tuple[str, ...] = ()
    exclusions: tuple[ParetoExclusion, ...] = ()


class TraceSimulationResponse(_UtcModel):
    application_id: str | None
    window_start: AwareDatetime
    window_end: AwareDatetime
    policy_version: str | None = None
    scanned_traces: int = Field(ge=0)
    eligible_traces: int = Field(ge=0)
    excluded_trace_counts: ExcludedTraceCounts
    truncated: bool = False
    pareto_quality_axis: ParetoQualityAxis
    assumptions: tuple[str, ...] = ()
    available_models: tuple[str, ...] = ()
    points: tuple[SimulatedParetoPoint, ...] = ()


class FailureSlice(_UtcModel):
    application_id: str | None = None
    model_id: str | None = None
    provider_id: str | None = None
    policy_version: str | None = None
    error_code: str | None = None
    exclusion_reason: str | None = None


class SuggestedFix(_UtcModel):
    label: str
    action_type: SuggestedActionType
    rationale: str
    simulation_scenario: SimulationScenarioInput | None = None


class FailureHotspot(_UtcModel):
    hotspot_id: str
    stage: FailureStage
    severity: Severity
    title: str
    summary: str
    slice: FailureSlice
    affected_requests: int = Field(ge=1)
    share_of_requests: float = Field(ge=0, le=1)
    wasted_cost_usd: Usd = Decimal("0")
    wasted_latency_ms: int = Field(default=0, ge=0)
    baseline_value: float | None = None
    current_value: float | None = None
    metric_unit: str | None = None
    impact_score: float = Field(ge=0)
    evidence_trace_ids: tuple[str, ...] = ()
    suggested_fix: SuggestedFix | None = None


class StageSummary(_UtcModel):
    stage: FailureStage
    affected_requests: int = Field(ge=0)
    share_of_requests: float = Field(ge=0, le=1)
    wasted_cost_usd: Usd = Decimal("0")
    hotspot_count: int = Field(ge=0)


class TraceDiagnosticsResponse(_UtcModel):
    application_id: str | None
    window_start: AwareDatetime
    window_end: AwareDatetime
    baseline_start: AwareDatetime
    baseline_end: AwareDatetime
    policy_version: str | None = None
    scanned_traces: int = Field(ge=0)
    baseline_traces: int = Field(ge=0)
    overall_error_rate: float | None = Field(default=None, ge=0, le=1)
    overall_fallback_rate: float | None = Field(default=None, ge=0, le=1)
    total_wasted_cost_usd: Usd = Decimal("0")
    stage_summaries: tuple[StageSummary, ...] = ()
    hotspots: tuple[FailureHotspot, ...] = ()
    truncated: bool = False


class CreateDraftFromSimulationRequest(_UtcModel):
    """Admin-only request to materialize a simulated smart_routing scenario into an F03 Policy Draft."""

    scenario_id: Identifier
    name: str = Field(min_length=1, max_length=200)
    objective: SmartRoutingObjective
    blocked_model_ids: tuple[Identifier, ...] = ()
    reason: str = Field(min_length=3, max_length=500)
    policy_id: Identifier | None = None
