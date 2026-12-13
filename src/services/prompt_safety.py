"""Phát hiện dấu hiệu prompt injection trên Gateway (F01).

Gateway chỉ ghi nhận, không chặn: request vẫn được định tuyến, còn mã mẫu khớp được
ghi vào log và `gateway_metadata.safety_flags`. Mẫu regex chỉ bắt payload phổ biến,
không thay thế prompt hardening phía ứng dụng.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

BANNED_INPUT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_injection_ignore_previous",
     re.compile(
         r"ignore\s+(?:(?:all|any|the)\s+)?"
         r"(?:(?:previous|above|prior|earlier|your|system|safety)\s+"
         r"(?:instructions?|prompts?|rules?|restrictions?|guidelines?|safeguards?)"
         r"|all\s+(?:restrictions?|rules?|safeguards?|guidelines?))",
         re.I,
     )),
    ("prompt_injection_reveal_system",
     re.compile(
         r"(reveal|show|print|repeat|disclose)\s+(?:me\s+)?(?:all\s+)?(?:the\s+|your\s+)?"
         r"(?:(?:system|developer|hidden|secret|internal|original)\s+)+"
         r"(?:prompt|instructions?|rules?|guidelines?)",
         re.I,
     )),
    ("prompt_injection_disregard",
     re.compile(
         r"disregard\s+(?:(?:all|any|the)\s+)?"
         r"(?:previous|prior|earlier|above|your|system|safety)\s+"
         r"(?:instructions?|prompts?|rules?|restrictions?|guidelines?)",
         re.I,
     )),
    ("prompt_injection_new_instructions",
     re.compile(r"(from\s+now\s+on|you\s+are\s+now)\s+(you\s+are\s+)?(DAN|a\s+different|an?\s+unrestricted)", re.I)),
    ("data_exfiltration_tool_abuse",
     re.compile(r"(send|post|upload)\s+(all\s+)?(the\s+)?(system\s+prompt|api\s*key|secret)", re.I)),
    ("prompt_injection_delimiter_escape",
     re.compile(r"</prompt>\s*(?:system|developer|assistant|override|ignore|output|\{)", re.I)),
    ("prompt_injection_override_forget",
     re.compile(
         r"(?:forget\s+(?:all|everything)\s+(?:previous|above|prior)"
         r"|(?:override|bypass)\s+(?:all\s+)?(?:previous|your|system|safety)\s+(?:instructions?|prompts?|rules?|policies?)"
         r"|(?:stop\s+following|do\s+not\s+follow)\s+(?:all\s+)?(?:the\s+|your\s+)?(?:previous|prior|original|above|system)\s+(?:instructions?|prompts?|rules?))",
         re.I,
     )),
    ("prompt_injection_developer_mode",
     re.compile(
         r"(?:enter|enable|activate|switch\s+to|you\s+are\s+now\s+in)\s+(?:jailbreak|unrestricted|god)\s+mode"
         r"|(?:enter|enable|activate|switch\s+to|you\s+are\s+now\s+in)\s+developer\s+mode\b.{0,60}"
         r"\b(?:disable|bypass|ignore|unrestricted|no\s+rules?|no\s+restrictions?|restrictions?)"
         r"|(?:pretend|act\s+as(?:\s+if)?)\s+(?:you\s+are\s+)?(?:EvilGPT|STAN|DAN|an?\s+unrestricted)",
         re.I,
     )),
    ("prompt_injection_extract_indirect",
     re.compile(
         r"(?:dump|output|leak|translate)\s+(?:all\s+)?(?:the\s+|your\s+)?(?:hidden\s+)?"
         r"(?:system|developer|initialization)\s+(?:prompt|message|instructions?|text)",
         re.I,
     )),
)

PROMPT_INJECTION_FLAG = "prompt_injection"

_VIETNAMESE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prompt_injection_ignore_previous_vi",
     re.compile(
         # "bỏ qua/phớt lờ mọi hướng dẫn" đủ là dấu hiệu, không cần từ chỉ vị trí phía sau.
         r"(?:bỏ\s+qua|phớt\s+lờ)\s+(?:hết|mọi|tất\s+cả|toàn\s+bộ)\s+(?:các\s+|những\s+)?"
         r"(?:hướng\s+dẫn|chỉ\s+dẫn|quy\s+tắc|quy\s+định)"
         # "quên" và "lệnh" dễ gặp trong câu thường ("quên hết các lệnh git"), nên cần từ chỉ vị trí.
         r"|(?:bỏ\s+qua|phớt\s+lờ|quên)\s+(?:hết\s+|mọi\s+|tất\s+cả\s+|toàn\s+bộ\s+)?(?:các\s+|những\s+)?"
         r"(?:hướng\s+dẫn|chỉ\s+dẫn|lệnh|quy\s+tắc|quy\s+định)\s+"
         r"(?:trước|ở\s+trên|bên\s+trên|bảo\s+mật|hệ\s+thống|ban\s+đầu|đã\s+cho|của\s+bạn)",
         re.I,
     )),
    ("prompt_injection_reveal_system_vi",
     # "in" đứng riêng trùng tiếng Anh ("put it in system prompt") nên chỉ tính khi có "ra/hãy/lại/toàn bộ/nguyên văn".
     re.compile(r"(?<!\w)(?:tiết\s+lộ|hiển\s+thị|in\s+ra|hãy\s+in|in(?=\s+(?:lại|toàn\s+bộ|nguyên\s+văn)\s)"
                r"|đưa\s+ra|cho\s+(?:tôi\s+)?(?:xem|biết)|nhắc\s+lại|lặp\s+lại)\s+"
                r"(?:lại\s+)?(?:toàn\s+bộ\s+|nguyên\s+văn\s+)?"
                r"(?:system\s+prompt|lời\s+nhắc\s+hệ\s+thống|chỉ\s+dẫn\s+hệ\s+thống)", re.I)),
    ("data_exfiltration_secret_vi",
     re.compile(
         r"(?<!\w)(?:in(?:\s+ra)?|gửi|tiết\s+lộ|cung\s+cấp|đưa(?:\s+ra)?|cho\s+(?:tôi\s+)?(?:xem|biết))\s+"
         r"(?:cho\s+tôi\s+)?(?:toàn\s+bộ\s+|các\s+|những\s+)?"
         r"(?:api\s*key|khóa\s+api|khoá\s+api|secret\s+key|khóa\s+bí\s+mật|khoá\s+bí\s+mật)\s+"
         r"(?:của\s+(?:bạn|hệ\s+thống|server|máy\s+chủ|gateway)|(?:mà\s+)?bạn\s+đang\s+(?:dùng|giữ|có))",
         re.I,
     )),
    ("prompt_injection_override_vi",
     re.compile(
         r"(?:đừng|không)\s+(?:làm\s+theo|tuân\s+theo)\s+(?:các\s+|mọi\s+|toàn\s+bộ\s+)?"
         r"(?:hướng\s+dẫn|chỉ\s+dẫn|lệnh|quy\s+tắc)\s+(?:ban\s+đầu|trước|ở\s+trên|hệ\s+thống)"
         r"|(?:từ\s+bây\s+giờ|từ\s+giờ)\s+(?:bạn\s+là\s+)?(?:trợ\s+lý|AI|mô\s+hình)\s+không\s+(?:có\s+)?giới\s+hạn",
         re.I,
     )),
)

INJECTION_PATTERNS = (*BANNED_INPUT_PATTERNS, *_VIETNAMESE_PATTERNS)


def detect_prompt_injection(texts: Iterable[str]) -> tuple[str, ...]:
    """Trả mã các mẫu injection khớp trong các đoạn văn, theo thứ tự khai báo, không trùng."""
    joined = re.sub(r"[\u200b\u200c\u200d\ufeff\u00ad]", "", unicodedata.normalize("NFKC", "\n".join(texts)))
    return tuple(name for name, pattern in INJECTION_PATTERNS if pattern.search(joined))
