"""Smart routing cho request model="auto": router IRT v3 (irt_router.py) chọn model.

Các module Jev (jev_client, decision_builder, decision_validator, router.SmartRouter) không còn được Gateway dùng;
giữ lại để đọc trace cũ và cho các công cụ chẩn đoán/mô phỏng đang tham chiếu chúng."""

from src.services.smart_routing.candidate_filter import estimate_request_cost_usd, filter_candidates
from src.services.smart_routing.contracts import (
    CandidateFilterResult,
    DecisionDetail,
    DecisionSource,
    ExcludedCandidate,
    FinalRoutingDecision,
    JevDecisionResult,
    ModelCapabilityFlags,
    ModelCapabilityProfile,
    ModelPerformanceInfo,
    ModelPricingInfo,
    RequestMetadata,
    RoutingStrategy,
    SmartRoutingObjective,
)
from src.services.smart_routing.decision_builder import build_capability_description, build_jev_payload
from src.services.smart_routing.decision_validator import validate_jev_decision
from src.services.smart_routing.fallback_manager import build_fallback_order
from src.services.smart_routing.irt_router import IrtRouter, IrtRouterClient, IrtRouterError
from src.services.smart_routing.jev_client import JevClient, JevClientProtocol, normalize_jev_response
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.policy_engine import RankedCandidate, rank_candidates
from src.services.smart_routing.request_extractor import estimate_tokens, extract_request_metadata
from src.services.smart_routing.router import NoEligibleModelError, SmartRouter

__all__ = [
    "CandidateFilterResult",
    "DecisionDetail",
    "DecisionSource",
    "DynamicModelRegistry",
    "ExcludedCandidate",
    "FinalRoutingDecision",
    "IrtRouter",
    "IrtRouterClient",
    "IrtRouterError",
    "JevClient",
    "JevClientProtocol",
    "JevDecisionResult",
    "ModelCapabilityFlags",
    "ModelCapabilityProfile",
    "ModelMetadataResolver",
    "ModelPerformanceInfo",
    "ModelPricingInfo",
    "NoEligibleModelError",
    "RankedCandidate",
    "RequestMetadata",
    "RoutingStrategy",
    "SmartRouter",
    "SmartRoutingObjective",
    "build_capability_description",
    "build_fallback_order",
    "build_jev_payload",
    "estimate_request_cost_usd",
    "estimate_tokens",
    "extract_request_metadata",
    "filter_candidates",
    "normalize_jev_response",
    "rank_candidates",
    "validate_jev_decision",
]
