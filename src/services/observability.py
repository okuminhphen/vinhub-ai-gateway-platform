"""Trace ingestion and scoped reads for F04."""

from collections.abc import Iterable, Mapping
from threading import Lock
from typing import Protocol

from pydantic import ValidationError

from src.models.observability import RequestAttempt, RequestTrace
from src.services.observability_access import AppScope


class InvalidTraceError(ValueError):
    pass


class TraceConflictError(ValueError):
    pass


class TraceStore(Protocol):
    def save(self, trace: RequestTrace) -> RequestTrace:
        """Atomically save a request and its attempts, or handle replay by ID."""
        ...

    def snapshot(self, scope: AppScope) -> tuple[RequestTrace, ...]:
        """Read only traces for the authorized app scope."""
        ...

    def find(self, scope: AppScope, request_id: str) -> RequestTrace | None:
        """Find a request only within the authorized app scope."""
        ...


class InMemoryTraceStore:
    """Fixture store. Publishes the request and all staged attempts together."""

    def __init__(self) -> None:
        self._traces: dict[str, RequestTrace] = {}
        self._lock = Lock()

    def save(self, trace: RequestTrace) -> RequestTrace:
        with self._lock:
            existing = self._traces.get(trace.id)
            if existing is not None:
                if existing != trace:
                    raise TraceConflictError("Conflicting trace for an existing request ID")
                return existing
            attempts = tuple(self._stage_attempts(trace.attempts))
            recorded = trace.model_copy(update={"attempts": attempts})
            self._traces[trace.id] = recorded
            return recorded

    def _stage_attempts(self, attempts: tuple[RequestAttempt, ...]) -> Iterable[RequestAttempt]:
        return attempts

    def snapshot(self, scope: AppScope) -> tuple[RequestTrace, ...]:
        with self._lock:
            return tuple(trace for trace in self._traces.values() if scope is None or trace.application_id in scope)

    def find(self, scope: AppScope, request_id: str) -> RequestTrace | None:
        with self._lock:
            trace = self._traces.get(request_id)
            if trace is not None and (scope is None or trace.application_id in scope):
                return trace
            return None


def ingest_trace(store: TraceStore, payload: Mapping[str, object]) -> RequestTrace:
    """Validate the metadata allowlist before handing the trace to storage."""
    try:
        trace = RequestTrace.model_validate(payload)
    except ValidationError:
        raise InvalidTraceError("Invalid trace metadata") from None
    return store.save(trace)
