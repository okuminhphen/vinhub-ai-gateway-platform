"""Trace ingestion and scoped reads for F04."""

import re
from base64 import b64decode, urlsafe_b64encode
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from threading import Lock
from typing import Protocol
from uuid import uuid4

from pydantic import ValidationError

from src.models.observability import (
    Alert,
    AlertThreshold,
    AlertThresholdConfig,
    AlertThresholdPatch,
    AttemptCoverage,
    AttemptError,
    AttemptStatus,
    CacheLatency,
    CacheMetrics,
    CostComparison,
    DailyMetrics,
    DailyRequests,
    MeasurementCoverage,
    MetricsCoverage,
    MetricsMeasurements,
    MetricsSummary,
    ModelDistributionEntry,
    ModelMetrics,
    ModelPrice,
    ProviderMetrics,
    QualityScore,
    RequestAttempt,
    RequestCursor,
    RequestError,
    RequestHistoryItem,
    RequestHistoryPage,
    RequestStatus,
    RequestTrace,
    RoutingDistributionEntry,
    SafetyFlag,
    TokenUsage,
)
from src.models.routing import RoutingTrace
from src.services.observability_access import AppScope, CallerContext, NotFoundError, read_scope


class InvalidTraceError(ValueError):
    pass


class TraceConflictError(ValueError):
    pass


class TraceWriteError(RuntimeError):
    pass


@dataclass(frozen=True)
class TraceQuery:
    reporting_application_id: str | None = field(default=None, kw_only=True)
    fallback_used: bool | None = field(default=None, kw_only=True)
    error_code: RequestError | None = field(default=None, kw_only=True)
    attempt_status: AttemptStatus | None = field(default=None, kw_only=True)
    attempt_error_code: AttemptError | None = field(default=None, kw_only=True)
    safety_flag: SafetyFlag | None = field(default=None, kw_only=True)
    start: datetime | None = None
    end: datetime | None = None
    model_id: str | None = None
    status: RequestStatus | None = None
    before: tuple[datetime, str] | None = None
    limit: int | None = None
    page_size: int | None = None
    recorded_before: datetime | None = None


class TraceStore(Protocol):
    def save(self, trace: RequestTrace) -> RequestTrace:
        """Atomically save a request and its attempts, or handle replay by ID."""
        ...

    def snapshot(self, scope: AppScope, query: TraceQuery = TraceQuery()) -> tuple[RequestTrace, ...]:
        """Read only traces for the authorized app scope."""
        ...

    def find(self, scope: AppScope, request_id: str) -> RequestTrace | None:
        """Find a request only within the authorized app scope."""
        ...


def classifier_model_identifier(model_name: str) -> str:
    """Convert a classifier model name into a valid F04/F05 Identifier."""
    sanitized = re.sub(r"[^A-Za-z0-9_-]", "-", model_name.strip())
    sanitized = sanitized.lstrip("_-") or "classifier"
    return f"classifier-{sanitized}"[:128]


_CLASSIFIER_CALL_STATUS: dict[str, AttemptStatus] = {
    "success": "success", "low_confidence": "success", "timeout": "timeout", "error": "error",
}


def classifier_call(
    trace: RoutingTrace, *, created_at: datetime, started_ms: float, model_id: str | None = None,
) -> RequestAttempt | None:
    """Lượt gọi classifier của F01 dưới dạng lượt gọi phụ; None khi classifier không được gọi."""
    status = _CLASSIFIER_CALL_STATUS.get(trace.classifier_status or "")
    if status is None:
        return None
    start = trace.classifier_started_ms if trace.classifier_started_ms is not None else started_ms
    end = trace.classifier_ended_ms if trace.classifier_ended_ms is not None else start
    return RequestAttempt(
        model_id=model_id or classifier_model_identifier(trace.classifier_model or "classifier"),
        attempt_number=1,
        dispatched_at=created_at + timedelta(milliseconds=max(0.0, start - started_ms)),
        status=status,
        latency_ms=max(0, int(end - start)),
        usage=trace.classifier_usage,
        error_code={"timeout": "ATTEMPT_TIMEOUT", "error": "PROVIDER_ERROR"}.get(status),
    )


def _matches_attempt(trace: RequestTrace, query: TraceQuery) -> bool:
    if query.attempt_status is None and query.attempt_error_code is None:
        if query.model_id is None:
            return True
        if trace.cache == "hit":
            return bool(trace.routing and trace.routing.actual_model == query.model_id)
        return any(call.model_id == query.model_id for call in trace.billable_calls)
    return any(
        (query.model_id is None or attempt.model_id == query.model_id)
        and (query.attempt_status is None or attempt.status == query.attempt_status)
        and (query.attempt_error_code is None or attempt.error_code == query.attempt_error_code)
        for attempt in trace.attempts
    )


class InMemoryTraceStore:
    """Fixture store. Publishes the request and all staged attempts together."""

    def __init__(self, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._traces: dict[str, RequestTrace] = {}
        self._recorded_at: dict[str, datetime] = {}
        self._clock = clock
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
            self._recorded_at[trace.id] = self._clock().astimezone(UTC)
            return recorded

    def _stage_attempts(self, attempts: tuple[RequestAttempt, ...]) -> Iterable[RequestAttempt]:
        return attempts

    def snapshot(self, scope: AppScope, query: TraceQuery = TraceQuery()) -> tuple[RequestTrace, ...]:
        with self._lock:
            rows = [
                trace
                for trace in self._traces.values()
                if (scope is None or trace.application_id in scope)
                and (query.reporting_application_id is None or query.reporting_application_id in (
                    trace.application_id, trace.reporting_application_id,
                ))
                and (query.start is None or trace.created_at >= query.start)
                and (query.end is None or trace.created_at < query.end)
                and (query.status is None or trace.status == query.status)
                and (query.fallback_used is None or trace.fallback_used == query.fallback_used)
                and (query.error_code is None or trace.error_code == query.error_code)
                and (query.safety_flag is None or query.safety_flag in trace.safety_flags)
                and _matches_attempt(trace, query)
                and (query.before is None or (trace.created_at, trace.id) < query.before)
                and (
                    query.recorded_before is None
                    or self._recorded_at.get(trace.id, trace.created_at) <= query.recorded_before
                )
            ]
        if query.limit is not None:
            rows.sort(key=lambda trace: (trace.created_at, trace.id), reverse=True)
        return tuple(rows[:query.limit])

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

    def __init__(self, prices: Iterable[ModelPrice], *, use_recorded_cost: bool = False) -> None:
        self._use_recorded_cost = use_recorded_cost
        self._by_model: dict[str, list[ModelPrice]] = defaultdict(list)
        for price in sorted(prices, key=lambda price: price.effective_from, reverse=True):
            self._by_model[price.model_id].append(price)

    def _price_attempt(self, attempt: RequestAttempt) -> RequestAttempt:
        if attempt.model_id == "jev-router" and attempt.estimated_cost_usd is not None:
            return attempt
        if self._use_recorded_cost and attempt.usage is not None and attempt.estimated_cost_usd is not None:
            return attempt
        for price in self._by_model.get(attempt.model_id, ()):
            if price.effective_from <= attempt.dispatched_at and (
                price.effective_to is None or attempt.dispatched_at < price.effective_to
            ):
                cost = None
                if attempt.usage is not None:
                    cost = (
                        attempt.usage.prompt_tokens * price.input_usd_per_million
                        + attempt.usage.completion_tokens * price.output_usd_per_million
                    ) / Decimal(1_000_000)
                return attempt.model_copy(update={"estimated_cost_usd": cost, "model_price_id": price.id})
        return attempt.model_copy(update={"estimated_cost_usd": None})

    def resolve(self) -> "VersionedPricing":
        return self

    def price_usage(self, model_id: str, usage: TokenUsage, dispatched_at: datetime) -> Decimal | None:
        """Giá của một lượng token nếu gửi cho model_id tại thời điểm đó; None khi thiếu giá hiệu lực."""
        probe = RequestAttempt(
            model_id=model_id, attempt_number=1, dispatched_at=dispatched_at, status="success", usage=usage,
        )
        # Bỏ qua chi phí đã ghi: đây là lượt giả định, luôn tính từ bảng giá.
        return self._price_attempt(probe).estimated_cost_usd

    def price_trace(self, trace: RequestTrace) -> RequestTrace:
        if trace.cache == "hit":
            return trace
        attempts = tuple(self._price_attempt(attempt) for attempt in trace.attempts)
        auxiliary_calls = tuple(self._price_attempt(call) for call in trace.auxiliary_calls)
        winning_attempt = _answer_attempt(trace, attempts)
        return trace.model_copy(
            update={
                "attempts": attempts,
                "auxiliary_calls": auxiliary_calls,
                "usage": winning_attempt.usage if winning_attempt else None,
                "estimated_cost_usd": _complete_cost(attempts + auxiliary_calls),
            }
        )


def _answer_attempt(trace: RequestTrace, attempts: tuple[RequestAttempt, ...]) -> RequestAttempt | None:
    """Lượt sinh đã trả câu trả lời của request thành công."""
    if trace.status != "success" or trace.routing is None:
        return None
    return next(
        (
            attempt
            for attempt in reversed(attempts)
            if attempt.status == "success" and attempt.model_id == trace.routing.actual_model
        ),
        None,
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
    recorded_before: datetime | None = None,
) -> tuple[RequestTrace, ...]:
    read_scope(caller, application_id)
    return store.snapshot(
        read_scope(caller),
        TraceQuery(start=start, end=end, model_id=model_id, recorded_before=recorded_before,
                   reporting_application_id=application_id),
    )


def _attempts_for(trace: RequestTrace, model_id: str | None) -> tuple[RequestAttempt, ...]:
    calls = trace.billable_calls
    return calls if model_id is None else tuple(call for call in calls if call.model_id == model_id)


def _measurements(
    groups: list[tuple[RequestAttempt, ...]],
    latency_samples: list[int | None],
    *, cache_hits: int = 0,
) -> MetricsMeasurements:
    attempts = [attempt for group in groups for attempt in group]
    usage = [attempt.usage for attempt in attempts if attempt.usage is not None]
    costs = [attempt.estimated_cost_usd for attempt in attempts if attempt.estimated_cost_usd is not None]
    complete_costs = [cost for group in groups if (cost := _complete_cost(group)) is not None]
    complete_costs.extend([Decimal(0)] * cache_hits)
    latencies = sorted(value for value in latency_samples if value is not None)
    count = len(latencies)
    return MetricsMeasurements(
        total_requests=len(groups),
        total_attempts=len(attempts),
        prompt_tokens=sum(u.prompt_tokens for u in usage) if usage else None,
        completion_tokens=sum(u.completion_tokens for u in usage) if usage else None,
        total_tokens=sum(u.total_tokens for u in usage) if usage else None,
        total_cost_usd=sum(costs, Decimal(0)) if costs or cache_hits else None,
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


ProviderLookup = Callable[[set[str]], dict[str, tuple[str, str]]]


def _daily_metrics(
    traces: tuple[RequestTrace, ...], groups: list[tuple[RequestAttempt, ...]],
) -> list[DailyMetrics]:
    days: dict[date, list[tuple[RequestTrace, tuple[RequestAttempt, ...]]]] = defaultdict(list)
    for trace, attempts in zip(traces, groups, strict=True):
        days[trace.created_at.date()].append((trace, attempts))
    result = []
    for day, rows in sorted(days.items()):
        data = _measurements(
            [attempts for _, attempts in rows], [trace.latency_ms for trace, _ in rows],
            cache_hits=sum(trace.cache == "hit" for trace, _ in rows),
        )
        result.append(DailyMetrics(
            date=day,
            total_requests=data.total_requests,
            total_cost_usd=data.total_cost_usd,
            total_tokens=data.total_tokens,
            error_rate=sum(trace.status == "error" for trace, _ in rows) / data.total_requests,
            p95_latency_ms=data.p95_latency_ms,
            coverage=data.coverage,
        ))
    return result


def _provider_metrics(
    groups: list[tuple[RequestAttempt, ...]], lookup: ProviderLookup,
) -> list[ProviderMetrics]:
    models = {attempt.model_id for group in groups for attempt in group}
    providers = lookup(models) if models else {}
    by_provider: dict[tuple[str | None, str | None], list[RequestAttempt]] = defaultdict(list)
    for group in groups:
        for attempt in group:
            by_provider[providers.get(attempt.model_id, (None, None))].append(attempt)
    result = []
    for (provider_id, provider_name), attempts in by_provider.items():
        measured = _measurements([tuple(attempts)], [])
        result.append(ProviderMetrics(
            provider_id=provider_id,
            provider_name=provider_name,
            total_attempts=measured.total_attempts,
            total_tokens=measured.total_tokens,
            total_cost_usd=measured.total_cost_usd,
            coverage=AttemptCoverage(tokens=measured.coverage.tokens, cost_attempts=measured.coverage.cost_attempts),
        ))
    return sorted(result, key=lambda item: (-item.total_attempts, item.provider_id or ""))


def _cache_metrics(traces: tuple[RequestTrace, ...]) -> CacheMetrics:
    counts = Counter(trace.cache for trace in traces)
    latencies = {status: [] for status in ("hit", "miss")}
    for trace in traces:
        if trace.cache in latencies and trace.latency_ms is not None:
            latencies[trace.cache].append(trace.latency_ms)

    def percentiles(samples: list[int]) -> CacheLatency:
        samples.sort()
        count = len(samples)
        return CacheLatency(
            p50_latency_ms=samples[(50 * count - 1) // 100] if count else None,
            p95_latency_ms=samples[(95 * count - 1) // 100] if count else None,
        )

    eligible = counts["hit"] + counts["miss"]
    return CacheMetrics(
        hits=counts["hit"], misses=counts["miss"], bypasses=counts["bypass"],
        hit_rate=counts["hit"] / eligible if eligible else None,
        hit_latency=percentiles(latencies["hit"]), miss_latency=percentiles(latencies["miss"]),
    )


def _routing_distribution(traces: tuple[RequestTrace, ...]) -> list[RoutingDistributionEntry]:
    counts = Counter(
        (
            trace.classification.difficulty if trace.classification else None,
            trace.routing.actual_model if trace.routing else None,
        )
        for trace in traces
    )
    order = {"easy": 0, "medium": 1, "hard": 2, None: 3}
    return [
        RoutingDistributionEntry(difficulty=difficulty, model_id=model_id, request_count=count)
        for (difficulty, model_id), count in sorted(
            counts.items(), key=lambda item: (order[item[0][0]], item[0][1] is None, item[0][1] or ""),
        )
    ]


def _cost_comparison(
    traces: tuple[RequestTrace, ...], pricing: VersionedPricing, compare_model_id: str | None,
) -> CostComparison:
    """So chi phí thật của routing với "luôn dùng một model" trên cùng request.

    ``traces`` đã được định giá. Cache hit bị loại vì không có token. Mỗi request cần chi phí thật đầy đủ
    (mọi lượt sinh, fallback và classifier) và usage của lượt trả lời; ước tính định giá usage đó bằng
    model được so, tại thời điểm dispatch của lượt trả lời.
    """
    eligible = [trace for trace in traces if trace.cache != "hit"]
    samples = [
        (trace.estimated_cost_usd, answer.usage, answer.dispatched_at)
        for trace in eligible
        if trace.estimated_cost_usd is not None
        and (answer := _answer_attempt(trace, trace.attempts)) is not None
        and answer.usage is not None
    ]
    candidates = sorted(
        {attempt.model_id for trace in traces for attempt in trace.attempts}
        | {trace.routing.actual_model for trace in traces if trace.routing and trace.routing.actual_model}
    )

    def priced(model_id: str) -> list[tuple[Decimal, Decimal, int]]:
        return [
            (actual, estimate, usage.total_tokens)
            for actual, usage, dispatched_at in samples
            if (estimate := pricing.price_usage(model_id, usage, dispatched_at)) is not None
        ]

    model_id = compare_model_id
    if model_id is None:
        # Mặc định: model đắt nhất theo giá hiệu lực bình quân mỗi token trên các request so được.
        unit_costs: dict[str, Decimal] = {}
        for candidate in candidates:
            candidate_rows = priced(candidate)
            tokens = sum(count for _, _, count in candidate_rows)
            if tokens:
                unit_costs[candidate] = sum(estimate for _, estimate, _ in candidate_rows) / tokens
        model_id = max(unit_costs, key=unit_costs.__getitem__) if unit_costs else None
    rows = priced(model_id) if model_id is not None else []
    return CostComparison(
        model_id=model_id,
        is_default=compare_model_id is None,
        candidate_model_ids=candidates,
        estimated_cost_usd=sum((estimate for _, estimate, _ in rows), Decimal(0)) if rows else None,
        actual_cost_usd=sum((actual for actual, _, _ in rows), Decimal(0)) if rows else None,
        coverage=MeasurementCoverage(available=len(rows), total=len(eligible)),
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
    recorded_before: datetime | None = None,
    provider_lookup: ProviderLookup | None = None,
    compare_model_id: str | None = None,
) -> MetricsSummary:
    resolved_pricing = pricing.resolve()
    if hasattr(store, "aggregate"):
        read_scope(caller, application_id)
        return store.aggregate(read_scope(caller), TraceQuery(reporting_application_id=application_id, start=start, end=end, model_id=model_id, recorded_before=recorded_before),
                               resolved_pricing, provider_lookup=provider_lookup, compare_model=compare_model_id)
    traces = _filtered_traces(store, caller, application_id, model_id, start, end, recorded_before=recorded_before)
    priced = tuple(resolved_pricing.price_trace(trace) for trace in traces)
    groups = [_attempts_for(trace, model_id) for trace in priced]
    classifier_calls = [
        call for trace in priced for call in trace.auxiliary_calls if model_id is None or call.model_id == model_id
    ]
    classifier_costs = [call.estimated_cost_usd for call in classifier_calls if call.estimated_cost_usd is not None]
    # 0 chỉ khi chắc chắn không có lượt classifier; có lượt mà thiếu giá, hoặc không có request, là N/A.
    classifier_cost = sum(classifier_costs, Decimal(0)) if classifier_costs or (traces and not classifier_calls) else None
    cache_metrics = _cache_metrics(traces)
    measurements = _measurements(groups, [trace.latency_ms for trace in traces], cache_hits=cache_metrics.hits)
    counts = Counter(trace.status for trace in traces)
    fallback_count = sum(trace.fallback_used for trace in traces)
    count = len(traces)
    distribution = Counter(trace.routing.actual_model if trace.routing else None for trace in traces)
    daily = _daily_metrics(traces, groups)
    return MetricsSummary(
        **measurements.model_dump(),
        classifier_cost_usd=classifier_cost,
        classifier_cost_coverage=MeasurementCoverage(available=len(classifier_costs), total=len(classifier_calls)),
        routing_distribution=_routing_distribution(traces),
        cost_comparison=_cost_comparison(priced, resolved_pricing, compare_model_id),
        cache=cache_metrics,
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
        daily_requests=[DailyRequests(date=day.date, total_requests=day.total_requests) for day in daily],
        daily_metrics=daily,
        provider_breakdown=_provider_metrics(groups, provider_lookup) if provider_lookup is not None else [],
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
    resolved_pricing = pricing.resolve()
    if hasattr(store, "aggregate"):
        read_scope(caller, application_id)
        return store.aggregate(read_scope(caller), TraceQuery(reporting_application_id=application_id, start=start, end=end, model_id=model_id),
                               resolved_pricing, quality=quality)
    traces = _filtered_traces(store, caller, application_id, model_id, start, end)
    groups: dict[str, list[tuple[RequestAttempt, ...]]] = defaultdict(list)
    apps: dict[str, set[str]] = defaultdict(set)
    for trace in traces:
        by_model: dict[str, list[RequestAttempt]] = defaultdict(list)
        for attempt in _attempts_for(resolved_pricing.price_trace(trace), model_id):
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
    fallback_used: bool | None = None,
    error_code: RequestError | None = None,
    attempt_status: AttemptStatus | None = None,
    attempt_error_code: AttemptError | None = None,
    safety_flag: SafetyFlag | None = None,
    cursor: str | None = None,
    limit: int = 25,
) -> RequestHistoryPage:
    read_scope(caller, application_id)
    scope = read_scope(caller)
    position = _decode_cursor(cursor) if cursor is not None else None
    rows = store.snapshot(
        scope,
        TraceQuery(
            start=start, end=end, model_id=model_id, status=status, before=position, limit=limit + 1, page_size=limit,
            fallback_used=fallback_used, error_code=error_code,
            attempt_status=attempt_status, attempt_error_code=attempt_error_code, safety_flag=safety_flag,
            reporting_application_id=application_id,
        ),
    )
    page = rows[:limit]
    next_cursor = None
    if len(rows) > len(page) and page:
        last = RequestCursor(created_at=page[-1].created_at, id=page[-1].id)
        next_cursor = urlsafe_b64encode(last.model_dump_json().encode()).decode()
    resolved_pricing = pricing.resolve()
    items = []
    for row in page:
        trace = resolved_pricing.price_trace(row)
        item = RequestHistoryItem.model_validate(trace, from_attributes=True)
        items.append(item.model_copy(update={
            "application_id": trace.reporting_application_id or trace.application_id,
            "recorded_cost_usd": trace.recorded_cost(),
        }))
    return RequestHistoryPage(items=items, next_cursor=next_cursor)


def get_trace(
    store: TraceStore,
    caller: CallerContext | None,
    pricing: VersionedPricing,
    request_id: str,
) -> RequestTrace:
    trace = store.find(read_scope(caller), request_id)
    if trace is None:
        raise NotFoundError
    return pricing.resolve().price_trace(trace)


_SYSTEM_CALLER = CallerContext(role="platform_admin")


def first_window_start(effective_from: datetime, size_hours: int) -> datetime:
    """Earliest UTC window start >= effective_from aligned to 1h or 24h boundaries."""
    ts = effective_from.astimezone(UTC)
    floored = ts.replace(minute=0, second=0, microsecond=0)
    if size_hours == 24:
        floored = floored.replace(hour=0)
    return floored if floored == ts else floored + timedelta(hours=size_hours)


def pending_windows(
    *,
    size_hours: int,
    latest_end: datetime,
    checkpoint_end: datetime | None,
    earliest_effective_from: datetime | None,
    max_lookback_days: int = 30,
) -> list[tuple[datetime, datetime]]:
    """Return closed UTC windows [start, end) to evaluate in ascending chronological order."""
    step = timedelta(hours=size_hours)
    floor_start = latest_end - timedelta(days=max_lookback_days)
    if checkpoint_end is not None:
        cursor = max(checkpoint_end.astimezone(UTC), floor_start)
    elif earliest_effective_from is not None:
        cursor = max(first_window_start(earliest_effective_from, size_hours), floor_start)
    else:
        return []
    windows: list[tuple[datetime, datetime]] = []
    while cursor + step <= latest_end:
        windows.append((cursor, cursor + step))
        cursor += step
    return windows


class AlertMonitor:
    """In-memory rule versions and evaluations for the F04 fixture."""

    def __init__(
        self,
        store: TraceStore,
        pricing: VersionedPricing,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        late_grace_minutes: int = 0,
        catch_up: bool = False,
    ) -> None:
        self._store = store
        self._pricing = pricing
        self._clock = clock
        self._late_grace_minutes = late_grace_minutes
        self._catch_up = catch_up
        self._thresholds: dict[str, list[AlertThreshold]] = {}
        self._alerts: dict[tuple[str, int, datetime], Alert] = {}
        self._checkpoints: dict[int, datetime] = {}
        self._lock = Lock()

    def _now(self) -> datetime:
        now = self._clock()
        if now.utcoffset() is None:
            raise ValueError("The alert clock must return an aware datetime")
        return now.astimezone(UTC)

    def create(self, config: AlertThresholdConfig) -> AlertThreshold:
        with self._lock:
            threshold = AlertThreshold(
                **config.model_dump(),
                id=uuid4().hex,
                version=1,
                effective_from=self._now(),
            )
            self._thresholds[threshold.id] = [threshold]
            return threshold

    def update(self, threshold_id: str, patch: AlertThresholdPatch) -> AlertThreshold:
        with self._lock:
            history = self._thresholds.get(threshold_id)
            if history is None:
                raise NotFoundError
            current = history[-1]
            changes = patch.model_dump(exclude_unset=True)
            if all(value == getattr(current, field) for field, value in changes.items()):
                return current
            changed = current.model_copy(
                update={
                    **changes,
                    "version": current.version + 1,
                    "effective_from": max(self._now(), current.effective_from),
                }
            )
            history.append(changed)
            return changed

    def list_thresholds(self) -> tuple[AlertThreshold, ...]:
        with self._lock:
            return tuple(versions[-1] for versions in self._thresholds.values())

    def list_alerts(
        self,
        caller: CallerContext | None,
        application_id: str | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[Alert, ...]:
        scope = read_scope(caller, application_id)
        with self._lock:
            alerts = (
                item
                for item in self._alerts.values()
                if (scope is None or item.application_id in scope)
                and (start is None or item.window_end > start)
                and (end is None or item.window_start < end)
            )
            return tuple(sorted(alerts, key=lambda item: (item.window_end, item.id), reverse=True))

    def evaluate(self) -> tuple[Alert, ...]:
        """Evaluate all closed UTC windows that passed the grace period, catching up from checkpoint."""
        with self._lock:
            now = self._now()
            grace = timedelta(minutes=self._late_grace_minutes)
            eligible = now - grace
            hour_end = eligible.replace(minute=0, second=0, microsecond=0)
            day_end = hour_end.replace(hour=0)
            created: list[Alert] = []
            summaries: dict[tuple[str | None, datetime, datetime], MetricsSummary] = {}
            resolved_pricing = self._pricing.resolve()
            all_versions = [v for versions in self._thresholds.values() for v in versions]
            for size, latest_end in ((1, hour_end), (24, day_end)):
                if self._catch_up:
                    matching = [v.effective_from for v in all_versions if v.window_hours == size]
                    earliest = min(matching) if matching else None
                    windows = pending_windows(
                        size_hours=size,
                        latest_end=latest_end,
                        checkpoint_end=self._checkpoints.get(size),
                        earliest_effective_from=earliest,
                    )
                else:
                    windows = [(latest_end - timedelta(hours=size), latest_end)]
                for start, end in windows:
                    for versions in self._thresholds.values():
                        rule = next((version for version in reversed(versions) if version.effective_from <= start), None)
                        if rule is None or not rule.enabled or rule.window_hours != size:
                            continue
                        key = (rule.id, rule.version, start)
                        if key in self._alerts:
                            continue
                        scope_window = (rule.application_id, start, end)
                        if scope_window not in summaries:
                            summaries[scope_window] = metrics_summary(
                                self._store,
                                _SYSTEM_CALLER,
                                resolved_pricing,
                                application_id=rule.application_id,
                                start=start,
                                end=end,
                                recorded_before=end + grace if self._late_grace_minutes else None,
                            )
                        value = _alert_measurement(rule, summaries[scope_window])
                        if value is None or value <= rule.threshold:
                            continue
                        alert = Alert(
                            id=uuid4().hex,
                            threshold_id=rule.id,
                            threshold_version=rule.version,
                            metric=rule.metric,
                            application_id=rule.application_id,
                            threshold=rule.threshold,
                            measured_value=value,
                            window_start=start,
                            window_end=end,
                            created_at=now,
                        )
                        self._alerts[key] = alert
                        created.append(alert)
                if windows:
                    self._checkpoints[size] = latest_end
            return tuple(created)


def _alert_measurement(rule: AlertThreshold, summary: MetricsSummary) -> Decimal | None:
    if not summary.total_requests:
        return None
    if rule.metric == "total_cost_usd":
        coverage = summary.coverage.cost_requests
        return summary.total_cost_usd if coverage.available == coverage.total else None
    if summary.coverage.latency.available == summary.total_requests and summary.p95_latency_ms is not None:
        return Decimal(summary.p95_latency_ms)
    return None
