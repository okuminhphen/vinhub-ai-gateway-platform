"""Durable F04 metadata, pricing, alerts, quality and retention on PostgreSQL."""

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from psycopg import Connection, Error, sql
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.db import open_postgres
from src.models.observability import (
    Alert,
    AlertThreshold,
    AlertThresholdConfig,
    AlertThresholdPatch,
    ModelPrice,
    QualityScore,
    RequestTrace,
)
from src.services.observability import (
    _SYSTEM_CALLER,
    TraceConflictError,
    TraceQuery,
    TraceStore,
    TraceWriteError,
    VersionedPricing,
    _alert_measurement,
    metrics_summary,
)
from src.services.observability_access import AppScope, CallerContext, NotFoundError, read_scope

DEFAULT_RETENTION_DAYS = 30
DEFAULT_LATE_GRACE_MINUTES = 10

_INSERT_REQUEST = """
    INSERT INTO requests (
        id, application_id, created_at, status, task_type, difficulty, confidence,
        selected_model_id, actual_model_id, policy_version_id, routing_reason, fallback_models,
        fallback_used, pii_masked_count, latency_ms, cost_usd, error_code,
        prompt_tokens, completion_tokens, total_tokens
    ) VALUES (
        %(id)s, %(application_id)s, %(created_at)s, %(status)s, %(task_type)s, %(difficulty)s, %(confidence)s,
        %(selected_model)s, %(actual_model)s, %(policy_version)s, %(reason)s, %(fallback_models)s,
        %(fallback_used)s, %(pii_masked_count)s, %(latency_ms)s, %(estimated_cost_usd)s, %(error_code)s,
        %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s
    ) ON CONFLICT (id) DO NOTHING RETURNING id
"""
_INSERT_ATTEMPT = """
    INSERT INTO request_attempts (
        request_id, attempt_number, model_id, dispatched_at, status, latency_ms, error_code,
        prompt_tokens, completion_tokens, total_tokens, cost_usd, model_price_id
    ) VALUES (
        %(request_id)s, %(attempt_number)s, %(model_id)s, %(dispatched_at)s, %(status)s, %(latency_ms)s,
        %(error_code)s, %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s, %(estimated_cost_usd)s, %(model_price_id)s
    )
"""
_SELECT = sql.SQL("""
    WITH scoped_requests AS (
        SELECT r.* FROM requests r
        WHERE {where}
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT %s
    )
    SELECT r.*, COALESCE((
        SELECT jsonb_agg(
            to_jsonb(a) || jsonb_build_object('estimated_cost_usd', a.cost_usd::text)
            ORDER BY a.attempt_number
        )
        FROM request_attempts a WHERE a.request_id = r.id
    ), '[]'::jsonb) AS attempts
    FROM scoped_requests r ORDER BY r.created_at DESC, r.id DESC
""")
_TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")


def _read_usage(row: DictRow) -> dict | None:
    return None if row["total_tokens"] is None else {name: row[name] for name in _TOKEN_FIELDS}


def _decode_trace(row: DictRow) -> RequestTrace:
    classification = None
    if row["task_type"] is not None:
        classification = {name: row[name] for name in ("task_type", "difficulty", "confidence")}
    routing = None
    if row["selected_model_id"] is not None:
        routing = {
            "selected_model": row["selected_model_id"],
            "actual_model": row["actual_model_id"],
            "policy_version": row["policy_version_id"],
            "reason": row["routing_reason"],
            "fallback_models": row["fallback_models"] or (),
        }
    return RequestTrace.model_validate({
        **row,
        "classification": classification,
        "routing": routing,
        "usage": _read_usage(row),
        "estimated_cost_usd": row["cost_usd"],
        "attempts": [{**attempt, "usage": _read_usage(attempt)} for attempt in row["attempts"]],
    })


def _utc_now(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    if now.utcoffset() is None:
        raise ValueError("The clock must return an aware datetime")
    return now.astimezone(UTC)


class PostgresTraceStore:
    def __init__(self, url: str):
        self._url = url

    def save(self, trace: RequestTrace) -> RequestTrace:
        payload = trace.model_dump()
        classification = payload.pop("classification") or dict.fromkeys(("task_type", "difficulty", "confidence"))
        routing = payload.pop("routing") or dict.fromkeys(("selected_model", "actual_model", "policy_version", "reason"))
        routing["fallback_models"] = Jsonb(routing["fallback_models"]) if "fallback_models" in routing else None
        usage = payload.pop("usage") or dict.fromkeys(_TOKEN_FIELDS)
        attempts = payload.pop("attempts")
        try:
            with open_postgres(self._url) as conn:
                inserted = conn.execute(_INSERT_REQUEST, payload | classification | routing | usage).fetchone()
                if inserted is None:
                    copies = self._read(conn, None, TraceQuery(limit=1), request_id=trace.id)
                    if not copies or copies[0] != trace:
                        raise TraceConflictError("Conflicting trace for an existing request ID")
                    return copies[0]
                with conn.cursor() as cursor:
                    cursor.executemany(
                        _INSERT_ATTEMPT,
                        [dict(attempt, request_id=trace.id) | (attempt["usage"] or dict.fromkeys(_TOKEN_FIELDS))
                         for attempt in attempts],
                    )
        except Error:
            # Do not expose SQL diagnostics, connection settings or invalid metadata to callers.
            raise TraceWriteError("Could not commit request and attempts") from None
        return trace

    def snapshot(self, scope: AppScope, query: TraceQuery = TraceQuery()) -> tuple[RequestTrace, ...]:
        with open_postgres(self._url) as conn:
            return self._read(conn, scope, query)

    def find(self, scope: AppScope, request_id: str) -> RequestTrace | None:
        with open_postgres(self._url) as conn:
            rows = self._read(conn, scope, TraceQuery(limit=1), request_id=request_id)
        return rows[0] if rows else None

    def purge_expired(
        self, now: datetime | None = None, *, retention_days: int = DEFAULT_RETENTION_DAYS
    ) -> int:
        """Delete requests (and cascaded attempts) older than retention_days UTC (T030/T032)."""
        cutoff = (now.astimezone(UTC) if now is not None else datetime.now(UTC)) - timedelta(days=retention_days)
        with open_postgres(self._url) as conn:
            deleted = conn.execute("DELETE FROM requests WHERE created_at < %s", (cutoff,)).rowcount
        return int(deleted or 0)

    @staticmethod
    def _read(
        conn: Connection[DictRow], scope: AppScope, query: TraceQuery, *, request_id: str | None = None
    ) -> tuple[RequestTrace, ...]:
        predicates: list[sql.SQL] = []
        params: list[object] = []
        filters = (
            (None if scope is None else sorted(scope), "r.application_id = ANY(%s::text[])"),
            (request_id, "r.id = %s"),
            (query.start, "r.created_at >= %s"),
            (query.end, "r.created_at < %s"),
            (query.recorded_before, "r.recorded_at <= %s"),
            (query.status, "r.status = %s"),
            (query.model_id, "EXISTS (SELECT 1 FROM request_attempts a WHERE a.request_id = r.id AND a.model_id = %s)"),
        )
        for value, predicate in filters:
            if value is not None:
                predicates.append(sql.SQL(predicate))
                params.append(value)
        if query.before is not None:
            predicates.append(sql.SQL("(r.created_at, r.id) < (%s, %s)"))
            params.extend(query.before)
        where = sql.SQL(" AND ").join(predicates) if predicates else sql.SQL("true")
        rows = conn.execute(_SELECT.format(where=where), [*params, query.limit])
        return tuple(_decode_trace(row) for row in rows)


def load_postgres_prices(url: str) -> tuple[ModelPrice, ...]:
    """Read F03 versioned model_prices as half-open [effective_from, next) intervals."""
    with open_postgres(url) as conn:
        rows = conn.execute("""
            SELECT id, model_id, effective_from, price_in, price_out
            FROM model_prices
            ORDER BY model_id, effective_from ASC, id ASC
        """).fetchall()
    by_model: dict[str, list[DictRow]] = defaultdict(list)
    for row in rows:
        by_model[row["model_id"]].append(row)
    prices: list[ModelPrice] = []
    for model_id, model_rows in by_model.items():
        for index, row in enumerate(model_rows):
            effective_to = model_rows[index + 1]["effective_from"] if index + 1 < len(model_rows) else None
            if row["price_in"] is None or row["price_out"] is None:
                continue
            prices.append(
                ModelPrice(
                    id=row["id"],
                    model_id=model_id,
                    effective_from=row["effective_from"],
                    effective_to=effective_to,
                    input_usd_per_million=row["price_in"],
                    output_usd_per_million=row["price_out"],
                )
            )
    return tuple(prices)


class PostgresVersionedPricing(VersionedPricing):
    """Dynamic F03 pricing view backed by PostgreSQL model_prices."""

    def __init__(self, url: str, *, use_recorded_cost: bool = True) -> None:
        super().__init__((), use_recorded_cost=use_recorded_cost)
        self._url = url

    def resolve(self) -> VersionedPricing:
        return VersionedPricing(load_postgres_prices(self._url), use_recorded_cost=self._use_recorded_cost)

    def price_trace(self, trace: RequestTrace) -> RequestTrace:
        return self.resolve().price_trace(trace)


def _decode_threshold(row: DictRow) -> AlertThreshold:
    return AlertThreshold(
        id=row["id"],
        metric=row["metric"],
        application_id=row["application_id"],
        threshold=row["threshold"],
        window_hours=row["window_hours"],
        enabled=row["enabled"],
        version=row["version"],
        effective_from=row["effective_from"],
    )


def _decode_alert(row: DictRow) -> Alert:
    return Alert(
        id=row["id"],
        threshold_id=row["threshold_id"],
        threshold_version=row["threshold_version"],
        metric=row["metric"],
        application_id=row["application_id"],
        threshold=row["threshold"],
        measured_value=row["measured_value"],
        window_start=row["window_start"],
        window_end=row["window_end"],
        created_at=row["created_at"],
    )


class PostgresAlertMonitor:
    """Durable F04 alert threshold versions, evaluations (T030/T031) and retention (T032)."""

    def __init__(
        self,
        url: str,
        store: TraceStore,
        pricing: VersionedPricing,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        late_grace_minutes: int = DEFAULT_LATE_GRACE_MINUTES,
    ) -> None:
        self._url = url
        self._store = store
        self._pricing = pricing
        self._clock = clock
        self._late_grace_minutes = late_grace_minutes

    def create(self, config: AlertThresholdConfig) -> AlertThreshold:
        now = _utc_now(self._clock)
        threshold_id = uuid4().hex
        with open_postgres(self._url) as conn:
            conn.execute(
                """
                INSERT INTO alert_thresholds (id, metric, application_id, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (threshold_id, config.metric, config.application_id, now),
            )
            conn.execute(
                """
                INSERT INTO alert_threshold_versions (
                    threshold_id, version, threshold, window_hours, enabled, effective_from
                ) VALUES (%s, 1, %s, %s, %s, %s)
                """,
                (threshold_id, config.threshold, config.window_hours, config.enabled, now),
            )
        return AlertThreshold(
            **config.model_dump(),
            id=threshold_id,
            version=1,
            effective_from=now,
        )

    def update(self, threshold_id: str, patch: AlertThresholdPatch) -> AlertThreshold:
        now = _utc_now(self._clock)
        changes = patch.model_dump(exclude_unset=True)
        with open_postgres(self._url) as conn:
            row = conn.execute(
                """
                SELECT t.id, t.metric, t.application_id,
                       v.version, v.threshold, v.window_hours, v.enabled, v.effective_from
                FROM alert_thresholds t
                JOIN alert_threshold_versions v ON v.threshold_id = t.id
                WHERE t.id = %s
                ORDER BY v.version DESC
                LIMIT 1
                FOR UPDATE OF t
                """,
                (threshold_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError
            current = _decode_threshold(row)
            if all(value == getattr(current, field) for field, value in changes.items()):
                return current
            changed = current.model_copy(
                update={
                    **changes,
                    "version": current.version + 1,
                    "effective_from": max(now, current.effective_from),
                }
            )
            conn.execute(
                """
                INSERT INTO alert_threshold_versions (
                    threshold_id, version, threshold, window_hours, enabled, effective_from
                ) VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    changed.id,
                    changed.version,
                    changed.threshold,
                    changed.window_hours,
                    changed.enabled,
                    changed.effective_from,
                ),
            )
            return changed

    def list_thresholds(self) -> tuple[AlertThreshold, ...]:
        with open_postgres(self._url) as conn:
            rows = conn.execute("""
                SELECT DISTINCT ON (t.id)
                       t.id, t.metric, t.application_id,
                       v.version, v.threshold, v.window_hours, v.enabled, v.effective_from
                FROM alert_thresholds t
                JOIN alert_threshold_versions v ON v.threshold_id = t.id
                ORDER BY t.id, v.version DESC
            """).fetchall()
        return tuple(_decode_threshold(row) for row in rows)

    def list_alerts(
        self,
        caller: CallerContext | None,
        application_id: str | None = None,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[Alert, ...]:
        scope = read_scope(caller, application_id)
        predicates: list[sql.SQL] = []
        params: list[object] = []
        if scope is not None:
            predicates.append(sql.SQL("application_id = ANY(%s::text[])"))
            params.append(sorted(scope))
        if start is not None:
            predicates.append(sql.SQL("window_end > %s"))
            params.append(start)
        if end is not None:
            predicates.append(sql.SQL("window_start < %s"))
            params.append(end)
        where = sql.SQL(" AND ").join(predicates) if predicates else sql.SQL("true")
        query = sql.SQL("SELECT * FROM alerts WHERE {where} ORDER BY window_end DESC, id DESC").format(where=where)
        with open_postgres(self._url) as conn:
            rows = conn.execute(query, params).fetchall()
        return tuple(_decode_alert(row) for row in rows)

    def evaluate(self) -> tuple[Alert, ...]:
        """Evaluate closed UTC windows that passed the T030 late-data grace period."""
        now = _utc_now(self._clock)
        grace = timedelta(minutes=self._late_grace_minutes)
        eligible = now - grace
        hour_end = eligible.replace(minute=0, second=0, microsecond=0)
        day_end = hour_end.replace(hour=0)
        resolved_pricing = self._pricing.resolve()

        with open_postgres(self._url) as conn:
            conn.execute("SELECT pg_advisory_xact_lock(135, 4)")
            rows = conn.execute("""
                SELECT t.id, t.metric, t.application_id,
                       v.version, v.threshold, v.window_hours, v.enabled, v.effective_from
                FROM alert_thresholds t
                JOIN alert_threshold_versions v ON v.threshold_id = t.id
                ORDER BY t.id, v.version ASC
            """).fetchall()
            by_threshold: dict[str, list[AlertThreshold]] = defaultdict(list)
            for row in rows:
                by_threshold[row["id"]].append(_decode_threshold(row))

            created: list[Alert] = []
            summaries: dict[tuple[str | None, datetime, datetime], object] = {}
            for versions in by_threshold.values():
                for size, end in ((1, hour_end), (24, day_end)):
                    start = end - timedelta(hours=size)
                    rule = next((version for version in reversed(versions) if version.effective_from <= start), None)
                    if rule is None or not rule.enabled or rule.window_hours != size:
                        continue
                    exists = conn.execute(
                        """
                        SELECT 1 FROM alerts
                        WHERE threshold_id = %s AND threshold_version = %s AND window_start = %s
                        """,
                        (rule.id, rule.version, start),
                    ).fetchone()
                    if exists is not None:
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
                            recorded_before=end + grace,
                        )
                    value = _alert_measurement(rule, summaries[scope_window])
                    if value is None or value <= rule.threshold:
                        continue
                    alert_id = uuid4().hex
                    inserted = conn.execute(
                        """
                        INSERT INTO alerts (
                            id, threshold_id, threshold_version, metric, application_id,
                            threshold, measured_value, window_start, window_end, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (threshold_id, threshold_version, window_start) DO NOTHING
                        RETURNING *
                        """,
                        (
                            alert_id,
                            rule.id,
                            rule.version,
                            rule.metric,
                            rule.application_id,
                            rule.threshold,
                            value,
                            start,
                            end,
                            now,
                        ),
                    ).fetchone()
                    if inserted is not None:
                        created.append(_decode_alert(inserted))
            return tuple(created)

    def purge_expired(
        self, now: datetime | None = None, *, retention_days: int = DEFAULT_RETENTION_DAYS
    ) -> int:
        """Delete alerts older than retention_days UTC; threshold versions remain preserved (T030/T032)."""
        cutoff = (now.astimezone(UTC) if now is not None else _utc_now(self._clock)) - timedelta(days=retention_days)
        with open_postgres(self._url) as conn:
            deleted = conn.execute("DELETE FROM alerts WHERE created_at < %s", (cutoff,)).rowcount
        return int(deleted or 0)


class PostgresQualityStore:
    """Durable F05 -> F04 quality observations scoped by application and model (T029/T041)."""

    def __init__(self, url: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._url = url
        self._clock = clock

    def save_observation(
        self,
        *,
        source: str,
        application_id: str,
        model_id: str,
        score: float,
        strategy: str,
        rubric_version: str,
        dataset_version: str,
        evaluated_at: datetime,
        valid_until: datetime,
    ) -> QualityScore:
        now = _utc_now(self._clock)
        with open_postgres(self._url) as conn:
            conn.execute(
                """
                INSERT INTO f04_quality_observations (
                    source, application_id, model_id, score, strategy,
                    rubric_version, dataset_version, evaluated_at, published_at, valid_until, revoked_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)
                ON CONFLICT (source) DO UPDATE SET
                    score = EXCLUDED.score,
                    strategy = EXCLUDED.strategy,
                    rubric_version = EXCLUDED.rubric_version,
                    dataset_version = EXCLUDED.dataset_version,
                    evaluated_at = EXCLUDED.evaluated_at,
                    published_at = EXCLUDED.published_at,
                    valid_until = EXCLUDED.valid_until,
                    revoked_at = NULL
                """,
                (
                    source,
                    application_id,
                    model_id,
                    score,
                    strategy,
                    rubric_version,
                    dataset_version,
                    evaluated_at.astimezone(UTC),
                    now,
                    valid_until.astimezone(UTC),
                ),
            )
        return QualityScore(application_id=application_id, model_id=model_id, score=score, source=source)

    def revoke_observation(self, source: str, now: datetime | None = None) -> bool:
        revoked_at = now.astimezone(UTC) if now is not None else _utc_now(self._clock)
        with open_postgres(self._url) as conn:
            updated = conn.execute(
                "UPDATE f04_quality_observations SET revoked_at = %s WHERE source = %s AND revoked_at IS NULL",
                (revoked_at, source),
            ).rowcount
        return bool(updated)

    def list_active(self, scope: AppScope, now: datetime | None = None) -> tuple[QualityScore, ...]:
        """Return latest valid, non-revoked quality score per (application_id, model_id) in scope."""
        at = now.astimezone(UTC) if now is not None else _utc_now(self._clock)
        predicates = [sql.SQL("revoked_at IS NULL"), sql.SQL("valid_until > %s")]
        params: list[object] = [at]
        if scope is not None:
            predicates.append(sql.SQL("application_id = ANY(%s::text[])"))
            params.append(sorted(scope))
        where = sql.SQL(" AND ").join(predicates)
        query = sql.SQL("""
            SELECT DISTINCT ON (application_id, model_id)
                   application_id, model_id, score, source
            FROM f04_quality_observations
            WHERE {where}
            ORDER BY application_id, model_id, evaluated_at DESC, published_at DESC, source DESC
        """).format(where=where)
        with open_postgres(self._url) as conn:
            rows = conn.execute(query, params).fetchall()
        return tuple(
            QualityScore(
                application_id=row["application_id"],
                model_id=row["model_id"],
                score=float(row["score"]),
                source=row["source"],
            )
            for row in rows
        )
