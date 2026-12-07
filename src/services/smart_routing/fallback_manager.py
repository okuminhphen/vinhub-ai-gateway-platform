"""Policy-Compliant Fallback Manager (Section 14).

Constructs bounded, policy-compliant fallback chains without ever defaulting
blindly to a hardcoded flagship model or relaxing security/policy constraints.
"""

from __future__ import annotations

from src.services.smart_routing.contracts import (
    ModelCapabilityProfile,
    SmartRoutingObjective,
)
from src.services.smart_routing.policy_engine import RankedCandidate


def build_fallback_order(
    selected_model_id: str,
    ranked: list[RankedCandidate],
    eligible: tuple[ModelCapabilityProfile, ...],
    objective: SmartRoutingObjective,
    *,
    max_fallbacks: int = 3,
) -> tuple[str, ...]:
    """Recommended fallback order:
    1. Explicit policy-configured fallback models that remain eligible.
    2. Other eligible candidates ordered by policy-constrained ranking.
    """
    eligible_ids = {p.model_id for p in eligible}
    chain: list[str] = []
    seen = {selected_model_id}

    def add(mid: str) -> None:
        if mid in eligible_ids and mid not in seen and len(chain) < max_fallbacks:
            seen.add(mid)
            chain.append(mid)

    # 1. Explicit policy-configured fallbacks (still subject to hard eligibility!)
    for mid in objective.explicit_fallback_models:
        add(mid)

    # 2. Remaining ranked eligible candidates
    for candidate in ranked:
        add(candidate.profile.model_id)

    return tuple(chain)
