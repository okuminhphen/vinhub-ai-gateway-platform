"""Contracts for Dynamic Capability-aware Zero-shot Smart Routing (Jev Decision Model).

All schemas keep Jev selection probability strictly separate from measured answer
quality, and represent unknown capabilities/metrics explicitly as None.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RoutingStrategy = Literal[
    "balanced",
    "cost_optimized",
    "quality_optimized",
    "latency_optimized",
    "custom",
]

DecisionSource = Literal[
    "irt_router",
    "tool_loop",
    "jev",
    "single_candidate",
    "deterministic_fallback",
    "explicit_model",
]

Modality = Literal["text", "vision", "audio"]


class ModelCapabilityFlags(BaseModel):
    """Normalized capability flags; None explicitly means unknown/unverified."""

    model_config = ConfigDict(frozen=True)

    text: bool | None = True
    vision: bool | None = None
    audio: bool | None = None
    function_calling: bool | None = None
    structured_output: bool | None = None
    reasoning: bool | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)


class ModelPricingInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    currency: str = "USD"
    input_per_million_tokens: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    output_per_million_tokens: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)


class ModelPerformanceInfo(BaseModel):
    """Historical observed telemetry. Never fabricated; None when unobserved."""

    model_config = ConfigDict(frozen=True)

    average_latency_ms: float | None = Field(default=None, ge=0)
    p95_latency_ms: float | None = Field(default=None, ge=0)
    success_rate: float | None = Field(default=None, ge=0, le=1)
    quality_score: float | None = Field(default=None, ge=0, le=1)
    sample_count: int = Field(default=0, ge=0)


class ModelCapabilityProfile(BaseModel):
    """Normalized model capability profile (never contains credentials/secrets)."""

    model_config = ConfigDict(frozen=True)

    model_id: str
    model_name: str
    display_name: str
    provider_id: str
    provider: str
    provider_kind: Literal["external", "internal"] = "external"
    description: str | None = None
    enabled: bool = True
    status: Literal["available", "disabled", "degraded"] = "available"
    capabilities: ModelCapabilityFlags = Field(default_factory=ModelCapabilityFlags)
    pricing: ModelPricingInfo = Field(default_factory=ModelPricingInfo)
    performance: ModelPerformanceInfo = Field(default_factory=ModelPerformanceInfo)
    metadata_source: str = "catalog"
    metadata_updated_at: datetime | None = None


class SmartRoutingObjective(BaseModel):
    """Policy-level dynamic routing objective (replaces static tier mappings)."""

    model_config = ConfigDict(frozen=True)

    strategy: RoutingStrategy = "balanced"
    suitability_weight: float = Field(default=0.7, ge=0, le=1)
    cost_weight: float = Field(default=0.2, ge=0, le=1)
    latency_weight: float = Field(default=0.1, ge=0, le=1)
    allowed_model_ids: tuple[str, ...] = ()
    allowed_provider_ids: tuple[str, ...] = ()
    max_estimated_cost_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    min_selection_probability: float | None = Field(default=None, ge=0, le=1)
    explicit_fallback_models: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_weights(self) -> SmartRoutingObjective:
        total = self.suitability_weight + self.cost_weight + self.latency_weight
        if total <= 0:
            raise ValueError("Sum of routing objective weights must be greater than 0")
        return self

    def normalized_weights(self) -> tuple[float, float, float]:
        if self.strategy == "cost_optimized":
            return (0.30, 0.55, 0.15)
        if self.strategy == "quality_optimized":
            return (0.75, 0.15, 0.10)
        if self.strategy == "latency_optimized":
            return (0.30, 0.15, 0.55)
        if self.strategy == "balanced":
            return (0.70, 0.20, 0.10)
        total = self.suitability_weight + self.cost_weight + self.latency_weight
        return (
            self.suitability_weight / total,
            self.cost_weight / total,
            self.latency_weight / total,
        )


class RequestMetadata(BaseModel):
    """Deterministically extracted request properties (no LLM call)."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    application_id: str
    input_tokens: int = Field(ge=0)
    expected_output_tokens: int = Field(ge=1)
    max_output_tokens: int | None = Field(default=None, gt=0)
    has_tools: bool = False
    has_images: bool = False
    has_audio: bool = False
    requires_structured_output: bool = False
    requested_modalities: tuple[Modality, ...] = ("text",)
    stream: bool = False
    tool_names: tuple[str, ...] = ()


class ExcludedCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    reason: str


class CandidateFilterResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    eligible_models: tuple[ModelCapabilityProfile, ...]
    excluded_models: tuple[ExcludedCandidate, ...]


class JevDecisionResult(BaseModel):
    """Provider-independent normalized output from Jev Decision Model.

    Note: `selection_probability` is relative selection preference among candidates,
    NOT response accuracy or predicted answer quality.
    """

    model_config = ConfigDict(frozen=True)

    decision_model: str = "jev"
    selected_model: str | None = None
    selection_probability: float | None = Field(default=None, ge=0, le=1)
    candidate_probabilities: dict[str, float] = Field(default_factory=dict)
    confidence: float | None = Field(default=None, ge=0, le=1)
    routing_latency_ms: int = Field(default=0, ge=0)
    routing_cost_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    status: Literal["success", "timeout", "error", "invalid_response", "unconfigured"] = "success"
    error: str | None = None


class DecisionDetail(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: DecisionSource
    selection_probability: float | None = Field(default=None, ge=0, le=1)
    candidate_probabilities: dict[str, float] = Field(default_factory=dict)
    candidate_count: int = Field(ge=0)
    eligible_models: tuple[str, ...] = ()
    policy_version: str | None = None
    estimated_cost_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)
    predicted_latency_ms: float | None = Field(default=None, ge=0)
    measured_quality_score: float | None = Field(default=None, ge=0, le=1)
    routing_cost_usd: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)


class FinalRoutingDecision(BaseModel):
    """Normalized routing decision contract (Section 15)."""

    model_config = ConfigDict(frozen=True)

    request_id: str
    application_id: str
    strategy: str = "dynamic_jev_routing"
    selected_model: str
    selected_provider: str
    fallback_models: tuple[str, ...] = ()
    decision: DecisionDetail
    decision_reasons: tuple[str, ...] = ()
    excluded_models: tuple[ExcludedCandidate, ...] = ()
    routing_latency_ms: int = Field(default=0, ge=0)
    status: Literal["success", "fallback", "error"] = "success"
