"""Dịch vụ F01 — định tuyến prompt theo độ khó, policy và fallback khi timeout.

Vì sao tồn tại: prototype chọn model theo vai trò tác vụ agent (`get_llm`),
còn F01 chọn theo độ khó của prompt và policy của ứng dụng. Điểm gọi này
dành cho phía server: bên gọi truyền CallerContext đã xác thực, dịch vụ tự
kiểm tra quyền, chụp policy, phân loại và duyệt model. Mọi phụ thuộc bên
ngoài (provider, clock, policy, trace) được inject để kiểm thử tại biên
provider với thời gian giả lập. [Hợp đồng](specs/002-f01-prompt-routing/contracts/f01-routing.md)
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from src.models.routing import CallerContext, Difficulty, PolicySnapshot, RoutingResult

logger = logging.getLogger(__name__)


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
    """Adapter tự phân loại lỗi là timeout — được phép kích hoạt fallback."""


class ModelProvider(Protocol):
    """Adapter của một nhà cung cấp. Lỗi khác ProviderTimeoutError là lỗi cuối."""

    async def invoke(self, model_id: str, payload: str) -> str: ...


class Clock(Protocol):
    """Đồng hồ đơn điệu (ms) và cơ chế chờ có hạn trên cùng trục thời gian."""

    def now_ms(self) -> float: ...

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        """Chờ task tối đa timeout_ms. True nếu task xong trước hạn."""
        ...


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


def validate_policy_adapters(policy: PolicySnapshot, providers: Mapping[str, ModelProvider]) -> None:
    """Từ chối policy tham chiếu model mà provider chưa có adapter."""
    missing = sorted({m.model_id for m in policy.models if m.provider_id not in providers})
    if missing:
        raise RoutingConfigError(f"policy {policy.version} tham chiếu model chưa có adapter: {missing}")


class PromptRouter:
    """Điểm gọi F01 phía server: route_prompt."""

    def __init__(
        self,
        *,
        providers: Mapping[str, ModelProvider],
        policies: PolicySource,
        clock: Clock | None = None,
        id_factory: Callable[[], str] | None = None,
    ) -> None:
        self._providers = dict(providers)
        self._policies = policies
        self._clock = clock or MonotonicClock()
        self._new_id = id_factory or (lambda: uuid.uuid4().hex)

    async def route_prompt(self, caller: CallerContext, app_id: str, prompt: str) -> RoutingResult:
        """Định tuyến một prompt cho ứng dụng và trả đúng một kết quả cuối."""
        request_id = self._new_id()
        # FR-001: quyền xác nhận trước mọi bước khác — 0 lượt gọi khi bị từ chối.
        if not caller.can_access_app(app_id):
            logger.info("f01 request=%s app=%s access_denied", request_id, app_id)
            return RoutingResult.fail(request_id, "access_denied")

        policy = self._policies.get(app_id)
        if policy is None or policy.app_id != app_id:
            return RoutingResult.fail(request_id, "no_route")
        try:
            validate_policy_adapters(policy, self._providers)
        except RoutingConfigError:
            logger.error("f01 request=%s app=%s policy=%s config_error", request_id, app_id, policy.version)
            return RoutingResult.fail(request_id, "no_route")

        # Phân loại và duyệt model được bổ sung ở US1/US2.
        return RoutingResult.fail(request_id, "no_route")
