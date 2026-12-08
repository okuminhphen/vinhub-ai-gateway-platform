"""F05 routing trial management and nullable F04 attribution."""

from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from src.models.observability import Identifier
from src.models.policy_optimization import ConfirmationReason, PolicyReference, ScopedInput


class ExperimentInput(ScopedInput):
    policy_id: Identifier
    version: Identifier
    held_out_run_id: Identifier | None = None
    mode: Literal["fixture", "live"] = "fixture"
    assignment_unit: Literal["request", "gateway_key"] = "request"
    eligible_key_ids: list[Identifier] = Field(default_factory=list, max_length=100)
    share_bps: int = Field(ge=1, le=9999)
    cost_cap_usd: Decimal = Field(gt=0, max_digits=16, decimal_places=8)
    ends_at: AwareDatetime
    min_samples_per_arm: int = Field(default=30, ge=2, le=10000)
    max_b_error_rate: Decimal = Field(default=Decimal("0.20"), gt=0, le=1)
    primary_metric: Literal["error_rate", "p95_ms", "cost_per_request"] = "error_rate"

    @model_validator(mode="after")
    def check_population(self):
        if self.mode == "live" and self.assignment_unit == "gateway_key" and not self.eligible_key_ids:
            raise ValueError("Live Gateway key assignment needs application Gateway key IDs")
        if self.mode == "fixture" and (self.assignment_unit != "request" or self.eligible_key_ids):
            raise ValueError("Fixture assignment uses synthetic request IDs")
        return self


class ExperimentManifest(ExperimentInput):
    version_number: Literal[1] = 1
    a: PolicyReference
    b: PolicyReference
    runtime_fingerprint: str


class ExperimentAction(ScopedInput):
    confirm: Literal[True]
    manifest_version: Literal[1]
    reason: ConfirmationReason
