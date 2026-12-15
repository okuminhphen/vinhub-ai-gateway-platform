"""Kiểu dữ liệu F01 — định tuyến prompt theo độ khó và policy.

Vì sao tồn tại: router F01 cần một hợp đồng dữ liệu chung giữa dịch vụ,
fixture kiểm thử và các feature F02–F05 (quyền app, policy, trace). Mọi
kiểu ở đây bất biến (frozen) để snapshot policy và kết quả không bị sửa
giữa chừng một request. [Spec F01](specs/002-f01-prompt-routing/spec.md)

Đơn vị thời gian là mili-giây, đơn vị chi phí là "đơn vị chi phí" trừu
tượng do policy quy định.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, get_args

from src.models.f02 import ChatMessage, CompletionOptions, ToolCall
from src.models.observability import AttemptError, TokenUsage

Difficulty = Literal["easy", "medium", "hard"]
DIFFICULTIES: tuple[Difficulty, ...] = get_args(Difficulty)

Role = Literal["ai_engineer", "admin"]

ErrorCode = Literal[
    "access_denied", "invalid_prompt", "no_route", "request_deadline", "provider_error",
    "output_token_limit", "empty_completion",
]
ProviderOutputCode = Literal["output_token_limit", "empty_completion"]
# Loại lỗi công khai của một lượt gọi. Policy chỉ được cho phép fallback với nhóm FallbackError;
# lỗi request, xác thực, nội dung và lỗi chưa phân loại luôn kết thúc request.
FallbackError = Literal["timeout", "rate_limited", "server_error", "connection", "auth"]
FinishReason = Literal["stop", "length", "content_filter", "tool_calls"]
FALLBACK_ERRORS: tuple[FallbackError, ...] = get_args(FallbackError)
ProviderErrorKind = Literal[FallbackError, "bad_request", "content", "unknown"]

# Preserve only the F01 classifications already allowed as public trace metadata.
_ATTEMPT_ERRORS: Mapping[ProviderErrorKind | ProviderOutputCode, AttemptError] = MappingProxyType({
    "timeout": "ATTEMPT_TIMEOUT",
    "rate_limited": "PROVIDER_RATE_LIMITED",
    "server_error": "PROVIDER_SERVER_ERROR",
    "connection": "PROVIDER_CONNECTION_ERROR",
    "bad_request": "PROVIDER_BAD_REQUEST",
    "auth": "PROVIDER_AUTH_ERROR",
    "content": "PROVIDER_CONTENT_REJECTED",
    "unknown": "PROVIDER_ERROR",
    "output_token_limit": "OUTPUT_TOKEN_LIMIT",
    "empty_completion": "EMPTY_COMPLETION",
})

# Thông báo công khai — không chứa chi tiết nội bộ, key hay nội dung lỗi thô.
PUBLIC_ERROR_MESSAGES: Mapping[ErrorCode, str] = MappingProxyType(
    {
        "access_denied": "Bạn không có quyền truy cập tài nguyên này.",
        "invalid_prompt": "Prompt không hợp lệ.",
        "no_route": "Không còn model phù hợp để xử lý yêu cầu.",
        "request_deadline": "Yêu cầu đã hết thời gian chờ.",
        "provider_error": "Không thể hoàn tất yêu cầu.",
        "output_token_limit": "Model đã dùng hết giới hạn token mà chưa có nội dung trả lời.",
        "empty_completion": "Model không trả nội dung.",
    }
)


@dataclass(frozen=True)
class CallerContext:
    """Danh tính đã xác thực do bên gọi phía server cấp (FR-001).

    Không bao giờ dựng từ dữ liệu client tự khai (prompt, mã phiên chat).
    """

    identity_id: str
    role: Role
    app_ids: frozenset[str] = frozenset()
    system_wide: bool = False

    def __post_init__(self) -> None:
        if not self.identity_id:
            raise ValueError("identity_id không được rỗng")
        if self.role not in get_args(Role):
            raise ValueError(f"role không hợp lệ: {self.role!r}")
        object.__setattr__(self, "app_ids", frozenset(self.app_ids))

    def can_access_app(self, app_id: str) -> bool:
        if self.role == "admin" and self.system_wide:
            return True
        return app_id in self.app_ids


@dataclass(frozen=True)
class RoutingRequest:
    """Request định tuyến đã qua kiểm tra quyền và prompt."""

    request_id: str
    app_id: str
    prompt: str
    messages: tuple[ChatMessage, ...] = ()
    temperature: float | None = None
    max_output_tokens: int | None = None
    options: CompletionOptions | None = None

    def __post_init__(self) -> None:
        if not self.request_id or not self.app_id:
            raise ValueError("request_id và app_id không được rỗng")
        if not self.prompt or not self.prompt.strip():
            raise ValueError("prompt phải có nội dung ngoài khoảng trắng")


@dataclass(frozen=True)
class ModelCandidate:
    """Model gọi được theo policy.

    max_latency_ms là thời gian chờ tối đa của một lượt và cũng là mức thời
    gian cần còn lại để được phép bắt đầu lượt. cost_units là định mức chi
    phí hạch toán khi dispatch, kể cả khi lượt timeout.
    """

    model_id: str
    provider_id: str
    external: bool
    max_latency_ms: float
    cost_units: float

    def __post_init__(self) -> None:
        if not self.model_id or not self.provider_id:
            raise ValueError("model_id và provider_id không được rỗng")
        if self.max_latency_ms <= 0:
            raise ValueError(f"{self.model_id}: thời gian chờ phải dương")
        if self.cost_units < 0:
            raise ValueError(f"{self.model_id}: chi phí không được âm")


@dataclass(frozen=True)
class PolicySnapshot:
    """Phiên bản policy chụp một lần cho mỗi request (bất biến).

    routes giữ thứ tự ưu tiên theo nhãn; vị trí đầu là model ưu tiên. Mục
    trùng trong một tuyến được phép và sẽ bị bỏ qua khi model đã được thử.
    """

    version: str
    app_id: str
    models: tuple[ModelCandidate, ...]
    routes: Mapping[Difficulty, tuple[str, ...]]
    uncertain_difficulty: Difficulty
    max_latency_ms: float
    max_cost_units: float
    blocked_models: frozenset[str] = frozenset()
    unsafe_models: frozenset[str] = frozenset()
    allow_external_egress: bool = True
    task_routes: Mapping[tuple[str, Difficulty], tuple[str, ...]] = field(default_factory=dict)
    use_rubric_on_classifier_failure: bool = True
    classifier_cost_units: float = 0.0
    # Loại lỗi được thử model tiếp theo (F01-07).
    fallback_on: frozenset[FallbackError] = frozenset(FALLBACK_ERRORS)
    injection_action: Literal["flag", "block"] = "flag"
    numbered_pii: bool = False
    response_pii_filter: Literal["off", "mask", "block"] = "mask"
    _by_id: Mapping[str, ModelCandidate] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.version or not self.app_id:
            raise ValueError("version và app_id không được rỗng")
        if self.uncertain_difficulty not in DIFFICULTIES:
            raise ValueError(f"uncertain_difficulty phải là một trong {DIFFICULTIES}")
        if self.max_latency_ms <= 0:
            raise ValueError("ngân sách thời gian của request phải dương")
        if self.max_cost_units < 0:
            raise ValueError("ngân sách chi phí không được âm")

        by_id: dict[str, ModelCandidate] = {}
        for model in self.models:
            if model.model_id in by_id:
                raise ValueError(f"model_id trùng trong danh mục: {model.model_id}")
            by_id[model.model_id] = model

        missing = [d for d in DIFFICULTIES if d not in self.routes]
        if missing:
            raise ValueError(f"policy thiếu tuyến cho nhãn: {missing}")
        extra = [d for d in self.routes if d not in DIFFICULTIES]
        if extra:
            raise ValueError(f"policy có nhãn không hợp lệ: {extra}")

        routes: dict[Difficulty, tuple[str, ...]] = {}
        for difficulty in DIFFICULTIES:
            route = tuple(self.routes[difficulty])
            unknown = [m for m in route if m not in by_id]
            if unknown:
                raise ValueError(f"tuyến {difficulty} tham chiếu model chưa đăng ký: {unknown}")
            routes[difficulty] = route

        task_routes = {key: tuple(route) for key, route in self.task_routes.items()}
        for (task, difficulty), route in task_routes.items():
            if not task or difficulty not in DIFFICULTIES or any(model_id not in by_id for model_id in route):
                raise ValueError("Tuyến theo tác vụ không hợp lệ")
        if self.classifier_cost_units < 0:
            raise ValueError("Chi phí dự kiến của classifier phải không âm")
        if not set(self.fallback_on) <= set(FALLBACK_ERRORS):
            raise ValueError(f"fallback_on chỉ nhận các loại lỗi {FALLBACK_ERRORS}")

        object.__setattr__(self, "task_routes", MappingProxyType(task_routes))
        object.__setattr__(self, "models", tuple(self.models))
        object.__setattr__(self, "routes", MappingProxyType(routes))
        object.__setattr__(self, "blocked_models", frozenset(self.blocked_models))
        object.__setattr__(self, "unsafe_models", frozenset(self.unsafe_models))
        object.__setattr__(self, "fallback_on", frozenset(self.fallback_on))
        object.__setattr__(self, "_by_id", MappingProxyType(by_id))

    def model(self, model_id: str) -> ModelCandidate:
        return self._by_id[model_id]

    def route_for(self, difficulty: Difficulty, task_type: str | None = None) -> tuple[str, ...]:
        if task_type is not None and (task_type, difficulty) in self.task_routes:
            return self.task_routes[task_type, difficulty]
        return self.routes[difficulty]


AttemptOutcome = Literal["success", "timeout", "error", "cancelled"]
# llm: Small LLM classifier đạt ngưỡng tin cậy; llm_low_confidence: dưới ngưỡng nên dùng nhãn an toàn.
DifficultySource = Literal["llm", "llm_low_confidence", "rubric", "policy_uncertain", "explicit"]
FinalStatus = Literal[
    "success", "access_denied", "invalid_prompt", "no_route", "request_deadline", "provider_error", "cancelled",
    "output_token_limit", "empty_completion",
]


BudgetSkip = Literal["deadline_exhausted", "insufficient_time", "insufficient_cost"]


@dataclass
class RequestBudget:
    """Ngân sách thời gian và chi phí của một request (FR-004).

    Deadline tuyệt đối lấy từ clock đơn điệu lúc bắt đầu. Chi phí hạch toán
    khi dispatch và giữ nguyên nếu lượt timeout. Mức cần cho lượt được phép
    đúng bằng phần còn lại khi thời gian còn dương.
    """

    started_ms: float
    deadline_ms: float
    cost_limit: float
    cost_spent: float = 0.0

    @classmethod
    def start(cls, now_ms: float, policy: PolicySnapshot) -> RequestBudget:
        return cls(started_ms=now_ms, deadline_ms=now_ms + policy.max_latency_ms, cost_limit=policy.max_cost_units)

    def remaining_ms(self, now_ms: float) -> float:
        return self.deadline_ms - now_ms

    @property
    def remaining_cost(self) -> float:
        return self.cost_limit - self.cost_spent

    def expired(self, now_ms: float) -> bool:
        return now_ms >= self.deadline_ms

    def check(self, candidate: ModelCandidate, now_ms: float) -> BudgetSkip | None:
        """None nếu lượt được phép bắt đầu, ngược lại là lý do bỏ qua."""
        remaining = self.remaining_ms(now_ms)
        if remaining <= 0:
            return "deadline_exhausted"
        if candidate.max_latency_ms > remaining:
            return "insufficient_time"
        if candidate.cost_units > self.remaining_cost:
            return "insufficient_cost"
        return None

    def charge(self, candidate: ModelCandidate) -> None:
        if candidate.cost_units > self.remaining_cost:
            raise ValueError(f"{candidate.model_id}: vượt ngân sách chi phí còn lại")
        self.cost_spent += candidate.cost_units


@dataclass(frozen=True)
class RoutingAttempt:
    """Một lượt gọi model đã dispatch và đã đóng. Ứng viên bị loại không phải lượt."""

    seq: int
    model_id: str
    provider_id: str
    started_ms: float
    ended_ms: float
    cost_units: float
    outcome: AttemptOutcome
    usage: TokenUsage | None = None
    output_error: ProviderOutputCode | None = None
    failure: ProviderErrorKind | None = None
    simulated: bool = False

    @property
    def error_code(self) -> AttemptError | None:
        if self.simulated:
            return "SIMULATED_TIMEOUT"
        kind = self.output_error or self.failure
        return _ATTEMPT_ERRORS.get(kind) if kind is not None else None


@dataclass(frozen=True)
class ProviderCompletion:
    content: str = field(repr=False)
    usage: TokenUsage | None = None
    finish_reason: FinishReason = "stop"
    tool_calls: tuple[ToolCall, ...] = field(default=(), repr=False)


@dataclass
class PendingAttempt:
    """Lượt đang chờ — chỉ tạo khi dispatch và chỉ đóng được một lần."""

    seq: int
    model_id: str
    provider_id: str
    started_ms: float
    cost_units: float
    closed: RoutingAttempt | None = None

    def close(
        self, outcome: AttemptOutcome, ended_ms: float, usage: TokenUsage | None = None,
        *, output_error: ProviderOutputCode | None = None, failure: ProviderErrorKind | None = None,
        simulated: bool = False,
    ) -> RoutingAttempt:
        if self.closed is not None:
            raise RuntimeError(f"lượt {self.seq} ({self.model_id}) đã đóng")
        self.closed = RoutingAttempt(
            self.seq, self.model_id, self.provider_id, self.started_ms, ended_ms, self.cost_units,
            outcome, usage, output_error, failure, simulated,
        )
        return self.closed


SkipReason = Literal["duplicate", "blocked", "unsafe", "egress_denied", "provider_circuit_open", BudgetSkip]


@dataclass(frozen=True)
class OutboundPayload:
    """Payload riêng của một lượt sắp gửi (FR-006).

    Với model ngoài, allowed=True chỉ khi quyền gửi được xác nhận và PII đã
    được che; khi không xác minh được thì content=None và không gửi.
    """

    attempt_seq: int
    model_id: str
    allowed: bool
    content: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.allowed and self.content is None:
            raise ValueError("payload được phép gửi phải có nội dung")
        if not self.allowed and self.content is not None:
            raise ValueError("payload bị chặn không được giữ nội dung")

    @classmethod
    def deny(cls, attempt_seq: int, model_id: str) -> OutboundPayload:
        return cls(attempt_seq, model_id, allowed=False)


@dataclass(frozen=True)
class SkippedCandidate:
    """Ứng viên bị loại trước dispatch — không tính là lượt, không tốn chi phí."""

    model_id: str
    reason: SkipReason
    at_ms: float


ClassifierStatus = Literal["success", "low_confidence", "timeout", "error", "skipped"]
ClassifierErrorCode = Literal["CLASSIFIER_TIMEOUT", "CLASSIFIER_INVALID_SCHEMA", "CLASSIFIER_PROVIDER_ERROR"]


@dataclass(frozen=True)
class RoutingTrace:
    """Metadata định tuyến của một request (FR-007).

    Chỉ chứa metadata được phép: request, app, policy, nhãn, các lượt, ứng
    viên bị loại, lý do fallback và trạng thái cuối. Không chứa prompt,
    payload, nội dung phản hồi, key hay nội dung exception.
    """

    request_id: str
    app_id: str
    policy_version: str
    difficulty: Difficulty
    difficulty_source: DifficultySource
    attempts: tuple[RoutingAttempt, ...]
    skipped: tuple[SkippedCandidate, ...]
    cost_units_spent: float
    final_status: FinalStatus
    # Nhãn của classifier khi có: loại tác vụ đã chuẩn hoá và độ tin cậy 0–1.
    task_type: str | None = None
    confidence: float | None = None
    classifier_started_ms: float | None = None
    classifier_ended_ms: float | None = None
    classifier_status: ClassifierStatus | None = None
    classifier_model: str | None = None
    classifier_usage: TokenUsage | None = None
    decision_at_ms: float | None = None
    selected_route: tuple[str, ...] = ()
    pii_masked_count: int | None = None
    classifier_predicted_difficulty: Difficulty | None = None
    classifier_error_code: ClassifierErrorCode | None = None

    @property
    def fallback_reasons(self) -> tuple[str, ...]:
        """Lý do chuyển tuyến: lượt timeout hoặc lỗi dẫn tới một lượt sau đó."""
        return tuple(
            f"{a.model_id}:{a.failure or a.outcome}"
            for a in self.attempts[:-1]
            if a.outcome in ("timeout", "error")
        )

    @property
    def fallback_used(self) -> bool:
        return bool(self.fallback_reasons)


@dataclass(frozen=True)
class RoutingResult:
    """Kết quả cuối duy nhất của một request (FR-005).

    Thành công có answer đã lọc; lỗi có mã và thông báo công khai.
    """

    request_id: str
    status: Literal["success", "error"]
    answer: str | None = None
    error_code: ErrorCode | None = None
    error_message: str | None = None
    finish_reason: FinishReason | None = None
    tool_calls: tuple[ToolCall, ...] = field(default=(), repr=False)

    response_filtered: bool = False

    def __post_init__(self) -> None:
        if self.status == "success":
            if self.answer is None or self.error_code is not None or self.error_message is not None:
                raise ValueError("kết quả thành công chỉ có answer")
        elif self.status == "error":
            if self.answer is not None or self.error_code not in PUBLIC_ERROR_MESSAGES:
                raise ValueError("kết quả lỗi cần mã lỗi công khai và không có answer")
            if self.error_message != PUBLIC_ERROR_MESSAGES[self.error_code]:
                raise ValueError("thông báo lỗi phải là thông báo công khai của mã lỗi")
        else:
            raise ValueError(f"status không hợp lệ: {self.status!r}")

    @classmethod
    def ok(
        cls, request_id: str, answer: str, finish_reason: FinishReason = "stop",
        *, response_filtered: bool = False, tool_calls: tuple[ToolCall, ...] = (),
    ) -> RoutingResult:
        return cls(
            request_id=request_id, status="success", answer=answer, finish_reason=finish_reason,
            response_filtered=response_filtered, tool_calls=tool_calls,
        )

    @classmethod
    def fail(cls, request_id: str, code: ErrorCode) -> RoutingResult:
        return cls(request_id=request_id, status="error", error_code=code, error_message=PUBLIC_ERROR_MESSAGES[code])
