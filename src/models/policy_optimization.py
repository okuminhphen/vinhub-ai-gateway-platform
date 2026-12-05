"""App-scoped policy advisor requests and immutable evidence."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from src.models.policy import PolicyDraft, ValidationResult

Mode = Literal["optimize", "bootstrap"]
ChatStatus = Literal["ok", "model_unavailable", "tool_limit", "tool_error", "no_tool"]
ChatOutcome = Literal["proposal_ready", "no_signal", "blocked", "answered", "no_tool", "tool_error", "model_unavailable"]
ProposalStatus = Literal["pending_review", "draft_created", "dismissed", "stale"]
ConfirmationReason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]


class ScopedInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Preferences(ScopedInput):
    objective: Literal["reliability", "cost", "latency"] = "reliability"
    cost_limit_usd: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=8)
    p95_ms: int | None = Field(default=None, gt=0)
    quality_floor: Decimal | None = Field(default=None, ge=0, le=1)
    scheduled: bool = False


class PreferenceOverrides(ScopedInput):
    objective: Literal["reliability", "cost", "latency"] | None = None
    cost_limit_usd: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=8)
    p95_ms: int | None = Field(default=None, gt=0)
    quality_floor: Decimal | None = Field(default=None, ge=0, le=1)


class PreferenceInput(Preferences):
    expected_version: int = Field(ge=0)
    confirmed: Literal[True]


class Preference(Preferences):
    version: int = 0
    actor_id: str | None = None
    created_at: datetime | None = None


class ChatInput(ScopedInput):
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class DecisionInput(ScopedInput):
    action: Literal["create_draft", "dismiss"]
    expected_base_version: str | None
    expected_base_hash: str | None
    expected_preference_version: int = Field(ge=0)
    reason: ConfirmationReason


class Decision(BaseModel):
    actor_id: str
    action: Literal["create_draft", "dismiss"]
    reason: str
    created_at: datetime
    draft_policy_id: str | None = None
    draft_version: str | None = None


class PolicyReference(BaseModel):
    policy_id: str
    version: str
    config_hash: str


class Proposal(BaseModel):
    id: str
    application_id: str
    created_at: datetime
    mode: Mode
    status: ProposalStatus = "pending_review"
    base: PolicyReference | None
    effective: PolicyReference | None
    preference_version: int
    rule_version: str
    before: PolicyDraft | None
    after: PolicyDraft
    candidate_hash: str
    catalog_hash: str
    diff: list[dict]
    evidence: dict
    validation: ValidationResult
    eligible: bool
    decision: Decision | None = None


class ChatTurn(BaseModel):
    session_id: str
    answer: str
    status: ChatStatus
    outcome: ChatOutcome | None = None
    reason: str | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    cost_usd: Decimal | None = Field(default=None, ge=0)
    tools: list[str]
    proposal_id: str | None = None

