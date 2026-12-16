"""Phiên bản quy tắc an toàn nằm trong fingerprint cổng hồi quy (AIP-01 FR-009)."""

import inspect
import re
from hashlib import sha256

import pytest

from src.gateway import prompt_routing
from src.gateway.active_gateway import ActiveRoutingSettings
from src.guardrail import prompt_safety, safety_rules
from tests.conftest import make_f01_policy

# Logic chặn viết bằng code, không nằm trong regex.
_RULE_FUNCTIONS = (
    prompt_routing._luhn_valid,
    prompt_routing._card,
    prompt_routing._citizen_id,
    prompt_routing._phone,
    prompt_routing._labelled_pattern,
    prompt_routing._mask_labelled_value,
    prompt_routing._labelled,
    prompt_routing._date_of_birth,
    prompt_routing.count_pii_redactions,
    prompt_routing._mask_pii,
    prompt_routing.RequestPII,
    prompt_routing._filter_generated_pii,
    prompt_routing.contains_pii,
    prompt_routing.redact_pii,
    prompt_routing.default_payload_guard,
    prompt_routing.sanitize_response,
    prompt_safety.detect_prompt_injection,
)


PINNED_RULES = ("safety-6", "9e3ada1f31edd2e7a4de9f0442a40caf7c24281251a5acf40c02207a777e6298")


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
    direct = re.findall(r"_[A-Z_]+?_RE(?![A-Z_])", inspect.getsource(prompt_routing._mask_pii))
    assert direct and {getattr(prompt_routing, name) for name in direct} <= listed
    assert {pattern for pattern, _ in prompt_routing._VALIDATED_PII} <= listed


@pytest.mark.parametrize(("raw", "expected"), [
    ("STK: 123456", "STK: [BANK_ACCOUNT]"),
    ("MST: 1234567890", "MST: [TAX_ID]"),
    ("mã số thuế 1234567890-001.", "mã số thuế [TAX_ID]."),
    ("ma so thue la 1234567890", "ma so thue la [TAX_ID]"),
    ("Tax code 1234567890", "Tax code [TAX_ID]"),
    ("Tax ID: 1234567890-003", "Tax ID: [TAX_ID]"),
    ("so tai khoan ngan hang la 1903665512345678901", "so tai khoan ngan hang la [BANK_ACCOUNT]"),
    ("Vietcombank: 1234-5678-01", "Vietcombank: [BANK_ACCOUNT]"),
    ("Đối chiếu 1234567890 (STK)", "Đối chiếu [BANK_ACCOUNT] (STK)"),
    ("BHYT DN4011234567890", "BHYT [INSURANCE_ID]"),
    ("Thẻ DN 4 01 1234567890", "Thẻ [INSURANCE_ID]"),
    ("ma BHXH 1234567890", "ma BHXH [INSURANCE_ID]"),
    ("mã BHXH số 1234567890", "mã BHXH số [INSURANCE_ID]"),
    ("Số hộ chiếu: B1234567", "Số hộ chiếu: [PASSPORT]"),
    ("passport no. C7654321", "passport no. [PASSPORT]"),
    ("ho chieu N1234567", "ho chieu [PASSPORT]"),
    ("số CMND 123456789", "số CMND [ID_NUMBER]"),
    ("Số CMND cũ: 012345678.", "Số CMND cũ: [ID_NUMBER]."),
    ("chung minh nhan dan so 123456789", "chung minh nhan dan so [ID_NUMBER]"),
    ("Use gsk_FakeGroqKey1234567890abcdef123456 now", "Use [SECRET] now"),
    ("GitHub PAT ghp_FakeGitHubToken1234567890abcdefghij", "GitHub PAT [SECRET]"),
    ("AWS key " + "AKIA" + "IOSFODNN7EXAMPLE leaked", "AWS key [SECRET] leaked"),
    ("Slack xoxb-123456789012-123456789012-FakeSlackToken1234", "Slack [SECRET]"),
    ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.FakeSig12345", "Authorization: [SECRET]"),
    ("Xe 30A-123.45", "Xe [PLATE]"),
    ("Xe 59X1-12345", "Xe [PLATE]"),
    ("Ngày sinh của tôi là 29/02/2000", "Ngày sinh của tôi là [DOB]"),
    ("sinh ngay 01-12-2004", "sinh ngay [DOB]"),
    ("DOB: 2004-12-01", "DOB: [DOB]"),
    ("Ngày sinh: 01/12/2004.", "Ngày sinh: [DOB]."),
])
def test_g1_masks_new_pii_in_egress_and_response(raw, expected):
    policy = make_f01_policy()
    redacted, count = prompt_routing.count_pii_redactions(raw)
    assert (redacted, count) == (expected, 1)
    assert not prompt_routing.contains_pii(redacted)
    assert prompt_routing.sanitize_response(raw) == expected
    outbound = prompt_routing.default_payload_guard(raw, policy.model("B1"), policy, 1)
    assert (outbound.allowed, outbound.content) == (True, expected)


@pytest.mark.parametrize("text", [
    "INC-207 · HTTP 502 · cổng 8080 · bản 1.2.3",
    "Mã đơn 1234567890 và mã ticket 1234567890-001.",
    "mstaging 1234567890 và tax identity 1234567890",
    "MST: 123456789, mã số thuế 12345678901",
    "tax ID 1234567890-12 hoặc ma so thue 1234567890-1234",
    "Kiểm tra đơn 123456789 hoặc ticket 1234567890.",
    "Khởi động ngày 01/12/2026 và chốt vào 2026-12-02.",
    "Bộ định tuyến 192.0.2.1 và MAC 02:00:00:00:00:01",
    "Tài khoản đang khoá. Kiểm tra đơn 123456789.",
    "STK: 12345; CMND: 12345678; BHXH: 123456789",
    "Mã hàng B1234567; passport B123456789; mã BHYT DN6011234567891",
    "Cấu hình xe 30AAA-12345 và ký hiệu ticket-30A-12345",
    "DOB: 31/02/2000 hoặc sinh ngày 29/02/2001",
    "Ngày sinh: 01/12/2004/02",
])
def test_g1_keeps_operational_codes_or_malformed_identifiers(text):
    assert prompt_routing.count_pii_redactions(text) == (text, 0)
