"""Dynamic Capability-aware Zero-shot Smart Router (Section 4 & Section 15).

Orchestrates:
  Request Metadata Extraction
    -> Dynamic Model Discovery
    -> Deterministic Candidate Filtering
    -> Single-candidate Jev Bypass OR Dynamic Jev Decision Request
    -> Decision Validation
    -> Policy-Constrained Candidate Ranking
    -> Policy-Compliant Fallback Chain
    -> Normalized FinalRoutingDecision
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime
from typing import Any

from src.models.f02 import ChatMessage
from src.services.smart_routing.candidate_filter import estimate_request_cost_usd, filter_candidates
from src.services.smart_routing.contracts import (
    DecisionDetail,
    DecisionSource,
    FinalRoutingDecision,
    ModelCapabilityProfile,
    SmartRoutingObjective,
)
from src.services.smart_routing.decision_builder import build_jev_payload, redact_messages_for_jev
from src.services.smart_routing.decision_validator import validate_jev_decision
from src.services.smart_routing.fallback_manager import build_fallback_order
from src.services.smart_routing.jev_client import DEFAULT_JEV_MODEL, JevClientProtocol
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.policy_engine import rank_candidates
from src.services.smart_routing.request_extractor import extract_request_metadata


class NoEligibleModelError(Exception):
    def __init__(self, message: str, excluded_models: tuple[Any, ...] = ()):
        super().__init__(message)
        self.excluded_models = excluded_models


class SmartRouter:
    def __init__(
        self,
        registry: DynamicModelRegistry,
        *,
        jev_client: JevClientProtocol | None = None,
        max_choices: int = 12,
        max_fallbacks: int = 3,
    ):
        self.registry = registry
        self.jev_client = jev_client
        self.max_choices = max_choices
        self.max_fallbacks = max_fallbacks

    async def route(
        self,
        *,
        request_id: str,
        application_id: str,
        messages: list[ChatMessage],
        objective: SmartRoutingObjective,
        policy_version: str | None = None,
        allow_external_egress: bool = True,
        blocked_model_ids: Collection[str] = (),
        circuit_open_providers: Collection[str] = (),
        available_provider_ids: Collection[str] | None = None,
        available_model_ids: Collection[str] | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
        expected_output_tokens: int | None = None,
        stream: bool = False,
        has_images: bool = False,
        has_audio: bool = False,
        at: datetime | None = None,
    ) -> FinalRoutingDecision:
        # 1. Deterministic request metadata extraction (zero LLM calls)
        req_meta = extract_request_metadata(
            request_id=request_id,
            application_id=application_id,
            messages=messages,
            tools=tools,
            response_format=response_format,
            max_output_tokens=max_output_tokens,
            expected_output_tokens=expected_output_tokens,
            stream=stream,
            has_images=has_images,
            has_audio=has_audio,
        )

        # 2. Dynamic model discovery from registry
        all_profiles = self.registry.list_profiles(include_disabled=True, at=at)

        # 3. Deterministic hard-constraint candidate filtering
        filtered = filter_candidates(
            all_profiles,
            req_meta,
            objective,
            allow_external_egress=allow_external_egress,
            blocked_model_ids=blocked_model_ids,
            circuit_open_providers=circuit_open_providers,
            available_provider_ids=available_provider_ids,
            available_model_ids=available_model_ids,
        )
        eligible = filtered.eligible_models
        if not eligible:
            raise NoEligibleModelError(
                "No registered model satisfies the request and application policy constraints.",
                excluded_models=filtered.excluded_models,
            )

        eligible_ids = tuple(p.model_id for p in eligible)

        # 4. Single eligible candidate -> bypass Jev
        if len(eligible) == 1:
            sole = eligible[0]
            est_cost = estimate_request_cost_usd(sole, req_meta)
            return FinalRoutingDecision(
                request_id=request_id,
                application_id=application_id,
                strategy=f"dynamic_jev_routing:{objective.strategy}",
                selected_model=sole.model_id,
                selected_provider=sole.provider_id,
                fallback_models=(),
                decision=DecisionDetail(
                    source="single_candidate",
                    selection_probability=1.0,
                    candidate_probabilities={sole.model_id: 1.0},
                    candidate_count=1,
                    eligible_models=eligible_ids,
                    policy_version=policy_version,
                    estimated_cost_usd=est_cost,
                    predicted_latency_ms=sole.performance.average_latency_ms,
                    measured_quality_score=sole.performance.quality_score,
                    routing_cost_usd=None,
                ),
                decision_reasons=(
                    "Only one registered model satisfied all hard constraints",
                    "Bypassed Jev decision call",
                ),
                excluded_models=filtered.excluded_models,
                routing_latency_ms=0,
                status="success",
            )

        # 5. Multiple eligible models -> invoke Jev if configured
        jev_result = None
        reasons: list[str] = [
            f"Discovered {len(eligible)} eligible candidate models dynamically",
            "All candidates passed hard capability, budget, and security filters",
        ]
        source: DecisionSource = "deterministic_fallback"
        routing_latency_ms = 0
        routing_cost_usd = None
        candidate_probs: dict[str, float] = {}
        selected_profile: ModelCapabilityProfile | None = None

        jev_messages, redaction_verified = redact_messages_for_jev(messages)
        if self.jev_client is not None and not redaction_verified:
            # Fail-closed: không xác minh được bản che thì không gọi Jev (không ghi nội dung vào lý do).
            reasons.append("Bỏ qua Jev vì không xác minh được bản che PII")
            ranked = rank_candidates(eligible, req_meta, objective, jev_result=None)
            selected_profile = ranked[0].profile
            reasons.append(f"Selected via deterministic policy ranking under '{objective.strategy}'")
        elif self.jev_client is not None:
            jev_model = getattr(self.jev_client, "model", DEFAULT_JEV_MODEL)
            payload, shortlisted = build_jev_payload(
                jev_model=jev_model,
                messages=jev_messages,
                request=req_meta,
                eligible=eligible,
                objective=objective,
                max_choices=self.max_choices,
            )
            jev_result = await self.jev_client.decide(payload)
            routing_latency_ms = jev_result.routing_latency_ms
            routing_cost_usd = jev_result.routing_cost_usd
            validation = validate_jev_decision(jev_result, shortlisted, objective)
            if validation.valid and jev_result.selected_model is not None:
                source = "jev"
                candidate_probs = {
                    mid: prob
                    for mid, prob in jev_result.candidate_probabilities.items()
                    if mid in {p.model_id for p in shortlisted}
                }
                ranked = rank_candidates(shortlisted, req_meta, objective, jev_result=jev_result)
                # Combine Jev suitability with policy-constrained ranking
                selected_profile = ranked[0].profile
                reasons.append(f"Evaluated {len(shortlisted)} candidates with Jev ({jev_result.decision_model})")
                if selected_profile.model_id == jev_result.selected_model:
                    reasons.append(f"Selected Jev top choice under strategy '{objective.strategy}'")
                else:
                    reasons.append(
                        f"Reranked Jev candidates under strategy '{objective.strategy}' "
                        f"(Jev top={jev_result.selected_model}, policy-selected={selected_profile.model_id})"
                    )
            else:
                reasons.append(f"Jev decision fallback triggered ({validation.reason})")
                ranked = rank_candidates(eligible, req_meta, objective, jev_result=None)
                selected_profile = ranked[0].profile
                reasons.append(f"Selected via deterministic policy ranking under '{objective.strategy}'")
        else:
            reasons.append("Jev client not configured; used deterministic policy ranking")
            ranked = rank_candidates(eligible, req_meta, objective, jev_result=None)
            selected_profile = ranked[0].profile

        assert selected_profile is not None
        fallback_models = build_fallback_order(
            selected_profile.model_id,
            ranked,
            eligible,
            objective,
            max_fallbacks=self.max_fallbacks,
        )
        est_cost = estimate_request_cost_usd(selected_profile, req_meta)
        sel_prob = candidate_probs.get(selected_profile.model_id)

        return FinalRoutingDecision(
            request_id=request_id,
            application_id=application_id,
            strategy=f"dynamic_jev_routing:{objective.strategy}",
            selected_model=selected_profile.model_id,
            selected_provider=selected_profile.provider_id,
            fallback_models=fallback_models,
            decision=DecisionDetail(
                source=source,
                selection_probability=sel_prob,
                candidate_probabilities=candidate_probs,
                candidate_count=len(eligible),
                eligible_models=eligible_ids,
                policy_version=policy_version,
                estimated_cost_usd=est_cost,
                predicted_latency_ms=selected_profile.performance.average_latency_ms,
                measured_quality_score=selected_profile.performance.quality_score,
                routing_cost_usd=routing_cost_usd,
            ),
            decision_reasons=tuple(reasons),
            excluded_models=filtered.excluded_models,
            routing_latency_ms=routing_latency_ms,
            status="success" if source == "jev" else "fallback",
        )
