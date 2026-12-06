"""Deterministic Policy-Constrained Candidate Filtering (Section 9).

Filters all registered models using hard constraints BEFORE Jev is ever called.
Jev can never see or select a model excluded by hard policy or technical constraints.
"""

from __future__ import annotations

from collections.abc import Collection
from decimal import Decimal

from src.services.smart_routing.contracts import (
    CandidateFilterResult,
    ExcludedCandidate,
    ModelCapabilityProfile,
    RequestMetadata,
    SmartRoutingObjective,
)

_ONE_MILLION = Decimal(1_000_000)


def estimate_request_cost_usd(
    profile: ModelCapabilityProfile,
    request: RequestMetadata,
) -> Decimal | None:
    """Estimated cost = input_tokens * price_in + expected_output_tokens * price_out.

    Returns None when pricing metadata is missing. Never claimed as exact billed cost.
    """
    p_in = profile.pricing.input_per_million_tokens
    p_out = profile.pricing.output_per_million_tokens
    if p_in is None or p_out is None:
        return None
    cost = (
        Decimal(request.input_tokens) * p_in
        + Decimal(request.expected_output_tokens) * p_out
    ) / _ONE_MILLION
    return cost.quantize(Decimal("0.00000001"))


def filter_candidates(
    profiles: list[ModelCapabilityProfile],
    request: RequestMetadata,
    objective: SmartRoutingObjective,
    *,
    allow_external_egress: bool = True,
    blocked_model_ids: Collection[str] = (),
    circuit_open_providers: Collection[str] = (),
    available_provider_ids: Collection[str] | None = None,
    available_model_ids: Collection[str] | None = None,
) -> CandidateFilterResult:
    eligible: list[ModelCapabilityProfile] = []
    excluded: list[ExcludedCandidate] = []
    blocked_set = set(blocked_model_ids)
    open_circuits = set(circuit_open_providers)
    allowed_models = set(objective.allowed_model_ids)
    allowed_providers = set(objective.allowed_provider_ids)
    available_providers = set(available_provider_ids) if available_provider_ids is not None else None
    available_models = set(available_model_ids) if available_model_ids is not None else None

    for profile in profiles:
        reason = _check_hard_constraints(
            profile,
            request,
            objective,
            allow_external_egress=allow_external_egress,
            blocked_set=blocked_set,
            open_circuits=open_circuits,
            allowed_models=allowed_models,
            allowed_providers=allowed_providers,
            available_providers=available_providers,
            available_models=available_models,
        )
        if reason is not None:
            excluded.append(ExcludedCandidate(model_id=profile.model_id, reason=reason))
        else:
            eligible.append(profile)

    return CandidateFilterResult(
        eligible_models=tuple(eligible),
        excluded_models=tuple(excluded),
    )


def _check_hard_constraints(
    profile: ModelCapabilityProfile,
    request: RequestMetadata,
    objective: SmartRoutingObjective,
    *,
    allow_external_egress: bool,
    blocked_set: set[str],
    open_circuits: set[str],
    allowed_models: set[str],
    allowed_providers: set[str],
    available_providers: set[str] | None,
    available_models: set[str] | None = None,
) -> str | None:
    if not profile.enabled or profile.status != "available":
        return "model_disabled_or_unavailable"
    if profile.model_id in blocked_set:
        return "blocked_by_guardrail_policy"
    if profile.provider_id in open_circuits:
        return "provider_circuit_open"
    if available_providers is not None and profile.provider_id not in available_providers:
        return "provider_not_bound"
    if available_models is not None and profile.model_id not in available_models:
        return "model_not_bound"
    if not allow_external_egress and profile.provider_kind == "external":
        return "external_egress_denied"
    if allowed_models and profile.model_id not in allowed_models:
        return "not_in_allowed_models"
    if allowed_providers and profile.provider_id not in allowed_providers:
        return "not_in_allowed_providers"

    caps = profile.capabilities
    # Modality requirements (unknown != assumed capable)
    if request.has_images and caps.vision is not True:
        return "vision_not_supported"
    if request.has_audio and caps.audio is not True:
        return "audio_not_supported"
    if "text" in request.requested_modalities and caps.text is False:
        return "text_not_supported"

    # Capability requirements (unknown treated as uncertain -> excluded for strict tool/schema calls)
    if request.has_tools and caps.function_calling is not True:
        return "function_calling_not_supported"
    if request.requires_structured_output and caps.structured_output is not True:
        return "structured_output_not_supported"

    # Context window & output token bounds
    required_context = request.input_tokens + (request.max_output_tokens or request.expected_output_tokens)
    if caps.context_window is not None and required_context > caps.context_window:
        return "context_window_exceeded"
    if (
        request.max_output_tokens is not None
        and caps.max_output_tokens is not None
        and request.max_output_tokens > caps.max_output_tokens
    ):
        return "max_output_tokens_exceeded"

    # Estimated budget limit
    if objective.max_estimated_cost_usd is not None:
        est_cost = estimate_request_cost_usd(profile, request)
        if est_cost is not None and est_cost > objective.max_estimated_cost_usd:
            return "estimated_cost_exceeds_budget"

    return None
