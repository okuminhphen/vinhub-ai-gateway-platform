"""Dịch vụ F01 — định tuyến prompt theo độ khó, policy và fallback theo loại lỗi.

Vì sao tồn tại: prototype chọn model theo vai trò tác vụ agent (`get_llm`),
còn F01 chọn theo độ khó của prompt và policy của ứng dụng. Điểm gọi này
dành cho phía server: bên gọi truyền CallerContext đã xác thực, dịch vụ tự
kiểm tra quyền, chụp policy, phân loại và duyệt model. Mọi phụ thuộc bên
ngoài (provider, clock, policy, trace) được inject để kiểm thử tại biên
provider với thời gian giả lập. [Hợp đồng](specs/002-f01-prompt-routing/contracts/f01-routing.md)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from itertools import permutations
from typing import Any, Literal, Protocol

from openai import APITimeoutError

from src.models.f02 import ChatMessage, CompletionOptions, ToolCall
from src.models.observability import TokenUsage
from src.models.routing import (
    PUBLIC_ERROR_MESSAGES,
    AttemptOutcome,
    CallerContext,
    ClassifierErrorCode,
    ClassifierStatus,
    Difficulty,
    FinalStatus,
    ModelCandidate,
    OutboundPayload,
    PendingAttempt,
    PolicySnapshot,
    ProviderCompletion,
    ProviderErrorKind,
    ProviderOutputCode,
    RequestBudget,
    RoutingRequest,
    RoutingResult,
    RoutingTrace,
    SkippedCandidate,
    SkipReason,
)
from src.services.prompt_classifier import ClassifierOutputError, LLMClassification, PromptClassifier

logger = logging.getLogger(__name__)

# Ngưỡng tin cậy mặc định của Small LLM classifier (F01-04). Dưới ngưỡng thì dùng nhãn an toàn của policy.
DEFAULT_CONFIDENCE_THRESHOLD = 0.6
# Thời gian chờ tối đa cho classifier; phần còn lại của deadline dành cho model trả lời.
DEFAULT_CLASSIFIER_TIMEOUT_MS = 3000.0


# ---------------------------------------------------------------------------
# Rubric phân loại cục bộ (FR-002, research R02)
#
# Phân loại trong dịch vụ để prompt chưa rời khỏi gateway trước bước kiểm
# tra egress. Kết quả lặp lại được; khi không đủ căn cứ trả None để dùng
# nhãn an toàn của policy. Small LLM classifier thuộc phần tích hợp G1.
# ---------------------------------------------------------------------------


def _word_pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)")


# Suy luận tổng hợp, so sánh nhiều tiêu chí hoặc cân nhắc đánh đổi.
_HARD_MARKERS = (
    "so sánh", "đánh đổi", "đề xuất", "lập luận", "rủi ro", "phân tích", "đánh giá", "cân nhắc",
    "ưu nhược", "compare", "trade-off", "tradeoff", "recommend", "justify", "evaluate", "analyze",
    "analyse", "pros and cons",
)  # fmt: skip
# Thao tác trực tiếp, xác định.
_OPERATIONS = (
    "chuyển", "đổi", "tính", "dịch", "trích", "sắp xếp", "lọc", "đếm", "liệt kê", "tóm tắt",
    "viết lại", "định dạng", "convert", "calculate", "compute", "translate", "extract", "sort",
    "filter", "count", "list", "summarize", "format",
)  # fmt: skip
# Nối các bước tuần tự.
_SEQUENCE_MARKERS = ("rồi", "sau đó", "tiếp theo", "sau khi", "then", "after that")
# Tham chiếu tới thứ chưa có trong prompt.
_DEICTIC = ("này", "đó", "ấy", "kia", "trên", "this", "that", "it", "above")

_HARD_RE = _word_pattern(_HARD_MARKERS)
_OPERATION_RE = _word_pattern(_OPERATIONS)
_SEQUENCE_RE = _word_pattern(_SEQUENCE_MARKERS)
_DEICTIC_RE = _word_pattern(_DEICTIC)
_EXPLICIT_INPUT_RE = re.compile(r"\d|[\"“”'‘’:]")
_SHORT_PROMPT_WORDS = 10


@dataclass(frozen=True)
class Classification:
    """Nhãn theo rubric; difficulty=None nghĩa là không chắc chắn."""

    difficulty: Difficulty | None
    reason: Literal["missing_context", "multi_criteria", "multi_step", "direct", "insufficient_signal"]


def classify_prompt(prompt: str) -> Classification:
    """Gắn nhãn `easy` / `medium` / `hard` theo rubric của spec F01.

    - hard: từ hai dấu hiệu suy luận tổng hợp, so sánh hoặc đánh đổi trở lên.
    - medium: nhiều thao tác xác định hoặc có từ nối các bước.
    - easy: một thao tác trực tiếp với đầu vào rõ (số, trích dẫn, dấu hai chấm).
    - None: prompt ngắn tham chiếu thứ chưa cung cấp, hoặc không đủ căn cứ.
    """
    text = unicodedata.normalize("NFC", prompt).casefold().strip()
    has_explicit_input = bool(_EXPLICIT_INPUT_RE.search(text))

    if _DEICTIC_RE.search(text) and not has_explicit_input and len(text.split()) <= _SHORT_PROMPT_WORDS:
        return Classification(None, "missing_context")

    hard_markers = set(_HARD_RE.findall(text))
    if len(hard_markers) >= 2:
        return Classification("hard", "multi_criteria")

    operations = set(_OPERATION_RE.findall(text))
    if hard_markers:
        return Classification(None, "insufficient_signal")
    if len(operations) >= 2 or (operations and _SEQUENCE_RE.search(text)):
        return Classification("medium", "multi_step")
    if len(operations) == 1 and has_explicit_input:
        return Classification("easy", "direct")
    return Classification(None, "insufficient_signal")


def resolve_difficulty(classification: Classification, policy: PolicySnapshot) -> Difficulty:
    """Nhãn dùng cho cả request: nhãn rubric, hoặc nhãn an toàn của policy."""
    return classification.difficulty or policy.uncertain_difficulty


class RoutingConfigError(ValueError):
    """Cấu hình policy tham chiếu model không gọi được (thiếu adapter)."""


class ProviderTimeoutError(Exception):
    """Adapter tự phân loại lỗi là timeout."""

    def __init__(self, message: str = "", usage: TokenUsage | None = None):
        super().__init__(message)
        self.usage = usage


class ProviderCallError(Exception):
    """Lỗi gọi provider mà adapter đã phân loại; không giữ nội dung lỗi gốc.

    status_code là mã HTTP của lỗi gốc khi có, để bên gọi nhận biết 429 hoặc 401.
    """

    def __init__(self, kind: ProviderErrorKind, *, status_code: int | None = None, usage: TokenUsage | None = None):
        super().__init__(kind)
        self.kind = kind
        self.status_code = status_code
        self.usage = usage


class ProviderOutputError(Exception):
    def __init__(self, code: ProviderOutputCode, usage: TokenUsage | None = None):
        super().__init__(code)
        self.code = code
        self.usage = usage


class ModelProvider(Protocol):
    """Adapter của một nhà cung cấp.

    Timeout báo bằng ProviderTimeoutError, lỗi gọi khác bằng ProviderCallError.
    Ngoại lệ chưa phân loại được coi là "unknown" và kết thúc request.
    """

    async def invoke(self, model_id: str, payload: str) -> str | ProviderCompletion: ...


class Clock(Protocol):
    """Đồng hồ đơn điệu (ms) và cơ chế chờ có hạn trên cùng trục thời gian."""

    def now_ms(self) -> float: ...

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        """Chờ task tối đa timeout_ms. True nếu task xong trước hạn."""
        ...


@dataclass
class _ProviderCircuit:
    generation: int = 0
    failures: int = 0
    opened_until_ms: float | None = None
    probe_in_flight: bool = False


class ProviderCircuitBreaker:
    """Circuit breaker theo provider trong một event loop, chia sẻ giữa các request."""

    _FAILURES = frozenset({"timeout", "server_error", "connection"})

    def __init__(self, clock: Callable[[], float], failures: int = 5, open_seconds: float = 30):
        self._clock = clock
        self._failure_threshold = failures
        self._open_ms = open_seconds * 1000
        self._providers: dict[str, _ProviderCircuit] = {}

    def open_providers(self) -> frozenset[str]:
        now = self._clock()
        return frozenset(
            provider_id
            for provider_id, state in self._providers.items()
            if state.opened_until_ms is not None and now < state.opened_until_ms
        )

    def acquire(self, provider_id: str) -> int | None:
        state = self._providers.setdefault(provider_id, _ProviderCircuit())
        if state.opened_until_ms is not None:
            if self._clock() < state.opened_until_ms or state.probe_in_flight:
                return None
            state.probe_in_flight = True
        return state.generation

    def finish(
        self, provider_id: str, generation: int, outcome: AttemptOutcome, failure: ProviderErrorKind | None,
    ) -> None:
        state = self._providers[provider_id]
        if state.generation != generation:
            return  # Lượt cũ hoàn tất sau khi circuit đã đổi trạng thái.
        state.probe_in_flight = False
        if outcome == "cancelled":
            return
        if failure in self._FAILURES:
            state.failures += 1
            if state.failures >= self._failure_threshold:
                state.generation += 1
                state.opened_until_ms = self._clock() + self._open_ms
        elif outcome == "success" or state.opened_until_ms is None:
            state.failures = 0
            if state.opened_until_ms is not None:
                state.generation += 1
                state.opened_until_ms = None


class PolicySource(Protocol):
    """Nguồn policy đang áp dụng theo ứng dụng. dict cũng thoả giao diện này."""

    def get(self, app_id: str) -> PolicySnapshot | None: ...


class MonotonicClock:
    """Clock thật cho runtime — dùng time.monotonic và asyncio.wait."""

    def now_ms(self) -> float:
        return time.monotonic() * 1000

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        if timeout_ms <= 0:
            return task.done()
        done, _ = await asyncio.wait({task}, timeout=timeout_ms / 1000)
        return task in done


# ---------------------------------------------------------------------------
# Egress và che PII (FR-006, research R04)
#
# Bộ thử nhận diện email tổng hợp và che bằng [EMAIL]. Phạm vi PII và quyền
# egress production do team chốt theo AIP-01; thay bằng payload_guard khác.
# ---------------------------------------------------------------------------

# Bắt đầu giữa một dãy chữ thì chỉ lùi tối đa 64 ký tự, để chuỗi dài không có `@` (như base64) không chạy theo bình phương
# độ dài. Nhánh đó cần cho email dính liền ngay sau một email vừa khớp.
_EMAIL_RE = re.compile(r"(?:(?<![\w.+-])[\w.+-]+|[\w.+-]{1,64})@[\w-]+(?:\.[\w-]+)+")
# Bí mật nhận diện được trong payload và phản hồi, gồm key Gateway do F02 cấp
# và các prefix phổ biến của nhà cung cấp LLM, GitHub, AWS, Slack, Bearer JWT.
_SECRET_RE = re.compile(
    r"(?<![\w-])(?:"
    r"(?i:(?:sk|pk|rk)-[A-Za-z0-9_-]{6,}|gw_[A-Za-z0-9_-]{43,}|gsk_[A-Za-z0-9_-]{20,}"
    r"|AIza[A-Za-z0-9_-]{20,}|AQ\.[A-Za-z0-9_.-]{20,})"
    r"|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}(?![A-Za-z0-9])"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|(?i:Bearer[ \t]+)eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"
    r")"
    r"|(?i:(?<!\w)(?:api[_-]?key|token|secret|password)\s*[=:]\s*\S+)"
)

PayloadGuard = Callable[[str, ModelCandidate, PolicySnapshot, int], OutboundPayload]

# Chuỗi 13-19 chữ số, có thể cách bằng khoảng trắng hoặc gạch; chỉ che khi qua kiểm tra Luhn.
_CARD_RE = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
# CCCD 12 số: 3 số đầu là mã tỉnh 001-096.
_CITIZEN_ID_RE = re.compile(r"(?<!\d)0\d{11}(?!\d)")
# Số điện thoại Việt Nam: di động 0[35789]xxxxxxxx, cố định 02xxxxxxxxx, có thể viết +84/84 và cách nhóm.
_PHONE_RE = re.compile(r"(?<![\w+])(?:\+84|84|0)(?:[ .-]?\d){9,10}(?![\d])")


def _label_variants(pattern: str) -> str:
    """Mở rộng chữ có dấu trong nhãn, giữ nguyên cú pháp regex và văn bản gốc."""
    parts = []
    for char in pattern:
        nfd = unicodedata.normalize("NFD", char)
        if nfd == char:
            parts.append(char)
            continue
        # Chữ Việt có tối đa hai dấu. Ví dụ ộ có thể tách thành ô + nặng hoặc ọ + mũ.
        forms = {char}
        for marks in permutations(nfd[1:]):
            form = nfd[0] + "".join(marks)
            if unicodedata.normalize("NFC", form) == char:
                forms.add(form)
                forms.add(unicodedata.normalize("NFC", form[:2]) + form[2:])
        parts.append("(?:" + "|".join(sorted(forms)) + ")")
    return "".join(parts)


# Nhãn gần giá trị, giữ nguyên nhãn khi che. Giới hạn trong cùng dòng để
# một nhãn ở dòng trước không che nhầm mã đơn hoặc số liệu ở dòng sau.
# Không để hai cụm `[ \t]*` liền nhau: nhãn theo sau bởi hàng nghìn dấu cách sẽ chạy theo bình phương độ dài.
_LABEL_WORD = r"[\w\u0300-\u036f]"
_LABEL_GAP = _label_variants(
    r"[ \t]*(?:(?:của[ \t]+tôi|cua[ \t]+toi)[ \t]+)?"
    rf"(?:(?:số|so|no\.?|number)[ \t]+)?(?:(?:là|la)(?!{_LABEL_WORD})[ \t]*)?(?:[:#=][ \t]*)?"
)


def _labelled_pattern(label: str, value: str) -> re.Pattern[str]:
    label = rf"(?:{_label_variants(label)})"
    # Phía trước chỉ chặn chữ, không chặn dấu rời: thà che dư còn hơn để lọt số thật khi có dấu lạ đứng trước nhãn.
    return re.compile(
        rf"(?i)(?:(?<!\w){label}(?!{_LABEL_WORD}){_LABEL_GAP}(?P<value>{value})"
        rf"|(?P<before_label>{value})[ \t]*\({label}\))"
    )


_BANK_ACCOUNT_RE = _labelled_pattern(
    r"STK|(?:số[ \t]+)?tài[ \t]+khoản(?:[ \t]+ngân[ \t]+hàng)?"
    r"|(?:so[ \t]+)?tai[ \t]+khoan(?:[ \t]+ngan[ \t]+hang)?"
    r"|bank[ \t]+account|account[ \t]+(?:number|no)|acct?[ \t]+no"
    r"|Vietcombank|VCB|VietinBank|BIDV|Agribank|Techcombank|MBBank|MB[ \t]+Bank|ACB|VPBank|TPBank|Sacombank",
    r"(?<![\w.-])[0-9](?:[ .-]?[0-9]){5,18}(?![\w]|[.-][0-9])",
)
# BHYT mẫu cũ có 15 ký tự, gồm mã đối tượng, mức hưởng 1–5, mã tỉnh
# và mã BHXH. Thẻ mẫu mới ghi mã BHXH 10 số, cần nhãn khi che.
_HEALTH_INSURANCE_RE = re.compile(r"(?i)(?<![\w-])[A-Z]{2}[ -]?[1-5][ -]?[0-9]{2}[ -]?[0-9]{10}(?![\w-])")
_SOCIAL_INSURANCE_RE = _labelled_pattern(
    r"BHXH|BHYT|bảo[ \t]+hiểm[ \t]+xã[ \t]+hội|bao[ \t]+hiem[ \t]+xa[ \t]+hoi"
    r"|bảo[ \t]+hiểm[ \t]+y[ \t]+tế|bao[ \t]+hiem[ \t]+y[ \t]+te",
    r"(?<![\w.-])[0-9]{10}(?![\w]|[.-][0-9])",
)
_PASSPORT_RE = _labelled_pattern(
    r"hộ[ \t]+chiếu|ho[ \t]+chieu|passport", r"(?<![\w-])[A-Z][0-9]{7}(?![\w-])",
)
_TAX_ID_RE = _labelled_pattern(
    r"MST|mã[ \t]+số[ \t]+thuế|ma[ \t]+so[ \t]+thue|tax[ \t]+(?:code|id)",
    r"(?<![\w.-])[0-9]{10}(?:-[0-9]{3})?(?![\w-]|\.[0-9])",
)
_LEGACY_ID_RE = _labelled_pattern(
    r"(?:CMND|CMT(?:ND)?|chứng[ \t]+minh(?:[ \t]+nhân[ \t]+dân|[ \t]+thư)"
    r"|chung[ \t]+minh(?:[ \t]+nhan[ \t]+dan|[ \t]+thu))(?:[ \t]+(?:cũ|cu|mới|moi))?",
    r"(?<![\w.-])[0-9]{9}(?![\w]|[.-][0-9])",
)
_PLATE_RE = re.compile(r"(?i)(?<![\w-])[0-9]{2}[A-Z][0-9]?[ -][0-9]{3}\.?[0-9]{2}(?![\w-]|\.[0-9])")
_DATE_OF_BIRTH_RE = _labelled_pattern(
    r"ngày[ \t]+sinh|ngay[ \t]+sinh|sinh[ \t]+ngày|sinh[ \t]+ngay|DOB|date[ \t]+of[ \t]+birth",
    r"(?<![\w/.-])(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}"
    r"|[0-9]{1,2}-[0-9]{1,2}-[0-9]{4})(?![\w/-]|\.[0-9])",
)


def _mask_labelled_value(match: re.Match[str], marker: str) -> str:
    value_group = "value" if match["value"] is not None else "before_label"
    start, end = match.span(value_group)
    offset = match.start()
    return match.group()[:start - offset] + marker + match.group()[end - offset:]


def _labelled(marker: str) -> Callable[[re.Match[str]], str]:
    def mask(match: re.Match[str]) -> str:
        return _mask_labelled_value(match, marker)

    return mask


def _date_of_birth(match: re.Match[str]) -> str | None:
    value = match["value"] or match["before_label"]
    first, month, last = value.replace("/", "-").split("-")
    year, day = (first, last) if len(first) == 4 else (last, first)
    try:
        date(int(year), int(month), int(day))
    except ValueError:
        return None
    return _mask_labelled_value(match, "[DOB]")



def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _card(match: re.Match[str]) -> str | None:
    digits = re.sub(r"\D", "", match.group())
    return "[CARD]" if 13 <= len(digits) <= 19 and _luhn_valid(digits) else None


def _citizen_id(match: re.Match[str]) -> str | None:
    return "[ID_NUMBER]" if 1 <= int(match.group()[:3]) <= 96 else None


def _phone(match: re.Match[str]) -> str | None:
    digits = re.sub(r"\D", "", match.group())
    national = digits[2:] if match.group().lstrip("+").startswith("84") else digits[1:]
    mobile = len(national) == 9 and national[0] in "35789"
    landline = len(national) == 10 and national[0] == "2"
    return "[PHONE]" if mobile or landline else None


_VALIDATED_PII = (
    (_BANK_ACCOUNT_RE, _labelled("[BANK_ACCOUNT]")),
    (_HEALTH_INSURANCE_RE, lambda _: "[INSURANCE_ID]"),
    (_SOCIAL_INSURANCE_RE, _labelled("[INSURANCE_ID]")),
    (_PASSPORT_RE, _labelled("[PASSPORT]")),
    (_TAX_ID_RE, _labelled("[TAX_ID]")),
    (_LEGACY_ID_RE, _labelled("[ID_NUMBER]")),
    (_PLATE_RE, lambda _: "[PLATE]"),
    (_DATE_OF_BIRTH_RE, _date_of_birth),
    (_CARD_RE, _card),
    (_CITIZEN_ID_RE, _citizen_id),
    (_PHONE_RE, _phone),
)
# Mọi mẫu che dữ liệu theo thứ tự áp dụng; `safety_rules` đưa vào fingerprint cổng hồi quy.
PII_RULE_PATTERNS = (
    ("secret", _SECRET_RE),
    ("email", _EMAIL_RE),
    ("bank_account", _BANK_ACCOUNT_RE),
    ("health_insurance", _HEALTH_INSURANCE_RE),
    ("social_insurance", _SOCIAL_INSURANCE_RE),
    ("passport", _PASSPORT_RE),
    ("tax_id", _TAX_ID_RE),
    ("legacy_id", _LEGACY_ID_RE),
    ("plate", _PLATE_RE),
    ("date_of_birth", _DATE_OF_BIRTH_RE),
    ("card", _CARD_RE),
    ("citizen_id", _CITIZEN_ID_RE),
    ("phone", _PHONE_RE),
)


def count_pii_redactions(text: str) -> tuple[str, int]:
    """Che PII tổng hợp và bí mật nhận diện được, trả về bản đã che cùng số mục đã che."""
    return _mask_pii(text)


_MARKER_TYPE = re.compile(r"\[([A-Z_]+)\]")
_REQUEST_TOKEN = re.compile(r"\[([A-Z_]+_\d+_[a-p]{16})\]")
_NONCE_ALPHABET = str.maketrans("0123456789abcdef", "abcdefghijklmnop")


def _mask_pii(
    text: str, number: Callable[[re.Match[str], str], str] | None = None,
) -> tuple[str, int]:
    redacted, count = _SECRET_RE.subn("[SECRET]", text)
    redacted, email_count = _EMAIL_RE.subn(
        (lambda match: number(match, "[EMAIL]")) if number else "[EMAIL]", redacted,
    )
    count += email_count
    for pattern, marker_for in _VALIDATED_PII:
        hits = 0

        def replace(match: re.Match[str], marker_for=marker_for) -> str:
            nonlocal hits
            marker = marker_for(match)
            if marker is None:
                return match.group()
            hits += 1
            return number(match, marker) if number else marker

        redacted = pattern.sub(replace, redacted)
        count += hits
    return redacted, count


def map_json_strings(value: Any, change: Callable[[str], str], *, numbers: bool = False) -> Any:
    """Áp `change` lên từng chuỗi (và số, nếu bật) trong một giá trị JSON; khóa giữ nguyên."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, dict):
        return {key: map_json_strings(item, change, numbers=numbers) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [map_json_strings(item, change, numbers=numbers) for item in value]
    if numbers and isinstance(value, int | float) and not isinstance(value, bool):
        changed = change(str(value))
        return value if changed == str(value) else changed
    return value


def is_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def map_tool_arguments(arguments: str, change: Callable[[str], str]) -> str:
    """Sửa từng giá trị trong đối số tool để chuỗi vẫn là JSON hợp lệ; không phải JSON thì sửa cả chuỗi."""
    try:
        value = json.loads(arguments)
    except ValueError:
        return change(arguments)
    changed = map_json_strings(value, change, numbers=True)
    return arguments if changed == value else json.dumps(changed, ensure_ascii=False)


def map_message(message: ChatMessage, change: Callable[[str], str]) -> ChatMessage:
    """Áp `change` lên nội dung và đối số tool call của một message."""
    return message.model_copy(update={
        "content": change(message.content),
        "tool_calls": map_tool_calls(message.tool_calls, change),
    })


def map_tool_calls(calls: tuple[ToolCall, ...], change: Callable[[str], str]) -> tuple[ToolCall, ...]:
    return tuple(
        call.model_copy(update={"function": call.function.model_copy(
            update={"arguments": map_tool_arguments(call.function.arguments, change)},
        )})
        for call in calls
    )


class RequestPII:
    """Ánh xạ chỉ tồn tại trong một request. Không chứa secret có thể khôi phục."""

    def __init__(self) -> None:
        # Giữ 16 ký tự ngẫu nhiên mà không tạo chuỗi số bị nhận nhầm là PII.
        self._nonce = uuid.uuid4().hex[:16].translate(_NONCE_ALPHABET)
        self._counts: Counter[str] = Counter()
        self._tokens: dict[tuple[str, str], str] = {}
        self._values: dict[str, str] = {}

    def _number(self, match: re.Match[str], marker: str) -> str:
        tag = _MARKER_TYPE.search(marker)
        if tag is None:
            raise UnsafeContentError("không chọn được mã che PII")
        kind = tag[1]
        groups = match.groupdict()
        original = groups.get("value") or groups.get("before_label") or match.group()
        key = (kind, original)
        token = self._tokens.get(key)
        if token is None:
            self._counts[kind] += 1
            token = f"[{kind}_{self._counts[kind]}_{self._nonce}]"
            self._tokens[key] = token
            self._values[token] = original
        return marker[:tag.start()] + token + marker[tag.end():]

    def mask(self, text: str) -> tuple[str, int]:
        return _mask_pii(text, self._number)

    def publish(self, text: str, mode: Literal["off", "mask", "block"]) -> str:
        # Chỉ thay token đầy đủ thuộc request. Các đoạn được khôi phục được giữ
        # riêng để bộ lọc chỉ xét nội dung phát sinh từ model.
        parts = []
        start = 0
        for match in _REQUEST_TOKEN.finditer(text):
            original = self._values.get(match.group())
            if original is None:
                continue
            parts.extend((_filter_generated_pii(text[start:match.start()], mode), original))
            start = match.end()
        parts.append(_filter_generated_pii(text[start:], mode))
        return "".join(parts)


def _counting_mask(pii: RequestPII) -> tuple[Callable[[str], str], Callable[[], int]]:
    count = 0

    def change(text: str) -> str:
        nonlocal count
        masked, hits = pii.mask(text)
        count += hits
        return masked

    return change, lambda: count


def mask_message(pii: RequestPII, message: ChatMessage) -> tuple[ChatMessage, int]:
    """Che nội dung và đối số tool call, trả kèm số mục đã che."""
    change, total = _counting_mask(pii)
    return map_message(message, change), total()


def mask_options(pii: RequestPII, options: CompletionOptions) -> tuple[CompletionOptions, int]:
    """Che mô tả tool và schema; số trong schema (minimum, maximum…) giữ nguyên."""
    change, total = _counting_mask(pii)
    masked = replace(
        options, tools=tuple(map_json_strings(options.tools, change)),
        response_format=map_json_strings(options.response_format, change),
    )
    return masked, total()


def _filter_generated_pii(text: str, mode: Literal["off", "mask", "block"]) -> str:
    text = _SECRET_RE.sub("[SECRET]", text)
    if mode == "off":
        return text
    if mode == "block" and contains_pii(text):
        raise UnsafeContentError("phản hồi chứa PII do model sinh")
    return sanitize_response(text)


def contains_pii(text: str) -> bool:
    """Bản che còn dữ liệu nhạy cảm nhận diện được: không được gửi hay công bố."""
    return count_pii_redactions(text)[1] > 0


def redact_pii(text: str) -> str:
    """Che PII tổng hợp và bí mật nhận diện được trước khi gửi ra ngoài."""
    return count_pii_redactions(text)[0]


def default_payload_guard(
    prompt: str, candidate: ModelCandidate, policy: PolicySnapshot, attempt_seq: int
) -> OutboundPayload:
    """Quyết định gửi cho một lượt ra provider ngoài: chỉ cho phép bản đã che."""
    if not policy.allow_external_egress:
        return OutboundPayload.deny(attempt_seq, candidate.model_id)
    redacted = redact_pii(prompt)
    if contains_pii(redacted):  # không xác minh được bản che: không gửi
        return OutboundPayload.deny(attempt_seq, candidate.model_id)
    return OutboundPayload(attempt_seq, candidate.model_id, allowed=True, content=redacted)


ResponseFilter = Callable[[str], str]


class UnsafeContentError(Exception):
    """Phản hồi không thể làm sạch an toàn — trả provider_error thay vì công bố."""


class TraceAccessDeniedError(Exception):
    """Từ chối đọc trace. Dùng chung cho thiếu quyền và trace không tồn tại."""

    code = "access_denied"

    def __init__(self) -> None:
        super().__init__(PUBLIC_ERROR_MESSAGES["access_denied"])


def sanitize_response(text: str) -> str:
    """Che PII và bí mật trước khi công bố, kể cả phản hồi từ model nội bộ."""
    cleaned = redact_pii(text)
    if contains_pii(cleaned):
        raise UnsafeContentError("phản hồi còn dữ liệu nhạy cảm sau khi lọc")
    return cleaned


# Lý do bỏ model vì không còn đủ thời gian cho một lượt gọi.
_TIME_SKIPS = frozenset({"deadline_exhausted", "insufficient_time"})


def _attempt_failure_code(outcome: AttemptOutcome) -> Literal["request_deadline", "provider_error"]:
    """Mã lỗi cuối khi lượt vừa gọi là lý do kết thúc request."""
    return "request_deadline" if outcome == "timeout" else "provider_error"


def validate_policy_adapters(policy: PolicySnapshot, providers: Mapping[str, ModelProvider]) -> None:
    """Từ chối policy tham chiếu model mà provider chưa có adapter."""
    missing = sorted({m.model_id for m in policy.models if m.provider_id not in providers})
    if missing:
        raise RoutingConfigError(f"policy {policy.version} tham chiếu model chưa có adapter: {missing}")


class TraceStore(Protocol):
    def save(self, trace: RoutingTrace) -> None: ...

    def get(self, request_id: str) -> RoutingTrace | None: ...


class InMemoryTraceStore:
    """Kho trace trong bộ nhớ cho lát cắt nghiệm thu `002`."""

    def __init__(self) -> None:
        self._traces: dict[str, RoutingTrace] = {}

    def save(self, trace: RoutingTrace) -> None:
        self._traces[trace.request_id] = trace

    def get(self, request_id: str) -> RoutingTrace | None:
        return self._traces.get(request_id)


class _TraceBuilder:
    """Gom metadata trong lúc định tuyến; chốt thành RoutingTrace một lần."""

    def __init__(
        self,
        request: RoutingRequest,
        policy: PolicySnapshot,
        difficulty: Difficulty,
        source,
        task_type: str | None = None,
        confidence: float | None = None,
        *,
        classifier_started_ms: float | None = None,
        classifier_ended_ms: float | None = None,
        classifier_status: ClassifierStatus | None = None,
        classifier_model: str | None = None,
        classifier_usage: TokenUsage | None = None,
        classifier_predicted_difficulty: Difficulty | None = None,
        classifier_error_code: ClassifierErrorCode | None = None,
        decision_at_ms: float | None = None,
        selected_route: tuple[str, ...] = (),
        pii_masked_count: int | None = None,
    ) -> None:
        self.request = request
        self.policy = policy
        self.difficulty = difficulty
        self.source = source
        self.task_type = task_type
        self.confidence = confidence
        self.classifier_started_ms = classifier_started_ms
        self.classifier_ended_ms = classifier_ended_ms
        self.classifier_status = classifier_status
        self.classifier_model = classifier_model
        self.classifier_usage = classifier_usage
        self.classifier_predicted_difficulty = classifier_predicted_difficulty
        self.classifier_error_code = classifier_error_code
        self.decision_at_ms = decision_at_ms
        self.selected_route = selected_route
        self.pii_masked_count = pii_masked_count
        self.attempts: list[PendingAttempt] = []
        self.skipped: list[SkippedCandidate] = []

    def skip(self, model_id: str, reason: SkipReason, now_ms: float) -> None:
        self.skipped.append(SkippedCandidate(model_id, reason, now_ms))

    def open_attempt(self, candidate: ModelCandidate, now_ms: float) -> PendingAttempt:
        attempt = PendingAttempt(
            len(self.attempts) + 1, candidate.model_id, candidate.provider_id, now_ms, candidate.cost_units
        )
        self.attempts.append(attempt)
        return attempt

    def build(self, final_status: FinalStatus, budget: RequestBudget) -> RoutingTrace:
        closed = tuple(a.closed for a in self.attempts if a.closed is not None)
        if len(closed) != len(self.attempts):
            raise RuntimeError("còn lượt chưa đóng khi chốt trace")
        return RoutingTrace(
            request_id=self.request.request_id,
            app_id=self.request.app_id,
            policy_version=self.policy.version,
            difficulty=self.difficulty,
            difficulty_source=self.source,
            attempts=closed,
            skipped=tuple(self.skipped),
            cost_units_spent=budget.cost_spent,
            final_status=final_status,
            task_type=self.task_type,
            confidence=self.confidence,
            classifier_started_ms=self.classifier_started_ms,
            classifier_ended_ms=self.classifier_ended_ms,
            classifier_status=self.classifier_status,
            classifier_model=self.classifier_model,
            classifier_usage=self.classifier_usage,
            classifier_predicted_difficulty=self.classifier_predicted_difficulty,
            classifier_error_code=self.classifier_error_code,
            decision_at_ms=self.decision_at_ms,
            selected_route=self.selected_route,
            pii_masked_count=self.pii_masked_count,
        )


@dataclass(frozen=True)
class _Decision:
    """Nhãn dùng cho cả request và nguồn của nhãn đó."""

    difficulty: Difficulty
    source: str
    task_type: str | None = None
    confidence: float | None = None
    classifier_started_ms: float | None = None
    classifier_ended_ms: float | None = None
    classifier_status: ClassifierStatus | None = None
    classifier_model: str | None = None
    classifier_usage: TokenUsage | None = None
    classifier_predicted_difficulty: Difficulty | None = None
    classifier_error_code: ClassifierErrorCode | None = None


class PromptRouter:
    """Điểm gọi F01 phía server: route_prompt và read_trace."""

    def __init__(
        self,
        *,
        providers: Mapping[str, ModelProvider],
        policies: PolicySource,
        clock: Clock | None = None,
        traces: TraceStore | None = None,
        payload_guard: PayloadGuard | None = None,
        response_filter: ResponseFilter | None = None,
        id_factory: Callable[[], str] | None = None,
        classifier: PromptClassifier | None = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
        classifier_timeout_ms: float = DEFAULT_CLASSIFIER_TIMEOUT_MS,
        circuit_breaker: ProviderCircuitBreaker | None = None,
    ) -> None:
        if not 0 <= confidence_threshold <= 1:
            raise ValueError("confidence_threshold phải nằm trong 0..1")
        if classifier_timeout_ms <= 0:
            raise ValueError("classifier_timeout_ms phải dương")
        self._classifier = classifier
        self._circuit_breaker = circuit_breaker
        self._confidence_threshold = confidence_threshold
        self._classifier_timeout_ms = classifier_timeout_ms
        self._providers = dict(providers)
        self._policies = policies
        self._clock = clock or MonotonicClock()
        self.traces = traces if traces is not None else InMemoryTraceStore()
        self._payload_guard = payload_guard or default_payload_guard
        self._response_filter = response_filter or sanitize_response
        self._new_id = id_factory or (lambda: uuid.uuid4().hex)

    async def route_prompt(
        self,
        caller: CallerContext,
        app_id: str,
        prompt: str,
        *,
        messages: tuple[ChatMessage, ...] = (),
        temperature: float | None = None,
        model_id: str | None = None,
        request_id: str | None = None,
        started_ms: float | None = None,
        simulated_timeout_ms: int | None = None,
        max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> RoutingResult:
        """Định tuyến một prompt cho ứng dụng và trả đúng một kết quả cuối."""
        request_id = request_id or self._new_id()
        # FR-001: quyền xác nhận trước mọi bước khác — 0 lượt gọi khi bị từ chối.
        if not caller.can_access_app(app_id):
            logger.info("f01 request=%s app=%s access_denied", request_id, app_id)
            return RoutingResult.fail(request_id, "access_denied")
        if not prompt or not prompt.strip():
            return RoutingResult.fail(request_id, "invalid_prompt")

        # Chụp policy một lần sau khi xác thực; request giữ snapshot tới khi kết thúc.
        policy = self._policies.get(app_id)
        if policy is None or policy.app_id != app_id:
            return RoutingResult.fail(request_id, "no_route")
        try:
            validate_policy_adapters(policy, self._providers)
        except RoutingConfigError:
            logger.error("f01 request=%s app=%s policy=%s config_error", request_id, app_id, policy.version)
            return RoutingResult.fail(request_id, "no_route")

        pii = RequestPII() if policy.numbered_pii else None
        if pii is not None:
            masked_prompt, count = pii.mask(prompt)
            masked_messages, pii_count = [], 0
            for message in messages:
                masked_message, masked_count = mask_message(pii, message)
                pii_count += masked_count
                masked_messages.append(masked_message)
            if not messages:
                pii_count = count
            if options is not None:
                options, masked_count = mask_options(pii, options)
                pii_count += masked_count
            request = RoutingRequest(
                request_id, app_id, masked_prompt, tuple(masked_messages), temperature, max_output_tokens, options,
            )
        else:
            request = RoutingRequest(request_id, app_id, prompt, messages, temperature, max_output_tokens, options)
            texts = [text for message in messages for text in message.texts()] if messages else [prompt]
            if options is not None:
                texts.append(json.dumps(options.body(), ensure_ascii=False))
            pii_count = sum(count_pii_redactions(text)[1] for text in texts)
        if model_id is not None and model_id not in {model.model_id for model in policy.models}:
            return RoutingResult.fail(request_id, "access_denied")
        # Deadline tính từ trước bước phân loại: thời gian của classifier thuộc ngân sách request.
        budget = RequestBudget.start(self._clock.now_ms() if started_ms is None else started_ms, policy)
        if model_id is None:
            decision = await self._decide(prompt, policy, budget)
            route = policy.route_for(decision.difficulty, decision.task_type if decision.source == "llm" else None)
        else:
            decision, route = _Decision(policy.uncertain_difficulty, "explicit", classifier_status="skipped"), (model_id,)
        decision_at_ms = self._clock.now_ms()
        difficulty = decision.difficulty
        trace = _TraceBuilder(
            request,
            policy,
            difficulty,
            decision.source,
            decision.task_type,
            decision.confidence,
            classifier_started_ms=decision.classifier_started_ms,
            classifier_ended_ms=decision.classifier_ended_ms,
            classifier_status=decision.classifier_status,
            classifier_model=decision.classifier_model,
            classifier_usage=decision.classifier_usage,
            classifier_predicted_difficulty=decision.classifier_predicted_difficulty,
            classifier_error_code=decision.classifier_error_code,
            decision_at_ms=decision_at_ms,
            selected_route=route,
            pii_masked_count=pii_count,
        )

        try:
            result = await self._run(
                request, policy, route, trace, budget, pii=pii, simulated_timeout_ms=simulated_timeout_ms,
            )
        except asyncio.CancelledError:
            self.traces.save(trace.build("cancelled", budget))
            logger.info("f01 request=%s app=%s cancelled_by_caller", request_id, app_id)
            raise
        final_status = "success" if result.status == "success" else result.error_code
        self.traces.save(trace.build(final_status, budget))
        logger.info(
            "f01 request=%s app=%s policy=%s difficulty=%s attempts=%d final=%s",
            request_id, app_id, policy.version, difficulty, len(trace.attempts), final_status,
        )  # fmt: skip
        return result

    async def _decide(self, prompt: str, policy: PolicySnapshot, budget: RequestBudget) -> _Decision:
        """Chọn nhãn: Small LLM khi đủ tin cậy, nhãn an toàn khi dưới ngưỡng, rubric khi classifier lỗi.

        Classifier là một lượt gửi ra ngoài (F01-10): chỉ chạy khi policy cho
        phép egress và chỉ nhận prompt đã che PII xác minh được.
        """
        started_ms = self._clock.now_ms()
        model_name = getattr(self._classifier, "model", None)
        llm, status, usage, error_code = await self._run_classifier(prompt, policy, budget)
        ended_ms = self._clock.now_ms()
        if llm is not None:
            if llm.confidence >= self._confidence_threshold:
                return _Decision(
                    llm.difficulty,
                    "llm",
                    llm.task_type,
                    llm.confidence,
                    classifier_started_ms=started_ms,
                    classifier_ended_ms=ended_ms,
                    classifier_status="success",
                    classifier_predicted_difficulty=llm.difficulty,
                    classifier_model=model_name,
                    classifier_usage=usage,
                )
            return _Decision(
                policy.uncertain_difficulty,
                "llm_low_confidence",
                llm.task_type,
                llm.confidence,
                classifier_started_ms=started_ms,
                classifier_ended_ms=ended_ms,
                classifier_status="low_confidence",
                classifier_predicted_difficulty=llm.difficulty,
                classifier_model=model_name,
                classifier_usage=usage,
            )
        if not policy.use_rubric_on_classifier_failure:
            return _Decision(
                policy.uncertain_difficulty,
                "policy_uncertain",
                classifier_started_ms=started_ms,
                classifier_ended_ms=ended_ms,
                classifier_status=status,
                classifier_error_code=error_code,
                classifier_model=model_name,
                classifier_usage=usage,
            )
        rubric = classify_prompt(prompt)
        source = "rubric" if rubric.difficulty else "policy_uncertain"
        return _Decision(
            resolve_difficulty(rubric, policy),
            source,
            classifier_started_ms=started_ms,
            classifier_ended_ms=ended_ms,
            classifier_status=status,
            classifier_error_code=error_code,
            classifier_model=model_name,
            classifier_usage=usage,
        )

    async def _run_classifier(
        self, prompt: str, policy: PolicySnapshot, budget: RequestBudget
    ) -> tuple[LLMClassification | None, ClassifierStatus, TokenUsage | None, ClassifierErrorCode | None]:
        if (self._classifier is None or not policy.allow_external_egress or not policy.models
                or policy.classifier_cost_units > budget.remaining_cost):
            return None, "skipped", None, None
        redacted = redact_pii(prompt)
        if contains_pii(redacted):
            return None, "skipped", None, None
        now = self._clock.now_ms()
        wait_ms = min(self._classifier_timeout_ms, budget.remaining_ms(now))
        if wait_ms <= 0:
            return None, "skipped", None, None
        budget.cost_spent += policy.classifier_cost_units
        task = asyncio.ensure_future(self._classifier.classify(redacted))
        try:
            done = await self._clock.wait_ms(task, wait_ms)
        except asyncio.CancelledError:
            task.cancel()
            raise
        if not done:
            task.cancel()
            logger.info("f01 classifier_timeout wait_ms=%d", wait_ms)
            return None, "timeout", None, "CLASSIFIER_TIMEOUT"
        if task.cancelled():
            return None, "error", None, "CLASSIFIER_PROVIDER_ERROR"
        error = task.exception()
        if error is not None:
            # Không ghi nội dung lỗi: có thể chứa dữ liệu của provider.
            logger.warning("f01 classifier_failed type=%s", type(error).__name__)
            if isinstance(error, ClassifierOutputError):
                return None, "error", error.usage, "CLASSIFIER_INVALID_SCHEMA"
            if isinstance(error, (APITimeoutError, TimeoutError)):
                return None, "error", None, "CLASSIFIER_TIMEOUT"
            return None, "error", None, "CLASSIFIER_PROVIDER_ERROR"
        result = task.result()
        if not isinstance(result, LLMClassification):
            logger.warning("f01 classifier_invalid_result")
            return None, "error", None, "CLASSIFIER_INVALID_SCHEMA"
        usage = result.usage
        logger.info(
            "f01 classifier task_type=%s difficulty=%s confidence=%.2f tokens=%s",
            result.task_type, result.difficulty, result.confidence, usage.total_tokens if usage else None,
        )  # fmt: skip
        return result, "success", usage, None

    def read_trace(self, caller: CallerContext, app_id: str, request_id: str) -> RoutingTrace:
        """Đọc trace metadata theo quyền của ứng dụng (FR-001, FR-007).

        Thiếu quyền, sai ứng dụng hoặc không có trace đều trả cùng một lỗi
        công khai để không xác nhận trace có tồn tại.
        """
        trace = self.traces.get(request_id) if caller.can_access_app(app_id) else None
        if trace is None or trace.app_id != app_id:
            raise TraceAccessDeniedError()
        return trace

    @staticmethod
    def _policy_skip(candidate: ModelCandidate, policy: PolicySnapshot) -> SkipReason | None:
        if candidate.model_id in policy.blocked_models:
            return "blocked"
        if candidate.model_id in policy.unsafe_models:
            return "unsafe"
        return None

    def _prepare_payload(
        self, request: RoutingRequest, candidate: ModelCandidate, policy: PolicySnapshot, attempt_seq: int
    ) -> OutboundPayload:
        """Chuẩn bị payload riêng cho lượt sắp gửi.

        Model nội bộ nhận prompt trong phạm vi gateway. Model ngoài chỉ nhận
        payload mà payload_guard cho phép sau khi che PII; lỗi của bộ che
        được coi là không thể che an toàn.
        """
        if not request.messages:
            return self._prepare_text(request.prompt, candidate, policy, attempt_seq)

        messages = []
        for message in request.messages:
            prepared = message.wire()
            if message.content:
                outbound = self._prepare_text(message.content, candidate, policy, attempt_seq)
                if not outbound.allowed:
                    return outbound
                prepared["content"] = outbound.content
            for call in prepared.get("tool_calls", ()):
                arguments = call["function"]["arguments"]
                if candidate.external:
                    arguments = map_tool_arguments(arguments, redact_pii)
                outbound = self._prepare_json(arguments, candidate, policy, attempt_seq)
                if not outbound.allowed:
                    return outbound
                call["function"]["arguments"] = outbound.content
            messages.append(prepared)
        payload = {"messages": messages, "temperature": request.temperature}
        if request.options is not None:
            options = request.options.body()
            if candidate.external:
                options = map_json_strings(options, redact_pii)
            outbound = self._prepare_json(json.dumps(options, ensure_ascii=False), candidate, policy, attempt_seq)
            if not outbound.allowed:
                return outbound
            payload |= json.loads(outbound.content)
        if request.max_output_tokens is not None:
            payload["max_output_tokens"] = request.max_output_tokens
        content = json.dumps(payload, ensure_ascii=False)
        return OutboundPayload(attempt_seq, candidate.model_id, allowed=True, content=content)

    def _prepare_json(
        self, text: str, candidate: ModelCandidate, policy: PolicySnapshot, attempt_seq: int
    ) -> OutboundPayload:
        """Như _prepare_text, nhưng chặn gửi nếu bộ che làm hỏng cấu trúc JSON."""
        if not text:
            return OutboundPayload(attempt_seq, candidate.model_id, allowed=True, content=text)
        outbound = self._prepare_text(text, candidate, policy, attempt_seq)
        if outbound.allowed and is_json(text) and not is_json(outbound.content):
            return OutboundPayload.deny(attempt_seq, candidate.model_id)
        return outbound

    def _prepare_text(
        self, text: str, candidate: ModelCandidate, policy: PolicySnapshot, attempt_seq: int
    ) -> OutboundPayload:
        if not candidate.external:
            return OutboundPayload(attempt_seq, candidate.model_id, allowed=True, content=text)
        try:
            outbound = self._payload_guard(text, candidate, policy, attempt_seq)
        except Exception as exc:  # noqa: BLE001 — bất kỳ lỗi nào của bộ che đều chặn gửi ra ngoài
            logger.warning("f01 model=%s payload_guard_failed type=%s", candidate.model_id, type(exc).__name__)
            return OutboundPayload.deny(attempt_seq, candidate.model_id)
        if outbound.model_id != candidate.model_id or outbound.attempt_seq != attempt_seq:
            return OutboundPayload.deny(attempt_seq, candidate.model_id)
        return outbound

    async def _run(
        self,
        request: RoutingRequest,
        policy: PolicySnapshot,
        route: tuple[str, ...],
        trace: _TraceBuilder,
        budget: RequestBudget,
        *,
        pii: RequestPII | None = None,
        simulated_timeout_ms: int | None = None,
    ) -> RoutingResult:
        tried: set[str] = set()
        internal_only = False
        out_of_time = False
        for model_id in route:
            # FR-004: bỏ mục trùng, model không hợp lệ hoặc vượt ngân sách trước khi gửi.
            if model_id in tried:
                trace.skip(model_id, "duplicate", self._clock.now_ms())
                continue
            candidate = policy.model(model_id)
            if simulated_timeout_ms is not None and not tried:
                candidate = replace(candidate, cost_units=0)
            reason = self._policy_skip(candidate, policy)
            if reason is None and internal_only and candidate.external:
                reason = "egress_denied"
            reason = reason or budget.check(candidate, self._clock.now_ms())
            if reason is not None:
                out_of_time = out_of_time or (bool(tried) and reason in _TIME_SKIPS)
                trace.skip(model_id, reason, self._clock.now_ms())
                continue
            # FR-006: quyết định egress và che PII trên payload riêng của lượt này.
            outbound = self._prepare_payload(request, candidate, policy, len(trace.attempts) + 1)
            if not outbound.allowed:
                internal_only = True  # chỉ còn xét model nội bộ được policy cho phép
                trace.skip(model_id, "egress_denied", self._clock.now_ms())
                continue
            payload = outbound.content
            # Chuẩn bị payload có thể tiêu thời gian: kiểm tra lại ngay trước dispatch.
            reason = budget.check(candidate, self._clock.now_ms())
            if reason is not None:
                out_of_time = out_of_time or (bool(tried) and reason in _TIME_SKIPS)
                trace.skip(model_id, reason, self._clock.now_ms())
                continue

            breaker = self._circuit_breaker if simulated_timeout_ms is None else None
            generation = breaker.acquire(candidate.provider_id) if breaker else 0
            if generation is None:
                trace.skip(model_id, "provider_circuit_open", self._clock.now_ms())
                continue
            tried.add(model_id)
            if simulated_timeout_ms is not None:
                await self._simulate_timeout(candidate, trace, budget, simulated_timeout_ms)
                simulated_timeout_ms = None
                outcome, answer = "timeout", None
            else:
                try:
                    outcome, answer = await self._dispatch(candidate, payload, trace, budget)
                except BaseException:
                    if breaker:
                        breaker.finish(candidate.provider_id, generation, "cancelled", None)
                    raise
            attempt = trace.attempts[-1].closed
            if breaker:
                breaker.finish(candidate.provider_id, generation, outcome, attempt.failure)
            if outcome == "success":
                return self._publish(request, answer, budget, pii, policy.response_pii_filter)
            if attempt.output_error:
                # F01-07: phản hồi rỗng (hết token khi chưa có nội dung, hoặc không trả nội dung) là lỗi của
                # model, không phải của request: thử model tiếp theo nếu request còn hạn. Hết model thì trả
                # đúng mã này (xem cuối vòng lặp).
                if budget.expired(self._clock.now_ms()):
                    return RoutingResult.fail(request.request_id, "request_deadline")
                continue
            # F01-07: chỉ loại lỗi policy cho phép mới được thử model tiếp theo.
            if attempt.failure not in policy.fallback_on:
                return RoutingResult.fail(request.request_id, _attempt_failure_code(outcome))
            # Chỉ fallback khi request còn hạn (deadline thắng khi trùng mốc).
            if budget.expired(self._clock.now_ms()):
                return RoutingResult.fail(request.request_id, "request_deadline")

        if budget.expired(self._clock.now_ms()):
            return RoutingResult.fail(request.request_id, "request_deadline")
        last_output_error = trace.attempts[-1].closed.output_error if trace.attempts else None
        if last_output_error:
            return RoutingResult.fail(request.request_id, last_output_error)
        if trace.source == "explicit" and trace.attempts:
            return RoutingResult.fail(request.request_id, _attempt_failure_code(trace.attempts[-1].closed.outcome))
        # Model còn lại bị bỏ vì không đủ thời gian sau các lượt lỗi: đó là hết deadline (504), không phải
        # hết model hợp lệ (503 NO_ROUTE).
        if trace.attempts and out_of_time:
            return RoutingResult.fail(request.request_id, "request_deadline")
        return RoutingResult.fail(request.request_id, "no_route")

    def _publish(
        self, request: RoutingRequest, answer: ProviderCompletion, budget: RequestBudget,
        pii: RequestPII | None, mode: Literal["off", "mask", "block"],
    ) -> RoutingResult:
        """Lọc phản hồi rồi kiểm tra deadline lần cuối trước khi công bố."""
        def clean(text: str) -> str:
            return pii.publish(text, mode) if pii else self._response_filter(text)

        tool_calls = answer.tool_calls
        try:
            cleaned = clean(answer.content) if answer.content or not tool_calls else ""
            tool_calls = map_tool_calls(tool_calls, clean)
        except Exception as exc:  # noqa: BLE001 — không công bố nội dung chưa lọc được
            logger.warning("f01 request=%s response_filter_failed type=%s", request.request_id, type(exc).__name__)
            cleaned = None
        if budget.expired(self._clock.now_ms()):
            return RoutingResult.fail(request.request_id, "request_deadline")
        if cleaned is None:
            return RoutingResult.fail(request.request_id, "provider_error")
        return RoutingResult.ok(
            request.request_id, cleaned, answer.finish_reason,
            response_filtered=cleaned != answer.content or tool_calls != answer.tool_calls, tool_calls=tool_calls,
        )

    async def _simulate_timeout(
        self, candidate: ModelCandidate, trace: _TraceBuilder, budget: RequestBudget, delay_ms: int,
    ) -> None:
        started_ms = self._clock.now_ms()
        attempt = trace.open_attempt(candidate, started_ms)
        try:
            if delay_ms:
                remaining_ms = min(candidate.max_latency_ms, budget.remaining_ms(started_ms))
                await asyncio.sleep(min(delay_ms, remaining_ms) / 1000)
        except asyncio.CancelledError:
            attempt.close("cancelled", self._clock.now_ms())
            raise
        attempt.close(
            "timeout", self._clock.now_ms(), TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            failure="timeout", simulated=True,
        )

    async def _dispatch(
        self, candidate: ModelCandidate, payload: str, trace: _TraceBuilder, budget: RequestBudget
    ) -> tuple[AttemptOutcome, ProviderCompletion | None]:
        """Gửi một lượt và chờ tối đa min(hạn lượt, thời gian còn lại của request).

        Kết quả đến đúng hoặc sau hạn bị bỏ qua: task bị hủy và giá trị của
        nó không bao giờ được đọc, nên phản hồi muộn không tạo kết quả thứ hai.
        """
        now = self._clock.now_ms()
        budget.charge(candidate)  # hạch toán đúng một lần tại dispatch, kể cả khi timeout
        attempt = trace.open_attempt(candidate, now)
        provider = self._providers[candidate.provider_id]
        task = asyncio.ensure_future(provider.invoke(candidate.model_id, payload))
        wait_ms = min(candidate.max_latency_ms, budget.remaining_ms(now))
        try:
            done = await self._clock.wait_ms(task, wait_ms)
        except asyncio.CancelledError:
            # Hủy từ caller không phải timeout: dừng chờ, không kích hoạt fallback.
            task.cancel()
            attempt.close("cancelled", self._clock.now_ms())
            raise

        if not done:
            task.cancel()
            attempt.close("timeout", self._clock.now_ms(), failure="timeout")
            return "timeout", None
        if task.cancelled():
            # Adapter cancellation is a provider failure. Caller cancellation is handled above.
            attempt.close("error", self._clock.now_ms(), failure="unknown")
            return "error", None
        error = task.exception()
        if isinstance(error, ProviderTimeoutError):
            attempt.close("timeout", self._clock.now_ms(), error.usage, failure="timeout")
            return "timeout", None
        if isinstance(error, ProviderOutputError):
            attempt.close("error", self._clock.now_ms(), error.usage, output_error=error.code)
            return "error", None
        if isinstance(error, ProviderCallError):
            logger.warning(
                "f01 model=%s provider_error kind=%s status=%s", candidate.model_id, error.kind, error.status_code,
            )
            outcome: AttemptOutcome = "timeout" if error.kind == "timeout" else "error"
            attempt.close(outcome, self._clock.now_ms(), error.usage, failure=error.kind)
            return outcome, None
        if error is not None:
            # Không ghi nội dung lỗi thô: có thể chứa key hoặc dữ liệu của provider.
            logger.warning("f01 model=%s provider_error type=%s", candidate.model_id, type(error).__name__)
            attempt.close("error", self._clock.now_ms(), failure="unknown")
            return "error", None
        value = task.result()
        completion = ProviderCompletion(value) if isinstance(value, str) else value
        if not isinstance(completion, ProviderCompletion):
            logger.warning("f01 model=%s invalid_provider_response", candidate.model_id)
            attempt.close("error", self._clock.now_ms(), failure="unknown")
            return "error", None
        attempt.close("success", self._clock.now_ms(), completion.usage)
        return "success", completion
