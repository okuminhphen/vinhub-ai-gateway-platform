"""Rate limit theo ứng dụng của Gateway API."""

from src.services.rate_limit import SlidingWindowRateLimiter


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_blocks_after_limit_with_retry_after():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(2, 60, clock)
    assert limiter.acquire("app-a") is None
    clock.now += 10
    assert limiter.acquire("app-a") is None
    clock.now += 5
    assert limiter.acquire("app-a") == 45


def test_window_slides_and_rejected_requests_do_not_count():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(1, 60, clock)
    assert limiter.acquire("app-a") is None
    assert limiter.acquire("app-a") == 60
    clock.now += 60
    assert limiter.acquire("app-a") is None


def test_each_application_has_its_own_budget():
    limiter = SlidingWindowRateLimiter(1, 60, FakeClock())
    assert limiter.acquire("app-a") is None
    assert limiter.acquire("app-b") is None
    assert limiter.acquire("app-a") is not None


def test_zero_limit_disables_rate_limiting():
    limiter = SlidingWindowRateLimiter(0, 60, FakeClock())
    assert all(limiter.acquire("app-a") is None for _ in range(1000))


def test_wait_reports_block_without_recording_and_clear_resets():
    clock = FakeClock()
    limiter = SlidingWindowRateLimiter(2, 60, clock)
    assert limiter.wait("user") is None
    limiter.acquire("user")
    assert limiter.wait("user") is None
    limiter.acquire("user")
    clock.now += 10
    assert limiter.wait("user") == 50
    assert limiter.wait("user") == 50  # wait không tự ghi nhận
    limiter.clear("user")
    assert limiter.wait("user") is None
