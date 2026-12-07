import os
from uuid import uuid4

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from redis.asyncio import Redis

from src.models.f02 import ChatMessage
from src.models.observability import RoutingMetadata
from src.models.policy import ResponseCachePolicy
from src.services.active_gateway import ActiveRoutingSettings
from src.services.response_cache import (
    MAX_ENTRIES_PER_APP,
    MAX_ENTRY_BYTES,
    CachedResponse,
    MemoryCacheStore,
    RedisCacheStore,
    ResponseCache,
)


def test_cache_policy_defaults_off_and_limits_ttl():
    assert ResponseCachePolicy().enabled is False
    assert ResponseCachePolicy().ttl_seconds == 300
    for ttl in (0, 86401):
        with pytest.raises(ValueError):
            ResponseCachePolicy(ttl_seconds=ttl)
    with pytest.raises(ValueError):
        ResponseCachePolicy(enabled=True)
    assert ResponseCachePolicy(enabled=True, data_classification="synthetic").enabled


def test_fingerprint_includes_cache_runtime_when_configured():
    config = ActiveRoutingSettings(
        response_cache_key=Fernet.generate_key().decode(),
        response_cache_redis_url="redis://127.0.0.1:6379/15",
    )
    options = {"classifier_available": False, "environment": "test"}
    assert config.fingerprint(**options) != ActiveRoutingSettings().fingerprint(**options)
    assert config.fingerprint(**options) != config.model_copy(update={"response_cache_timeout_ms": 75}).fingerprint(
        **options
    )


def entry():
    return CachedResponse(
        answer="A synthetic answer",
        source_request_id="req_source",
        routing=RoutingMetadata(selected_model="model_test", actual_model="model_test", policy_version="policy_v1"),
    )


def test_key_is_opaque_and_exact_for_every_dimension():
    server_key = Fernet.generate_key().decode()
    cache = ResponseCache(MemoryCacheStore(), server_key)
    messages = [
        ChatMessage(role="system", content="System context"),
        ChatMessage(role="user", content="Synthetic prompt"),
    ]
    arguments = ["app_a", "policy_v1", "activation_a", "fingerprint_a", "auto", None, messages]
    key = cache.key(*arguments)
    assert len(key) == 64
    assert key == ResponseCache(MemoryCacheStore(), server_key).key(*arguments)
    alternatives = list(enumerate(
        ["app_b", "policy_v2", "activation_b", "fingerprint_b", "model_test", 0.0, messages[::-1]]
    ))
    alternatives.extend([
        (6, [messages[0].model_copy(update={"role": "assistant"}), messages[1]]),
        (6, [messages[0], messages[1].model_copy(update={"content": "Synthetic prompt "})]),
    ])
    for index, value in alternatives:
        changed = [*arguments]
        changed[index] = value
        assert cache.key(*changed) != key


@pytest.mark.asyncio
async def test_cache_encrypts_and_rejects_expired_corrupt_or_cross_key_values():
    now = [10.0]
    store = MemoryCacheStore(clock=lambda: now[0])
    cache = ResponseCache(store, Fernet.generate_key().decode())
    result = entry()
    key = "a" * 64
    other_key = "b" * 64
    lookup = await cache.lookup("app_a", key, 5)
    assert await cache.write("app_a", lookup, result, 5)
    _, encrypted = await store.read("app_a", key)
    assert result.answer.encode() not in encrypted
    assert result.source_request_id.encode() not in encrypted
    assert (await cache.lookup("app_a", key, 5)).response == result
    assert (await cache.lookup("app_b", key, 5)).response is None
    await store.write("app_a", other_key, lookup.generation, encrypted, 5)
    assert (await cache.lookup("app_a", other_key, 5)).response is None
    assert (await store.read("app_a", other_key))[1] is None
    now[0] = 15.0
    assert (await cache.lookup("app_a", key, 5)).response is None


@pytest.mark.asyncio
async def test_cache_limits_storage_and_purge_cancels_inflight_miss_write():
    store = MemoryCacheStore()
    cache = ResponseCache(store, Fernet.generate_key().decode())
    result = entry()
    stale = await cache.lookup("app", "stale", 300)
    oversized = result.model_copy(update={"answer": "a" * MAX_ENTRY_BYTES})
    assert not await cache.write("app", stale, oversized, 300)
    for index in range(MAX_ENTRIES_PER_APP + 1):
        lookup = await cache.lookup("app", str(index), 300)
        assert await cache.write("app", lookup, result, 300) == (index < MAX_ENTRIES_PER_APP)
    await cache.purge("app")
    assert (await cache.lookup("app", "0", 300)).response is None
    assert not await cache.write("app", stale, result, 300)


@pytest_asyncio.fixture
async def redis_store():
    url = os.getenv("P135_TEST_REDIS_URL")
    if not url:
        pytest.skip("Cần P135_TEST_REDIS_URL để kiểm thử Redis thật")
    client = Redis.from_url(url)
    store = RedisCacheStore(client, prefix=f"p135:test:f01:response:{uuid4().hex}")
    try:
        yield store
    finally:
        await store.purge("app_test")
        await store.close()


@pytest.mark.asyncio
async def test_redis_cache_has_native_ttl_atomic_purge_and_encrypted_storage(redis_store):
    cache = ResponseCache(redis_store, Fernet.generate_key().decode())
    result = entry()
    redis_key = redis_store._key("app_test")
    lookup = await cache.lookup("app_test", "digest", 10)
    assert await cache.write("app_test", lookup, result, 10)
    encrypted = await redis_store.client.hget(redis_key, "digest")
    assert result.answer.encode() not in encrypted
    remaining = (await redis_store.client.execute_command("HPTTL", redis_key, "FIELDS", 1, "digest"))[0]
    assert 0 < remaining <= 10_000
    assert (await cache.lookup("app_test", "digest", 10)).response == result
    assert (await redis_store.client.execute_command("HPTTL", redis_key, "FIELDS", 1, "digest"))[0] <= remaining
    await cache.purge("app_test")
    assert not await redis_store.client.exists(redis_key)
    await cache.lookup("app_test", "digest", 10)
    assert not await cache.write("app_test", lookup, result, 10)


@pytest.mark.asyncio
async def test_dynamic_jev_gateway_populates_hits_and_bypasses_pii_in_response_cache():
    """Regression test: model='auto' under Dynamic Jev (classification=None) writes/hits ResponseCache."""
    from dataclasses import replace as dc_replace
    from datetime import UTC, datetime
    from decimal import Decimal

    from eval.run_gateway_infra_benchmark import (
        BenchmarkGateway,
        CalibratedMockJevClient,
        CalibratedMockProvider,
    )
    from eval.run_jev_public_benchmark import build_benchmark_registry, resolve_model_spec
    from src.models.f02 import CallerContext
    from src.models.observability import ModelPrice
    from src.models.policy import ModelSnapshot, PolicyConstraints
    from src.models.policy import PolicySnapshot as F03PolicySnapshot
    from src.models.routing import ModelCandidate, PolicySnapshot
    from src.services.observability import InMemoryTraceStore, VersionedPricing
    from src.services.smart_routing.contracts import SmartRoutingObjective
    from src.services.smart_routing.router import SmartRouter

    cheap_id, strong_id = "model_gemini_flash_lite", "model_gpt54"
    cheap_spec = dc_replace(resolve_model_spec("gemini-3.5-flash-lite"), model_id=cheap_id)
    strong_spec = dc_replace(resolve_model_spec("gpt-5.4", reasoning_effort="low"), model_id=strong_id)
    registry = build_benchmark_registry([cheap_spec, strong_spec])
    jev = CalibratedMockJevClient(cheap_id, strong_id, latency_ms=0.0)
    provider = CalibratedMockProvider(cheap_latency_ms=0.0, strong_latency_ms=0.0)
    policy = PolicySnapshot(
        version="policy_jev_cache_v1",
        app_id="app_jev_cache",
        models=(
            ModelCandidate(cheap_id, "provider_gemini", True, 500, 1),
            ModelCandidate(strong_id, "provider_openai", True, 1800, 5),
        ),
        routes={"easy": (cheap_id, strong_id), "medium": (cheap_id, strong_id), "hard": (strong_id, cheap_id)},
        uncertain_difficulty="medium",
        max_latency_ms=5000,
        max_cost_units=10,
        allow_external_egress=True,
    )
    smart_obj = SmartRoutingObjective(strategy="balanced")
    f03_snap = F03PolicySnapshot(
        version="policy_jev_cache_v1",
        scope="application",
        application_id="app_jev_cache",
        name="Jev Cache Policy",
        rules=(),
        smart_routing=smart_obj,
        constraints=PolicyConstraints(max_latency_ms=5000),
        uncertain_difficulty="medium",
        on_exhausted="error",
        global_fallback_models=(),
        models=(
            ModelSnapshot(
                id=cheap_id,
                provider_id="provider_gemini",
                provider_kind="external",
                model_name="gemini-3.5-flash-lite",
                context_limit=1_048_576,
                price_in=Decimal("0.30"),
                price_out=Decimal("2.50"),
                price_effective_from=datetime(2026, 1, 1, tzinfo=UTC),
            ),
        ),
        response_cache=ResponseCachePolicy(enabled=True, ttl_seconds=300, data_classification="synthetic"),
        config_hash="hash_jev_cache_1",
    )
    pricing = VersionedPricing(
        [
            ModelPrice(
                model_id=cheap_id,
                input_usd_per_million=Decimal("0.30"),
                output_usd_per_million=Decimal("2.50"),
                effective_from=datetime(2026, 1, 1, tzinfo=UTC),
            )
        ]
    )

    class _Pol:
        def get(self, aid: str):
            return policy if aid == "app_jev_cache" else None

    gw = BenchmarkGateway(
        _Pol(),
        {"provider_gemini": provider, "provider_openai": provider},
        InMemoryTraceStore(),
        pricing,
        response_cache=ResponseCache(MemoryCacheStore(), Fernet.generate_key().decode()),
        smart_router=SmartRouter(registry, jev_client=jev),
        cache_policy_snapshot=f03_snap,
        smart_objective=smart_obj,
        activation_id="act_jev_1",
    )
    caller = CallerContext(application_id="app_jev_cache", key_id="key_1", role="ai_engineer", source="gateway_key")
    msg = [ChatMessage(role="user", content="Explain dynamic routing cache behavior.")]

    first = await gw.route(caller, msg, 0.0, model="auto")
    assert first["gateway_metadata"]["cache"] == "miss"
    assert jev.calls == 1 and provider.calls == 1

    second = await gw.route(caller, msg, 0.0, model="auto")
    assert second["gateway_metadata"]["cache"] == "hit"
    assert Decimal(str(first["gateway_metadata"]["estimated_cost_usd"])) > Decimal(0)
    assert Decimal(str(second["gateway_metadata"]["estimated_cost_usd"])) == Decimal(0)
    assert jev.calls == 1 and provider.calls == 1

    pii_msg = [ChatMessage(role="user", content="Send invoice to user@example.vn")]
    pii_first = await gw.route(caller, pii_msg, 0.0, model="auto")
    pii_second = await gw.route(caller, pii_msg, 0.0, model="auto")
    assert pii_first["gateway_metadata"]["cache"] == "bypass"
    assert pii_second["gateway_metadata"]["cache"] == "bypass"
    assert jev.calls == 3 and provider.calls == 3
