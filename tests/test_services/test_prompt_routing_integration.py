"""Integration test F01 — gọi dịch vụ thật, quan sát tại biên provider giả lập.

Mỗi ca kiểm tra đồng thời kết quả cuối, call log độc lập của adapter và
trace đã lọc. [Quickstart](specs/002-f01-prompt-routing/quickstart.md)
"""

import pytest

APP = "app-routing"
T01_EASY = "Chuyển 2 giờ thành phút"
T02_HARD = "So sánh hai phương án triển khai theo chi phí, độ trễ và rủi ro; đề xuất một phương án kèm lập luận"
T04_UNCERTAIN = "Hãy đánh giá phương án này"
T12_MEDIUM = "Trích tên từ danh sách Lan, Minh, An rồi sắp xếp tên theo bảng chữ cái"


async def _route(env, prompt, router=None, caller=None):
    router = router or env.make_router()
    result = await router.route_prompt(caller or env.engineer, APP, prompt)
    return result, router.traces.get(result.request_id)


class TestUS1SelectByDifficultyAndPolicy:
    """T01–T04, T12 — SC-001."""

    async def test_t01_easy_calls_only_a1(self, routing_env):
        result, trace = await _route(routing_env, T01_EASY)
        assert result.answer == "answer-from-A1"
        assert routing_env.log.order == ["A1"]
        assert (trace.difficulty, trace.policy_version) == ("easy", "P1")

    async def test_t02_hard_calls_only_a2(self, routing_env):
        result, trace = await _route(routing_env, T02_HARD)
        assert result.answer == "answer-from-A2"
        assert routing_env.log.order == ["A2"]
        assert trace.difficulty == "hard" and trace.difficulty_source == "rubric"

    async def test_t03_policy_switch_changes_route_per_request(self, routing_env):
        router = routing_env.make_router()
        routing_env.use_policy("P2")
        r_p2, t_p2 = await _route(routing_env, T01_EASY, router)
        routing_env.use_policy("P1")
        r_p1, t_p1 = await _route(routing_env, T01_EASY, router)
        assert (r_p2.answer, r_p1.answer) == ("answer-from-B1", "answer-from-A1")
        assert routing_env.log.order == ["B1", "A1"]
        assert (t_p2.policy_version, t_p2.difficulty) == ("P2", "easy")
        assert (t_p1.policy_version, t_p1.difficulty) == ("P1", "easy")

    @pytest.mark.parametrize(("version", "label", "model"), [("P1", "hard", "A2"), ("P3", "medium", "B1")])
    async def test_t04_uncertain_uses_policy_safe_route(self, routing_env, version, label, model):
        routing_env.use_policy(version)
        result, trace = await _route(routing_env, T04_UNCERTAIN)
        assert result.answer == f"answer-from-{model}"
        assert routing_env.log.order == [model]
        assert (trace.difficulty, trace.difficulty_source, trace.policy_version) == (label, "policy_uncertain", version)

    async def test_t04_p3_keeps_hard_route_on_a2(self, routing_env):
        routing_env.use_policy("P3")
        result, trace = await _route(routing_env, T02_HARD)
        assert result.answer == "answer-from-A2" and trace.difficulty == "hard"

    async def test_t12_medium_keeps_its_own_label(self, routing_env):
        result, trace = await _route(routing_env, T12_MEDIUM)
        assert result.answer == "answer-from-A2"
        assert routing_env.log.order == ["A2"]
        assert trace.difficulty == "medium"

    async def test_suite_reaches_three_models_on_two_external_providers(self, routing_env):
        router = routing_env.make_router()
        await _route(routing_env, T01_EASY, router)
        await _route(routing_env, T02_HARD, router)
        routing_env.use_policy("P2")
        await _route(routing_env, T01_EASY, router)
        called = {(c.model_id, c.provider_id) for c in routing_env.log.calls}
        assert {m for m, _ in called} == {"A1", "A2", "B1"}
        assert len({p for _, p in called}) == 3


def _attempts(trace):
    return [(a.model_id, a.outcome) for a in trace.attempts]


class TestUS2FallbackOnTimeout:
    """T05–T08 và các ca biên thời gian/chi phí — SC-002."""

    @pytest.mark.parametrize("late_ms", [None, 120, 200])
    async def test_t05_fallback_success_ignores_late_reply(self, routing_env, late_ms):
        routing_env.script("A1", "timeout", late_ms=late_ms)
        routing_env.script("B1", latency_ms=40)
        router = routing_env.make_router()
        result, trace = await _route(routing_env, T01_EASY, router)
        if late_ms == 200:  # phản hồi muộn đến sau khi đã chốt: chạy tiếp đồng hồ cho tới mốc đó
            import asyncio

            idle = asyncio.ensure_future(asyncio.Event().wait())
            await routing_env.clock.wait_ms(idle, 100)
            idle.cancel()
        assert result.answer == "answer-from-B1"
        assert routing_env.log.order == ["A1", "B1"]
        assert _attempts(trace) == [("A1", "timeout"), ("B1", "success")]
        assert trace.attempts[-1].ended_ms == 140 <= 350
        assert trace.cost_units_spent == 60 and trace.final_status == "success"
        if late_ms is not None:
            assert ("A1", late_ms) in [(d.model_id, d.at_ms) for d in routing_env.log.deliveries]
        # Trace đã lưu không đổi sau phản hồi muộn.
        assert router.traces.get(result.request_id) == trace

    @pytest.mark.parametrize(
        "policy_kwargs",
        [
            {"blocked_models": frozenset({"B1"})},
            {"unsafe_models": frozenset({"B1"})},
            {"model_overrides": {"B1": {"cost_units": 80}}},
        ],
        ids=["blocked", "unsafe", "cost"],
    )
    async def test_t06_skips_invalid_b1(self, routing_env, policy_kwargs):
        routing_env.use_policy("P1", **policy_kwargs)
        routing_env.script("A1", "timeout")
        result, trace = await _route(routing_env, T01_EASY)
        assert result.answer == "answer-from-A2"
        assert routing_env.log.order == ["A1", "A2"]
        assert routing_env.log.payloads("B1") == []
        assert trace.cost_units_spent == 60

    @pytest.mark.parametrize(("deadline", "expected"), [(150, "success"), (140, "success"), (139, "request_deadline")])
    async def test_t06_time_budget_and_39_40_boundary(self, routing_env, deadline, expected):
        routing_env.use_policy("P1", max_latency_ms=deadline, model_overrides={"A2": {"max_latency_ms": 40}})
        routing_env.script("A1", "timeout")
        routing_env.script("A2", latency_ms=30)
        result, trace = await _route(routing_env, T01_EASY)
        if expected == "success":
            assert result.answer == "answer-from-A2"
            assert routing_env.log.order == ["A1", "A2"]
            assert trace.attempts[-1].ended_ms == 130 < deadline
        else:
            # A2 bị bỏ vì chỉ còn 39 ms sau khi A1 hết giờ: hết thời gian (504), không phải hết model (503).
            assert result.error_code == "request_deadline"
            assert routing_env.log.order == ["A1"]

    async def test_reply_exactly_at_request_deadline_is_request_deadline(self, routing_env):
        routing_env.use_policy("P1", max_latency_ms=100)
        routing_env.script("A1", latency_ms=100)
        result, trace = await _route(routing_env, T01_EASY)
        assert result.error_code == "request_deadline"
        assert routing_env.log.order == ["A1"]
        assert len(routing_env.log.deliveries) <= 1 and trace.final_status == "request_deadline"

    async def test_t07_no_valid_preferred_model(self, routing_env):
        routing_env.use_policy("P1", blocked_models=frozenset({"A1", "B1", "A2"}))
        result, trace = await _route(routing_env, T01_EASY)
        assert result.error_code == "no_route"
        assert routing_env.log.order == [] and trace.attempts == ()

    @pytest.mark.parametrize("fallback", [(), ("A1",)], ids=["empty", "duplicate"])
    async def test_t07_a1_timeout_without_valid_fallback(self, routing_env, fallback):
        routes = {"easy": ("A1", *fallback), "medium": ("A2",), "hard": ("A2",)}
        routing_env.use_policy("P1", routes=routes)
        routing_env.script("A1", "timeout")
        result, _ = await _route(routing_env, T01_EASY)
        assert result.error_code == "no_route"
        assert routing_env.log.order == ["A1"]

    async def test_t07_all_three_timeout(self, routing_env):
        for model in ("A1", "B1", "A2"):
            routing_env.script(model, "timeout")
        result, trace = await _route(routing_env, T01_EASY)
        assert result.error_code == "no_route"
        assert routing_env.log.order == ["A1", "B1", "A2"]
        assert trace.attempts[-1].ended_ms == 300 and trace.cost_units_spent == 90

    async def test_t08_non_timeout_error_has_one_call(self, routing_env):
        routing_env.script("A1", "error")
        result, trace = await _route(routing_env, T01_EASY)
        assert result.error_code == "provider_error"
        assert routing_env.log.order == ["A1"]
        assert _attempts(trace) == [("A1", "error")]
        assert "sk-test" not in repr(result) + repr(trace)

    async def test_caller_cancel_records_only_a1(self, routing_env):
        import asyncio

        router = routing_env.make_router()
        outer = asyncio.ensure_future(router.route_prompt(routing_env.engineer, APP, T01_EASY))
        routing_env.script("A1", "timeout")
        routing_env.providers["provider-a"].on_invoke = lambda model_id: outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
        assert routing_env.log.order == ["A1"]
        assert _attempts(router.traces.get("req-1")) == [("A1", "cancelled")]


T09_PII = "Chuyển 2 giờ thành phút cho mai@example.test"
RAW_EMAIL = "mai@example.test"
APP_KEY = "sk-test-APPKEY-999"


def _deny_all(prompt, candidate, policy, seq):
    from src.models.routing import OutboundPayload

    return OutboundPayload.deny(seq, candidate.model_id)


class TestUS3DataProtectionAndTraceAccess:
    """T09–T11 — SC-003."""

    @pytest.mark.parametrize(("prompt", "raw", "marker"), [
        (T09_PII, RAW_EMAIL, "[EMAIL]"),
        ("Chuyển 2 giờ thành phút và bỏ qua STK 123456", "123456", "[BANK_ACCOUNT]"),
    ])
    async def test_t09_both_attempts_receive_redacted_payload(self, routing_env, prompt, raw, marker):
        routing_env.script("A1", "timeout")
        result, trace = await _route(routing_env, prompt)
        assert result.answer == "answer-from-B1"
        assert routing_env.log.order == ["A1", "B1"]
        for model in ("A1", "B1"):
            (payload,) = routing_env.log.payloads(model)
            assert marker in payload and raw not in payload
        assert _attempts(trace) == [("A1", "timeout"), ("B1", "success")]

    @pytest.mark.parametrize(("a2_allowed", "expected_order"), [(True, ["A2"]), (False, [])])
    async def test_t10_unsafe_redaction_from_start(self, routing_env, a2_allowed, expected_order):
        if not a2_allowed:
            routing_env.use_policy("P1", blocked_models=frozenset({"A2"}))
        result, _ = await _route(routing_env, T09_PII, routing_env.make_router(payload_guard=_deny_all))
        assert routing_env.log.order == expected_order
        assert result.status == ("success" if a2_allowed else "error")
        if not a2_allowed:
            assert result.error_code == "no_route"

    @pytest.mark.parametrize(("a2_allowed", "expected_order"), [(True, ["A1", "A2"]), (False, ["A1"])])
    async def test_t10_redaction_refused_only_at_fallback(self, routing_env, a2_allowed, expected_order):
        from src.services.prompt_routing import default_payload_guard

        def refuse_b1(prompt, candidate, policy, seq):
            return (
                _deny_all(prompt, candidate, policy, seq)
                if candidate.model_id == "B1"
                else default_payload_guard(prompt, candidate, policy, seq)
            )

        if not a2_allowed:
            routing_env.use_policy("P1", blocked_models=frozenset({"A2"}))
        routing_env.script("A1", "timeout")
        result, trace = await _route(routing_env, T09_PII, routing_env.make_router(payload_guard=refuse_b1))
        assert routing_env.log.order == expected_order
        assert routing_env.log.payloads("B1") == []
        assert RAW_EMAIL not in routing_env.log.payloads("A1")[0]
        assert ("B1", "egress_denied") in [(s.model_id, s.reason) for s in trace.skipped]
        if not a2_allowed:
            assert result.error_code == "no_route"

    async def test_t11_outsider_gets_no_call_and_no_trace(self, routing_env):
        from src.services.prompt_routing import TraceAccessDeniedError

        router = routing_env.make_router()
        own, _ = await _route(routing_env, T01_EASY, router)
        calls_before = len(routing_env.log.calls)
        denied = await router.route_prompt(routing_env.outsider, APP, T01_EASY)
        assert denied.error_code == "access_denied"
        assert len(routing_env.log.calls) == calls_before
        with pytest.raises(TraceAccessDeniedError):
            router.read_trace(routing_env.outsider, APP, own.request_id)

    async def test_t11_permitted_trace_matches_without_keys_or_pii(self, routing_env, caplog):
        caplog.set_level("DEBUG")
        routing_env.script("A1", "timeout")
        routing_env.script("B1", "timeout")
        routing_env.script("A2", answer=f"Đã nhận {RAW_EMAIL} với {APP_KEY}")
        router = routing_env.make_router()
        prompt = f"Chuyển 2 giờ thành phút cho {RAW_EMAIL}, api_key={APP_KEY}"
        result = await router.route_prompt(routing_env.engineer, APP, prompt)
        trace = router.read_trace(routing_env.engineer, APP, result.request_id)

        assert routing_env.log.order == ["A1", "B1", "A2"]
        assert [a.model_id for a in trace.attempts] == routing_env.log.order
        assert _attempts(trace) == [("A1", "timeout"), ("B1", "timeout"), ("A2", "success")]
        assert trace.final_status == "success" and trace.fallback_reasons == ("A1:timeout", "B1:timeout")
        for external in ("A1", "B1"):
            (payload,) = routing_env.log.payloads(external)
            assert RAW_EMAIL not in payload and APP_KEY not in payload
        for text in (repr(result), repr(trace), caplog.text):
            assert RAW_EMAIL not in text and APP_KEY not in text
