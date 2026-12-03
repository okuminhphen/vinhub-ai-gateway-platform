"""Pacing and retry for eval dispatches. Runtime F01 still dispatches each model once."""

import asyncio
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from time import monotonic

from eval.guarded import BudgetExceededError
from eval.provider_rate_limit import rate_limit_details
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.prompt_routing import MonotonicClock, ProviderCallError, ProviderOutputError, ProviderTimeoutError

MAX_RETRIES = 5
MIN_PAUSE_S = {"gemini": 6.5, "openai": 0.7}
DAILY_QUOTA_REASON = "hết hạn mức ngày"


class DailyQuotaError(ProviderCallError):
    def __init__(self, provider: str):
        super().__init__("rate_limited", status_code=429)
        self.provider = provider


class RateRetriesExhaustedError(ProviderCallError):
    pass


def rate_error(error: Exception) -> tuple[bool, float]:
    current = error
    visited = set()
    daily, delay = False, 0.0
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        for details in (getattr(current, "eval_rate_limit", None) or {}, rate_limit_details(current)):
            daily |= bool(details.get("daily_quota"))
            seconds = details.get("retry_after_seconds")
            if isinstance(seconds, (float, int)) and isfinite(seconds):
                delay = max(delay, seconds)
        current = current.__cause__ or current.__context__
    return daily or delay > 120, delay


@dataclass(frozen=True)
class GenerationSample:
    completion: ProviderCompletion | None
    # Save only constructors and safe arguments, never exception tracebacks/payloads.
    error: tuple | None
    latency_ms: float

    def replay(self) -> ProviderCompletion:
        if self.error:
            error_type, args, kwargs = self.error
            raise error_type(*args, **kwargs) from None
        assert self.completion is not None
        return self.completion

    @property
    def usage(self) -> TokenUsage | None:
        if self.error:
            return self.error[2]["usage"]
        assert self.completion is not None
        return self.completion.usage


class SharedGeneration:
    """Lives for one case. Only F01's already checked outbound payload can key it."""

    def __init__(self, *, clock=monotonic) -> None:
        self.clock = clock
        self.samples: dict[tuple[int, str, bytes], GenerationSample] = {}

    async def get(self, case: int, model: str, payload: str, dispatch) -> tuple[GenerationSample, bool]:
        key = (case, model, sha256(payload.encode()).digest())
        if key in self.samples:
            return self.samples[key], True
        started = self.clock()
        completion, failure = None, None
        try:
            completion = await dispatch()
        except (BudgetExceededError, DailyQuotaError):
            raise
        except ProviderCallError as error:
            failure = (ProviderCallError, (error.kind,), {"status_code": error.status_code, "usage": error.usage})
        except ProviderOutputError as error:
            failure = (ProviderOutputError, (error.code,), {"usage": error.usage})
        except (TimeoutError, ProviderTimeoutError) as error:
            failure = (ProviderTimeoutError, (), {"usage": getattr(error, "usage", None)})
        except Exception:
            failure = (ProviderCallError, ("unknown",), {"usage": None})
        sample = GenerationSample(completion, failure, (self.clock() - started) * 1000)
        self.samples[key] = sample
        return sample, False


class ProviderPacer:
    def __init__(self, pauses: dict[str, float], *, call_limits=None, clock=monotonic, sleep=asyncio.sleep) -> None:
        self.pauses = pauses
        self.clock = clock
        self.sleep = sleep
        self.locks = {provider: asyncio.Lock() for provider in pauses}
        self.ready: dict[str, float] = {}
        self.retries: dict[str, Counter] = {}
        self.call_limits = call_limits or {}
        self.calls: Counter = Counter()

    async def call(self, provider: str, strategy: str, dispatch, *, timeout_ms: int, terminal: list):
        async with self.locks[provider]:
            for attempt in range(MAX_RETRIES + 1):
                if provider in self.call_limits and self.calls[provider] >= self.call_limits[provider]:
                    exhausted = DailyQuotaError(provider)
                    terminal.append(exhausted)
                    raise exhausted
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
                    response = getattr(error, "response", None)
                    if (getattr(error, "status_code", None) or getattr(response, "status_code", None)) != 429:
                        raise
                    daily, delay = rate_error(error)
                    if daily:
                        exhausted = DailyQuotaError(provider)
                        terminal.append(exhausted)
                        raise exhausted from None
                    more_delay = max(more_delay, 2 ** attempt, delay)
                    if attempt == MAX_RETRIES:
                        exhausted = RateRetriesExhaustedError("rate_limited", status_code=429,
                                                              usage=getattr(error, "usage", None))
                        terminal.append(exhausted)
                        raise exhausted from None
                finally:
                    if sent:
                        self.calls[provider] += 1
                        if attempt:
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
