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
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Difficulty = Literal["easy", "medium", "hard"]
DIFFICULTIES: tuple[str, ...] = ("easy", "medium", "hard")
Role = Literal["ai_engineer", "platform_admin"]
ProviderKind = Literal["external", "internal"]
ProviderStatus = Literal["active", "disabled"]
ExhaustedAction = Literal["error", "global_fallback"]

# secret_ref là tên biến môi trường / đường dẫn secret storage, không phải khóa thật.
_SECRET_REF_RE = re.compile(r"^[A-Za-z0-9_./:-]{1,128}$")
_RAW_KEY_PREFIXES = ("sk-", "sk_", "AIza", "xoxb-", "ghp_")


class Actor(BaseModel):
    """Người thực hiện, do tầng xác thực phía server dựng (không lấy từ body)."""

    model_config = ConfigDict(frozen=True)

    id: str
    role: Role


# ── Catalog ──────────────────────────────────────────────────────────────


def _check_secret_ref(v: str) -> str:
    if not _SECRET_REF_RE.match(v) or v.startswith(_RAW_KEY_PREFIXES):
        raise ValueError("secret_ref phải là tham chiếu tới secret, không phải khóa thật")
    return v


class ProviderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=500)
    secret_ref: str = Field(description="Tên biến môi trường / secret storage chứa credential")
    kind: ProviderKind = "external"
    status: ProviderStatus = "active"

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_is_reference(cls, v: str) -> str:
        return _check_secret_ref(v)


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, min_length=1, max_length=500)
    secret_ref: str | None = None
    status: ProviderStatus | None = None

    @field_validator("secret_ref")
    @classmethod
    def _secret_ref_is_reference(cls, v: str | None) -> str | None:
        return None if v is None else _check_secret_ref(v)


class Provider(BaseModel):
    id: str
    name: str
    base_url: str
    secret_ref: str
    kind: ProviderKind
    status: ProviderStatus
    created_at: datetime


class PriceInput(BaseModel):
    """Giá USD trên một triệu token, áp dụng từ `effective_from`."""

    price_in: Decimal = Field(ge=0)
    price_out: Decimal = Field(ge=0)
    effective_from: datetime | None = None


class ModelPrice(BaseModel):
    price_in: Decimal
    price_out: Decimal
    effective_from: datetime


class ModelCreate(BaseModel):
    provider_id: str
    model_name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    context_limit: int | None = Field(default=None, gt=0)
    capabilities: dict[str, bool | int | float | str | list[str]] = Field(default_factory=dict)
    price: PriceInput | None = None


class ModelUpdate(BaseModel):
    enabled: bool | None = None
    context_limit: int | None = Field(default=None, gt=0)
    capabilities: dict[str, bool | int | float | str | list[str]] | None = None
    price: PriceInput | None = None


class Model(BaseModel):
    id: str
    provider_id: str
    model_name: str
    enabled: bool
    context_limit: int | None
    capabilities: dict
    prices: list[ModelPrice]
    created_at: datetime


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


class PolicyDraft(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    rules: list[RoutingRule] = Field(min_length=1)
    constraints: PolicyConstraints = Field(default_factory=PolicyConstraints)
    uncertain_difficulty: Difficulty = "medium"
    on_exhausted: ExhaustedAction = "error"
    global_fallback_models: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_routes(self) -> PolicyDraft:
        keys = [(r.task_type, r.difficulty) for r in self.rules]
        if len(set(keys)) != len(keys):
            raise ValueError("mỗi cặp (task_type, difficulty) chỉ được khai báo một lần")
        return self


class PolicyUpdate(BaseModel):
    """PATCH — các trường vắng mặt kế thừa từ version mới nhất."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    rules: list[RoutingRule] | None = Field(default=None, min_length=1)
    constraints: PolicyConstraints | None = None
    uncertain_difficulty: Difficulty | None = None
    on_exhausted: ExhaustedAction | None = None
    global_fallback_models: list[str] | None = None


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


class PolicySnapshot(BaseModel):
    """Cấu hình hiệu lực bất biến mà F01 giữ suốt một request và F05 đem đi chấm.

    `config_hash` định danh đúng nội dung: sửa bất cứ thứ gì ảnh hưởng routing
    (rule, ràng buộc, model/giá được tham chiếu) → hash đổi → bằng chứng hồi
    quy cũ không còn khớp.
    """

    model_config = ConfigDict(frozen=True)

    version: str
    scope: Literal["global"] = "global"
    name: str
    rules: tuple[RoutingRule, ...]
    constraints: PolicyConstraints
    uncertain_difficulty: Difficulty
    on_exhausted: ExhaustedAction
    global_fallback_models: tuple[str, ...]
    models: tuple[ModelSnapshot, ...]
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
    valid_until: datetime | None = None


class ActivateRequest(BaseModel):
    version: str
    evaluation_run_id: str
    confirm: bool = False


class ActivationRecord(BaseModel):
    id: str
    action: Literal["activate", "rollback"]
    policy_id: str
    version: str
    previous_version: str | None
    actor_id: str
    evaluation_run_id: str
    created_at: datetime


class AuditLog(BaseModel):
    id: str
    actor_id: str
    action: str
    entity_type: str
    entity_id: str
    before: dict | None
    after: dict | None
    created_at: datetime
