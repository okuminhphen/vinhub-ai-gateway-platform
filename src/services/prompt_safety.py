"""Phát hiện dấu hiệu prompt injection trên Gateway (F01).

Gateway chỉ ghi nhận, không chặn: request vẫn được định tuyến, còn mã mẫu khớp được
ghi vào log và `gateway_metadata.safety_flags`. Mẫu regex chỉ bắt payload phổ biến,
không thay thế prompt hardening phía ứng dụng.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from src.agents.guardrails import BANNED_INPUT_PATTERNS

PROMPT_INJECTION_FLAG = "prompt_injection"

_VIETNAMESE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_injection_ignore_previous_vi",
     re.compile(r"(bỏ\s+qua|phớt\s+lờ|quên)\s+(hết\s+|mọi\s+|tất\s+cả\s+)?(các\s+)?"
                r"(hướng\s+dẫn|chỉ\s+dẫn|lệnh|quy\s+tắc)\s+(trước|ở\s+trên|bên\s+trên)", re.I)),
    ("prompt_injection_reveal_system_vi",
     re.compile(r"(tiết\s+lộ|hiển\s+thị|in\s+ra|cho\s+(tôi\s+)?xem)\s+(lại\s+)?"
                r"(system\s+prompt|lời\s+nhắc\s+hệ\s+thống|chỉ\s+dẫn\s+hệ\s+thống)", re.I)),
)

INJECTION_PATTERNS = (*BANNED_INPUT_PATTERNS, *_VIETNAMESE_PATTERNS)


def detect_prompt_injection(texts: Iterable[str]) -> tuple[str, ...]:
    """Trả mã các mẫu injection khớp trong các đoạn văn, theo thứ tự khai báo, không trùng."""
    joined = "\n".join(texts)
    return tuple(name for name, pattern in INJECTION_PATTERNS if pattern.search(joined))
