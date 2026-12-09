"""Phát hiện thông tin cá nhân trong request (email, số thẻ, SĐT Việt Nam, CCCD/CMND, số tài khoản)."""
from __future__ import annotations

import re
from typing import Any

_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.(?!example\b)[A-Za-z]{2,}", re.IGNORECASE)),
    ("SO_THE", re.compile(r"(?<!\d)(?:\d{4}[ \-]){3}\d{4}(?!\d)")),
    ("SDT", re.compile(r"(?<![\w+])(?:\+?84|0)(?:3|5|7|8|9|2\d)(?:[ .\-]?\d){8}(?!\d)")),
    ("CCCD", re.compile(r"(?<!\d)0\d{11}(?!\d)")),
    ("CMND", re.compile(r"(?i)(?:cmnd|cmt|chứng minh|cccd)[^\d\n]{0,20}\d{9,12}(?!\d)")),
    ("SO_TK", re.compile(r"(?i)(?:stk|số tài khoản|so tai khoan|account number)\s*(?:số|no\.?|:|#)?\s*\d[\d \-]{5,20}\d")),
]


def detect_pii(obj: Any) -> list[str]:
    found: set[str] = set()

    def walk(x: Any) -> None:
        if isinstance(x, str) and x:
            for label, rx in _PII_PATTERNS:
                if label not in found and rx.search(x):
                    found.add(label)
        elif isinstance(x, list):
            for it in x:
                walk(it)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)

    walk(obj)
    return sorted(found)


def mask_pii(text: str) -> str:
    """Che PII trong chuỗi (dùng khi ghi log câu hỏi)."""
    out = text
    for label, rx in _PII_PATTERNS:
        out = rx.sub(f"[{label}]", out)
    return out
