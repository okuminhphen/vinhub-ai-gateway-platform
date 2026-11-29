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
