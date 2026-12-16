from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from psycopg import OperationalError

from src.gateway.policy_cache import PolicyCache
from src.models.observability import RequestTrace
from src.observability.api import SummaryFilters
from src.observability.metrics_cache import MetricsCache
from src.observability.trace_pipeline import TracePipeline


@pytest.fixture
def settings(tmp_path):
    return SimpleNamespace(
        trace_spool_path=tmp_path / "f04.jsonl",
        trace_flush_interval_s=1,
        trace_flush_batch_size=500,
        redis_url=None,
        policy_cache_ttl_s=5,
        policy_stale_max_s=60,
        auth_secret="fixture",
        database_url="local",
        observability_metrics_cache_ttl_s=15,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("outage", [False, True])
async def test_stream_unavailable_falls_back_without_loss(settings, outage):
    record = RequestTrace(id="req_mock", application_id="app_mock", created_at=datetime.now(UTC), status="error")
    store = Mock()
    store.save.return_value = record
    if outage:
        store.save.side_effect = OperationalError()
    pipeline = TracePipeline(store, settings)
    pipeline.writer = AsyncMock()
    pipeline.writer.xadd.side_effect = TimeoutError()
    assert await pipeline.submit(record) == record
    store.save.assert_called_once_with(record)
    assert settings.trace_spool_path.exists() == outage
    if outage:
        store.save_batch.side_effect = OperationalError()
        with pytest.raises(OperationalError):
            pipeline.spool.replay(store, 500)
        store.save_batch.side_effect = None
        pipeline.spool.replay(store, 500)
        store.save_batch.assert_called_with([record])
        assert not settings.trace_spool_path.with_suffix(".pending").exists()


def test_stale_verified_only(settings, monkeypatch):
    cache = PolicyCache(settings)
    monkeypatch.setattr("src.gateway.policy_cache.time", SimpleNamespace(time=lambda: 100))
    approved = SimpleNamespace(loaded=100)
    assert cache.get("known", lambda: approved) is approved
    down = Mock(side_effect=OperationalError())
    monkeypatch.setattr("src.gateway.policy_cache.time", SimpleNamespace(time=lambda: 120))
    assert cache.get("known", down) is approved
    with pytest.raises(OperationalError):
        cache.get("unknown", down)
    monkeypatch.setattr("src.gateway.policy_cache.time", SimpleNamespace(time=lambda: 161))
    with pytest.raises(OperationalError):
        cache.get("known", down)
    cache.clear()
    assert not cache.local
    cache.close()


def test_metrics_redis_outage(settings):
    settings.redis_url = "redis://localhost"
    cache = MetricsCache(settings)
    cache.db = Mock()
    cache.db.get.side_effect = TimeoutError()
    calculate = Mock(return_value=[])
    assert cache.get("models", None, SummaryFilters(), calculate) == []
    calculate.assert_called_once()
