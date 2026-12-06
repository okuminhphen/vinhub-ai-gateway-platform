"""Policy-Constrained Candidate Ranking Engine (Section 13).

Combines Jev semantic suitability preference with normalized cost efficiency and
observed latency efficiency without double-counting or fabricating missing data.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from src.services.smart_routing.candidate_filter import estimate_request_cost_usd
from src.services.smart_routing.contracts import (
    JevDecisionResult,
    ModelCapabilityProfile,
    RequestMetadata,
    SmartRoutingObjective,
)


@dataclass(frozen=True)
class RankedCandidate:
    profile: ModelCapabilityProfile
    utility_score: float
    suitability: float
    cost_efficiency: float
    latency_efficiency: float
    estimated_cost_usd: Decimal | None


def rank_candidates(
    eligible: tuple[ModelCapabilityProfile, ...],
    request: RequestMetadata,
    objective: SmartRoutingObjective,
    jev_result: JevDecisionResult | None = None,
) -> list[RankedCandidate]:
    """Rank eligible candidates using documented normalized utility.

    Strategy consistency (no double-counting):
    - Jev evaluates request-to-capability semantic suitability (`candidate_probabilities`).
    - Backend computes normalized cost efficiency & observed latency efficiency.
    - When `jev_result` is valid and `objective.strategy == "quality_optimized"`,
      suitability dominates (0.75); for `"cost_optimized"` cost efficiency dominates (0.55);
      for `"latency_optimized"` latency dominates (0.55); `"balanced"` uses (0.70, 0.20, 0.10)
      so high-confidence Jev selections can still beat cheaper/faster models on 2-model pairs.
    - Missing latency or cost observations receive a neutral 0.5 efficiency score
      rather than fabricated metrics.
    """
    if not eligible:
        return []

    w_suit, w_cost, w_lat = objective.normalized_weights()

    costs: dict[str, Decimal | None] = {
        p.model_id: estimate_request_cost_usd(p, request) for p in eligible
    }
    known_costs = [float(c) for c in costs.values() if c is not None]
    min_cost = min(known_costs) if known_costs else None
    max_cost = max(known_costs) if known_costs else None

    known_latencies = [
        p.performance.average_latency_ms
        for p in eligible
        if p.performance.average_latency_ms is not None
    ]
    min_lat = min(known_latencies) if known_latencies else None
    max_lat = max(known_latencies) if known_latencies else None

    probs = jev_result.candidate_probabilities if (jev_result and jev_result.status == "success") else {}
    max_prob = max(probs.values()) if probs else 0.0

    ranked: list[RankedCandidate] = []
    for profile in eligible:
        # 1. Normalized semantic suitability from Jev (or neutral 0.5 when Jev unavailable)
        if probs and max_prob > 0:
            suitability = float(probs.get(profile.model_id, 0.0)) / max_prob
        else:
            # Deterministic capability richness tie-breaker when Jev is unavailable
            suitability = _deterministic_suitability(profile)

        # 2. Normalized cost efficiency (1.0 = cheapest, 0.0 = most expensive, 0.5 = unknown/equal)
        est_cost = costs[profile.model_id]
        if est_cost is None or min_cost is None or max_cost is None:
            cost_eff = 0.5
        elif max_cost == min_cost:
            cost_eff = 1.0
        else:
            cost_eff = 1.0 - (float(est_cost) - min_cost) / (max_cost - min_cost)

        # 3. Normalized latency efficiency (1.0 = fastest, 0.0 = slowest, 0.5 = unobserved)
        obs_lat = profile.performance.average_latency_ms
        if obs_lat is None or min_lat is None or max_lat is None:
            lat_eff = 0.5
        elif max_lat == min_lat:
            lat_eff = 1.0
        else:
            lat_eff = 1.0 - (obs_lat - min_lat) / (max_lat - min_lat)

        utility = w_suit * suitability + w_cost * cost_eff + w_lat * lat_eff
        ranked.append(
            RankedCandidate(
                profile=profile,
                utility_score=round(utility, 6),
                suitability=round(suitability, 6),
                cost_efficiency=round(cost_eff, 6),
                latency_efficiency=round(lat_eff, 6),
                estimated_cost_usd=est_cost,
            )
        )

    ranked.sort(
        key=lambda item: (
            -item.utility_score,
            -(probs.get(item.profile.model_id, 0.0) if probs else 0.0),
            float(item.estimated_cost_usd) if item.estimated_cost_usd is not None else float("inf"),
            item.profile.model_id,
        )
    )
    return ranked


def _deterministic_suitability(profile: ModelCapabilityProfile) -> float:
    """Neutral baseline suitability when Jev is unavailable (never assumes flagship)."""
    score = 0.5
    if profile.performance.success_rate is not None and profile.performance.sample_count >= 5:
        score = 0.3 + 0.7 * profile.performance.success_rate
    return min(1.0, max(0.0, score))
