"""Rate limit theo ứng dụng cho Gateway API (Contracts 2.1: 429 RATE_LIMIT_EXCEEDED).

Cửa sổ trượt giữ trong bộ nhớ của tiến trình. Backend chạy một worker uvicorn, nên mọi
request của một app đi qua cùng bộ đếm. Chạy nhiều worker hoặc nhiều máy thì cần bộ đếm
dùng chung, ví dụ Redis.
"""

from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    def __init__(self, limit: int, window_seconds: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def acquire(self, key: str) -> int | None:
        """Ghi nhận một request. Trả None nếu được phép, hoặc số giây cần chờ (Retry-After)."""
        if self.limit <= 0:
            return None
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        while hits and hits[0] <= now - self.window_seconds:
            hits.popleft()
        if len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window_seconds - now))
        hits.append(now)
        return None
