"""F01-07 — chỉ fallback với loại lỗi policy cho phép, trong ngân sách, egress và che PII."""

import pytest

from src.models.routing import FALLBACK_ERRORS
from src.services.prompt_routing import ProviderCircuitBreaker
from tests.conftest import F01_APP

EASY = "Chuyển 2 giờ thành phút"
PII = EASY + " cho mai@example.test"


async def _route(env, prompt=EASY, router=None, **kwargs):
    router = router or env.make_router()
    result = await router.route_prompt(env.engineer, F01_APP, prompt, **kwargs)
    return result, router.traces.get(result.request_id)


def _fail(env, model_id, failure, latency_ms=10):
    env.script(model_id, "call_error", failure=failure, latency_ms=latency_ms)


@pytest.mark.parametrize("failure", FALLBACK_ERRORS)
async def test_default_policy_falls_back_on_each_retryable_kind(routing_env, failure):
    _fail(routing_env, "A1", failure)
    result, trace = await _route(routing_env)
    assert result.answer == "answer-from-B1"
    assert routing_env.log.order == ["A1", "B1"]
    assert [a.failure for a in trace.attempts] == [failure, None]
    assert trace.attempts[0].outcome == ("timeout" if failure == "timeout" else "error")
    assert trace.fallback_used and trace.fallback_reasons == (f"A1:{failure}",)
    assert trace.cost_units_spent == 60


@pytest.mark.parametrize("failure", ["bad_request", "content", "unknown"])
async def test_bad_request_content_and_unknown_errors_never_fall_back(routing_env, failure):
    _fail(routing_env, "A1", failure)
    result, trace = await _route(routing_env)
    assert result.error_code == "provider_error"
    assert routing_env.log.order == ["A1"]
    assert not trace.fallback_used and trace.attempts[0].failure == failure


@pytest.mark.parametrize(("failure", "terminal"), [
    ("rate_limited", "provider_error"), ("server_error", "provider_error"),
    ("connection", "provider_error"), ("timeout", "request_deadline"), ("auth", "provider_error"),
])
async def test_kind_removed_from_policy_ends_the_request(routing_env, failure, terminal):
    routing_env.use_policy("P1", fallback_on=frozenset(FALLBACK_ERRORS) - {failure})
    _fail(routing_env, "A1", failure)
    result, trace = await _route(routing_env)
    assert result.error_code == terminal and trace.final_status == terminal
    assert routing_env.log.order == ["A1"]


async def test_router_timeout_also_follows_the_policy(routing_env):
    routing_env.use_policy("P1", fallback_on=frozenset({"rate_limited"}))
    routing_env.script("A1", "timeout")
    result, trace = await _route(routing_env)
    assert result.error_code == "request_deadline" and routing_env.log.order == ["A1"]
    assert trace.attempts[0].failure == "timeout"


async def test_policy_can_allow_only_auth_fallback(routing_env):
    routing_env.use_policy("P1", fallback_on=frozenset({"auth"}))
    _fail(routing_env, "A1", "auth")
    result, trace = await _route(routing_env)
    assert result.answer == "answer-from-B1"
    assert trace.fallback_reasons == ("A1:auth",)
    assert routing_env.log.order == ["A1", "B1"]


async def test_exhausted_chain_returns_no_route_after_each_model_once(routing_env):
    for model_id, failure in (("A1", "rate_limited"), ("B1", "server_error"), ("A2", "connection")):
        _fail(routing_env, model_id, failure)
    result, trace = await _route(routing_env)
    assert result.error_code == "no_route"
    assert routing_env.log.order == ["A1", "B1", "A2"]
    assert trace.fallback_reasons == ("A1:rate_limited", "B1:server_error")


async def test_every_external_attempt_receives_redacted_payload(routing_env):
    _fail(routing_env, "A1", "server_error")
    result, trace = await _route(routing_env, PII)
    assert result.status == "success" and trace.pii_masked_count == 1
    for model_id in ("A1", "B1"):
        (payload,) = routing_env.log.payloads(model_id)
        assert "[EMAIL]" in payload and "mai@example.test" not in payload


async def test_guard_failure_after_error_allows_only_internal_model(routing_env):
    _fail(routing_env, "A1", "connection")
    default_guard = routing_env.make_router()._payload_guard

    def deny_second_model(prompt, candidate, policy, attempt_seq):
        if candidate.model_id == "B1":
            raise RuntimeError("synthetic guard failure")
        return default_guard(prompt, candidate, policy, attempt_seq)

    router = routing_env.make_router(payload_guard=deny_second_model)
    result, trace = await _route(routing_env, PII, router)
    assert result.answer == "answer-from-A2"
    assert routing_env.log.order == ["A1", "A2"]
    assert [(s.model_id, s.reason) for s in trace.skipped] == [("B1", "egress_denied")]


async def test_fallback_after_error_still_respects_cost_budget(routing_env):
    routing_env.use_policy("P1", model_overrides={"B1": {"cost_units": 80}})
    _fail(routing_env, "A1", "rate_limited")
    result, trace = await _route(routing_env)
    assert result.answer == "answer-from-A2"
    assert [(s.model_id, s.reason) for s in trace.skipped] == [("B1", "insufficient_cost")]


async def test_late_retryable_error_leaves_no_time_for_fallback(routing_env):
    routing_env.use_policy("P1", max_latency_ms=110)
    _fail(routing_env, "A1", "server_error", latency_ms=95)
    result, trace = await _route(routing_env)
    # Còn 15 ms, không đủ cho lượt dự phòng cần 100 ms: hết thời gian (504), không phải hết model (503).
    assert result.error_code == "request_deadline"
    assert routing_env.log.order == ["A1"]
    assert [s.reason for s in trace.skipped] == ["insufficient_time", "insufficient_time"]


async def test_timeouts_that_leave_no_time_for_the_next_model_end_as_gateway_timeout(routing_env):
    # Hai lượt hết giờ liên tiếp ăn hết ngân sách thời gian, model thứ ba không đủ chỗ để bắt đầu.
    routing_env.use_policy("P1", max_latency_ms=250)
    _fail(routing_env, "A1", "timeout", latency_ms=100)
    _fail(routing_env, "B1", "timeout", latency_ms=100)
    result, trace = await _route(routing_env)
    assert result.error_code == "request_deadline" and trace.final_status == "request_deadline"
    assert routing_env.log.order == ["A1", "B1"]
    assert [s.reason for s in trace.skipped] == ["insufficient_time"]


async def test_skip_for_time_before_any_call_is_still_no_route(routing_env):
    # Không model nào được gọi: vẫn là không còn ứng viên hợp lệ.
    routing_env.use_policy("P1", max_latency_ms=50)
    result, trace = await _route(routing_env)
    assert result.error_code == "no_route" and routing_env.log.order == []


async def test_deadline_wins_over_a_retryable_error_at_the_same_instant(routing_env):
    routing_env.use_policy("P1", max_latency_ms=100)
    _fail(routing_env, "A1", "server_error", latency_ms=10)
    routing_env.providers["provider-a"].on_invoke = lambda _model: None
    router = routing_env.make_router()
    original = router._dispatch

    async def slow_close(*args):
        outcome = await original(*args)
        routing_env.clock.advance(100)
        return outcome

    router._dispatch = slow_close
    result, _ = await _route(routing_env, router=router)
    assert result.error_code == "request_deadline" and routing_env.log.order == ["A1"]


@pytest.mark.parametrize(("failure", "terminal"), [
    ("server_error", "provider_error"), ("timeout", "request_deadline"), ("auth", "provider_error"),
])
async def test_explicit_model_never_switches_and_reports_the_attempt_failure(routing_env, failure, terminal):
    _fail(routing_env, "A1", failure)
    result, _ = await _route(routing_env, model_id="A1")
    assert result.error_code == terminal and routing_env.log.order == ["A1"]


async def test_classified_error_log_carries_no_provider_detail(routing_env, caplog):
    caplog.set_level("INFO")
    _fail(routing_env, "A1", "auth")
    await _route(routing_env)
    assert "kind=auth" in caplog.text and "SECRET" not in caplog.text


async def test_simulated_timeout_skips_dispatch_and_does_not_reserve_cost(routing_env):
    breaker = ProviderCircuitBreaker(routing_env.clock.now_ms, failures=1)
    router = routing_env.make_router(circuit_breaker=breaker)
    result, trace = await _route(routing_env, router=router, simulated_timeout_ms=0)
    assert breaker.acquire("provider-a") is not None
    assert result.answer == "answer-from-B1" and routing_env.log.order == ["B1"]
    simulated, actual = trace.attempts
    assert (simulated.error_code, simulated.cost_units) == ("SIMULATED_TIMEOUT", 0)
    assert simulated.usage.total_tokens == 0
    assert trace.cost_units_spent == actual.cost_units


@pytest.mark.parametrize("code", ["output_token_limit", "empty_completion"])
async def test_empty_answer_falls_back_to_the_next_model(routing_env, code):
    """Hồi quy 10/12: Haiku hết token khi chưa có nội dung thì request lỗi ngay dù còn model khác."""
    routing_env.script("A1", "output_error", failure=code)
    result, trace = await _route(routing_env)
    assert result.answer == "answer-from-B1"
    assert routing_env.log.order == ["A1", "B1"]
    assert [a.output_error for a in trace.attempts] == [code, None]
    assert [a.error_code for a in trace.attempts] == [code.upper(), None]


async def test_every_model_answering_empty_reports_the_empty_answer_code(routing_env):
    for model_id in ("A1", "B1", "A2"):
        routing_env.script(model_id, "output_error", failure="output_token_limit")
    result, trace = await _route(routing_env)
    assert result.error_code == "output_token_limit"
    assert routing_env.log.order == ["A1", "B1", "A2"]
    assert len(trace.attempts) == 3


async def test_empty_answer_then_non_retryable_error_ends_with_that_error(routing_env):
    routing_env.script("A1", "output_error", failure="empty_completion")
    _fail(routing_env, "B1", "bad_request")
    result, _ = await _route(routing_env)
    assert result.error_code == "provider_error"
    assert routing_env.log.order == ["A1", "B1"]


async def test_explicit_model_with_empty_answer_reports_the_empty_answer_code(routing_env):
    routing_env.script("A1", "output_error", failure="output_token_limit")
    result, _ = await _route(routing_env, model_id="A1")
    assert result.error_code == "output_token_limit" and routing_env.log.order == ["A1"]
