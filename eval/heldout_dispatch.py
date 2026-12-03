"""Pacing and retry for eval dispatches. Runtime F01 still dispatches each model once."""

import asyncio
from collections import Counter
from math import isfinite
from time import monotonic

from eval.guarded import BudgetExceededError
from eval.provider_rate_limit import rate_limit_details
from src.services.prompt_routing import MonotonicClock, ProviderCallError

MAX_RETRIES = 5
MIN_PAUSE_S = {"gemini": 6.5, "openai": 0.7}


def retry_delay(error: Exception, retry: int) -> float:
    current = error
    while current is not None:
        details = getattr(current, "eval_rate_limit", None) or rate_limit_details(current)
        delay = details.get("retry_after_seconds")
        if isinstance(delay, (float, int)) and isfinite(delay) and delay >= 0:
            return max(2 ** retry, delay)
        current = current.__cause__ or current.__context__
    return float(2 ** retry)


class ProviderPacer:
    def __init__(self, pauses: dict[str, float], *, clock=monotonic, sleep=asyncio.sleep) -> None:
        self.pauses = pauses
        self.clock = clock
        self.sleep = sleep
        self.locks = {provider: asyncio.Lock() for provider in pauses}
        self.ready: dict[str, float] = {}
        self.retries: dict[str, Counter] = {}

    async def call(self, provider: str, strategy: str, dispatch, *, timeout_ms: int, terminal: list):
        async with self.locks[provider]:
            for attempt in range(MAX_RETRIES + 1):
                wait = max(0, self.ready.get(provider, 0) - self.clock())
                await self.sleep(wait)
                more_delay = self.pauses[provider]
                sent = True
                try:
                    async with asyncio.timeout(timeout_ms / 1000):
                        return await dispatch()
                except BudgetExceededError as error:
                    sent = False
                    terminal.append(error)
                    raise
                except Exception as error:
                    if getattr(error, "status_code", None) != 429:
                        raise
                    delay = retry_delay(error, attempt)
                    more_delay = max(more_delay, delay)
                    if attempt == MAX_RETRIES:
                        exhausted = ProviderCallError("rate_limited", status_code=429)
                        terminal.append(exhausted)
                        raise exhausted from None
                finally:
                    if attempt and sent:
                        self.retries.setdefault(strategy, Counter())[provider] += 1
                    self.ready[provider] = self.clock() + more_delay


class PacedRouterClock(MonotonicClock):
    """Để pacer quản lý timeout từng HTTP dispatch, kể cả khi Retry-After dài hơn hạn F01."""

    def __init__(self) -> None:
        self.extra_ms = 0.0

    def now_ms(self) -> float:
        return super().now_ms() - self.extra_ms

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        start = super().now_ms()
        await asyncio.wait((task,))
        self.extra_ms += max(0, super().now_ms() - start - timeout_ms)
        return True
