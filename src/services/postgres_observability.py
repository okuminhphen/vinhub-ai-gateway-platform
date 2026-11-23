"""Durable F04 metadata, with scoped reads and atomic replay semantics."""

from psycopg import Connection, Error, sql
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.db import open_postgres
from src.models.observability import RequestTrace
from src.services.observability import TraceConflictError, TraceQuery, TraceWriteError
from src.services.observability_access import AppScope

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
            (query.status, "r.status = %s"),
            (query.fallback_used, "r.fallback_used = %s"),
            (query.error_code, "r.error_code = %s"),
        )
        for value, predicate in filters:
            if value is not None:
                predicates.append(sql.SQL(predicate))
                params.append(value)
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
        if attempt_predicates:
            predicates.append(sql.SQL(
                "EXISTS (SELECT 1 FROM request_attempts a WHERE a.request_id = r.id AND {})"
            ).format(sql.SQL(" AND ").join(attempt_predicates)))
        if query.before is not None:
            predicates.append(sql.SQL("(r.created_at, r.id) < (%s, %s)"))
            params.extend(query.before)
        where = sql.SQL(" AND ").join(predicates) if predicates else sql.SQL("true")
        rows = conn.execute(_SELECT.format(where=where), [*params, query.limit])
        return tuple(_decode_trace(row) for row in rows)
