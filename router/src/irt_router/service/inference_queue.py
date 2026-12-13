"""Bound the work waiting for a single inference worker."""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Event
from typing import Any

Prediction = dict[str, Any]
logger = logging.getLogger(__name__)


class InferenceUnavailable(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(eq=False)
class _PendingInference:
    request: dict[str, Any]
    predict: Callable[[dict[str, Any]], Prediction]
    enqueued_at: float
    deadline: float
    result: asyncio.Future[Prediction]
    cancelled: Event = field(default_factory=Event)


class InferenceQueue:
    def __init__(
        self, worker: ThreadPoolExecutor, capacity: int, timeout_ms: int, *,
        predict_batch: Callable[[list[dict[str, Any]]], list[Prediction]] | None = None,
        batch_size: int = 1, batch_wait_ms: int = 5,
    ):
        if capacity < 1 or timeout_ms < 1:
            raise ValueError("inference capacity and timeout must be positive")
        if not 1 <= batch_size <= 16 or not 0 <= batch_wait_ms <= 50:
            raise ValueError("inference batch size must be 1–16 and batch wait must be 0–50 ms")
        if batch_size > 1 and predict_batch is None:
            raise ValueError("microbatch requires a batch predictor")
        self.worker = worker
        self.capacity = capacity
        self.timeout = timeout_ms / 1000
        self.batch_size = batch_size
        self.batch_wait = batch_wait_ms / 1000
        self._predict_batch = predict_batch
        self._waiting: deque[_PendingInference] = deque()
        self._changed = asyncio.Event()
        self._drain: asyncio.Task[None] | None = None
        self._running = 0
        self.batches_by_size = [0] * (batch_size + 1)

    @property
    def pending(self) -> int:
        return self._running + len(self._waiting)

    async def predict(
        self, predict: Callable[[dict[str, Any]], Prediction], request: dict[str, Any], *, deadline: float | None = None,
    ) -> Prediction:
        loop = asyncio.get_running_loop()
        now = loop.time()
        local_deadline = now + self.timeout
        deadline = min(local_deadline, deadline) if deadline is not None else local_deadline
        if deadline <= now:
            raise InferenceUnavailable("IRT_DEADLINE_EXCEEDED")
        if self.pending >= self.capacity:
            raise InferenceUnavailable("IRT_OVERLOADED")

        item = _PendingInference(request, predict, now, deadline, loop.create_future())
        self._waiting.append(item)
        self._changed.set()
        if self._drain is None:
            self._drain = loop.create_task(self._process())
        timeout = asyncio.timeout_at(deadline)
        try:
            async with timeout:
                return await item.result
        except TimeoutError:
            if not timeout.expired():
                raise
            raise InferenceUnavailable("IRT_DEADLINE_EXCEEDED") from None
        finally:
            if item.result.cancelled():
                item.cancelled.set()
                if item in self._waiting:
                    self._waiting.remove(item)
                    self._changed.set()

    async def _process(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            while self._waiting:
                await self._collect(loop.time)
                batch = [self._waiting.popleft() for _ in range(min(self.batch_size, len(self._waiting)))]
                if not batch:
                    break
                self._running = len(batch)
                self.batches_by_size[len(batch)] += 1
                # Keep capacity occupied until native inference completes, even if the client leaves.
                try:
                    results = await loop.run_in_executor(self.worker, self._infer, batch, loop.time)
                except Exception as exc:  # noqa: BLE001 — deliver executor failures to every pending caller
                    results = [exc] * len(batch)
                finally:
                    self._running = 0
                for item, result in zip(batch, results, strict=True):
                    if not item.result.done():
                        if loop.time() >= item.deadline:
                            result = InferenceUnavailable("IRT_DEADLINE_EXCEEDED")
                        if isinstance(result, Exception):
                            item.result.set_exception(result)
                        else:
                            item.result.set_result(result)
        finally:
            self._drain = None

    async def _collect(self, now: Callable[[], float]) -> None:
        while 0 < len(self._waiting) < self.batch_size:
            dispatch_at = self._waiting[0].enqueued_at + self.batch_wait
            if now() >= dispatch_at or any(item.deadline <= dispatch_at for item in self._waiting):
                return
            self._changed.clear()
            try:
                async with asyncio.timeout_at(dispatch_at):
                    await self._changed.wait()
            except TimeoutError:
                return

    def _infer(self, batch: list[_PendingInference], now: Callable[[], float]) -> list[Prediction | Exception]:
        def ready(item: _PendingInference) -> bool:
            return not item.cancelled.is_set() and now() < item.deadline

        live = [item for item in batch if ready(item)]
        by_item: dict[_PendingInference, Prediction | Exception] = {}
        if len(live) > 1 and self._predict_batch is not None:
            try:
                by_item = dict(zip(live, self._predict_batch([item.request for item in live]), strict=True))
            except Exception as exc:  # noqa: BLE001 — retry items individually to isolate a bad input
                logger.warning("irt_microbatch_retry size=%s error_type=%s", len(live), type(exc).__name__)
        for item in live:
            if item not in by_item and ready(item):
                try:
                    by_item[item] = item.predict(item.request)
                except Exception as exc:  # noqa: BLE001 — return the original error to the matching caller
                    by_item[item] = exc
        return [by_item[item] if item in by_item else InferenceUnavailable("IRT_DEADLINE_EXCEEDED") for item in batch]
