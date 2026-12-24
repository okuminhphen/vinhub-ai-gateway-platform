"""Phiên bản của bộ quy tắc chặn an toàn trong fingerprint cổng hồi quy (F03, F05; AIP-01 FR-009).

Bộ quy tắc gồm che PII và bí mật trong `prompt_routing` và nhận diện prompt
injection trong `prompt_safety`. Đổi regex làm digest đổi ngay. Logic kiểm tra
bằng code (ví dụ Luhn, đầu số điện thoại) không nằm trong regex nên phải tăng
SAFETY_RULES_VERSION; `tests/test_services/test_safety_rules.py` ghim hai thứ
này với nhau.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from functools import cache
from hashlib import sha256

from src.services import guardrail_engine
from src.services.prompt_routing import _REQUEST_TOKEN, PII_RULE_PATTERNS
from src.services.prompt_safety import INJECTION_PATTERNS

SAFETY_RULES_VERSION = "safety-6"


def safety_patterns_digest() -> str:
    """SHA-256 của tên, mẫu và cờ regex theo đúng thứ tự áp dụng."""
    return _digest({"pii": _described(PII_RULE_PATTERNS), "prompt_injection": _described(INJECTION_PATTERNS)})


def _described(patterns: Iterable[tuple[str, re.Pattern[str]]]) -> list[tuple[str, str, int]]:
    return [(name, pattern.pattern, pattern.flags) for name, pattern in patterns]


def _digest(rules: object) -> str:
    return sha256(json.dumps(rules, sort_keys=True).encode("utf-8")).hexdigest()


def safety_rules_fingerprint() -> dict[str, str]:
    return {"version": SAFETY_RULES_VERSION, "patterns_sha256": safety_patterns_digest()}


# Mọi regex mà Gateway Go chạy, gồm cả guardrail. `scripts/export_safety_golden.py` xuất chúng ra file.
GATEWAY_RULE_PATTERNS: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {
    "pii": PII_RULE_PATTERNS,
    "request_token": (("request_token", _REQUEST_TOKEN),),
    "prompt_injection": INJECTION_PATTERNS,
    "prompt_injection_high": guardrail_engine._HIGH_SENSITIVITY_EXTRA_PATTERNS,
    "guardrail_pii": tuple(
        (entity, pattern) for entity, (pattern, _) in guardrail_engine._PII_ENTITY_PATTERNS.items()
    ),
    "prompt_leakage": tuple(
        (f"prompt_leakage_{index}", pattern)
        for index, pattern in enumerate(guardrail_engine._PROMPT_LEAKAGE_PATTERNS, 1)
    ),
}


@cache
def gateway_rules_fingerprint() -> dict[str, str]:
    """Go so mã này với mã trong file luật đi kèm nó và từ chối chạy khi khác nhau (FR-013-10)."""
    return {"version": SAFETY_RULES_VERSION, "patterns_sha256": _digest({
        "patterns": {group: _described(patterns) for group, patterns in GATEWAY_RULE_PATTERNS.items()},
        "markers": {entity: marker for entity, (_, marker) in guardrail_engine._PII_ENTITY_PATTERNS.items()},
        "topics": guardrail_engine._TOPIC_KEYWORDS,
    })}
