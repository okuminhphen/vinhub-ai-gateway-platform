"""Kiểu dữ liệu F03 — catalog (provider/model/giá) và routing policy có phiên bản.

Vì sao tồn tại: policy là thứ F01 đọc để định tuyến và F05 chấm hồi quy, nên
mọi ranh giới (giá không âm, ba mức độ khó, snapshot bất biến, hash cấu hình)
phải được ép ở schema thay vì rải rác trong service. Không kiểu nào ở đây
chứa secret: provider chỉ giữ `secret_ref` — tham chiếu tới cấu hình server.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal, NotRequired
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from typing_extensions import TypedDict

from src.models.routing import FALLBACK_ERRORS, FallbackError
from src.services.smart_routing.contracts import SmartRoutingObjective

Difficulty = Literal["easy", "medium", "hard"]
DIFFICULTIES: tuple[str, ...] = ("easy", "medium", "hard")
Role = Literal["ai_engineer", "platform_admin"]
ProviderKind = Literal["external", "internal"]
ProviderStatus = Literal["active", "disabled"]
ExhaustedAction = Literal["error", "global_fallback"]
InjectionAction = Literal["flag", "block"]

# secret_ref là tên biến môi trường của backend.
_SECRET_REF_RE = re.compile(r"[A-Z][A-Z0-9_]{0,127}")


class Actor(BaseModel):
    """Người thực hiện, do tầng xác thực phía server dựng (không lấy từ body)."""

    model_config = ConfigDict(frozen=True)

    id: str
    role: Role


# ── Catalog ──────────────────────────────────────────────────────────────


def _check_secret_ref(v: str) -> str:
    if not _SECRET_REF_RE.fullmatch(v):
        raise ValueError("secret_ref phải là tham chiếu tới secret, không phải khóa thật")
    return v


def _check_provider_key(value: SecretStr | None) -> SecretStr | None:
    if value is None:
        return None
    key = value.get_secret_value().strip()
    if not 12 <= len(key) <= 512 or any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("API key phải có 12–512 ký tự ASCII hợp lệ")
    return SecretStr(key)


def _check_base_url(value: str) -> str:
    try:
        url = urlsplit(value)
        valid = (
            url.scheme == "https" and url.hostname and url.port in (None, 443)
            and not (url.username or url.password or url.query or url.fragment)
            and not any(char.isspace() or char == "\\" for char in value)
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("base_url phải là URL HTTPS không có credential, query hoặc fragment")
    return value.rstrip("/")


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=500)
    secret_ref: str = Field(description="Tên biến môi trường chứa credential")
    kind: ProviderKind = "external"
    status: ProviderStatus = "active"
    api_key: SecretStr | None = Field(default=None, exclude=True)

    _api_key_is_valid = field_validator("api_key")(_check_provider_key)

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_is_reference(cls, v: str) -> str:
        return _check_secret_ref(v)

    @field_validator("base_url")
    @classmethod
    def _base_url_is_https(cls, value: str) -> str:
        return _check_base_url(value)


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, min_length=1, max_length=500)
    secret_ref: str | None = None
    status: ProviderStatus | None = None
    verify: bool = False
    api_key: SecretStr | None = Field(default=None, exclude=True)

    _api_key_is_valid = field_validator("api_key")(_check_provider_key)

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_is_reference(cls, v: str | None) -> str | None:
        return None if v is None else _check_secret_ref(v)

    @field_validator("base_url")
    @classmethod
    def _base_url_is_https(cls, value: str | None) -> str | None:
        return _check_base_url(value) if value is not None else None


class Provider(BaseModel):
    id: str
    name: str
    base_url: str
    secret_ref: str
    kind: ProviderKind
    status: ProviderStatus
    created_at: datetime
    verified_at: datetime | None = None
    credential_last4: str | None = None


class PriceInput(BaseModel):
    """Giá USD trên một triệu token, áp dụng từ `effective_from`."""

    price_in: Decimal = Field(ge=0, allow_inf_nan=False)
    price_out: Decimal = Field(ge=0, allow_inf_nan=False)
    effective_from: datetime | None = None

    @field_validator("effective_from")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("effective_from phải có múi giờ")
        return value.astimezone(UTC)


class ModelPrice(BaseModel):
    model_config = ConfigDict(frozen=True)

    price_in: Decimal | None
    price_out: Decimal | None
    effective_from: datetime
    id: int | None = Field(default=None, exclude=True)

    @field_validator("effective_from")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class ModelCapabilities(TypedDict, extra_items=bool | int | float | str | list[str]):
    max_output_tokens: NotRequired[Annotated[int, Field(strict=True, gt=0)]]


class ModelCreate(BaseModel):
    provider_id: str
    model_name: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool = True
    context_limit: int | None = Field(default=None, gt=0)
    capabilities: ModelCapabilities = Field(default_factory=dict)
    price: PriceInput | None = None


class ModelUpdate(BaseModel):
    verify: bool = False
    display_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool | None = None
    context_limit: int | None = Field(default=None, gt=0)
    capabilities: ModelCapabilities | None = None
    price: PriceInput | None = None


class Model(BaseModel):
    id: str
    provider_id: str
    model_name: str
    display_name: str | None = None
    description: str | None = None
    enabled: bool
    context_limit: int | None
    capabilities: dict
    prices: list[ModelPrice]
    created_at: datetime
    verified_at: datetime | None = None
    metadata_source: str | None = None
    metadata_updated_at: datetime | None = None

    @property
    def supports_chat(self) -> bool:
        return self.capabilities.get("chat") is not False


class ModelPublic(BaseModel):
    """Phần Engineer được xem: không có secret_ref, base_url hay lịch sử giá."""

    id: str
    provider: str
    model_name: str
    context_limit: int | None
    capabilities: dict
    price_in: Decimal | None
    price_out: Decimal | None


# ── Policy ───────────────────────────────────────────────────────────────


class RoutingRule(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_type: str = Field(default="default", min_length=1, max_length=64)
    difficulty: Difficulty
    primary_model: str
    fallback_models: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _no_duplicates(self) -> RoutingRule:
        chain = (self.primary_model, *self.fallback_models)
        if len(set(chain)) != len(chain):
            raise ValueError("primary_model và fallback_models không được trùng nhau")
        return self


class PolicyConstraints(BaseModel):
    model_config = ConfigDict(frozen=True)

    quality_floor: float | None = Field(default=None, ge=0, le=1)
    max_cost_per_request_usd: Decimal | None = Field(default=None, ge=0)
    max_latency_ms: int | None = Field(default=None, gt=0)
    # Preserve canonical snapshots and proposal hashes that predate this optional limit.
    max_input_tokens: int | None = Field(default=None, ge=128, strict=True, exclude_if=lambda value: value is None)


class ResponseCachePolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = Field(default=False, strict=True)
    ttl_seconds: int = Field(default=300, ge=1, le=86_400, strict=True)
    data_classification: Literal["synthetic", "internal_non_sensitive"] | None = None

    @model_validator(mode="after")
    def require_data_classification(self) -> ResponseCachePolicy:
        if self.enabled and self.data_classification is None:
            raise ValueError("Chọn loại dữ liệu được phép trước khi bật cache")
        return self


class PolicyDraft(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    scope: Literal["shared"] | None = None
    application_id: str | None = Field(default=None, min_length=1, max_length=128)
    rules: list[RoutingRule] = Field(default_factory=list)
    smart_routing: SmartRoutingObjective | None = None
    constraints: PolicyConstraints = Field(default_factory=PolicyConstraints)
    response_cache: ResponseCachePolicy = Field(default_factory=ResponseCachePolicy)
    uncertain_difficulty: Difficulty = "medium"
    on_exhausted: ExhaustedAction = "error"
    global_fallback_models: list[str] = Field(default_factory=list)
    # Loại lỗi được thử model dự phòng (F01-07). Mặc định là đề xuất chờ nhóm duyệt.
    fallback_on: tuple[FallbackError, ...] = FALLBACK_ERRORS
    injection_action: InjectionAction = "flag"

    @model_validator(mode="after")
    def _unique_routes(self) -> PolicyDraft:
        if self.scope == "shared" and (self.application_id is not None or self.smart_routing is None):
            raise ValueError("Policy dùng chung cần smart_routing và được gắn app sau khi lưu")
        if self.response_cache.enabled and self.application_id is None and self.scope != "shared":
            raise ValueError("Chỉ policy theo ứng dụng mới được bật cache")
        if self.smart_routing is None and not self.rules:
            raise ValueError("Cấu hình smart_routing hoặc ít nhất một tuyến định tuyến")
        keys = [(r.task_type, r.difficulty) for r in self.rules]
        if len(set(keys)) != len(keys):
            raise ValueError("mỗi cặp (task_type, difficulty) chỉ được khai báo một lần")
        return self


class PolicyUpdate(BaseModel):
    """PATCH — các trường vắng mặt kế thừa từ version mới nhất."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    rules: list[RoutingRule] | None = None
    smart_routing: SmartRoutingObjective | None = None
    constraints: PolicyConstraints | None = None
    response_cache: ResponseCachePolicy | None = None
    uncertain_difficulty: Difficulty | None = None
    on_exhausted: ExhaustedAction | None = None
    global_fallback_models: list[str] | None = None
    fallback_on: tuple[FallbackError, ...] | None = None
    injection_action: InjectionAction | None = None


class SnapshotPrice(ModelPrice):
    id: int | None = None


class ModelSnapshot(BaseModel):
    """Trạng thái model tại lúc chụp snapshot — không chứa secret."""

    model_config = ConfigDict(frozen=True)

    id: str
    provider_id: str
    provider_kind: ProviderKind
    model_name: str
    price_in: Decimal | None
    price_out: Decimal | None
    context_limit: int | None
    catalog_revision: str | None = None
    prices: tuple[SnapshotPrice, ...] = ()

    def price_at(self, at: datetime) -> SnapshotPrice | None:
        return next((price for price in reversed(self.prices) if price.effective_from <= at), None)


class PolicySnapshot(BaseModel):
    """Cấu hình hiệu lực bất biến mà F01 giữ suốt một request và F05 đem đi chấm.

    `config_hash` định danh đúng nội dung: sửa bất cứ thứ gì ảnh hưởng routing
    (rule, ràng buộc, model/giá được tham chiếu) → hash đổi → bằng chứng hồi
    quy cũ không còn khớp.
    """

    model_config = ConfigDict(frozen=True)

    version: str
    scope: Literal["global", "application", "shared"] = "global"
    application_id: str | None = None
    name: str
    rules: tuple[RoutingRule, ...]
    smart_routing: SmartRoutingObjective | None = None
    constraints: PolicyConstraints
    uncertain_difficulty: Difficulty
    on_exhausted: ExhaustedAction
    global_fallback_models: tuple[str, ...]
    # Snapshot lưu trước khi có trường này được đọc theo mặc định.
    fallback_on: tuple[FallbackError, ...] = FALLBACK_ERRORS
    injection_action: InjectionAction = "flag"
    models: tuple[ModelSnapshot, ...]
    response_cache: ResponseCachePolicy = Field(default_factory=ResponseCachePolicy)
    config_hash: str

    @staticmethod
    def compute_hash(payload: dict) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def route(self, task_type: str, difficulty: str) -> RoutingRule | None:
        """Tuyến cho (task, độ khó); không có task_type đó thì rơi về 'default'."""
        by_key = {(r.task_type, r.difficulty): r for r in self.rules}
        return by_key.get((task_type, difficulty)) or by_key.get(("default", difficulty))


class PolicyVersion(BaseModel):
    policy_id: str
    version: str
    seq: int
    created_by: str
    created_at: datetime
    snapshot: PolicySnapshot
    published_at: datetime | None = None
    activation_id: str | None = Field(default=None, exclude=True)


class PolicyMeta(BaseModel):
    id: str
    name: str
    created_by: str
    created_at: datetime
    versions: list[str] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    code: str
    path: str
    message: str


class ValidationResult(BaseModel):
    valid: bool
    issues: list[ValidationIssue]


# ── Bằng chứng F05 · kích hoạt · audit ────────────────────────────────────


PolicyStatus = Literal["draft", "evaluating", "passed", "failed", "expired", "active", "superseded"]


class GateReport(BaseModel):
    """Báo cáo hồi quy F05 — hình dạng đề xuất, chốt với người phụ trách F05."""

    evaluation_run_id: str
    kind: Literal["benchmark", "regression"]
    run_status: Literal["pending", "running", "completed", "failed"]
    status: Literal["pass", "fail", "insufficient_data"]
    policy_version: str
    config_hash: str
    dataset_version: str | None = None
    held_out: bool = False
    criteria_version: str | None = None
    valid_until: AwareDatetime | None = None


AUDIT_REASON_MIN_CHARS = 20
AUDIT_REASON_MIN_WORDS = 3
_REPEATED_LETTER_WORD = re.compile(r"^([^\W\d_])\1{2,}$")


def validate_audit_reason(value: str) -> str:
    """Lý do audit của thao tác đổi policy production phải đọc được (F03; mentor L135-310: 'xác nhận jjjjj')."""
    words = value.split()
    if len(value) < AUDIT_REASON_MIN_CHARS or len(words) < AUDIT_REASON_MIN_WORDS:
        raise ValueError(
            f"Lý do cần ít nhất {AUDIT_REASON_MIN_CHARS} ký tự và {AUDIT_REASON_MIN_WORDS} từ để lịch sử audit đọc được"
        )
    if any(_REPEATED_LETTER_WORD.match(word) for word in words):
        raise ValueError("Lý do không được chứa từ gõ lặp một chữ cái (ví dụ 'jjjjj')")
    return value


AuditReason = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=500),
    AfterValidator(validate_audit_reason),
]


class ActivateRequest(BaseModel):
    version: str
    evaluation_run_id: str | None = None
    confirm: bool = Field(default=False, strict=True)
    reason: AuditReason


class SharedPolicyDeployRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(min_length=1, max_length=128)
    application_ids: list[Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]] = Field(
        max_length=100,
    )
    confirm: bool = Field(default=False, strict=True)
    reason: AuditReason

    @field_validator("application_ids")
    @classmethod
    def unique_applications(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("Danh sách ứng dụng phải duy nhất")
        return values


class PolicyAssignment(BaseModel):
    application_id: str
    action: Literal["activate", "rollback"]
    previous_version: str | None


class SharedPolicyDeployment(BaseModel):
    version: str
    published_at: datetime
    activations: list[PolicyAssignment]


class ActivationRecord(BaseModel):
    id: str
    action: Literal["activate", "rollback"]
    policy_id: str
    application_id: str | None = None
    version: str
    previous_version: str | None
    actor_id: str
    evaluation_run_id: str | None = None
    created_at: datetime
    reason: str | None = None


class AuditLog(BaseModel):
    id: str
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    before: dict | None
    after: dict | None
    created_at: datetime
