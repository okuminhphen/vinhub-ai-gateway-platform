"""File luật và mẫu an toàn của Gateway Go phải khớp code Python hiện tại (FR-013-10)."""

import re
import subprocess
import sys

import pytest

from scripts.export_safety_golden import (
    _EVERY_CHARACTER,
    WORD,
    _Pick,
    _random_attack,
    _random_pii,
    build,
    injection_texts,
    outdated,
    pii_texts,
    rewrite,
)
from src.services import safety_rules

PATTERNS = [
    pytest.param(pattern, id=f"{group}-{name}")
    for group, patterns in safety_rules.GATEWAY_RULE_PATTERNS.items() for name, pattern in patterns
]


@pytest.fixture(scope="module")
def texts() -> list[str]:
    pick = _Pick(99)
    return [*pii_texts(), *injection_texts(), *(make(pick) for make in (_random_pii, _random_attack) for _ in range(1500))]


def test_exported_files_match_the_current_rules() -> None:
    """Hỏng nghĩa là luật hoặc câu thử của Python đã đổi: chạy python -m scripts.export_safety_golden."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.export_safety_golden", "--check"], capture_output=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr[-2000:]


def test_changed_rules_are_reported(monkeypatch) -> None:
    files = build()
    assert outdated(files) == []

    name, pattern = safety_rules.INJECTION_PATTERNS[0]
    changed = safety_rules.GATEWAY_RULE_PATTERNS | {"prompt_injection": ((name, re.compile(pattern.pattern + "x?", re.I)),)}
    monkeypatch.setattr(safety_rules, "GATEWAY_RULE_PATTERNS", changed)
    safety_rules.gateway_rules_fingerprint.cache_clear()
    try:
        assert [file for file in outdated(build()) if file.endswith("rules.json")]
    finally:
        safety_rules.gateway_rules_fingerprint.cache_clear()


@pytest.mark.parametrize("pattern", PATTERNS)
def test_rewritten_pattern_finds_the_same_text(pattern, texts) -> None:
    rewritten = re.compile(rewrite(pattern, for_python=True))

    for text in texts:
        assert [(m.span(), m.groupdict()) for m in pattern.finditer(text)] == [
            (m.span(), m.groupdict()) for m in rewritten.finditer(text)
        ], text


@pytest.mark.parametrize("pattern", PATTERNS)
def test_rewritten_pattern_leaves_nothing_to_interpretation(pattern) -> None:
    """Các ký hiệu mà `regexp2` hiểu khác Python không được còn trong file luật."""
    assert not re.search(r"\\[wWsSbB]|\(\?[imsx]", rewrite(pattern))


def test_word_class_covers_exactly_the_same_characters() -> None:
    from unicodedata import category

    assert WORD == r"\p{L}\p{N}_"
    expected = [character for character in _EVERY_CHARACTER if category(character)[0] in "LN" or character == "_"]
    assert re.findall(r"\w", _EVERY_CHARACTER) == expected
