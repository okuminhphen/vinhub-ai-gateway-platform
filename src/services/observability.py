"""Trace ingestion and scoped reads for F04."""

from base64 import b64decode, urlsafe_b64encode
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from threading import Lock
from typing import Protocol

from pydantic import ValidationError

from src.models.observability import (
    DailyRequests,
    MeasurementCoverage,
    MetricsCoverage,
    MetricsMeasurements,
    MetricsSummary,
    ModelDistributionEntry,
    ModelMetrics,
    ModelPrice,
    QualityScore,
    RequestAttempt,
    RequestCursor,
    RequestHistoryItem,
    RequestHistoryPage,
    RequestStatus,
    RequestTrace,
)
from src.services.observability_access import AppScope, CallerContext, NotFoundError, read_scope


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


class VersionedPricing:
    """F04-06 prices each attempt by model and dispatch time in half-open periods."""

    def __init__(self, prices: Iterable[ModelPrice]) -> None:
        self._by_model: dict[str, list[ModelPrice]] = defaultdict(list)
        for price in sorted(prices, key=lambda price: price.effective_from, reverse=True):
            self._by_model[price.model_id].append(price)

    def _price_attempt(self, attempt: RequestAttempt) -> RequestAttempt:
        cost = None
        if attempt.usage is not None:
            for price in self._by_model.get(attempt.model_id, ()):
                if price.effective_from <= attempt.dispatched_at and (
                    price.effective_to is None or attempt.dispatched_at < price.effective_to
                ):
                    cost = (
                        attempt.usage.prompt_tokens * price.input_usd_per_million
                        + attempt.usage.completion_tokens * price.output_usd_per_million
                    ) / Decimal(1_000_000)
                    break
        return attempt.model_copy(update={"estimated_cost_usd": cost})

    def price_trace(self, trace: RequestTrace) -> RequestTrace:
        attempts = tuple(self._price_attempt(attempt) for attempt in trace.attempts)
        actual_model = trace.routing.actual_model if trace.routing is not None else None
        winning_attempt = None
        if trace.status == "success":
            winning_attempt = next(
                (
                    attempt
                    for attempt in reversed(attempts)
                    if attempt.status == "success" and attempt.model_id == actual_model
                ),
                None,
            )
        return trace.model_copy(
            update={
                "attempts": attempts,
                "usage": winning_attempt.usage if winning_attempt else None,
                "estimated_cost_usd": _complete_cost(attempts),
            }
        )


def _complete_cost(attempts: tuple[RequestAttempt, ...]) -> Decimal | None:
    known = [attempt.estimated_cost_usd for attempt in attempts if attempt.estimated_cost_usd is not None]
    return sum(known, Decimal(0)) if known and len(known) == len(attempts) else None


def _filtered_traces(
    store: TraceStore,
    caller: CallerContext | None,
    application_id: str | None,
    model_id: str | None,
    start: datetime | None,
    end: datetime | None,
) -> list[RequestTrace]:
    return [
        trace
        for trace in store.snapshot(read_scope(caller, application_id))
        if (start is None or trace.created_at >= start)
        and (end is None or trace.created_at < end)
        and (model_id is None or any(attempt.model_id == model_id for attempt in trace.attempts))
    ]


def _attempts_for(trace: RequestTrace, model_id: str | None) -> tuple[RequestAttempt, ...]:
    return trace.attempts if model_id is None else tuple(a for a in trace.attempts if a.model_id == model_id)


def _measurements(
    groups: list[tuple[RequestAttempt, ...]],
    latency_samples: list[int | None],
) -> MetricsMeasurements:
    attempts = [attempt for group in groups for attempt in group]
    usage = [attempt.usage for attempt in attempts if attempt.usage is not None]
    costs = [attempt.estimated_cost_usd for attempt in attempts if attempt.estimated_cost_usd is not None]
    complete_costs = [cost for group in groups if (cost := _complete_cost(group)) is not None]
    latencies = sorted(value for value in latency_samples if value is not None)
    count = len(latencies)
    return MetricsMeasurements(
        total_requests=len(groups),
        total_attempts=len(attempts),
        prompt_tokens=sum(u.prompt_tokens for u in usage) if usage else None,
        completion_tokens=sum(u.completion_tokens for u in usage) if usage else None,
        total_tokens=sum(u.total_tokens for u in usage) if usage else None,
        total_cost_usd=sum(costs, Decimal(0)) if costs else None,
        average_cost_usd=sum(complete_costs, Decimal(0)) / len(complete_costs) if complete_costs else None,
        average_latency_ms=sum(latencies) / count if count else None,
        p50_latency_ms=latencies[(50 * count - 1) // 100] if count else None,
        p95_latency_ms=latencies[(95 * count - 1) // 100] if count else None,
        coverage=MetricsCoverage(
            tokens=MeasurementCoverage(available=len(usage), total=len(attempts)),
            cost_attempts=MeasurementCoverage(available=len(costs), total=len(attempts)),
            cost_requests=MeasurementCoverage(available=len(complete_costs), total=len(groups)),
            latency=MeasurementCoverage(available=count, total=len(latency_samples)),
        ),
    )


def metrics_summary(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    *,
    application_id: str | None = None,
    model_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> MetricsSummary:
    traces = _filtered_traces(store, caller, application_id, model_id, start, end)
    measurements = _measurements(
        [_attempts_for(pricing.price_trace(trace), model_id) for trace in traces],
        [trace.latency_ms for trace in traces],
    )
    counts = Counter(trace.status for trace in traces)
    fallback_count = sum(trace.fallback_used for trace in traces)
    count = len(traces)
    distribution = Counter(trace.routing.actual_model if trace.routing else None for trace in traces)
    daily = Counter(trace.created_at.date() for trace in traces)
    return MetricsSummary(
        **measurements.model_dump(),
        successful_requests=counts["success"],
        error_count=counts["error"],
        cancelled_count=counts["cancelled"],
        fallback_count=fallback_count,
        success_rate=counts["success"] / count if count else None,
        error_rate=counts["error"] / count if count else None,
        fallback_rate=fallback_count / count if count else None,
        model_distribution=[
            ModelDistributionEntry(model_id=model, request_count=count) for model, count in distribution.items()
        ],
        daily_requests=[DailyRequests(date=day, total_requests=daily[day]) for day in sorted(daily)],
    )


def metrics_by_model(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    *,
    application_id: str | None = None,
    model_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    quality: Iterable[QualityScore] = (),
) -> list[ModelMetrics]:
    traces = _filtered_traces(store, caller, application_id, model_id, start, end)
    groups: dict[str, list[tuple[RequestAttempt, ...]]] = defaultdict(list)
    apps: dict[str, set[str]] = defaultdict(set)
    for trace in traces:
        by_model: dict[str, list[RequestAttempt]] = defaultdict(list)
        for attempt in _attempts_for(pricing.price_trace(trace), model_id):
            by_model[attempt.model_id].append(attempt)
        for model, attempts in by_model.items():
            groups[model].append(tuple(attempts))
            apps[model].add(trace.application_id)

    scores: dict[str, list[QualityScore]] = defaultdict(list)
    for score in quality:
        if score.application_id in apps.get(score.model_id, ()):
            scores[score.model_id].append(score)

    breakdown = []
    for model, request_groups in sorted(groups.items()):
        attempts = [attempt for group in request_groups for attempt in group]
        measurements = _measurements(request_groups, [attempt.latency_ms for attempt in attempts])
        counts = Counter(attempt.status for attempt in attempts)
        breakdown.append(
            ModelMetrics(
                **measurements.model_dump(),
                model_id=model,
                successful_attempts=counts["success"],
                failed_count=counts["error"],
                timeout_count=counts["timeout"],
                cancelled_count=counts["cancelled"],
                error_rate=(counts["error"] + counts["timeout"]) / len(attempts),
                quality=scores.get(model),
            )
        )
    return breakdown


class InvalidCursorError(ValueError):
    pass


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    if len(cursor) > 512:
        raise InvalidCursorError
    try:
        data = b64decode(cursor, altchars=b"-_", validate=True)
        position = RequestCursor.model_validate_json(data)
    except ValueError:
        raise InvalidCursorError from None
    return position.created_at, position.id


def request_history(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    *,
    application_id: str | None = None,
    model_id: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    status: RequestStatus | None = None,
    cursor: str | None = None,
    limit: int = 25,
) -> RequestHistoryPage:
    traces = _filtered_traces(store, caller, application_id, model_id, start, end)
    position = _decode_cursor(cursor) if cursor is not None else None
    rows = sorted(
        (
            trace
            for trace in traces
            if (status is None or trace.status == status)
            and (position is None or (trace.created_at, trace.id) < position)
        ),
        key=lambda trace: (trace.created_at, trace.id),
        reverse=True,
    )
    page = rows[:limit]
    next_cursor = None
    if len(rows) > len(page) and page:
        last = RequestCursor(created_at=page[-1].created_at, id=page[-1].id)
        next_cursor = urlsafe_b64encode(last.model_dump_json().encode()).decode()
    return RequestHistoryPage(
        items=[RequestHistoryItem.model_validate(pricing.price_trace(trace), from_attributes=True) for trace in page],
        next_cursor=next_cursor,
    )


def get_trace(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    request_id: str,
) -> RequestTrace:
    trace = store.find(read_scope(caller), request_id)
    if trace is None:
        raise NotFoundError
    return pricing.price_trace(trace)
