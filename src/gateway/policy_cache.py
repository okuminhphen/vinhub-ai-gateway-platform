"""Bounded F01 read snapshots. Never cache a provider credential or an admin session."""

import hashlib
import hmac
import logging
import threading
import time
from uuid import uuid4
from weakref import WeakSet

from psycopg import OperationalError
from pydantic import BaseModel, model_serializer
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from src.models.guardrail import GuardrailPolicySnapshot
from src.models.policy import Model, PolicyVersion, Provider

_instances = WeakSet()
log = logging.getLogger(__name__)


class Approved(BaseModel):
    policy: PolicyVersion
    activation: str | None
    guards: tuple[GuardrailPolicySnapshot, ...]
    catalog: list[tuple[Provider, Model]]
    egress: bool
    loaded: float

    @model_serializer(mode="wrap")
    def serialize_with_price_ids(self, handler):
        # Price IDs are hidden in the public F03 contract, but F04 needs them
        # for accounting when the active catalog came from another replica.
        data = handler(self)
        for (_, model), (_, encoded) in zip(self.catalog, data["catalog"], strict=True):
            for price, item in zip(model.prices, encoded["prices"], strict=True):
                item["id"] = price.id
        return data


def invalidate(url):
    for cache in list(_instances):
        if cache.url == url:
            cache.clear()


class PolicyCache:
    def __init__(self, settings):
        self.url = settings.database_url
        self.ttl = settings.policy_cache_ttl_s
        self.max_age = max(self.ttl, settings.policy_stale_max_s)
        self.key = settings.auth_secret.encode()
        self.channel = "vinhub:f03:" + hashlib.sha256(self.url.encode()).hexdigest()
        self.redis = (
            Redis.from_url(
                settings.redis_url, socket_timeout=0.1, socket_connect_timeout=0.05, retry=Retry(NoBackoff(), 0)
            )
            if settings.redis_url
            else None
        )
        self.local = {}
        self.grants = {}
        self.lock = threading.RLock()
        self.retry = 0
        self.redis_retry = 0
        self.stopped = threading.Event()
        self.listener = threading.Thread(target=self.listen, daemon=True)
        if self.redis:
            self.listener.start()
        _instances.add(self)

    def listen(self):
        while not self.stopped.is_set():
            try:
                with self.redis.pubsub() as sub:
                    sub.subscribe(self.channel)
                    while not self.stopped.is_set():
                        message = sub.get_message(timeout=0.05)
                        if message and message["type"] == "message":
                            with self.lock:
                                self.local.clear()
                                self.grants.clear()
            except Exception:
                self.stopped.wait(0.5)

    def close(self):
        _instances.discard(self)
        self.stopped.set()
        if self.redis:
            self.listener.join(timeout=2)
            self.redis.close()

    def clear(self):
        with self.lock:
            self.local.clear()
            self.grants.clear()
            if self.redis:
                try:
                    with self.redis.pipeline() as pipe:
                        pipe.set(self.channel, uuid4().hex)
                        pipe.publish(self.channel, "reset")
                        pipe.execute()
                except Exception:
                    log.warning("policy cache invalidation unavailable")

    def generation(self):
        if self.redis and time.monotonic() >= self.redis_retry:
            try:
                current = self.redis.get(self.channel)
                if current is None:
                    self.redis.set(self.channel, uuid4().hex, nx=True)
                    current = self.redis.get(self.channel)
                return current
            except Exception:
                self.redis_retry = time.monotonic() + .5
                return None
        return None

    def _remote(self, name):
        try:
            data = self.redis.get(name)
            if data and hmac.compare_digest(data[:32], hmac.digest(self.key, name + data[32:], "sha256")):
                return Approved.model_validate_json(data[32:])
        except Exception:
            pass
        return None

    def get(self, app, load):
        with self.lock:
            now = time.time()
            generation = self.generation()
            name = b"f03:" + (generation or b"local") + b":" + app.encode()
            saved = self.local.get(app)
            old = saved[1] if saved and saved[0] == generation else None
            if generation and (not old or now - old.loaded >= self.ttl):
                remote = self._remote(name)
                if remote and (not old or remote.loaded > old.loaded):
                    old = remote
                    self.local[app] = (generation, old)
            if old and 0 <= now - old.loaded < self.ttl:
                return old
            try:
                if self.retry > now:
                    raise OperationalError("database reconnecting")
                entry = load()
            except OperationalError:
                self.retry = time.time() + 0.5
                if old and 0 <= time.time() - old.loaded <= self.max_age:
                    return old
                raise
            if entry is None:
                self.local.pop(app, None)
                return None
            if len(self.local) >= 1024:
                self.local.clear()
            self.local[app] = (generation, entry)
            if generation:
                data = entry.model_dump_json().encode()
                try:
                    self.redis.set(name, hmac.digest(self.key, name + data, "sha256") + data, ex=self.max_age)
                except Exception:
                    pass
            return entry

    def authenticate(self, digest, lookup):
        # Always check revocation in PG first. An outage lease is local to this
        # process and requires the same live Redis invalidation generation.
        epoch = self.generation()
        now = time.time()
        try:
            if self.retry > now:
                raise OperationalError("database reconnecting")
            caller, expiry = lookup()
        except OperationalError:
            self.retry = time.time() + 0.5
            grant = self.grants.get(digest)
            if grant and epoch and grant[0] == epoch == self.generation() and time.time() < grant[1]:
                return grant[2]
            raise
        self.grants.pop(digest, None)
        if caller and epoch:
            until = now + self.max_age
            if expiry:
                until = min(until, expiry.timestamp())
            if len(self.grants) >= 4096:
                self.grants.clear()
            self.grants[digest] = (epoch, until, caller)
        return caller
