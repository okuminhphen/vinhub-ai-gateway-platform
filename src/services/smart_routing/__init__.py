"""Định tuyến model bằng router IRT v1 (dịch vụ riêng), cùng các bước lọc cứng."""

from src.services.smart_routing.candidate_filter import estimate_request_cost_usd, filter_candidates
from src.services.smart_routing.contracts import (
    CandidateFilterResult,
    DecisionDetail,
    DecisionSource,
    ExcludedCandidate,
    FinalRoutingDecision,
    ModelCapabilityFlags,
    ModelCapabilityProfile,
    ModelPerformanceInfo,
    ModelPricingInfo,
    RequestMetadata,
    RoutingStrategy,
    SmartRoutingObjective,
)
from src.services.smart_routing.fallback_manager import build_fallback_order
from src.services.smart_routing.irt_router import (
    IrtRouter,
    IrtRouterClient,
    IrtRouterError,
    NoEligibleModelError,
    chain_by_threshold,
    pick_by_threshold,
)
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.policy_engine import RankedCandidate, rank_candidates
from src.services.smart_routing.request_extractor import estimate_tokens, extract_request_metadata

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
    "chain_by_threshold",
    "pick_by_threshold",
    "ModelCapabilityFlags",
    "ModelCapabilityProfile",
    "ModelMetadataResolver",
    "ModelPerformanceInfo",
    "ModelPricingInfo",
    "NoEligibleModelError",
    "RankedCandidate",
    "RequestMetadata",
    "RoutingStrategy",
    "SmartRoutingObjective",
    "build_fallback_order",
    "estimate_request_cost_usd",
    "estimate_tokens",
    "extract_request_metadata",
    "filter_candidates",
    "rank_candidates",
]
