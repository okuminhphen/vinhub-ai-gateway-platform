"""Unit test dịch vụ F01 — biên dịch vụ, phân loại, điều kiện policy, ngân sách và PII."""

import asyncio

import pytest

from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot
from src.services.prompt_routing import (
    MonotonicClock,
    PromptRouter,
    RoutingConfigError,
    validate_policy_adapters,
)


class _NeverCalledProvider:
    def __init__(self):
        self.calls = 0

    async def invoke(self, model_id, payload):
        self.calls += 1
        return "unexpected"


def _simple_policy(app_id="app-1"):
    models = (ModelCandidate("A1", "provider-a", True, 100, 30),)
    return PolicySnapshot(
        version="P1",
        app_id=app_id,
        models=models,
        routes={"easy": ("A1",), "medium": ("A1",), "hard": ("A1",)},
        uncertain_difficulty="hard",
        max_latency_ms=350,
        max_cost_units=100,
    )


class TestServiceBoundary:
    def test_policy_referencing_model_without_adapter_is_rejected(self):
        with pytest.raises(RoutingConfigError, match="A1"):
            validate_policy_adapters(_simple_policy(), {"provider-b": _NeverCalledProvider()})

    async def test_unconfigured_adapter_gives_no_route_without_calls(self):
        other = _NeverCalledProvider()
        router = PromptRouter(providers={"provider-b": other}, policies={"app-1": _simple_policy()})
        caller = CallerContext("u1", "ai_engineer", frozenset({"app-1"}))
        result = await router.route_prompt(caller, "app-1", "Chuyển 2 giờ thành phút")
        assert result.error_code == "no_route"
        assert other.calls == 0

    async def test_missing_policy_gives_no_route(self):
        provider = _NeverCalledProvider()
        router = PromptRouter(providers={"provider-a": provider}, policies={})
        caller = CallerContext("u1", "ai_engineer", frozenset({"app-1"}))
        result = await router.route_prompt(caller, "app-1", "Chuyển 2 giờ thành phút")
        assert result.error_code == "no_route"
        assert provider.calls == 0

    async def test_monotonic_clock_reports_timeout_and_completion(self):
        clock = MonotonicClock()

        async def slow():
            await asyncio.sleep(1)

        async def fast():
            return "ok"

        slow_task = asyncio.ensure_future(slow())
        assert await clock.wait_ms(slow_task, 10) is False
        slow_task.cancel()
        fast_task = asyncio.ensure_future(fast())
        assert await clock.wait_ms(fast_task, 1000) is True
        assert clock.now_ms() > 0
