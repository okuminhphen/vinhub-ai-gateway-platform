"""Phiên bản của bộ quy tắc chặn an toàn trong fingerprint cổng hồi quy (F03, F05; AIP-01 FR-009).

Bộ quy tắc gồm che PII và bí mật trong `prompt_routing` và nhận diện prompt
injection trong `prompt_safety`. Đổi regex làm digest đổi ngay. Logic kiểm tra
bằng code (ví dụ Luhn, đầu số điện thoại) không nằm trong regex nên phải tăng
SAFETY_RULES_VERSION; `tests/test_services/test_safety_rules.py` ghim hai thứ
này với nhau.
"""

from __future__ import annotations

import json
from hashlib import sha256

from src.services.prompt_routing import PII_RULE_PATTERNS
from src.services.prompt_safety import INJECTION_PATTERNS

SAFETY_RULES_VERSION = "safety-5"


def safety_patterns_digest() -> str:
    """SHA-256 của tên, mẫu và cờ regex theo đúng thứ tự áp dụng."""
    rules = {
        group: [(name, pattern.pattern, pattern.flags) for name, pattern in patterns]
        for group, patterns in (("pii", PII_RULE_PATTERNS), ("prompt_injection", INJECTION_PATTERNS))
    }
    return sha256(json.dumps(rules, sort_keys=True).encode("utf-8")).hexdigest()


def safety_rules_fingerprint() -> dict[str, str]:
    return {"version": SAFETY_RULES_VERSION, "patterns_sha256": safety_patterns_digest()}
