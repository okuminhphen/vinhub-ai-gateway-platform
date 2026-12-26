"""Durable F04 handoff. Only validated request metadata enters the queue."""

import asyncio
import logging
import os
import threading
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError
from redis import Redis, ResponseError
from redis.asyncio import Redis as AsyncRedis
from redis.backoff import NoBackoff
from redis.retry import Retry

from src.models.observability import RequestTrace
from src.services.observability import TraceConflictError, TraceWriteError

log = logging.getLogger(__name__)
STREAM = "vinhub:f04:traces"
REJECTED = "vinhub:f04:traces:rejected"
GROUP = "postgres"
GO = "go"  # giá trị của trường source trong trace do Gateway Go ghi


class Spool:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    @contextmanager
    def exclusive(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, self.path.with_suffix(".lock").open("ab") as guard:
            if os.name == "posix":
                import fcntl

                fcntl.flock(guard, fcntl.LOCK_EX)
            yield

    def append(self, payload):
        with self.exclusive():
            fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "ab") as stream:
                stream.write(payload + b"\n")
                stream.flush()
                os.fsync(stream.fileno())

    def replay(self, store, size):
        pending = self.path.with_suffix(".pending")
        if not (pending.exists() or self.path.exists()):
            return
        # Rotate under the append lock. New writes can continue while PG commits.
        with self.exclusive():
            if not pending.exists() and self.path.exists():
                self.path.replace(pending)
        try:
            with pending.open("rb") as stream:
                while lines := list(islice(stream, size)):
                    store.save_batch([RequestTrace.model_validate_json(line) for line in lines])
                replayed = os.fstat(stream.fileno())
            with self.exclusive():
                if pending.exists() and os.path.samestat(replayed, pending.stat()):
                    pending.unlink()
        except FileNotFoundError:
            pass  # Another replica finished the same committed segment.


class TracePipeline:
    def __init__(self, store, settings, telemetry=None):
        self.store = store
        self.telemetry = telemetry
        self.spool = Spool(settings.trace_spool_path)
        self.interval = settings.trace_flush_interval_s
        self.size = settings.trace_flush_batch_size
        self.consumer = uuid4().hex
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.run, daemon=True, name="f04-flusher")
        self.writer = self.reader = None
        if settings.redis_url:
            self.writer = AsyncRedis.from_url(settings.redis_url, socket_connect_timeout=0.04, socket_timeout=0.04)
            self.reader = Redis.from_url(
                settings.redis_url, socket_timeout=1, socket_connect_timeout=0.5, retry=Retry(NoBackoff(), 0)
            )

    async def submit(self, record):
        payload = record.model_dump_json().encode()
        if self.writer is not None:
            try:
                async with asyncio.timeout(0.05):
                    await self.writer.xadd(STREAM, {"payload": payload})
                return record
            except Exception:
                log.debug("F04 stream unavailable, using direct write")
        try:
            return await asyncio.to_thread(self.store.save, record)
        except TraceConflictError:
            raise
        except Exception:
            try:
                await asyncio.to_thread(self.spool.append, payload)
            except OSError:
                raise TraceWriteError("All trace stores unavailable") from None
            return record

    def flush(self, *, closing=False):
        redis = self.reader
        if redis is None:
            return
        try:
            redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        while True:
            _, entries, *_ = redis.xautoclaim(
                STREAM, GROUP, self.consumer, min_idle_time=0 if closing else int(self.interval * 1000), count=self.size
            )
            if not entries:
                reply = redis.xreadgroup(GROUP, self.consumer, {STREAM: ">"}, count=self.size)
                if not reply:
                    return
                entries = reply[0][1]
            records, rejected, from_go = [], [], []
            for entry_id, fields in entries:
                try:
                    record = RequestTrace.model_validate_json(fields[b"payload"])
                except (KeyError, ValidationError):
                    # Gateway Go cũng ghi vào stream này. Một trace sai không được chặn các trace khác, nhưng vẫn giữ lại để xem.
                    log.error("F04 trace rejected (stream entry %s)", entry_id.decode())
                    rejected.append(fields)
                    continue
                records.append(record)
                if fields.get(b"source") == GO.encode():
                    from_go.append(record)
            if records:
                self.store.save_batch(records)
            ids = [entry_id for entry_id, _ in entries]
            with redis.pipeline() as pipe:
                for fields in rejected:
                    pipe.xadd(REJECTED, fields, maxlen=10_000)
                pipe.xack(STREAM, GROUP, *ids)
                pipe.xdel(STREAM, *ids)
                pipe.execute()
            # Gateway Python đã tự gửi trace của nó sang Langfuse. Gửi sau khi xóa khỏi stream để lô ghi lại không gửi trùng.
            if from_go and self.telemetry is not None:
                self.telemetry.emit_stored(from_go)
            if not closing and self.stop.is_set():
                return

    def run(self):
        while True:
            closing = self.stop.is_set()
            try:
                self.spool.replay(self.store, self.size)
            except Exception as exc:
                log.warning("F04 spool retained (%s)", type(exc).__name__)
            try:
                self.flush(closing=closing)
            except Exception as exc:
                log.warning("F04 stream retained (%s)", type(exc).__name__)
            if closing:
                return
            remaining = self.interval
            while remaining > 0 and not self.stop.wait(min(0.5, remaining)):
                remaining -= 0.5
                try:
                    if self.reader is not None and self.reader.xlen(STREAM) >= self.size:
                        break
                except Exception:
                    self.stop.wait(max(0, remaining))
                    break

    async def close(self):
        self.stop.set()
        await asyncio.to_thread(self.worker.join)
        if self.writer is not None:
            await self.writer.aclose()
            self.reader.close()
