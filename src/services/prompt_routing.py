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
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Protocol

from src.models.routing import CallerContext, PolicySnapshot, RoutingResult

logger = logging.getLogger(__name__)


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
