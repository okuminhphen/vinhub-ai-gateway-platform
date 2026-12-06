"""Jev Decision Validator (Section 14).

Ensures Jev can NEVER select an unknown or excluded model, and checks optional
minimum selection probability thresholds before accepting a Jev decision.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.services.smart_routing.contracts import (
    JevDecisionResult,
    ModelCapabilityProfile,
    SmartRoutingObjective,
)


@dataclass(frozen=True)
class ValidationOutcome:
    valid: bool
    reason: str | None = None


def validate_jev_decision(
    result: JevDecisionResult,
    eligible: tuple[ModelCapabilityProfile, ...],
    objective: SmartRoutingObjective,
) -> ValidationOutcome:
    if result.status != "success":
        return ValidationOutcome(valid=False, reason=f"jev_{result.status}: {result.error or 'unavailable'}")

    if not result.selected_model:
        return ValidationOutcome(valid=False, reason="jev_missing_selected_model")

    eligible_ids = {p.model_id for p in eligible}
    if result.selected_model not in eligible_ids:
        return ValidationOutcome(
            valid=False,
            reason=f"jev_selected_ineligible_model:{result.selected_model}",
        )

    if objective.min_selection_probability is not None:
        prob = result.selection_probability
        if prob is None or prob < objective.min_selection_probability:
            return ValidationOutcome(
                valid=False,
                reason=(
                    f"jev_low_selection_probability:"
                    f"{prob if prob is not None else 'none'}<{objective.min_selection_probability}"
                ),
            )

    return ValidationOutcome(valid=True)
