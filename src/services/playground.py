"""F02 — Playground: cổng gọi routing (F01 `route_prompt`) và adapter giả lập.

Khi F01 merge, viết adapter mới thỏa `RoutingPort` rồi đổi `get_routing_port` — route không phải sửa.
Adapter giả lập chỉ trả dữ liệu mẫu theo fixture Contracts mục 7, KHÔNG phải kết quả routing thật.
"""

from __future__ import annotations

import time
from typing import Protocol

from fastapi import Request

from src.models.f02 import CallerContext, ChatMessage


class RoutingError(Exception):
    """Lỗi công khai từ tầng routing (mã HTTP + mã lỗi theo Contracts 2.1)."""

    def __init__(
        self, status: int, code: str, message: str, *, request_id: str | None = None,
        cache_metadata: dict[str, str | None] | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.cache_metadata = cache_metadata


class RoutingPort(Protocol):
    async def route(self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None) -> dict: ...


class FakeRoutingPort:
    """Trả completion mẫu: thành công, hoặc fallback khi prompt chứa `[fallback]`."""

    def __init__(self) -> None:
        self.calls = 0

    async def route(self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None) -> dict:
        self.calls += 1
        started = time.monotonic()
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        fallback = "[fallback]" in last_user
        actual = "model_balanced" if fallback else "model_strong"
        return {
            "id": "chatcmpl_mock_001",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": actual,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "[MOCK] Phản hồi mẫu từ adapter giả lập."},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            "gateway_metadata": {
                "request_id": f"req_mock_{self.calls:03d}",
                "task_type": "general",
                "difficulty": "hard" if fallback else "easy",
                "classification_confidence": 0.9,
                "selected_model": "model_strong",
                "actual_model": actual,
                "policy_version": "policy_v1",
                "routing_reason": "Mock adapter (F01 chưa tích hợp)",
                "fallback_used": fallback,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "estimated_cost_usd": "0.0001",
                "safety_flags": [],
            },
        }


class UnconfiguredRoutingPort:
    async def route(self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None) -> dict:
        raise RoutingError(503, "SERVICE_UNAVAILABLE", "Playground routing is unavailable")


def get_routing_port(request: Request) -> RoutingPort:
    return getattr(request.app.state, "gateway", None) or UnconfiguredRoutingPort()
