"""F02 — Cổng dùng chung Gateway F01 cho Playground và adapter giả lập dùng trong test."""

from __future__ import annotations

import time
from typing import Protocol

from fastapi import Request

from src.models.f02 import CallerContext, ChatMessage, CompletionOptions


class RoutingError(Exception):
    """Lỗi công khai từ tầng routing (mã HTTP + mã lỗi theo Contracts 2.1)."""

    def __init__(
        self, status: int, code: str, message: str, *, request_id: str | None = None,
        cache_metadata: dict[str, str | None] | None = None, details: dict | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.cache_metadata = cache_metadata
        self.details = details


class RoutingPort(Protocol):
    async def models(self, ctx: CallerContext) -> tuple[str, ...]: ...

    async def route(
        self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None, *, model: str = "auto",
        options: CompletionOptions | None = None,
    ) -> dict: ...


class FakeRoutingPort:
    """Trả completion mẫu: thành công, hoặc fallback khi prompt chứa `[fallback]`."""

    def __init__(self) -> None:
        self.calls = 0

    async def models(self, ctx: CallerContext) -> tuple[str, ...]:
        return ("model_strong", "model_balanced")

    async def route(
        self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None, *, model: str = "auto",
        options: CompletionOptions | None = None,
    ) -> dict:
        explicit = model != "auto"
        if explicit and model not in await self.models(ctx):
            raise RoutingError(403, "FORBIDDEN", "Model is not allowed for this application")
        self.calls += 1
        started = time.monotonic()
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        fallback = not explicit and "[fallback]" in last_user
        selected = model if explicit else "model_strong"
        actual = "model_balanced" if fallback else selected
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
                "task_type": None if explicit else "general",
                "difficulty": None if explicit else "hard" if fallback else "easy",
                "classification_confidence": None if explicit else 0.9,
                "difficulty_source": "explicit" if explicit else None,
                "selected_model": selected,
                "actual_model": actual,
                "policy_version": "policy_v1",
                "policy_name": "Policy mẫu",
                "routing_reason": "Model specified by caller" if explicit else "Định tuyến tự động (giả lập)",
                "fallback_used": fallback,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "estimated_cost_usd": "0.0001",
                "safety_flags": [],
            },
        }


class UnconfiguredRoutingPort:
    async def models(self, ctx: CallerContext) -> tuple[str, ...]:
        raise RoutingError(503, "SERVICE_UNAVAILABLE", "Playground routing is unavailable")

    async def route(
        self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None, *, model: str = "auto",
        options: CompletionOptions | None = None,
    ) -> dict:
        raise RoutingError(503, "SERVICE_UNAVAILABLE", "Playground routing is unavailable")


def get_routing_port(request: Request) -> RoutingPort:
    return getattr(request.app.state, "gateway", None) or UnconfiguredRoutingPort()
