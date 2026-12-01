"""Chat prototype: /chat, /chat/resume, /status.

Ở production mọi route của router này trả 404 như route không tồn tại. Prototype gọi agent LangGraph
trực tiếp, không đi qua Gateway nên không có che PII, egress allowlist, rate limit hay trace.

- Mọi route cần access token người dùng.
- `session_id` do server sinh và gắn với user tạo ra nó. Session không tồn tại hoặc của user
  khác đều trả 404, nên không ai resume hay duyệt hành động rủi ro của phiên người khác.
- Lỗi trả error contract chung, không trả nội dung exception. Log chỉ ghi loại lỗi.
"""

import logging
import secrets
from collections import OrderedDict
from typing import Annotated

from fastapi import APIRouter, Depends
from langgraph.types import Command
from pydantic import BaseModel, Field

from src.agents.graph import agent
from src.api.deps import get_current_user
from src.api.errors import ApiError
from src.config import get_settings
from src.models.f02 import User
from src.models.schemas import ChatRequest, ChatResponse

logger = logging.getLogger("ai20k.api")



def _prototype_enabled() -> None:
    if get_settings().app_env == "production":
        raise ApiError(404)


router = APIRouter(dependencies=[Depends(_prototype_enabled)])
CurrentUser = Annotated[User, Depends(get_current_user)]

# Giới hạn số session nhớ trong tiến trình; session cũ nhất bị bỏ trước.
MAX_SESSIONS = 10_000


class SessionRegistry:
    """Gắn session_id do server sinh với user sở hữu. Chỉ nằm trong bộ nhớ của tiến trình."""

    def __init__(self, capacity: int = MAX_SESSIONS):
        self.capacity = capacity
        self._owners: OrderedDict[str, str] = OrderedDict()

    def create(self, user_id: str) -> str:
        session_id = secrets.token_urlsafe(24)
        self._owners[session_id] = user_id
        while len(self._owners) > self.capacity:
            self._owners.popitem(last=False)
        return session_id

    def owned_by(self, session_id: str, user_id: str) -> bool:
        owner = self._owners.get(session_id)
        if owner is None or not secrets.compare_digest(owner, user_id):
            return False
        self._owners.move_to_end(session_id)
        return True


sessions = SessionRegistry()


def _config(session_id: str) -> dict:
    return {"configurable": {"thread_id": session_id}}


def _session_for(user: User, session_id: str | None) -> str:
    if session_id is None:
        return sessions.create(user.id)
    if not sessions.owned_by(session_id, user.id):
        raise ApiError(404)
    return session_id


def _to_chat_response(result: dict, session_id: str) -> ChatResponse:
    # Cả /chat lẫn /chat/resume đều có thể dừng ở interrupt (vd agent muốn gửi email thứ 2)
    if "__interrupt__" in result:
        interrupts = result["__interrupt__"]
        payload = getattr(interrupts[0], "value", interrupts[0])
        return ChatResponse(
            response=f"[CẦN PHÊ DUYỆT] {payload}. POST /chat/resume với resume='approve' hoặc 'reject'.",
            analysis="HITL interrupt",
            session_id=session_id,
        )
    trace = result.get("tool_trace", [])
    analysis = "; ".join(f"{t['tool']}({t['args']}) -> {str(t['output'])[:60]}" for t in trace)
    return ChatResponse(response=result.get("response", ""), analysis=analysis, session_id=session_id)


async def _run(route: str, payload, session_id: str) -> ChatResponse:
    try:
        result = await agent.ainvoke(payload, config=_config(session_id))
    except Exception as exc:
        # Không log thông điệp: exception của LLM client có thể chứa prompt, key hoặc dữ liệu người dùng.
        logger.error("FAILED %s type=%s", route, type(exc).__name__)
        raise ApiError(500, "INTERNAL_ERROR") from None
    return _to_chat_response(result, session_id)


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, user: CurrentUser) -> ChatResponse:
    """Chat với AI agent. Nếu agent đang chờ human review, response chứa hướng dẫn resume."""
    session_id = _session_for(user, request.session_id)
    return await _run("/chat", {"query": request.message}, session_id)


class ResumeRequest(BaseModel):
    session_id: str = Field(max_length=64)  # bắt buộc — lấy từ ChatResponse.session_id của /chat
    resume: str  # "approve" | "reject"


@router.post("/chat/resume", response_model=ChatResponse)
async def chat_resume(request: ResumeRequest, user: CurrentUser) -> ChatResponse:
    """Resume sau HITL interrupt — phê duyệt hoặc từ chối hành động rủi ro."""
    session_id = _session_for(user, request.session_id)
    return await _run("/chat/resume", Command(resume=request.resume), session_id)


@router.get("/status")
async def agent_status(_user: CurrentUser):
    """Kiểm tra trạng thái agent."""
    return {"status": "ready", "agent": "LangGraph Agent v2.0"}
