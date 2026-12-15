"""Kho phản hồi F01. Redis chỉ nhận khóa HMAC và nội dung đã mã hoá."""

from __future__ import annotations

import base64
import hmac
import json
import logging
from dataclasses import dataclass
from time import monotonic
from typing import Protocol
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from src.models.f02 import ChatMessage, CompletionOptions
from src.models.observability import Classification, Identifier, RoutingMetadata

RULES_VERSION = 1
MAX_TTL_SECONDS = 86_400
MAX_ENTRY_BYTES = 65_536
MAX_ENTRIES_PER_APP = 128
STORE_ERRORS = (RedisError, TimeoutError, OSError)
logger = logging.getLogger(__name__)

_READ = """
local generation = redis.call('HGET', KEYS[1], '@generation')
if not generation then
    generation = ARGV[1]
    redis.call('HSET', KEYS[1], '@generation', generation)
    redis.call('EXPIRE', KEYS[1], ARGV[3])
end
return {generation, redis.call('HGET', KEYS[1], ARGV[2])}
"""
_WRITE = """
if redis.call('HGET', KEYS[1], '@generation') ~= ARGV[1] then return 0 end
if redis.call('HEXISTS', KEYS[1], ARGV[2]) == 1
    or redis.call('HLEN', KEYS[1]) >= tonumber(ARGV[5]) + 1 then return 0 end
redis.call('HSET', KEYS[1], ARGV[2], ARGV[3])
local expiry = redis.pcall('HEXPIRE', KEYS[1], ARGV[4], 'FIELDS', 1, ARGV[2])
if expiry.err then
    redis.call('HDEL', KEYS[1], ARGV[2])
    return expiry
end
redis.call('EXPIRE', KEYS[1], ARGV[6])
return 1
"""
_DISCARD = """
if redis.call('HGET', KEYS[1], ARGV[1]) == ARGV[2] then
    return redis.call('HDEL', KEYS[1], ARGV[1])
end
return 0
"""


class CacheStore(Protocol):
    async def read(self, app: str, key: str) -> tuple[bytes, bytes | None]: ...
    async def write(self, app: str, key: str, generation: bytes, value: bytes, ttl: int) -> bool: ...
    async def discard(self, app: str, key: str, value: bytes) -> None: ...
    async def purge(self, app: str) -> None: ...


class RedisCacheStore:
    def __init__(self, client: Redis, *, prefix: str = "p135:f01:response:v1") -> None:
        self.client = client
        self.prefix = prefix

    def _key(self, app: str) -> str:
        return f"{self.prefix}:{app}"

    async def read(self, app: str, key: str) -> tuple[bytes, bytes | None]:
        return tuple(await self.client.eval(
            _READ, 1, self._key(app), uuid4().hex, key, MAX_TTL_SECONDS + 1,
        ))

    async def write(self, app: str, key: str, generation: bytes, value: bytes, ttl: int) -> bool:
        return bool(await self.client.eval(
            _WRITE, 1, self._key(app), generation, key, value, ttl, MAX_ENTRIES_PER_APP, MAX_TTL_SECONDS + 1,
        ))

    async def discard(self, app: str, key: str, value: bytes) -> None:
        await self.client.eval(_DISCARD, 1, self._key(app), key, value)

    async def purge(self, app: str) -> None:
        # Lần đọc kế tiếp tạo thế hệ mới. Lượt miss đang gọi provider không thể ghi lại vào thế hệ cũ.
        await self.client.delete(self._key(app))

    async def close(self) -> None:
        await self.client.aclose()


class MemoryCacheStore:
    """Kho giả lập chỉ được khởi tạo bởi test."""

    def __init__(self, clock=monotonic) -> None:
        self.clock = clock
        self.apps: dict[str, tuple[bytes, dict[str, tuple[float, bytes]]]] = {}

    def _active(self, app: str) -> tuple[bytes, dict[str, tuple[float, bytes]]]:
        generation, entries = self.apps.setdefault(app, (uuid4().hex.encode(), {}))
        expired = [key for key, (expires_at, _) in entries.items() if expires_at <= self.clock()]
        for key in expired:
            del entries[key]
        return generation, entries

    async def read(self, app: str, key: str) -> tuple[bytes, bytes | None]:
        generation, entries = self._active(app)
        return generation, entries[key][1] if key in entries else None

    async def write(self, app: str, key: str, generation: bytes, value: bytes, ttl: int) -> bool:
        active, entries = self._active(app)
        if generation != active or key in entries or len(entries) >= MAX_ENTRIES_PER_APP:
            return False
        entries[key] = (self.clock() + ttl, value)
        return True

    async def discard(self, app: str, key: str, value: bytes) -> None:
        pair = self.apps.get(app)
        if pair and key in pair[1] and pair[1][key][1] == value:
            del pair[1][key]

    async def purge(self, app: str) -> None:
        self.apps.pop(app, None)


class CachedResponse(BaseModel):
    answer: str = Field(min_length=1)
    source_request_id: Identifier
    routing: RoutingMetadata
    classification: Classification | None = None


@dataclass(frozen=True)
class CacheLookup:
    key: str
    generation: bytes
    response: CachedResponse | None


class ResponseCache:
    def __init__(self, store: CacheStore, server_key: str) -> None:
        self.store = store
        self.cipher = Fernet(server_key)
        self._hmac_key = hmac.digest(base64.urlsafe_b64decode(server_key), b"p135/f01/cache-key/v1", "sha256")

    def key(
        self, app: str, version: str, activation: str, fingerprint: str, model: str, temperature: float | None,
        messages: list[ChatMessage], *, max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> str:
        payload = [app, version, activation, fingerprint, model, temperature,
                   [[message.role, message.content] for message in messages]]
        if max_output_tokens is not None:
            payload.append(max_output_tokens)
        # Chỉ thêm khi có tool hoặc định dạng đầu ra để khóa của chat thường không đổi.
        if options is not None or any(message.tool_calls or message.tool_call_id for message in messages):
            payload.append({
                "options": options.body() if options else None, "messages": [message.wire() for message in messages],
            })
        canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        return hmac.digest(self._hmac_key, canonical, "sha256").hex()

    async def lookup(
        self, app: str, key: str, ttl: int, *, available_models: tuple[str, ...] | None = None,
    ) -> CacheLookup:
        generation, encrypted = await self.store.read(app, key)
        response = None
        if encrypted is not None:
            try:
                digest, payload = self.cipher.decrypt(encrypted, ttl=ttl).split(b":", 1)
                if not hmac.compare_digest(digest, key.encode()):
                    raise InvalidToken
                candidate = CachedResponse.model_validate_json(payload)
                if available_models is None or candidate.routing.actual_model in available_models:
                    response = candidate
            except (InvalidToken, ValueError):
                pass
            if response is None:
                await self.store.discard(app, key, encrypted)
        return CacheLookup(key, generation, response)

    async def write(self, app: str, lookup: CacheLookup, response: CachedResponse, ttl: int) -> bool:
        payload = response.model_dump_json().encode()
        if len(payload) >= MAX_ENTRY_BYTES:
            return False
        encrypted = self.cipher.encrypt(lookup.key.encode() + b":" + payload)
        if len(encrypted) > MAX_ENTRY_BYTES:
            return False
        return await self.store.write(app, lookup.key, lookup.generation, encrypted, ttl)

    async def purge(self, app: str) -> None:
        await self.store.purge(app)


def make_redis_response_cache(url: str, server_key: str, timeout_ms: int, environment: str) -> ResponseCache | None:
    try:
        # Validate the key before allocating a Redis client.
        Fernet(server_key)
        if not url.startswith(("redis://", "rediss://")):
            raise ValueError("Invalid Redis URL scheme")
        timeout = timeout_ms / 1000
        redis = Redis.from_url(
            url, socket_timeout=timeout, socket_connect_timeout=timeout, retry=Retry(NoBackoff(), 0),
        )
        return ResponseCache(RedisCacheStore(redis, prefix=f"p135:f01:response:v1:{environment}"), server_key)
    except (TypeError, ValueError):
        logger.warning("f01 response_cache_config_invalid")
        return None
