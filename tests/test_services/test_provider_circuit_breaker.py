from src.services.prompt_routing import ProviderCircuitBreaker
from tests.conftest import F01_APP


def test_breaker_opens_probes_once_and_recovers(routing_env):
    clock = routing_env.clock
    breaker = ProviderCircuitBreaker(clock.now_ms)
    for kind in ("server_error", "connection", "timeout", "timeout", "connection"):
        generation = breaker.acquire("provider-a")
        assert generation is not None
        breaker.finish("provider-a", generation, "error", kind)
    assert breaker.acquire("provider-a") is None
    assert breaker.acquire("provider-b") is not None

    clock.advance(29_999)
    assert breaker.acquire("provider-a") is None
    clock.advance(1)
    probe = breaker.acquire("provider-a")
    assert probe is not None
    assert breaker.acquire("provider-a") is None
    breaker.finish("provider-a", probe, "error", "connection")
    assert breaker.acquire("provider-a") is None

    clock.advance(30_000)
    probe = breaker.acquire("provider-a")
    assert probe is not None
    breaker.finish("provider-a", probe, "success", None)
    assert breaker.acquire("provider-a") is not None
    assert breaker.acquire("provider-a") is not None


def test_breaker_counts_only_consecutive_provider_failures_and_ignores_stale_results(routing_env):
    breaker = ProviderCircuitBreaker(routing_env.clock.now_ms, failures=2)
    generation = breaker.acquire("provider-a")
    breaker.finish("provider-a", generation, "error", "timeout")
    breaker.finish("provider-a", generation, "error", "bad_request")
    breaker.finish("provider-a", generation, "error", "server_error")
    assert breaker.acquire("provider-a") == generation
    breaker.finish("provider-a", generation, "error", "connection")
    assert breaker.acquire("provider-a") is None
    breaker.finish("provider-a", generation, "success", None)
    assert breaker.acquire("provider-a") is None


async def test_router_skips_open_provider_and_routes_to_an_independent_provider(routing_env):
    breaker = ProviderCircuitBreaker(routing_env.clock.now_ms, failures=1)
    routing_env.script("A1", "call_error", failure="server_error")
    router = routing_env.make_router(circuit_breaker=breaker)

    for expected in (["A1", "B1"], ["A1", "B1", "B1"]):
        result = await router.route_prompt(routing_env.engineer, F01_APP, "Chuyển 2 giờ thành phút")
        assert result.answer == "answer-from-B1"
        assert routing_env.log.order == expected

    trace = router.traces.get(result.request_id)
    assert [(item.model_id, item.reason) for item in trace.skipped] == [("A1", "provider_circuit_open")]
    assert [call.model_id for call in trace.attempts] == ["B1"]
