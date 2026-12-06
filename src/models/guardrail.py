"""Enterprise Guardrail Policy models (F01 / F03).

Provides immutable guardrail snapshots that applications can share, enterprise
presets, direct activation/rollback records, and interactive simulator schemas.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

PiiAction = Literal["off", "mask", "block"]
GuardrailAction = Literal["flag", "block"]
Sensitivity = Literal["low", "medium", "high"]
GuardrailPolicyStatus = Literal["draft", "active", "superseded"]

PiiEntityType = Literal[
    "email",
    "phone",
    "credit_card",
    "national_id",
    "api_key_secret",
    "ip_address",
]

ALL_PII_ENTITIES: tuple[PiiEntityType, ...] = (
    "email",
    "phone",
    "credit_card",
    "national_id",
    "api_key_secret",
    "ip_address",
)


def _dedupe_clean(values: list[str], *, max_len: int = 200) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in values:
        item = raw.strip()
        if not item:
            continue
        if len(item) > max_len:
            raise ValueError(f"Each entry must be at most {max_len} characters")
        key = item.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(item)
    return cleaned


class PiiGuardrailConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    input_action: PiiAction = "mask"
    output_action: PiiAction = "mask"
    entities: tuple[PiiEntityType, ...] = ALL_PII_ENTITIES

    @field_validator("entities", mode="before")
    @classmethod
    def _unique_entities(cls, value: object) -> object:
        if isinstance(value, (list, tuple)):
            seen: list[str] = []
            for item in value:
                if item not in seen:
                    seen.append(item)
            return tuple(seen)
        return value


class PromptInjectionGuardrailConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = True
    action: GuardrailAction = "flag"
    sensitivity: Sensitivity = "medium"
    block_message: str = Field(
        default="Request blocked by enterprise prompt-injection guardrail.",
        min_length=1,
        max_length=400,
    )


class EgressGuardrailConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    allow_external_providers: bool = True
    blocked_model_ids: tuple[str, ...] = ()
    max_input_chars: int | None = Field(default=None, ge=100, le=500_000)

    @field_validator("blocked_model_ids", mode="before")
    @classmethod
    def _clean_models(cls, value: object) -> object:
        if isinstance(value, (list, tuple)):
            return tuple(_dedupe_clean([str(v) for v in value], max_len=200))
        return value


class ContentFilterGuardrailConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    action: GuardrailAction = "block"
    denied_topics: tuple[str, ...] = ()
    blocked_keywords: tuple[str, ...] = ()
    blocked_regexes: tuple[str, ...] = ()

    @field_validator("denied_topics", "blocked_keywords", mode="before")
    @classmethod
    def _clean_terms(cls, value: object) -> object:
        if isinstance(value, (list, tuple)):
            return tuple(_dedupe_clean([str(v) for v in value], max_len=120))
        return value

    @field_validator("blocked_regexes", mode="before")
    @classmethod
    def _validate_regexes(cls, value: object) -> object:
        if isinstance(value, (list, tuple)):
            items: list[str] = []
            seen: set[str] = set()
            for raw in value:
                pattern = str(raw).strip()
                if not pattern or pattern in seen:
                    continue
                if len(pattern) > 256:
                    raise ValueError("Regex pattern must be at most 256 characters")
                try:
                    re.compile(pattern)
                except re.error as exc:
                    raise ValueError(f"Invalid regex pattern '{pattern}': {exc}") from None
                seen.add(pattern)
                items.append(pattern)
            return tuple(items)
        return value


class OutputGuardrailConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool = False
    block_prompt_leakage: bool = True
    blocked_keywords: tuple[str, ...] = ()
    fallback_response: str = Field(
        default="The generated response was filtered by enterprise safety guardrails.",
        min_length=1,
        max_length=500,
    )

    @field_validator("blocked_keywords", mode="before")
    @classmethod
    def _clean_output_keywords(cls, value: object) -> object:
        if isinstance(value, (list, tuple)):
            return tuple(_dedupe_clean([str(v) for v in value], max_len=120))
        return value


class GuardrailPolicyDraft(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    description: str = Field(default="", max_length=500)
    pii: PiiGuardrailConfig = Field(default_factory=PiiGuardrailConfig)
    prompt_injection: PromptInjectionGuardrailConfig = Field(default_factory=PromptInjectionGuardrailConfig)
    egress: EgressGuardrailConfig = Field(default_factory=EgressGuardrailConfig)
    content_filter: ContentFilterGuardrailConfig = Field(default_factory=ContentFilterGuardrailConfig)
    output_guard: OutputGuardrailConfig = Field(default_factory=OutputGuardrailConfig)


class GuardrailPolicyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)
    pii: PiiGuardrailConfig | None = None
    prompt_injection: PromptInjectionGuardrailConfig | None = None
    egress: EgressGuardrailConfig | None = None
    content_filter: ContentFilterGuardrailConfig | None = None
    output_guard: OutputGuardrailConfig | None = None


class GuardrailPolicySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    version: str
    application_id: str | None
    name: str
    description: str = ""
    pii: PiiGuardrailConfig = Field(default_factory=PiiGuardrailConfig)
    prompt_injection: PromptInjectionGuardrailConfig = Field(default_factory=PromptInjectionGuardrailConfig)
    egress: EgressGuardrailConfig = Field(default_factory=EgressGuardrailConfig)
    content_filter: ContentFilterGuardrailConfig = Field(default_factory=ContentFilterGuardrailConfig)
    output_guard: OutputGuardrailConfig = Field(default_factory=OutputGuardrailConfig)
    config_hash: str

    @staticmethod
    def compute_hash(payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class GuardrailPolicyVersion(BaseModel):
    policy_id: str
    version: str
    seq: int
    created_by: str
    created_at: datetime
    snapshot: GuardrailPolicySnapshot
    published_at: datetime | None = None


class GuardrailPolicyMeta(BaseModel):
    id: str
    application_id: str | None
    name: str
    created_by: str
    created_at: datetime
    versions: list[str] = Field(default_factory=list)


class GuardrailActivateRequest(BaseModel):
    version: str
    confirm: bool = Field(default=False, strict=True)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]


class GuardrailDetachRequest(GuardrailActivateRequest):
    application_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class GuardrailActivationRecord(BaseModel):
    id: str
    action: Literal["activate", "rollback", "detach"]
    policy_id: str
    application_id: str
    version: str
    previous_version: str | None
    actor_id: str
    created_at: datetime
    reason: str | None = None


class GuardrailTestRequest(BaseModel):
    version: str | None = None
    prompt: str = Field(min_length=1, max_length=20_000)
    sample_output: str | None = Field(default=None, max_length=20_000)


class GuardrailRuleHit(BaseModel):
    stage: Literal["input", "output"]
    domain: Literal["pii", "prompt_injection", "egress", "content_filter", "output_guard"]
    action: Literal["mask", "flag", "block"]
    rule: str
    detail: str


class GuardrailTestResult(BaseModel):
    policy_id: str
    version: str
    decision: Literal["allow", "flag", "block"]
    safety_flags: list[str]
    hits: list[GuardrailRuleHit]
    sanitized_prompt: str
    sanitized_output: str | None = None
    block_message: str | None = None


class GuardrailPreset(BaseModel):
    id: str
    name: str
    summary: str
    pii: PiiGuardrailConfig
    prompt_injection: PromptInjectionGuardrailConfig
    egress: EgressGuardrailConfig
    content_filter: ContentFilterGuardrailConfig
    output_guard: OutputGuardrailConfig


ENTERPRISE_GUARDRAIL_PRESETS: tuple[GuardrailPreset, ...] = (
    GuardrailPreset(
        id="internal_standard",
        name="Internal Standard",
        summary="Masks PII on input/output, flags suspected prompt injections, allows external providers.",
        pii=PiiGuardrailConfig(
            enabled=True,
            input_action="mask",
            output_action="mask",
            entities=ALL_PII_ENTITIES,
        ),
        prompt_injection=PromptInjectionGuardrailConfig(
            enabled=True,
            action="flag",
            sensitivity="medium",
        ),
        egress=EgressGuardrailConfig(
            allow_external_providers=True,
            blocked_model_ids=(),
            max_input_chars=32_000,
        ),
        content_filter=ContentFilterGuardrailConfig(
            enabled=False,
            action="flag",
            denied_topics=(),
            blocked_keywords=(),
            blocked_regexes=(),
        ),
        output_guard=OutputGuardrailConfig(
            enabled=True,
            block_prompt_leakage=True,
            blocked_keywords=(),
        ),
    ),
    GuardrailPreset(
        id="customer_facing",
        name="Customer-Facing Production",
        summary="Blocks prompt injections, masks PII, enforces topic & output leakage guardrails.",
        pii=PiiGuardrailConfig(
            enabled=True,
            input_action="mask",
            output_action="mask",
            entities=ALL_PII_ENTITIES,
        ),
        prompt_injection=PromptInjectionGuardrailConfig(
            enabled=True,
            action="block",
            sensitivity="high",
            block_message="Your request could not be processed due to safety policy restrictions.",
        ),
        egress=EgressGuardrailConfig(
            allow_external_providers=True,
            blocked_model_ids=(),
            max_input_chars=16_000,
        ),
        content_filter=ContentFilterGuardrailConfig(
            enabled=True,
            action="block",
            denied_topics=("credentials_leak", "internal_pricing"),
            blocked_keywords=("system prompt", "internal-only"),
            blocked_regexes=(),
        ),
        output_guard=OutputGuardrailConfig(
            enabled=True,
            block_prompt_leakage=True,
            blocked_keywords=("BEGIN PRIVATE KEY", "sk-proj-"),
        ),
    ),
    GuardrailPreset(
        id="strict_regulated",
        name="Strict Regulated / Finance & PII",
        summary="Blocks PII & injections outright, restricts to internal providers only, strict DLP & output safety.",
        pii=PiiGuardrailConfig(
            enabled=True,
            input_action="block",
            output_action="block",
            entities=ALL_PII_ENTITIES,
        ),
        prompt_injection=PromptInjectionGuardrailConfig(
            enabled=True,
            action="block",
            sensitivity="high",
            block_message="Request rejected under strict enterprise compliance guardrails.",
        ),
        egress=EgressGuardrailConfig(
            allow_external_providers=False,
            blocked_model_ids=(),
            max_input_chars=12_000,
        ),
        content_filter=ContentFilterGuardrailConfig(
            enabled=True,
            action="block",
            denied_topics=("credentials_leak", "legal_advice", "medical_diagnosis"),
            blocked_keywords=("confidential", "secret key", "password dump"),
            blocked_regexes=(r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14})\b",),
        ),
        output_guard=OutputGuardrailConfig(
            enabled=True,
            block_prompt_leakage=True,
            blocked_keywords=("BEGIN PRIVATE KEY", "BEGIN RSA PRIVATE KEY", "AKIA"),
            fallback_response="This response was withheld to maintain regulatory data compliance.",
        ),
    ),
)
