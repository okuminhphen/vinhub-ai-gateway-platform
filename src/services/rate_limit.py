"""Rate limit theo ứng dụng cho Gateway API (Contracts 2.1: 429 RATE_LIMIT_EXCEEDED).

Hai bộ đếm cùng một cửa sổ trượt. Có `REDIS_URL` thì mọi tiến trình dùng chung bộ
đếm trong Redis. Không có thì đếm trong bộ nhớ của từng tiến trình. Khi Redis
không trả lời, tiến trình tạm đếm trong bộ nhớ để Gateway vẫn giới hạn được và
không phụ thuộc Redis để phục vụ request.
"""

from __future__ import annotations

import logging
import math
import time
import uuid
from collections import deque
from collections.abc import Callable

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

# Redis chậm hơn mức này được coi là không dùng được cho lượt đó.
REDIS_TIMEOUT_SECONDS = 0.25
# Sau một lỗi, không gọi lại Redis trong khoảng này để request không phải chờ timeout liên tiếp.
REDIS_RETRY_SECONDS = 5.0
REDIS_KEY_PREFIX = "p135:gateway-rate"

# Chạy nguyên khối trên Redis và dùng đồng hồ của Redis, nên các tiến trình không cần đồng bộ giờ.
# Trả 0 khi ghi nhận request, hoặc số mili-giây còn phải chờ khi đã đủ giới hạn.
_SLIDING_WINDOW = """
local time = redis.call('TIME')
local now = time[1] * 1000 + math.floor(time[2] / 1000)
local window = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return tonumber(oldest[2]) + window - now
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return 0
"""


class SlidingWindowRateLimiter:
    """Bộ đếm trong bộ nhớ của một tiến trình."""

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

    async def check(self, key: str) -> int | None:
        return self.acquire(key)

    async def aclose(self) -> None:
        return None


class RedisSlidingWindowRateLimiter:
    """Bộ đếm dùng chung trong Redis, có bộ đếm bộ nhớ dự phòng khi Redis lỗi."""

    def __init__(
        self, client: Redis, limit: int, window_seconds: float = 60.0, *,
        prefix: str = REDIS_KEY_PREFIX, clock: Callable[[], float] = time.monotonic,
    ):
        self.client = client
        self.limit = limit
        self.window_seconds = window_seconds
        self.prefix = prefix
        self._clock = clock
        self._script = client.register_script(_SLIDING_WINDOW)
        self._fallback = SlidingWindowRateLimiter(limit, window_seconds, clock)
        self._retry_at: float | None = None

    async def check(self, key: str) -> int | None:
        """Như SlidingWindowRateLimiter.acquire, đếm trên Redis khi Redis trả lời."""
        if self.limit <= 0:
            return None
        if self._retry_at is not None and self._clock() < self._retry_at:
            return self._fallback.acquire(key)
        try:
            wait_ms = await self._script(
                keys=[f"{self.prefix}:{key}"],
                args=[int(self.window_seconds * 1000), self.limit, uuid.uuid4().hex],
            )
        except (RedisError, OSError) as error:
            if self._retry_at is None:
                # Chỉ ghi loại lỗi: thông điệp của client có thể chứa địa chỉ hoặc thông tin đăng nhập.
                logger.warning("rate_limit redis_unavailable type=%s; dùng bộ đếm trong bộ nhớ", type(error).__name__)
            self._retry_at = self._clock() + REDIS_RETRY_SECONDS
            return self._fallback.acquire(key)
        if self._retry_at is not None:
            logger.info("rate_limit redis_recovered")
            self._retry_at = None
        return None if wait_ms <= 0 else max(1, math.ceil(wait_ms / 1000))

    async def aclose(self) -> None:
        await self.client.aclose()


RateLimiter = SlidingWindowRateLimiter | RedisSlidingWindowRateLimiter


def create_rate_limiter(limit: int, redis_url: str | None, *, environment: str) -> RateLimiter:
    """Chọn bộ đếm theo cấu hình. Không mở kết nối ở bước này."""
    url = (redis_url or "").strip()
    if limit <= 0 or not url:
        return SlidingWindowRateLimiter(limit)
    try:
        client = Redis.from_url(
            url, socket_timeout=REDIS_TIMEOUT_SECONDS, socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
            retry=Retry(NoBackoff(), 0),
        )
    except ValueError:
        logger.error("rate_limit REDIS_URL không hợp lệ; dùng bộ đếm trong bộ nhớ")
        return SlidingWindowRateLimiter(limit)
    # Tách khoá theo môi trường để hai môi trường dùng chung một Redis không cộng dồn.
    return RedisSlidingWindowRateLimiter(client, limit, prefix=f"{REDIS_KEY_PREFIX}:{environment}")
