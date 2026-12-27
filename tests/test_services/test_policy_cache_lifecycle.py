from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from redis import Redis

from src import manage_policy_optimization as optimization
from src.config import get_settings
from src.manage_regression import CandidateExecutor
from src.services import active_gateway
from src.services.policy_cache import PolicyCache
from src.services.postgres_applications import PostgresApplicationStore


@pytest.fixture
def policy_caches(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "policy_cache_ttl_s", 5)
    monkeypatch.setattr(settings, "redis_url", "redis://unused")
    monkeypatch.setenv("F01_CLASSIFIER_MODEL", "")
    caches = []

    def fake_redis(*args, **kwargs):
        client = Mock()
        client.pubsub.return_value = nullcontext(Mock(get_message=Event().wait))
        return client

    def track_cache(settings):
        cache = PolicyCache(settings)
        caches.append(cache)
        assert cache.listener.is_alive()
        return cache

    monkeypatch.setattr(Redis, "from_url", fake_redis)
    monkeypatch.setattr(active_gateway, "PolicyCache", track_cache)
    yield caches
    # Dọn cả luồng còn sót nếu test thất bại.
    for cache in caches:
        if cache.listener.is_alive():
            cache.close()


def test_run_analysis_leaves_no_listeners(monkeypatch, policy_caches):
    result = {"app": "completed"}
    monkeypatch.setattr(optimization, "analyze", Mock(return_value=result))

    for _ in range(3):
        assert optimization.run_analysis("postgresql://unused", application_id="app") is result

    assert len(policy_caches) == 3
    for cache in policy_caches:
        assert not cache.listener.is_alive()
        cache.redis.close.assert_called_once_with()


def test_run_analysis_closes_cache_on_error(monkeypatch, policy_caches):
    monkeypatch.setattr(optimization, "analyze", Mock(side_effect=RuntimeError("analysis failed")))

    with pytest.raises(RuntimeError, match="analysis failed"):
        optimization.run_analysis("postgresql://unused")

    (cache,) = policy_caches
    assert not cache.listener.is_alive()
    cache.redis.close.assert_called_once_with()


def test_run_analysis_leaves_no_listener_if_gateway_init_fails(monkeypatch, policy_caches):
    monkeypatch.setattr(active_gateway.ActiveRoutingSettings, "fingerprint", Mock(side_effect=FileNotFoundError))

    with pytest.raises(FileNotFoundError):
        optimization.run_analysis("postgresql://unused")

    assert not any(cache.listener.is_alive() for cache in policy_caches)


def test_candidate_executor_closes_cache_on_bind_error(monkeypatch, policy_caches):
    monkeypatch.setattr(PostgresApplicationStore, "get_app", Mock(return_value=SimpleNamespace(status="active")))
    monkeypatch.setattr(active_gateway.ActivePolicyGateway, "bind_snapshot", Mock(side_effect=RuntimeError("bind failed")))
    executor = CandidateExecutor(get_settings(), active_gateway.ActiveRoutingSettings(), Mock())

    with pytest.raises(RuntimeError, match="bind failed"):
        executor.execute(SimpleNamespace(application_id="app", messages=[]))

    (cache,) = policy_caches
    assert not cache.listener.is_alive()
    cache.redis.close.assert_called_once_with()
