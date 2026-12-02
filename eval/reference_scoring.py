"""Bộ chấm reference có phiên bản dùng cho ma trận và runner Router v2."""

import json
import re
from collections import Counter

from eval.pilot_data import _reject_constant, _unique_fields
from eval.routing_suite import _normalized, _quantity, score_reference

REFERENCE_SCORER_V2 = "reference-v2"
_MARKER = re.compile(r"^(?:đáp án|kết quả|vậy)(?:\s+cuối cùng)?(?:\s*[:：=,–-]\s*|\s+|$)|^=>\s*")
_ORDERED = re.compile(r"sắp\s+(?:xếp|thứ tự)|theo\s+thứ\s+tự|tăng\s+dần|giảm\s+dần|lần\s+lượt")
_QUANTITY_SUFFIX = re.compile(r"(?<![\w.,:+^-])([+-]?\d(?:[\d., ]*\d)?\s*(?:[%₫]|[^\W\d_]+(?:\s+[^\W\d_]+)*))$")
_COMPETING = re.compile(r"\b(?:hoặc|hay là|hay|or)\b")


def _plain(text: str) -> str:
    text = re.sub(r"\\(?:text|mathrm|mathbf|boxed)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:[,;! ]|quad\b|qquad\b)", " ", text)
    text = re.sub(r"\\([%₫])", r"\1", text)
    text = re.sub(r"\\[\[\]()]", "", text)
    text = re.sub(r"^[ \t]*(?:[-+*>#]+\s+|(?i:response)\s*:\s*)", "", text)
    return _normalized(text.translate(str.maketrans("", "", "*\x60$_{}"))).strip(" .!?\"“”")


def _conclusion(response: str) -> str:
    lines = [line for raw in response.splitlines() if (line := _plain(raw)) and line not in ("text", "latex")]
    for index in range(len(lines) - 1, -1, -1):
        marker = _MARKER.match(lines[index])
        if marker:
            return lines[index][marker.end():].strip() or (lines[index + 1] if index + 1 < len(lines) else "")
    return lines[-1] if lines else ""


def score_reference_v2(response: str, reference: str, prompt: str) -> bool:
    if score_reference(response, reference):
        return True
    actual, expected = _conclusion(response), _plain(reference)
    if not actual or not expected:
        return False
    if _COMPETING.search(actual):
        return actual == expected

    quantity = _quantity(expected)
    if quantity is not None and quantity[1]:
        # Dừng ở câu cuối có số, kể cả khi đơn vị sai hoặc thiếu.
        lines = [_plain(raw) for raw in response.splitlines()]
        numeric = next((part for line in reversed(lines) for part in reversed(re.split(r"[.!?]\s+", line))
                        if re.search(r"\d", part)), "")
        if _COMPETING.search(numeric):
            return False
        match = _QUANTITY_SUFFIX.search(numeric)
        return bool(match and ("=" in numeric[:match.start()] or not re.search(r"\d", numeric[:match.start()]))
                    and _quantity(match[1]) == quantity)
    if score_reference(actual, expected):
        return True

    parts = [_plain(part) for part in reference.split(";")]
    if len(parts) < 2 or not all(parts):
        return False
    counts = Counter(parts)
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(counts, key=len, reverse=True))) + r")(?!\w)")
    # Kiểm toàn bộ các mục trong phản hồi, giữ thứ tự xuất hiện khi đề yêu cầu.
    observed = pattern.findall(" ".join(_plain(line) for line in response.splitlines()))
    if _ORDERED.search(_normalized(prompt)):
        return observed == parts
    return not counts - Counter(observed)


def json_extra_keys(response: str, expected: dict) -> bool:
    """Đúng mọi khóa yêu cầu nhưng có khóa thừa, với so sánh kiểu như scorer JSON."""
    text = response.strip()
    fence = re.fullmatch(r"\x60\x60\x60(?:json)?\s*(.*?)\s*\x60\x60\x60", text, re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence[1]
    try:
        actual = json.loads(text, object_pairs_hook=_unique_fields, parse_constant=_reject_constant)
        if not isinstance(actual, dict) or not expected.keys() < actual.keys():
            return False
        subset = {key: actual[key] for key in expected}
        return json.dumps(subset, sort_keys=True) == json.dumps(expected, sort_keys=True)
    except (ValueError, RecursionError):
        return False
