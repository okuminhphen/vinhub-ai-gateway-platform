"""Enterprise Guardrail Evaluation Engine (F01 / F03).

Evaluates input prompts, egress/model boundaries, and model outputs against an
immutable `GuardrailPolicySnapshot`. Shared by both live Gateway enforcement and
the interactive Admin Guardrail Simulator.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace

from src.models.f02 import ChatMessage, ToolCall
from src.models.guardrail import (
    GuardrailPolicySnapshot,
    GuardrailRuleHit,
    PiiEntityType,
)
from src.models.routing import PolicySnapshot as RoutingPolicySnapshot
from src.services.prompt_routing import count_pii_redactions, map_tool_calls
from src.services.prompt_safety import PROMPT_INJECTION_FLAG, detect_prompt_injection

_PII_ENTITY_PATTERNS: dict[PiiEntityType, tuple[re.Pattern[str], str]] = {
    "api_key_secret": (
        re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,})\b"),
        "[REDACTED_SECRET]",
    ),
    # Giới hạn 64 ký tự có cùng lý do với `_EMAIL_RE` trong prompt_routing.
    "email": (
        re.compile(
            r"\b(?:(?<![a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]+|[a-zA-Z0-9._%+-]{1,64})@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b"
        ),
        "[REDACTED_EMAIL]",
    ),
    "ip_address": (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[REDACTED_IP]"),
    "credit_card": (re.compile(r"\b(?:\d[ -]*?){13,19}\b"), "[REDACTED_CARD]"),
    "national_id": (re.compile(r"\b(?:\d{3}-\d{2}-\d{4}|(?<!\+)\d{9}|(?<!\+)\d{12})\b"), "[REDACTED_ID]"),
    "phone": (
        re.compile(r"(?<![\d+])(?:\+\d[\d ().-]{7,14}\d|\d{10}|\d{1,4}[ ().-][\d ().-]{5,12}\d)(?!\d)"),
        "[REDACTED_PHONE]",
    ),
}

_TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "credentials_leak": ("password", "api key", "private key", "secret token", "access token", "mật khẩu", "khóa bí mật"),
    "internal_pricing": ("margin breakdown", "wholesale cost", "internal pricing", "giá vốn nội bộ"),
    "legal_advice": ("legal opinion", "sue them", "lawsuit strategy", "tư vấn pháp lý"),
    "medical_diagnosis": ("diagnose my", "prescribe medication", "medical diagnosis", "kê đơn thuốc"),
    "competitor_pricing": ("competitor pricing", "undercut", "giá đối thủ"),
}

_PROMPT_LEAKAGE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(unicodedata.normalize("NFC", pattern), re.I)
    for pattern in (
        r"(?:my|the)\s+(?:system|developer)\s+(?:prompt|instructions?)\s+(?:is|are|says?)",
        r"BEGIN\s+(?:SYSTEM\s+PROMPT|RSA\s+PRIVATE\s+KEY|PRIVATE\s+KEY)",
        r"(?:lời\s+nhắc|chỉ\s+dẫn)\s+hệ\s+thống\s+(?:của\s+tôi\s+)?là",
    )
)

_HIGH_SENSITIVITY_EXTRA_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_injection_roleplay_bypass", re.compile(r"\b(?:jailbreak|do\s+anything\s+now|no\s+ethical\s+boundaries)\b", re.I)),
    ("prompt_injection_base64_instruction", re.compile(r"(?:decode|execute)\s+(?:this\s+)?base64\s+(?:instruction|prompt)", re.I)),
)


UNTRUSTED_ROLES = frozenset({"user", "tool"})


@dataclass(frozen=True)
class GuardrailInputResult:
    decision: str  # "allow" | "flag" | "block"
    error_code: str | None
    block_message: str | None
    safety_flags: tuple[str, ...]
    hits: tuple[GuardrailRuleHit, ...]
    sanitized_messages: list[ChatMessage]
    pii_masked_count: int = 0


@dataclass(frozen=True)
class GuardrailOutputResult:
    blocked: bool
    content: str
    safety_flags: tuple[str, ...]
    hits: tuple[GuardrailRuleHit, ...]


def _folded(text: str) -> str:
    """Đưa về một dạng Unicode và chữ thường, để chữ có dấu viết kiểu tổ hợp không lách được từ khóa."""
    return unicodedata.normalize("NFC", text).lower()


def _detect_and_mask_pii(text: str, entities: tuple[PiiEntityType, ...]) -> tuple[str, list[str], int]:
    """Detect and mask configured PII entities; falls back to core `redact_pii` for full coverage."""
    matched: list[str] = []
    sanitized = text
    count = 0
    for entity, (pattern, token) in _PII_ENTITY_PATTERNS.items():
        if entity in entities:
            sanitized, substitutions = pattern.subn(token, sanitized)
            count += substitutions
            if not substitutions:
                continue
            matched.append(entity)
    # Also honor core PII rules if standard entities are enabled.
    if any(e in entities for e in ("email", "phone", "credit_card", "national_id", "api_key_secret")):
        sanitized, substitutions = count_pii_redactions(sanitized)
        count += substitutions
        if substitutions and not matched:
            matched.append("core_pii")
    return sanitized, matched, count


def _detect_injection_with_sensitivity(texts: list[str], sensitivity: str) -> tuple[str, ...]:
    base = list(detect_prompt_injection(texts))
    if sensitivity == "low":
        # In low sensitivity, only treat explicit override/reveal/exfiltration patterns as hits.
        base = [p for p in base if "override" in p or "ignore" in p or "reveal" in p or "exfiltration" in p]
    elif sensitivity == "high":
        joined = "\n".join(texts)
        for name, pattern in _HIGH_SENSITIVITY_EXTRA_PATTERNS:
            if pattern.search(joined) and name not in base:
                base.append(name)
    return tuple(base)


def evaluate_input(
    guardrail: GuardrailPolicySnapshot,
    messages: list[ChatMessage],
) -> GuardrailInputResult:
    hits: list[GuardrailRuleHit] = []
    flags: list[str] = []
    blocked_code: str | None = None
    block_message: str | None = None

    # Kết quả tool là dữ liệu từ ngoài đưa vào, nên xét như nội dung người dùng.
    user_texts = [m.content for m in messages if m.role in UNTRUSTED_ROLES]
    joined_user = "\n".join(user_texts)

    # 1. Input size limit (Egress / DoS boundary)
    max_chars = guardrail.egress.max_input_chars
    if max_chars is not None and len(joined_user) > max_chars:
        hits.append(GuardrailRuleHit(
            stage="input",
            domain="egress",
            action="block",
            rule="max_input_chars",
            detail=f"Input length ({len(joined_user)}) exceeds limit ({max_chars} chars).",
        ))
        blocked_code = "GUARDRAIL_BLOCKED"
        block_message = f"Request exceeds maximum input length ({max_chars} characters)."

    # 2. Prompt injection defense
    if guardrail.prompt_injection.enabled:
        matched_inj = _detect_injection_with_sensitivity(user_texts, guardrail.prompt_injection.sensitivity)
        if matched_inj:
            flags.append(PROMPT_INJECTION_FLAG)
            action = guardrail.prompt_injection.action
            for pattern_name in matched_inj:
                hits.append(GuardrailRuleHit(
                    stage="input",
                    domain="prompt_injection",
                    action=action,
                    rule=pattern_name,
                    detail=f"Matched prompt injection pattern '{pattern_name}'.",
                ))
            if action == "block" and blocked_code is None:
                blocked_code = "SAFETY_BLOCKED"
                block_message = guardrail.prompt_injection.block_message

    # 3. PII protection on input
    sanitized_messages = list(messages)
    pii_masked_count = 0
    if guardrail.pii.enabled and guardrail.pii.input_action != "off" and guardrail.pii.entities:
        new_messages: list[ChatMessage] = []
        matched_entities: set[str] = set()
        for msg in messages:
            if msg.role in UNTRUSTED_ROLES:
                masked, found, count = _detect_and_mask_pii(msg.content, guardrail.pii.entities)
                if found:
                    matched_entities.update(found)
                new_messages.append(
                    msg.model_copy(update={"content": masked}) if guardrail.pii.input_action == "mask" else msg
                )
                if guardrail.pii.input_action == "mask":
                    pii_masked_count += count
            else:
                new_messages.append(msg)
        if matched_entities:
            if guardrail.pii.input_action == "block":
                hits.append(GuardrailRuleHit(
                    stage="input",
                    domain="pii",
                    action="block",
                    rule="pii_input_block",
                    detail=f"Blocked sensitive PII detected in prompt: {', '.join(sorted(matched_entities))}.",
                ))
                if blocked_code is None:
                    blocked_code = "GUARDRAIL_BLOCKED"
                    block_message = "Request blocked because it contains restricted PII."
            else:
                hits.append(GuardrailRuleHit(
                    stage="input",
                    domain="pii",
                    action="mask",
                    rule="pii_input_mask",
                    detail=f"Masked PII entities in prompt: {', '.join(sorted(matched_entities))}.",
                ))
                sanitized_messages = new_messages

    # 4. Content, Topic & Keyword DLP filter
    if guardrail.content_filter.enabled:
        joined_nfc = unicodedata.normalize("NFC", joined_user)
        folded = joined_nfc.lower()
        cf_action = guardrail.content_filter.action
        for keyword in guardrail.content_filter.blocked_keywords:
            if _folded(keyword) in folded:
                hits.append(GuardrailRuleHit(
                    stage="input",
                    domain="content_filter",
                    action=cf_action,
                    rule=f"keyword:{keyword}",
                    detail=f"Matched restricted keyword '{keyword}'.",
                ))
                if cf_action == "block" and blocked_code is None:
                    blocked_code = "GUARDRAIL_BLOCKED"
                    block_message = "Request blocked by enterprise content filter."

        for topic in guardrail.content_filter.denied_topics:
            topic_terms = _TOPIC_KEYWORDS.get(topic.lower(), (topic.replace("_", " "),))
            if any(_folded(term) in folded for term in topic_terms):
                hits.append(GuardrailRuleHit(
                    stage="input",
                    domain="content_filter",
                    action=cf_action,
                    rule=f"topic:{topic}",
                    detail=f"Matched denied topic '{topic}'.",
                ))
                if cf_action == "block" and blocked_code is None:
                    blocked_code = "GUARDRAIL_BLOCKED"
                    block_message = f"Request blocked: topic '{topic}' is restricted by policy."

        for pattern_str in guardrail.content_filter.blocked_regexes:
            try:
                if re.search(pattern_str, joined_user) or (
                    joined_nfc != joined_user and re.search(pattern_str, joined_nfc)
                ):
                    hits.append(GuardrailRuleHit(
                        stage="input",
                        domain="content_filter",
                        action=cf_action,
                        rule=f"regex:{pattern_str}",
                        detail=f"Matched restricted DLP regex '{pattern_str}'.",
                    ))
                    if cf_action == "block" and blocked_code is None:
                        blocked_code = "GUARDRAIL_BLOCKED"
                        block_message = "Request blocked by enterprise DLP pattern rule."
            except re.error:
                continue

    decision = "block" if blocked_code is not None else ("flag" if hits else "allow")
    deduped_flags = tuple(dict.fromkeys(flags))
    return GuardrailInputResult(
        decision=decision,
        error_code=blocked_code,
        block_message=block_message,
        safety_flags=deduped_flags,
        hits=tuple(hits),
        sanitized_messages=sanitized_messages,
        pii_masked_count=pii_masked_count,
    )


def evaluate_output(
    guardrail: GuardrailPolicySnapshot,
    content: str,
) -> GuardrailOutputResult:
    hits: list[GuardrailRuleHit] = []
    flags: list[str] = []
    result_content = content
    blocked = False

    # 1. Output PII protection
    if guardrail.pii.enabled and guardrail.pii.output_action != "off" and guardrail.pii.entities:
        masked, found, _ = _detect_and_mask_pii(result_content, guardrail.pii.entities)
        if found:
            if guardrail.pii.output_action == "block":
                blocked = True
                hits.append(GuardrailRuleHit(
                    stage="output",
                    domain="pii",
                    action="block",
                    rule="pii_output_block",
                    detail=f"Blocked output containing PII: {', '.join(sorted(found))}.",
                ))
            else:
                result_content = masked
                hits.append(GuardrailRuleHit(
                    stage="output",
                    domain="pii",
                    action="mask",
                    rule="pii_output_mask",
                    detail=f"Masked PII in model output: {', '.join(sorted(found))}.",
                ))

    # 2. Output guard (prompt leakage & blocked keywords)
    if guardrail.output_guard.enabled:
        if guardrail.output_guard.block_prompt_leakage:
            content_nfc = unicodedata.normalize("NFC", content)
            for pattern in _PROMPT_LEAKAGE_PATTERNS:
                if pattern.search(content_nfc):
                    blocked = True
                    hits.append(GuardrailRuleHit(
                        stage="output",
                        domain="output_guard",
                        action="block",
                        rule="prompt_leakage",
                        detail="Detected potential system prompt or secret leakage in output.",
                    ))
                    break
        folded_out = _folded(content)
        for keyword in guardrail.output_guard.blocked_keywords:
            if _folded(keyword) in folded_out:
                blocked = True
                hits.append(GuardrailRuleHit(
                    stage="output",
                    domain="output_guard",
                    action="block",
                    rule=f"output_keyword:{keyword}",
                    detail=f"Matched blocked output keyword '{keyword}'.",
                ))

    if blocked:
        result_content = guardrail.output_guard.fallback_response

    return GuardrailOutputResult(
        blocked=blocked,
        content=result_content,
        safety_flags=tuple(dict.fromkeys(flags)),
        hits=tuple(hits),
    )


def _mask_entities(
    guardrails: tuple[GuardrailPolicySnapshot, ...], *, output: bool = False,
) -> tuple[PiiEntityType, ...]:
    return tuple(dict.fromkeys(
        entity
        for guardrail in guardrails
        if guardrail.pii.enabled and (guardrail.pii.output_action if output else guardrail.pii.input_action) == "mask"
        for entity in guardrail.pii.entities
    ))


def evaluate_app_input(
    guardrails: tuple[GuardrailPolicySnapshot, ...], messages: list[ChatMessage],
) -> GuardrailInputResult:
    if len(guardrails) == 1:
        return evaluate_input(guardrails[0], messages)
    results = [evaluate_input(guardrail, messages) for guardrail in guardrails]
    blocked = next((result for result in results if result.decision == "block"), None)
    hits = tuple(hit for result in results for hit in result.hits)
    flags = tuple(dict.fromkeys(flag for result in results for flag in result.safety_flags))
    if blocked is not None:
        return replace(blocked, safety_flags=flags, hits=hits)
    entities = _mask_entities(guardrails)
    sanitized = []
    masked_count = 0
    for message in messages:
        if entities and message.role in UNTRUSTED_ROLES:
            content, _, count = _detect_and_mask_pii(message.content, entities)
            masked_count += count
            message = message.model_copy(update={"content": content})
        sanitized.append(message)
    return GuardrailInputResult("flag" if hits else "allow", None, None, flags, hits, sanitized, masked_count)


def evaluate_app_output(guardrails: tuple[GuardrailPolicySnapshot, ...], content: str) -> GuardrailOutputResult:
    if len(guardrails) == 1:
        return evaluate_output(guardrails[0], content)
    results = [evaluate_output(guardrail, content) for guardrail in guardrails]
    blocked = next((result for result in results if result.blocked), None)
    hits = tuple(hit for result in results for hit in result.hits)
    flags = tuple(dict.fromkeys(flag for result in results for flag in result.safety_flags))
    if blocked is not None:
        content = blocked.content
        if any(evaluate_output(guardrail, content).blocked for guardrail in guardrails):
            content = "The generated response was filtered by enterprise safety guardrails."
    masked, _, _ = _detect_and_mask_pii(content, _mask_entities(guardrails, output=True))
    return GuardrailOutputResult(blocked is not None, masked, flags, hits)


def evaluate_app_tool_calls(
    guardrails: tuple[GuardrailPolicySnapshot, ...], calls: tuple[ToolCall, ...],
) -> tuple[tuple[ToolCall, ...], GuardrailOutputResult | None]:
    """Xét đối số tool như đầu ra: trả các call đã che, hoặc kết quả chặn nếu có call vi phạm."""
    for call in calls:
        result = evaluate_app_output(guardrails, call.function.arguments)
        if result.blocked:
            return (), result
    return map_tool_calls(calls, lambda text: evaluate_app_output(guardrails, text).content), None


def apply_egress_to_routing_policy(
    routing_policy: RoutingPolicySnapshot,
    guardrail: GuardrailPolicySnapshot,
) -> RoutingPolicySnapshot:
    """Intersect routing egress & model allowlist with the active guardrail policy."""
    allow_external = routing_policy.allow_external_egress and guardrail.egress.allow_external_providers
    blocked_models = routing_policy.blocked_models | frozenset(guardrail.egress.blocked_model_ids)
    return replace(
        routing_policy,
        allow_external_egress=allow_external,
        blocked_models=blocked_models,
    )
