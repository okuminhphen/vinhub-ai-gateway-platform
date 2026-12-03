"""F02 — kiểu dữ liệu cho Auth, Application và Gateway API key (Contracts 3.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Role = Literal["ai_engineer", "platform_admin"]
UserStatus = Literal["active", "disabled"]
AppStatus = Literal["active", "disabled"]


def utcnow() -> datetime:
    return datetime.now(UTC)


# ---- Domain (lưu trong repository) ----


class User(BaseModel):
    id: str
    email: str
    role: Role
    password_hash: str = Field(repr=False)
    created_at: datetime = Field(default_factory=utcnow)
    # Tăng khi đăng xuất, khoá tài khoản hoặc đổi mật khẩu: token mang version cũ bị từ chối.
    token_version: int = 0
    status: UserStatus = "active"


class Application(BaseModel):
    id: str
    owner_id: str
    name: str
    description: str | None = None
    status: AppStatus = "active"
    allow_external_egress: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class ApplicationMember(BaseModel):
    application_id: str
    user_id: str
    can_read: bool = False
    can_manage: bool = False
    can_use_playground: bool = False


class ApiKey(BaseModel):
    id: str
    application_id: str
    name: str
    key_hash: str = Field(repr=False)
    prefix: str
    created_at: datetime = Field(default_factory=utcnow)
    revoked_at: datetime | None = None
    # Tuỳ chọn. Từ thời điểm này key bị Gateway từ chối như key sai.
    expires_at: datetime | None = None

    def expired(self, at: datetime | None = None) -> bool:
        return self.expires_at is not None and self.expires_at <= (at or utcnow())


class CallerContext(BaseModel):
    """Danh tính đã xác thực, dựng ở server. KHÔNG chứa bí mật key."""

    model_config = ConfigDict(frozen=True)

    user_id: str | None = None
    role: Role | None = None
    application_id: str | None = None
    key_id: str | None = None
    source: Literal["dashboard", "gateway_key"]
    local_playground: bool = False
    bypass_response_cache: bool = False


# ---- HTTP schema ----


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class MeResponse(BaseModel):
    id: str
    email: str
    role: Role


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)


class ApplicationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=500)
    status: AppStatus | None = None
    allow_external_egress: bool | None = None


class ApplicationOut(BaseModel):
    id: str
    name: str
    description: str | None
    status: AppStatus
    allow_external_egress: bool = False
    created_at: datetime


class KeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    # ISO 8601 có múi giờ; phải ở tương lai. Bỏ trống là key không hết hạn.
    expires_at: AwareDatetime | None = None


class KeyCreated(BaseModel):
    """Chỉ response tạo key có field `key` (plaintext, hiện một lần)."""

    id: str
    name: str
    key: str
    prefix: str
    created_at: datetime
    expires_at: datetime | None = None


class KeyOut(BaseModel):
    id: str
    name: str
    prefix: str
    created_at: datetime
    revoked_at: datetime | None
    expires_at: datetime | None = None


AuditTarget = Literal["application", "api_key", "user", "application_member"]


class AuditEvent(BaseModel):
    """Ai làm gì, lúc nào, trên đối tượng nào. Không chứa key, mật khẩu hay secret."""

    id: str
    occurred_at: datetime = Field(default_factory=utcnow)
    actor_id: str | None = None  # None khi thao tác chạy từ CLI vận hành
    actor_label: str
    action: str
    target_type: AuditTarget
    target_id: str
    application_id: str | None = None
    details: dict = Field(default_factory=dict)


class AuditPage(BaseModel):
    items: list[AuditEvent]
    next_cursor: str | None = None


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant"]
    content: str


class PlaygroundRequest(BaseModel):
    """Request non-stream cho Auto Routing hoặc một model được phép."""

    model_config = ConfigDict(extra="forbid")
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, strict=True, ge=0, le=2)
    model: str = Field(default="auto", min_length=1)


class PlaygroundModels(BaseModel):
    items: tuple[str, ...]
