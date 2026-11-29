"""Phiên bản quy tắc an toàn nằm trong fingerprint cổng hồi quy (AIP-01 FR-009)."""

import inspect
import re
from hashlib import sha256

import pytest

from src.services import prompt_routing, prompt_safety, safety_rules
from src.services.active_gateway import ActiveRoutingSettings

# Logic chặn viết bằng code, không nằm trong regex.
_RULE_FUNCTIONS = (
    prompt_routing._luhn_valid,
    prompt_routing._card,
    prompt_routing._citizen_id,
    prompt_routing._phone,
    prompt_routing.count_pii_redactions,
    prompt_routing.contains_pii,
    prompt_routing.redact_pii,
    prompt_routing.default_payload_guard,
    prompt_routing.sanitize_response,
    prompt_safety.detect_prompt_injection,
)


PINNED_RULES = ("safety-1", "150862946ab876d8632f69c979b9a727f91b93cdc2c98820dc099761ea747a13")


def _rules_digest() -> str:
    source = "".join(inspect.getsource(function) for function in _RULE_FUNCTIONS)
    return sha256((safety_rules.safety_patterns_digest() + source).encode("utf-8")).hexdigest()


def _fingerprint(**overrides) -> str:
    config = ActiveRoutingSettings(_env_file=None, **overrides)
    return config.fingerprint(classifier_available=False, environment="test")


def test_changing_a_safety_rule_requires_a_new_version():
    # Khi ca này hỏng: tăng SAFETY_RULES_VERSION nếu hành vi chặn đổi, rồi cập nhật cặp ghim.
    # Bằng chứng hồi quy cũ hết khớp khi version hoặc regex đổi.
    assert (safety_rules.SAFETY_RULES_VERSION, _rules_digest()) == PINNED_RULES


def test_regression_fingerprint_is_stable_for_unchanged_rules():
    assert _fingerprint() == _fingerprint()
    assert safety_rules.safety_rules_fingerprint() == safety_rules.safety_rules_fingerprint()


def test_regression_fingerprint_follows_the_rule_version(monkeypatch):
    before = _fingerprint()
    monkeypatch.setattr(safety_rules, "SAFETY_RULES_VERSION", "safety-next")
    assert _fingerprint() != before


@pytest.mark.parametrize("group", ["PII_RULE_PATTERNS", "INJECTION_PATTERNS"])
@pytest.mark.parametrize("change", ["pattern", "flags", "removed"])
def test_regression_fingerprint_follows_every_rule_pattern(monkeypatch, group, change):
    before = _fingerprint()
    rules = getattr(safety_rules, group)
    name, pattern = rules[0]
    replaced = {
        "pattern": ((name, re.compile(pattern.pattern + "x?", pattern.flags)), *rules[1:]),
        "flags": ((name, re.compile(pattern.pattern, pattern.flags | re.MULTILINE)), *rules[1:]),
        "removed": rules[1:],
    }[change]
    monkeypatch.setattr(safety_rules, group, replaced)
    assert _fingerprint() != before


def test_every_masking_pattern_is_part_of_the_versioned_rules():
    # Mẫu mới trong bộ che phải được thêm vào PII_RULE_PATTERNS.
    listed = {pattern for _, pattern in safety_rules.PII_RULE_PATTERNS}
    direct = re.findall(r"_[A-Z_]+?_RE(?![A-Z_])", inspect.getsource(prompt_routing.count_pii_redactions))
    assert direct and {getattr(prompt_routing, name) for name in direct} <= listed
    assert {pattern for pattern, _ in prompt_routing._VALIDATED_PII} <= listed
