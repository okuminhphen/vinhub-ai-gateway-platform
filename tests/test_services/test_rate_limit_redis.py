"""Bộ đếm rate limit dùng Redis, bộ đếm dự phòng và cách chọn theo REDIS_URL."""

import asyncio
import logging
import os
import uuid

import pytest
import pytest_asyncio
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from src.services.rate_limit import (
    REDIS_RETRY_SECONDS,
    RedisSlidingWindowRateLimiter,
    SlidingWindowRateLimiter,
    create_rate_limiter,
)

REDIS_URL = os.environ.get("P135_TEST_REDIS_URL")
# Không có dịch vụ nào nghe ở cổng 1: lỗi kết nối thật mà không ra ngoài máy.
UNREACHABLE = "redis://user:synthetic-redis-password@127.0.0.1:1/0"
requires_redis = pytest.mark.skipif(not REDIS_URL, reason="P135_TEST_REDIS_URL is not set")


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class ScriptedClient:
    """Client giả: mỗi lượt trả giá trị hoặc ném lỗi theo kịch bản."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.closed = False

    def register_script(self, _source):
        async def run(*, keys, args):
            self.calls.append((keys, args))
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return run

    async def aclose(self):
        self.closed = True


# ── chọn bộ đếm ──


@pytest.mark.parametrize(("limit", "url", "expected"), [
    (60, None, SlidingWindowRateLimiter),
    (60, "  ", SlidingWindowRateLimiter),
    (0, "redis://127.0.0.1:6379/0", SlidingWindowRateLimiter),
    (60, "redis://127.0.0.1:6379/0", RedisSlidingWindowRateLimiter),
])
async def test_backend_follows_redis_url_and_limit(limit, url, expected):
    limiter = create_rate_limiter(limit, url, environment="test")
    assert type(limiter) is expected and limiter.limit == limit
    await limiter.aclose()


async def test_invalid_redis_url_uses_memory_without_logging_it(caplog):
    limiter = create_rate_limiter(5, "http://user:synthetic-redis-password@example.test", environment="test")
    assert type(limiter) is SlidingWindowRateLimiter
    assert "REDIS_URL" in caplog.text and "synthetic-redis-password" not in caplog.text


async def test_memory_backend_supports_the_async_interface():
    limiter = create_rate_limiter(1, None, environment="test")
    assert await limiter.check("app-a") is None
    assert await limiter.check("app-a") == 60
    await limiter.aclose()


# ── Redis lỗi ──


async def test_unreachable_redis_still_limits_in_memory_and_hides_credentials(caplog):
    limiter = create_rate_limiter(2, UNREACHABLE, environment="test")
    started = asyncio.get_running_loop().time()
    results = [await limiter.check("app-a") for _ in range(4)]
    elapsed = asyncio.get_running_loop().time() - started
    await limiter.aclose()
    assert results[:2] == [None, None] and all(wait >= 1 for wait in results[2:])
    assert elapsed < 3
    warnings = [record for record in caplog.records if "redis_unavailable" in record.getMessage()]
    assert len(warnings) == 1
    assert "synthetic-redis-password" not in caplog.text


async def test_redis_is_retried_after_the_backoff_and_recovery_is_logged(caplog):
    caplog.set_level(logging.INFO)
    clock = FakeClock()
    client = ScriptedClient(RedisConnectionError("synthetic"), TimeoutError(), 0, 1500)
    limiter = RedisSlidingWindowRateLimiter(client, 1, clock=clock)
    assert await limiter.check("app-a") is None  # lỗi: bộ đếm dự phòng nhận lượt đầu
    assert await limiter.check("app-a") == 60 and len(client.calls) == 1  # trong backoff không gọi Redis
    clock.now += REDIS_RETRY_SECONDS
    assert await limiter.check("app-a") == 55 and len(client.calls) == 2  # vẫn lỗi
    clock.now += REDIS_RETRY_SECONDS
    assert await limiter.check("app-a") is None and len(client.calls) == 3
    assert await limiter.check("app-a") == 2  # 1500 ms làm tròn lên
    assert "redis_recovered" in caplog.text
    await limiter.aclose()
    assert client.closed


async def test_zero_limit_never_calls_redis():
    client = ScriptedClient()
    limiter = RedisSlidingWindowRateLimiter(client, 0)
    assert await limiter.check("app-a") is None and client.calls == []


async def test_unexpected_programming_errors_are_not_swallowed():
    limiter = RedisSlidingWindowRateLimiter(ScriptedClient(KeyError("synthetic")), 1)
    with pytest.raises(KeyError):
        await limiter.check("app-a")


# ── Redis thật ──


@pytest_asyncio.fixture
async def redis_limiters():
    """Tạo limiter trên Redis test với tiền tố riêng, dọn khoá sau ca."""
    prefix = f"p135-test:{uuid.uuid4().hex}"
    clients = []

    def make(limit, window_seconds=60.0):
        client = Redis.from_url(REDIS_URL)
        clients.append(client)
        return RedisSlidingWindowRateLimiter(client, limit, window_seconds, prefix=prefix)

    yield make
    cleaner = Redis.from_url(REDIS_URL)
    keys = [key async for key in cleaner.scan_iter(f"{prefix}:*")]
    if keys:
        await cleaner.delete(*keys)
    await cleaner.aclose()
    for client in clients:
        await client.aclose()


@requires_redis
async def test_redis_blocks_after_limit_with_retry_after(redis_limiters):
    limiter = redis_limiters(2)
    assert await limiter.check("app-a") is None
    assert await limiter.check("app-a") is None
    assert 59 <= await limiter.check("app-a") <= 60
    assert await limiter.check("app-b") is None


@requires_redis
async def test_redis_budget_is_shared_by_separate_processes(redis_limiters):
    first, second = redis_limiters(5), redis_limiters(5)
    results = await asyncio.gather(*(limiter.check("app-a") for _ in range(10) for limiter in (first, second)))
    assert sum(result is None for result in results) == 5


@requires_redis
async def test_redis_window_slides_rejections_are_free_and_keys_expire(redis_limiters):
    limiter = redis_limiters(1, 0.5)
    assert await limiter.check("app-a") is None
    for _ in range(3):
        assert await limiter.check("app-a") == 1
    key = f"{limiter.prefix}:app-a"
    assert 0 < await limiter.client.pttl(key) <= 500
    assert await limiter.client.zcard(key) == 1
    await asyncio.sleep(0.6)
    assert await limiter.client.exists(key) == 0
    assert await limiter.check("app-a") is None


async def test_unreachable_redis_peek_and_reset_use_the_memory_counter():
    limiter = create_rate_limiter(1, UNREACHABLE, environment="test", window_seconds=900, prefix="p135:login:test")
    assert await limiter.peek("user") is None
    assert await limiter.check("user") is None
    assert await limiter.peek("user") is not None
    await limiter.reset("user")
    assert await limiter.peek("user") is None
    await limiter.aclose()


@requires_redis
async def test_redis_peek_does_not_record_and_reset_clears(redis_limiters):
    limiter = redis_limiters(2)
    assert await limiter.peek("user") is None
    assert await limiter.check("user") is None
    assert await limiter.check("user") is None
    assert await limiter.peek("user") is not None
    assert await limiter.client.zcard(f"{limiter.prefix}:user") == 2
    await limiter.reset("user")
    assert await limiter.peek("user") is None
