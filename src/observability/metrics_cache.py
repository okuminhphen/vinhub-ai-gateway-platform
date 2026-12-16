"""Short-lived scoped HTTP metric responses, separate from chat caching."""

import hashlib
import json
import time
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import TypeAdapter
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from src.models.observability import MetricsSummary, ModelMetrics

_TYPES = {"summary": TypeAdapter(MetricsSummary), "models": TypeAdapter(list[ModelMetrics])}


class MetricsCache:
    def __init__(self, settings):
        self.ttl = settings.observability_metrics_cache_ttl_s
        self.namespace = hashlib.sha256(settings.database_url.encode()).hexdigest()
        self.db = Redis.from_url(
            settings.redis_url, socket_timeout=0.15, socket_connect_timeout=0.1, retry=Retry(NoBackoff(), 0)
        )

    def get(self, kind, scope, filters, calculate):
        args = filters.model_dump(mode="json")
        # A continuously moving dashboard range is identified by its exact duration.
        # Fixed historical boundaries always retain their full precision.
        if filters.end and filters.start and abs((datetime.now(UTC) - filters.end).total_seconds()) < 2:
            args["start"] = str(filters.end - filters.start)
            args["end"] = "rolling"
        raw = json.dumps([self.namespace, kind, sorted(scope) if scope is not None else None, args], sort_keys=True)
        key = "vinhub:f04:metrics:" + hashlib.sha256(raw.encode()).hexdigest()
        owner = uuid4().hex
        lock = key + ":building"
        adapter = _TYPES[kind]
        deadline = time.monotonic() + 30
        try:
            while True:
                hit = self.db.get(key)
                if hit:
                    return adapter.validate_json(hit)
                if self.db.set(lock, owner, nx=True, ex=35):
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError
                time.sleep(0.1)
        except Exception:
            return calculate()
        try:
            result = calculate()
            try:
                self.db.set(key, adapter.dump_json(result), ex=self.ttl)
            except Exception:
                pass
            return result
        finally:
            try:
                self.db.eval(
                    "if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) end", 1, lock, owner
                )
            except Exception:
                pass
