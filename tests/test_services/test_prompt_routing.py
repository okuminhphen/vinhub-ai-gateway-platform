"""Unit test dịch vụ F01 — biên dịch vụ, phân loại, điều kiện policy, ngân sách và PII."""

import asyncio
import unicodedata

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


class TestRoutingFixtures:
    """Kiểm tra đồng hồ giả lập và provider spy trước khi dùng cho nghiệm thu."""

    async def test_reply_before_timeout_is_received(self, routing_env):
        routing_env.script("B1", latency_ms=40)
        task = asyncio.ensure_future(routing_env.providers["provider-b"].invoke("B1", "x"))
        assert await routing_env.clock.wait_ms(task, 100) is True
        assert task.result() == "answer-from-B1"
        assert routing_env.clock.now_ms() == 40

    async def test_reply_at_deadline_counts_as_timeout(self, routing_env):
        routing_env.script("A1", latency_ms=100)
        task = asyncio.ensure_future(routing_env.providers["provider-a"].invoke("A1", "x"))
        assert await routing_env.clock.wait_ms(task, 100) is False
        assert routing_env.clock.now_ms() == 100
        task.cancel()

    async def test_late_reply_is_delivered_after_cancel(self, routing_env):
        routing_env.script("A1", "timeout", late_ms=120)
        routing_env.script("B1", latency_ms=40)
        a1 = asyncio.ensure_future(routing_env.providers["provider-a"].invoke("A1", "x"))
        assert await routing_env.clock.wait_ms(a1, 100) is False
        a1.cancel()
        b1 = asyncio.ensure_future(routing_env.providers["provider-b"].invoke("B1", "x"))
        assert await routing_env.clock.wait_ms(b1, 100) is True
        assert [(d.model_id, d.at_ms) for d in routing_env.log.deliveries] == [("A1", 120), ("B1", 140)]
        assert routing_env.log.order == ["A1", "B1"]

    def test_policies_follow_spec_fixture(self, routing_env):
        from tests.conftest import make_f01_policy

        p1, p2, p3 = make_f01_policy("P1"), make_f01_policy("P2"), make_f01_policy("P3")
        assert p1.route_for("easy") == ("A1", "B1", "A2") and p1.uncertain_difficulty == "hard"
        assert p2.route_for("easy") == ("B1", "A1", "A2") and p2.route_for("hard") == p1.route_for("hard")
        assert p3.uncertain_difficulty == "medium" and p3.route_for("medium") == ("B1", "A2", "A1")
        assert make_f01_policy(model_overrides={"B1": {"cost_units": 80}}).model("B1").cost_units == 80


class TestClassifier:
    """Rubric ba mức và nhãn an toàn (FR-002)."""

    @pytest.mark.parametrize(
        ("prompt", "expected"),
        [
            ("Chuyển 2 giờ thành phút", "easy"),
            ("Convert 3 km to meters", "easy"),
            ("Trích tên từ danh sách Lan, Minh, An rồi sắp xếp tên theo bảng chữ cái", "medium"),
            ("Extract the emails then sort them: a@x.test, b@x.test", "medium"),
            (
                "So sánh hai phương án triển khai theo chi phí, độ trễ và rủi ro; đề xuất một phương án kèm lập luận",
                "hard",
            ),
            ("Compare Postgres and MongoDB, then recommend one with trade-off notes", "hard"),
        ],
    )
    def test_rubric_labels(self, prompt, expected):
        from src.services.prompt_routing import classify_prompt

        assert classify_prompt(prompt).difficulty == expected

    @pytest.mark.parametrize(
        "prompt",
        ["Hãy đánh giá phương án này", "Sửa cái đó giúp tôi", "xin chào", "Phân tích doanh thu"],
    )
    def test_missing_context_or_weak_signal_is_uncertain(self, prompt):
        from src.services.prompt_routing import classify_prompt

        assert classify_prompt(prompt).difficulty is None

    def test_classification_is_deterministic_and_normalized(self):
        from src.services.prompt_routing import classify_prompt

        nfd = unicodedata.normalize("NFD", "Chuyển 2 giờ thành phút")
        assert classify_prompt(nfd) == classify_prompt("Chuyển 2 giờ thành phút")
        assert classify_prompt("  CHUYỂN 2 GIỜ THÀNH PHÚT ").difficulty == "easy"

    @pytest.mark.parametrize(("version", "expected"), [("P1", "hard"), ("P3", "medium")])
    def test_uncertain_uses_policy_safe_label(self, version, expected):
        from src.services.prompt_routing import classify_prompt, resolve_difficulty
        from tests.conftest import make_f01_policy

        policy = make_f01_policy(version)
        assert resolve_difficulty(classify_prompt("Hãy đánh giá phương án này"), policy) == expected
        assert resolve_difficulty(classify_prompt("Chuyển 2 giờ thành phút"), policy) == "easy"
