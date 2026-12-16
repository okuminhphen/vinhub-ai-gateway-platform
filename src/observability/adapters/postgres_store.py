"""Durable F04 metadata, pricing, alerts (catch-up), F05 quality resolution and retention on PostgreSQL."""

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from logging import getLogger
from uuid import uuid4

from psycopg import Connection, Error, sql
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.core.db import open_postgres
from src.evaluation.adapters.postgres_experiments import settle_trace
from src.evaluation.quality import observation_matches_policy
from src.models.evaluation import QualityObservation, QualityPublicationPolicy, content_hash
from src.models.observability import (
    Alert,
    AlertThreshold,
    AlertThresholdConfig,
    AlertThresholdPatch,
    ModelPrice,
    QualityScore,
    RequestTrace,
)
from src.models.policy import Model, Provider
from src.observability.access import AppScope, CallerContext, NotFoundError, read_scope
from src.observability.adapters.postgres_metrics import aggregate, report_timeout
from src.observability.alert_delivery import enqueue_alert
from src.observability.service import (
    _SYSTEM_CALLER,
    TraceConflictError,
    TraceQuery,
    TraceStore,
    TraceWriteError,
    VersionedPricing,
    _alert_measurement,
    metrics_summary,
    pending_windows,
)
from src.policy.catalog import catalog_revision

logger = getLogger(__name__)

DEFAULT_RETENTION_DAYS = 30
DEFAULT_LATE_GRACE_MINUTES = 10

_INSERT_REQUEST = """
    INSERT INTO requests (
        id, application_id, created_at, status, task_type, difficulty, confidence,
        selected_model_id, actual_model_id, policy_version_id, routing_reason, fallback_models,
        fallback_used, pii_masked_count, latency_ms, cost_usd, error_code,
        prompt_tokens, completion_tokens, total_tokens, cache, cache_bypass_reason, cache_source_request_id,
        safety_flags, experiment, routing_decision
    ) VALUES (
        %(id)s, %(application_id)s, %(created_at)s, %(status)s, %(task_type)s, %(difficulty)s, %(confidence)s,
        %(selected_model)s, %(actual_model)s, %(policy_version)s, %(reason)s, %(fallback_models)s,
        %(fallback_used)s, %(pii_masked_count)s, %(latency_ms)s, %(estimated_cost_usd)s, %(error_code)s,
        %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s,
        %(cache)s, %(cache_bypass_reason)s, %(cache_source_request_id)s,
        %(safety_flags)s::text[], %(experiment)s, %(routing_decision)s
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
_INSERT_AUXILIARY_CALL = """
    INSERT INTO request_auxiliary_calls (
        request_id, attempt_number, model_id, dispatched_at, status, latency_ms, error_code,
        prompt_tokens, completion_tokens, total_tokens, cost_usd
    ) VALUES (
        %(request_id)s, %(attempt_number)s, %(model_id)s, %(dispatched_at)s, %(status)s, %(latency_ms)s,
        %(error_code)s, %(prompt_tokens)s, %(completion_tokens)s, %(total_tokens)s, %(estimated_cost_usd)s
    )
"""
_SELECT = sql.SQL("""
    WITH scoped_requests AS MATERIALIZED (
        SELECT r.* FROM requests r
        WHERE {where}
        ORDER BY r.created_at DESC, r.id DESC
        LIMIT %s
    )
    , page AS (
        SELECT s.*, row_number() OVER (ORDER BY created_at DESC,id DESC) AS position FROM scoped_requests s
    )
    SELECT r.*, COALESCE((
        SELECT jsonb_agg(
            to_jsonb(a) || jsonb_build_object('estimated_cost_usd', a.cost_usd::text)
            ORDER BY a.attempt_number
        )
        FROM request_attempts a WHERE a.request_id = r.id AND r.position <= %s
    ), '[]'::jsonb) AS attempts, COALESCE((
        SELECT jsonb_agg(
            to_jsonb(x) || jsonb_build_object('estimated_cost_usd', x.cost_usd::text)
            ORDER BY x.attempt_number
        )
        FROM request_auxiliary_calls x WHERE x.request_id = r.id AND r.position <= %s
    ), '[]'::jsonb) AS auxiliary_calls
    FROM page r ORDER BY r.created_at DESC, r.id DESC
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
        "auxiliary_calls": [{**call, "usage": _read_usage(call)} for call in row["auxiliary_calls"]],
    })


def _utc_now(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    if now.utcoffset() is None:
        raise ValueError("The clock must return an aware datetime")
    return now.astimezone(UTC)


class PostgresTraceStore:
    def __init__(self, url: str):
        self._url = url

    @staticmethod
    def _insert(conn, trace: RequestTrace) -> RequestTrace:
        payload = trace.model_dump()
        classification = payload.pop("classification") or dict.fromkeys(("task_type", "difficulty", "confidence"))
        routing = payload.pop("routing") or dict.fromkeys(("selected_model", "actual_model", "policy_version", "reason"))
        routing["fallback_models"] = Jsonb(routing["fallback_models"]) if "fallback_models" in routing else None
        usage = payload.pop("usage") or dict.fromkeys(_TOKEN_FIELDS)
        payload["experiment"] = Jsonb(payload["experiment"]) if trace.experiment else None
        payload["routing_decision"] = Jsonb(payload["routing_decision"]) if trace.routing_decision else None
        attempts = payload.pop("attempts")
        auxiliary_calls = payload.pop("auxiliary_calls")
        payload["safety_flags"] = list(payload["safety_flags"])  # psycopg đổi list thành mảng, tuple thành record
        inserted = conn.execute(_INSERT_REQUEST, payload | classification | routing | usage).fetchone()
        if inserted is None:
            copies = PostgresTraceStore._read(conn, None, TraceQuery(limit=1), request_id=trace.id)
            if not copies or copies[0].model_dump() != trace.model_dump():
                raise TraceConflictError("Conflicting trace for an existing request ID")
            return copies[0]
        with conn.cursor() as cursor:
            cursor.executemany(
                _INSERT_ATTEMPT,
                [dict(attempt, request_id=trace.id) | (attempt["usage"] or dict.fromkeys(_TOKEN_FIELDS))
                 for attempt in attempts],
            )
            if auxiliary_calls:
                cursor.executemany(
                    _INSERT_AUXILIARY_CALL,
                    [dict(call, request_id=trace.id) | (call["usage"] or dict.fromkeys(_TOKEN_FIELDS))
                     for call in auxiliary_calls],
                )
        return trace

    def save_batch(self, records):
        try:
            with open_postgres(self._url) as conn:
                for trace in records:
                    self._insert(conn, trace)
        except Error:
            raise TraceWriteError("Could not commit request and attempts") from None
        for trace in records:
            self._settle(trace)

    def save(self, trace: RequestTrace) -> RequestTrace:
        self.save_batch([trace])
        return trace

    def _settle(self, trace):
        if trace.experiment is not None:
            try:
                with open_postgres(self._url) as conn:
                    settle_trace(conn, trace)
            except Exception as exc:
                # Trace and provider result have already succeeded. Recovery can reconcile the ledger.
                code = getattr(exc, "sqlstate", None) or type(exc).__name__
                logger.warning("routing_experiment_settlement_failed code=%s", code)

    def aggregate(self, scope, query, pricing, **kwargs):
        return aggregate(self._url, scope, query, pricing, **kwargs)

    def snapshot(self, scope: AppScope, query: TraceQuery = TraceQuery()) -> tuple[RequestTrace, ...]:
        with open_postgres(self._url) as conn:
            report_timeout(conn)
            return self._read(conn, scope, query)

    def find(self, scope: AppScope, request_id: str) -> RequestTrace | None:
        with open_postgres(self._url) as conn:
            report_timeout(conn)
            rows = self._read(conn, scope, TraceQuery(limit=1), request_id=request_id)
        return rows[0] if rows else None

    def application_exists(self, application_id: str) -> bool:
        with open_postgres(self._url) as conn:
            return conn.execute(
                "SELECT 1 FROM trace_applications WHERE id = %s", (application_id,),
            ).fetchone() is not None

    def retired_applications(self, user_id: str | None) -> dict[str, str]:
        with open_postgres(self._url) as conn:
            rows = conn.execute("""
                SELECT a.id, a.name FROM trace_applications a
                WHERE a.retired_at IS NOT NULL
                  AND (%s::text IS NULL OR EXISTS (
                      SELECT 1 FROM trace_application_readers r
                      WHERE r.application_id = a.id AND r.user_id = %s
                  ))
                ORDER BY a.name, a.id
                """, (user_id, user_id))
            return {row["id"]: row["name"] for row in rows}

    def providers_for_models(self, model_ids: set[str]) -> dict[str, tuple[str, str]]:
        with open_postgres(self._url) as conn:
            report_timeout(conn)
            rows = conn.execute(
                """
                SELECT m.id AS model_id, p.id AS provider_id, p.name AS provider_name
                FROM models m JOIN providers p ON p.id = m.provider_id
                WHERE m.id = ANY(%s::text[])
                """,
                (sorted(model_ids),),
            )
            return {row["model_id"]: (row["provider_id"], row["provider_name"]) for row in rows}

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
            (query.fallback_used, "r.fallback_used = %s"),
            (query.error_code, "r.error_code = %s"),
            (query.safety_flag, "r.safety_flags @> ARRAY[%s]::text[]"),
        )
        for value, predicate in filters:
            if value is not None:
                predicates.append(sql.SQL(predicate))
                params.append(value)
        if query.reporting_application_id is not None:
            predicates.append(sql.SQL("(r.application_id = %s OR r.reporting_application_id = %s)"))
            params.extend((query.reporting_application_id, query.reporting_application_id))
        attempt_filters = (
            (query.model_id, "a.model_id = %s"),
            (query.attempt_status, "a.status = %s"),
            (query.attempt_error_code, "a.error_code = %s"),
        )
        attempt_predicates = []
        for value, predicate in attempt_filters:
            if value is not None:
                attempt_predicates.append(sql.SQL(predicate))
                params.append(value)
        if query.model_id is not None and len(attempt_predicates) == 1:
            predicates.append(sql.SQL(
                "(EXISTS (SELECT 1 FROM request_attempts a WHERE a.request_id = r.id AND a.model_id = %s OFFSET 0)"
                " OR EXISTS (SELECT 1 FROM request_auxiliary_calls x WHERE x.request_id = r.id AND x.model_id = %s OFFSET 0)"
                " OR (r.cache = 'hit' AND r.actual_model_id = %s))"
            ))
            params.extend((query.model_id, query.model_id))
        elif attempt_predicates:
            predicates.append(sql.SQL(
                "EXISTS (SELECT 1 FROM request_attempts a WHERE a.request_id = r.id AND {})"
            ).format(sql.SQL(" AND ").join(attempt_predicates)))
        if query.before is not None:
            predicates.append(sql.SQL("(r.created_at, r.id) < (%s, %s)"))
            params.extend(query.before)
        where = sql.SQL(" AND ").join(predicates) if predicates else sql.SQL("true")
        page = query.page_size or 9223372036854775807
        rows = conn.execute(_SELECT.format(where=where), [*params, query.limit, page, page])
        return tuple(_decode_trace(row) for row in rows)


def load_postgres_prices(url: str) -> tuple[ModelPrice, ...]:
    """Read F03 versioned model_prices as half-open [effective_from, next) intervals."""
    with open_postgres(url) as conn:
        report_timeout(conn)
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
    """Durable F04 alert threshold versions, catch-up evaluations (T030/T031) and retention (T032)."""

    def __init__(
        self,
        url: str,
        store: TraceStore,
        pricing: VersionedPricing,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        late_grace_minutes: int = DEFAULT_LATE_GRACE_MINUTES,
        retention_days: int = DEFAULT_RETENTION_DAYS,
    ) -> None:
        self._url = url
        self._store = store
        self._pricing = pricing
        self._clock = clock
        self._late_grace_minutes = late_grace_minutes
        self._retention_days = retention_days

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
            report_timeout(conn)
            rows = conn.execute(query, params).fetchall()
        return tuple(_decode_alert(row) for row in rows)

    def evaluate(self) -> tuple[Alert, ...]:
        """Catch up and evaluate every closed UTC window that passed the T030 late-data grace period."""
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

            checkpoints = {
                row["window_hours"]: row["last_evaluated_window_end"]
                for row in conn.execute("SELECT window_hours, last_evaluated_window_end FROM alert_evaluation_checkpoints")
            }

            created: list[Alert] = []
            summaries: dict[tuple[str | None, datetime, datetime], object] = {}
            all_versions = [v for versions in by_threshold.values() for v in versions]

            for size, latest_end in ((1, hour_end), (24, day_end)):
                matching = [v.effective_from for v in all_versions if v.window_hours == size]
                earliest = min(matching) if matching else None
                windows = pending_windows(
                    size_hours=size,
                    latest_end=latest_end,
                    checkpoint_end=checkpoints.get(size),
                    earliest_effective_from=earliest,
                    max_lookback_days=self._retention_days,
                )
                for start, end in windows:
                    for versions in by_threshold.values():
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
                            alert = _decode_alert(inserted)
                            enqueue_alert(conn, alert)
                            created.append(alert)
                if windows:
                    conn.execute(
                        """
                        INSERT INTO alert_evaluation_checkpoints (window_hours, last_evaluated_window_end, updated_at)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (window_hours) DO UPDATE SET
                            last_evaluated_window_end = GREATEST(
                                alert_evaluation_checkpoints.last_evaluated_window_end,
                                EXCLUDED.last_evaluated_window_end
                            ),
                            updated_at = EXCLUDED.updated_at
                        """,
                        (size, latest_end, now),
                    )
            return tuple(created)

    def purge_expired(
        self, now: datetime | None = None, *, retention_days: int = DEFAULT_RETENTION_DAYS
    ) -> int:
        """Delete alerts older than retention_days UTC; threshold versions remain preserved (T030/T032)."""
        cutoff = (now.astimezone(UTC) if now is not None else _utc_now(self._clock)) - timedelta(days=retention_days)
        with open_postgres(self._url) as conn:
            deleted = conn.execute("DELETE FROM alerts WHERE created_at < %s", (cutoff,)).rowcount
        return int(deleted or 0)


def model_catalog_binding(conn: Connection[DictRow], model_id: str) -> tuple[str, str] | None:
    """Compute current F03 (model_revision, model_configuration_hash) for model_id in PostgreSQL."""
    row = conn.execute(
        """
        SELECT models.*, to_jsonb(providers) AS provider
        FROM models
        JOIN providers ON providers.id = models.provider_id
        WHERE models.id = %s
        """,
        (model_id,),
    ).fetchone()
    if row is None:
        return None
    provider = Provider.model_validate(row["provider"])
    model = Model.model_validate({**row, "prices": []})
    cfg_hash = catalog_revision(provider, model, prices=())
    return f"rev_{cfg_hash[:16]}", cfg_hash


class PostgresQualityStore:
    """Durable F05 -> F04 quality observations enforcing app, revision, share, coverage and freshness (T029/T041)."""

    def __init__(self, url: str, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._url = url
        self._clock = clock

    def current_binding(self, model_id: str) -> tuple[str, str]:
        with open_postgres(self._url) as conn:
            binding = model_catalog_binding(conn, model_id)
        if binding is None:
            raise NotFoundError
        return binding

    def grant_report_share(
        self,
        report_id: str,
        application_id: str,
        *,
        granted_by: str,
    ) -> str:
        """Atomically return an active grant or create a new grant generation."""
        grant_id = f"grant_{uuid4().hex}"
        with open_postgres(self._url) as conn:
            row = conn.execute(
                """
                INSERT INTO f05_report_shares (grant_id, report_id, application_id, granted_by, granted_at)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (report_id, application_id) WHERE revoked_at IS NULL
                DO UPDATE SET granted_at = f05_report_shares.granted_at
                RETURNING grant_id
                """,
                (grant_id, report_id, application_id, granted_by, _utc_now(self._clock)),
            ).fetchone()
        return str(row["grant_id"])

    def revoke_report_share(self, report_id: str, application_id: str, now: datetime | None = None) -> bool:
        """Revoke an F05 report share grant; F04 immediately stops projecting quality from that report."""
        revoked_at = now.astimezone(UTC) if now is not None else _utc_now(self._clock)
        with open_postgres(self._url) as conn:
            updated = conn.execute(
                """
                UPDATE f05_report_shares
                SET revoked_at = %s
                WHERE report_id = %s AND application_id = %s AND revoked_at IS NULL
                """,
                (revoked_at, report_id, application_id),
            ).rowcount
        return bool(updated)

    def publish_f05_observation(
        self,
        observation: QualityObservation,
        policy: QualityPublicationPolicy,
    ) -> QualityScore:
        """Persist a verified F05 QualityService observation + policy rules for F04 resolution."""
        if observation.score is None:
            raise ValueError("Cannot publish a missing quality score")
        if policy.status != "approved" or observation.publication_policy_version != policy.version:
            raise ValueError("Quality observation requires a matching approved publication policy")
        return self.save_observation(
            source=observation.source,
            observation_id=observation.observation_id,
            report_id=observation.report_id,
            run_id=observation.run_id,
            grant_id=observation.grant_id,
            application_id=observation.application_id,
            model_id=observation.model_id,
            model_revision=observation.model_revision,
            model_configuration_hash=observation.model_configuration_hash,
            score=float(observation.score),
            strategy=observation.strategy,
            rubric_version=observation.rubric_version,
            rubric_hash=observation.rubric_hash,
            scorer_version=observation.scorer_version,
            dataset_id=observation.dataset_id,
            dataset_version=observation.dataset_version,
            source_type=observation.source_type,
            coverage_available=observation.coverage.available,
            coverage_expected=observation.coverage.expected,
            min_samples=policy.min_samples,
            minimum_coverage=policy.minimum_coverage,
            publication_policy_version=policy.version,
            publication_policy_hash=policy.content_hash,
            evaluated_at=observation.evaluated_at,
            published_at=observation.published_at,
            valid_until=observation.valid_until,
        )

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
        report_id: str,
        grant_id: str,
        run_id: str | None = None,
        observation_id: str | None = None,
        model_revision: str | None = None,
        model_configuration_hash: str | None = None,
        rubric_hash: str | None = None,
        scorer_version: str = "rule_fixture_v1",
        dataset_id: str = "ds_live",
        source_type: str = "live",
        coverage_available: int = 1,
        coverage_expected: int = 1,
        min_samples: int = 1,
        minimum_coverage: Decimal = Decimal("1.0"),
        publication_policy_version: str = "qpol_default_v1",
        publication_policy_hash: str | None = None,
        published_at: datetime | None = None,
    ) -> QualityScore:
        now = (published_at or _utc_now(self._clock)).astimezone(UTC)
        obs_id = observation_id or source
        r_id = run_id or f"eval_{source}"
        if model_revision is None or model_configuration_hash is None:
            resolved_rev, resolved_hash = self.current_binding(model_id)
            model_revision = model_revision or resolved_rev
            model_configuration_hash = model_configuration_hash or resolved_hash
        r_hash = rubric_hash or content_hash({"rubric_version": rubric_version, "scorer_version": scorer_version})
        p_hash = publication_policy_hash or content_hash(
            {"version": publication_policy_version, "strategy": strategy, "min_samples": min_samples}
        )
        with open_postgres(self._url) as conn:
            grant = conn.execute(
                """
                SELECT grant_id FROM f05_report_shares
                WHERE grant_id = %s AND report_id = %s AND application_id = %s AND revoked_at IS NULL
                FOR SHARE
                """,
                (grant_id, report_id, application_id),
            ).fetchone()
            if grant is None:
                raise NotFoundError("Active report share grant not found")
            saved = conn.execute(
                """
                INSERT INTO f04_quality_observations (
                    source, observation_id, report_id, run_id, grant_id,
                    application_id, model_id, model_revision, model_configuration_hash,
                    strategy, rubric_version, rubric_hash, scorer_version,
                    dataset_id, dataset_version, dataset_split, source_type,
                    score, coverage_available, coverage_expected, min_samples, minimum_coverage,
                    publication_policy_version, publication_policy_hash,
                    evaluated_at, published_at, valid_until, revoked_at
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, 'development', %s,
                    %s, %s, %s, %s, %s,
                    %s, %s,
                    %s, %s, %s, NULL
                )
                ON CONFLICT (source) DO UPDATE SET
                    model_revision = EXCLUDED.model_revision,
                    model_configuration_hash = EXCLUDED.model_configuration_hash,
                    score = EXCLUDED.score,
                    coverage_available = EXCLUDED.coverage_available,
                    coverage_expected = EXCLUDED.coverage_expected,
                    min_samples = EXCLUDED.min_samples,
                    minimum_coverage = EXCLUDED.minimum_coverage,
                    evaluated_at = EXCLUDED.evaluated_at,
                    published_at = EXCLUDED.published_at,
                    valid_until = EXCLUDED.valid_until
                WHERE f04_quality_observations.grant_id = EXCLUDED.grant_id
                  AND f04_quality_observations.revoked_at IS NULL
                RETURNING source
                """,
                (
                    source,
                    obs_id,
                    report_id,
                    r_id,
                    grant_id,
                    application_id,
                    model_id,
                    model_revision,
                    model_configuration_hash,
                    strategy,
                    rubric_version,
                    r_hash,
                    scorer_version,
                    dataset_id,
                    dataset_version,
                    source_type,
                    score,
                    coverage_available,
                    coverage_expected,
                    min_samples,
                    minimum_coverage,
                    publication_policy_version,
                    p_hash,
                    evaluated_at.astimezone(UTC),
                    now,
                    valid_until.astimezone(UTC),
                ),
            ).fetchone()
            if saved is None:
                raise NotFoundError("Active quality observation not found")
        return QualityScore(application_id=application_id, model_id=model_id, score=score, source=source,
                            source_type=source_type)

    def revoke_observation(self, source: str, now: datetime | None = None) -> bool:
        revoked_at = now.astimezone(UTC) if now is not None else _utc_now(self._clock)
        with open_postgres(self._url) as conn:
            updated = conn.execute(
                "UPDATE f04_quality_observations SET revoked_at = %s WHERE source = %s AND revoked_at IS NULL",
                (revoked_at, source),
            ).rowcount
        return bool(updated)

    def list_active(
        self,
        scope: AppScope,
        now: datetime | None = None,
        *,
        allowed_source_types: tuple[str, ...] | None = None,
    ) -> tuple[QualityScore, ...]:
        """Return latest F05 quality score per (app, model) matching share grant, F03 revision, coverage & TTL."""
        at = now.astimezone(UTC) if now is not None else _utc_now(self._clock)
        params: list[object] = [at]
        api_scope = sql.SQL("") if scope is None else sql.SQL("AND q.application_id = ANY(%s::text[])")
        if scope is not None:
            params.append(sorted(scope))
        query = sql.SQL("""
            WITH observations(application_id, model_id, model_revision, model_configuration_hash,
                              score, source, source_type, evaluated_at, published_at, observation, publication_policy) AS (
                SELECT q.application_id, q.payload->>'model_id', q.payload->>'model_revision',
                       q.payload->>'model_configuration_hash', (q.payload->>'score')::double precision,
                       q.payload->>'source', q.payload->>'source_type', (q.payload->>'evaluated_at')::timestamptz,
                       (q.payload->>'published_at')::timestamptz, q.payload, c.payload
                FROM f05_quality_observations q
                JOIN f05_report_grants g USING (report_id, application_id)
                JOIN f05_runs r ON r.run_id = q.payload->>'run_id' AND r.status = 'completed'
                JOIN f05_configs c ON c.kind = 'quality_policy' AND c.status = 'approved'
                   AND c.version = q.payload->>'publication_policy_version'
                WHERE q.grant_id = g.payload->>'grant_id' AND g.payload->>'revoked_at' IS NULL
                  AND q.payload->>'source_type' = 'live'
                  AND r.payload->'request'->>'kind' = 'benchmark'
                  AND r.payload->'dataset'->>'kind' = 'development'
                  AND r.payload->>'execution_mode' = 'live'
                  AND (q.payload->>'valid_until')::timestamptz > %s
                  {api_scope}
            )
            SELECT o.*, to_jsonb(m) AS model, to_jsonb(p) AS provider
            FROM observations o
            JOIN models m ON m.id = o.model_id
            JOIN providers p ON p.id = m.provider_id
            ORDER BY o.application_id, o.model_id, o.evaluated_at DESC, o.published_at DESC, o.source DESC
        """).format(api_scope=api_scope)
        with open_postgres(self._url) as conn:
            report_timeout(conn)
            rows = conn.execute(query, params).fetchall()

        chosen: dict[tuple[str, str], QualityScore] = {}
        for row in rows:
            key = (row["application_id"], row["model_id"])
            if key in chosen:
                continue
            if allowed_source_types is not None and row["source_type"] not in allowed_source_types:
                continue
            if not observation_matches_policy(
                QualityObservation.model_validate(row["observation"]),
                QualityPublicationPolicy.model_validate(row["publication_policy"]),
                at,
            ):
                continue
            provider = Provider.model_validate(row["provider"])
            model = Model.model_validate({**row["model"], "prices": []})
            current_hash = catalog_revision(provider, model, prices=())
            current_rev = f"rev_{current_hash[:16]}"
            if row["model_revision"] != current_rev or row["model_configuration_hash"] != current_hash:
                continue
            chosen[key] = QualityScore(
                application_id=row["application_id"],
                model_id=row["model_id"],
                score=float(row["score"]),
                source=row["source"],
                source_type=row["source_type"],
            )
        return tuple(chosen[key] for key in sorted(chosen))
