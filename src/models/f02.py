"""F02 — kiểu dữ liệu cho Auth, Application và Gateway API key (Contracts 3.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self, get_args

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, model_validator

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


# Mức độ của router IRT, từ rẻ nhất đến chắc nhất.
RoutingMode = Literal["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"]
ROUTING_LEVELS: tuple[RoutingMode, ...] = get_args(RoutingMode)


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
    # Mức độ người dùng chọn trong Playground; None thì theo policy của ứng dụng.
    routing_mode: RoutingMode | None = None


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


ToolName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
# ID do model sinh. Gemini gắn chữ ký suy luận (base64) vào ID nên phải cho phép chuỗi dài.
ToolCallId = Annotated[str, Field(min_length=1, max_length=32_768, pattern=r"^[A-Za-z0-9_.:+/=-]+$")]


class ToolCallFunction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ToolName
    arguments: str


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: ToolCallId
    type: Literal["function"] = "function"
    function: ToolCallFunction


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: ToolCallId | None = None

    @model_validator(mode="before")
    @classmethod
    def _empty_tool_call_content(cls, value: Any) -> Any:
        if isinstance(value, dict):
            value = dict(value)
            if value.get("tool_calls", ()) is None:
                value.pop("tool_calls")
            if value.get("tool_calls") and value.get("content") is None:
                value["content"] = ""
        return value

    @model_validator(mode="after")
    def _tool_fields_match_role(self) -> Self:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("Only assistant messages can contain tool calls")
        if (self.tool_call_id is not None) != (self.role == "tool"):
            raise ValueError("tool_call_id is required on tool messages and only allowed there")
        return self

    def texts(self) -> tuple[str, ...]:
        """Mọi đoạn văn bản rời Gateway cùng message: nội dung và đối số của từng tool call."""
        return (self.content, *(call.function.arguments for call in self.tool_calls))

    def wire(self) -> dict[str, Any]:
        """Message kiểu OpenAI; message văn bản thường chỉ có role và content."""
        body: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            body["content"] = self.content or None
            body["tool_calls"] = [call.model_dump() for call in self.tool_calls]
        if self.tool_call_id is not None:
            body["tool_call_id"] = self.tool_call_id
        return body


class ToolFunction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ToolName
    description: str | None = None
    parameters: dict[str, Any] | None = None
    strict: bool | None = None


class ToolDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["function"]
    function: ToolFunction


class NamedFunction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: ToolName


class NamedToolChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["function"]
    function: NamedFunction


class JsonSchemaFormat(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)
    name: ToolName
    description: str | None = None
    schema_: dict[str, Any] | None = Field(default=None, alias="schema")
    strict: bool | None = None


class ResponseFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["text", "json_object", "json_schema"]
    json_schema: JsonSchemaFormat | None = None

    @model_validator(mode="after")
    def _schema_matches_type(self) -> Self:
        if (self.json_schema is not None) != (self.type == "json_schema"):
            raise ValueError("json_schema is required for type json_schema and only allowed there")
        return self


@dataclass(frozen=True)
class CompletionOptions:
    """Tham số tool và định dạng đầu ra đã kiểm tra, ở dạng dict kiểu OpenAI."""

    tools: tuple[dict[str, Any], ...] = ()
    tool_choice: str | dict[str, Any] | None = None
    parallel_tool_calls: bool | None = None
    response_format: dict[str, Any] | None = None

    def body(self) -> dict[str, Any]:
        fields = {
            "tools": list(self.tools) or None, "tool_choice": self.tool_choice,
            "parallel_tool_calls": self.parallel_tool_calls, "response_format": self.response_format,
        }
        return {key: value for key, value in fields.items() if value is not None}


class PlaygroundRequest(BaseModel):
    """Request non-stream cho Auto Routing hoặc một model được phép."""

    model_config = ConfigDict(extra="forbid")
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, strict=True, ge=0, le=2)
    model: str = Field(default="auto", min_length=1)
    tools: list[ToolDefinition] | None = Field(default=None, max_length=128)
    tool_choice: Literal["none", "auto", "required"] | NamedToolChoice | None = None
    parallel_tool_calls: StrictBool | None = None
    response_format: ResponseFormat | None = None

    def options(self) -> CompletionOptions | None:
        """None khi request chỉ là chat thường. tool_choice và parallel_tool_calls chỉ có nghĩa khi có tools."""
        tools = tuple(tool.model_dump(exclude_none=True) for tool in self.tools or ())
        choice = self.tool_choice.model_dump() if isinstance(self.tool_choice, NamedToolChoice) else self.tool_choice
        output = self.response_format
        if not tools and (output is None or output.type == "text"):
            return None
        return CompletionOptions(
            tools=tools,
            tool_choice=choice if tools else None,
            parallel_tool_calls=self.parallel_tool_calls if tools else None,
            response_format=output.model_dump(exclude_none=True) if output and output.type != "text" else None,
        )

    def tool_error(self) -> str | None:
        """Lỗi ngữ nghĩa mà mọi provider đều từ chối: báo sớm, trước khi tốn tiền gọi."""
        names = [tool.function.name for tool in self.tools or ()]
        if len(set(names)) != len(names):
            return "Tool names must be unique"
        if isinstance(self.tool_choice, NamedToolChoice) and self.tool_choice.function.name not in names:
            return "tool_choice names a function that is not in tools"
        if self.tool_choice == "required" and not names:
            return "tool_choice 'required' needs at least one tool"
        pending: set[str] = set()
        for index, message in enumerate(self.messages):
            if message.role == "tool":
                if message.tool_call_id not in pending:
                    return f"messages[{index}] does not answer a tool call of the preceding assistant message"
                pending.discard(message.tool_call_id)
                continue
            if pending:
                return f"messages[{index}] comes before every preceding tool call has a tool message"
            ids = [call.id for call in message.tool_calls or ()]
            if len(set(ids)) != len(ids):
                return f"messages[{index}] repeats a tool call id"
            pending = set(ids)
        return "Every tool call needs a tool message with its result" if pending else None


class PlaygroundRunRequest(PlaygroundRequest):
    """Riêng dashboard: chọn mức độ cho từng request. Gateway key luôn theo policy do Admin đặt."""

    routing_mode: RoutingMode | None = None


class PlaygroundModels(BaseModel):
    items: tuple[str, ...]
