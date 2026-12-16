"""F04 SQL reductions. Only aggregate rows cross the database boundary."""

import os
from collections import defaultdict
from decimal import Decimal

from psycopg.types.json import Jsonb

from src.core.db import open_postgres
from src.models.observability import MetricsSummary, ModelMetrics, TokenUsage


def report_timeout(conn):
    seconds = max(1, int(os.getenv("OBSERVABILITY_STATEMENT_TIMEOUT_S", "10")))
    conn.execute(f"SET LOCAL statement_timeout = '{seconds}s'")


# Use the resolved pricing view, including custom price periods from callers.
# Recorded costs are authoritative only under the same conditions as VersionedPricing.
_BASE = """
WITH prices AS MATERIALIZED (
 SELECT * FROM jsonb_to_recordset(%(prices)s) AS p(model_id text, lo timestamptz, hi timestamptz, pin numeric, pout numeric)
), calls AS (
 SELECT request_id, model_id, attempt_number, dispatched_at, status, latency_ms,
        prompt_tokens, completion_tokens, total_tokens, cost_usd, false aux FROM request_attempts
 UNION ALL
 SELECT request_id, model_id, attempt_number, dispatched_at, status, latency_ms,
        prompt_tokens, completion_tokens, total_tokens, cost_usd, true FROM request_auxiliary_calls
), filtered AS (
 SELECT id, application_id, actual_model_id, cache, created_at, status, difficulty, fallback_used, latency_ms
 FROM requests r WHERE (%(scope)s::text[] IS NULL OR application_id=ANY(%(scope)s::text[]))
 AND (%(app)s::text IS NULL OR application_id=%(app)s OR reporting_application_id=%(app)s)
 AND (%(start)s::timestamptz IS NULL OR created_at >= %(start)s)
 AND (%(end)s::timestamptz IS NULL OR created_at < %(end)s)
 AND (%(before)s::timestamptz IS NULL OR recorded_at <= %(before)s)
), priced AS (
 SELECT r.*, a.model_id, a.aux, a.dispatched_at, a.attempt_number, a.status AS outcome,
        a.latency_ms AS elapsed, a.prompt_tokens AS pin, a.completion_tokens AS pout, a.total_tokens AS tokens,
        (%(model)s::text IS NULL OR a.model_id=%(model)s) AS wanted,
        CASE WHEN a.cost_usd IS NOT NULL AND (a.model_id='jev-router' OR (%(recorded)s AND a.total_tokens IS NOT NULL))
             THEN a.cost_usd ELSE (a.prompt_tokens*p.pin+a.completion_tokens*p.pout)*0.000001 END AS amount
 FROM filtered r LEFT JOIN calls a ON r.id=a.request_id
 LEFT JOIN prices p ON p.model_id=a.model_id AND a.dispatched_at>=p.lo AND (p.hi IS NULL OR a.dispatched_at<p.hi)
)
"""
_MODELS = """
, ranked AS (
 SELECT *, row_number() OVER w AS rn, count(*) OVER w AS n, count(amount) OVER w AS known,
        sum(amount) OVER w AS subtotal
 FROM priced WHERE wanted AND model_id IS NOT NULL WINDOW w AS (PARTITION BY model_id,id)
)
"""
_MODEL_TOTALS = """
SELECT model_id, array_agg(DISTINCT application_id) apps, count(*) FILTER (WHERE rn=1) requests,
 count(*) attempts, count(tokens) used, count(amount) priced, sum(amount) cost,
 count(*) FILTER (WHERE rn=1 AND known=n) complete, sum(subtotal) FILTER (WHERE rn=1 AND known=n) whole,
 sum(pin) pin, sum(pout) pout, sum(tokens) tokens, count(elapsed) timed, sum(elapsed) ms,
 percentile_disc(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY elapsed) pct,
 count(*) FILTER (WHERE outcome='success') success, count(*) FILTER (WHERE outcome='error') errors,
 count(*) FILTER (WHERE outcome='timeout') timeout, count(*) FILTER (WHERE outcome='cancelled') cancelled
FROM ranked GROUP BY model_id ORDER BY model_id
"""
_PROVIDERS = """
SELECT model_id, bool_or(NOT aux) generator, count(*) attempts, count(tokens) used,
 count(amount) priced, sum(tokens) tokens, sum(amount) cost
FROM priced WHERE model_id IS NOT NULL GROUP BY model_id
"""
# A single generation attempt is common. Under the same repeatable-read
# snapshot, omit per-request sorting when no retry or auxiliary rows exist.
_SINGLE = """
, reduced AS (
 SELECT created_at, cache,status, fallback_used, latency_ms,
 (model_id IS NOT NULL)::int n, (amount IS NOT NULL)::int known,
 (tokens IS NOT NULL)::int used, pin,pout,tokens,amount subtotal,
 0 classifiers,0 classified,NULL::numeric classifier_cost,amount actual,
 CASE WHEN status='success' AND outcome='success' AND model_id=actual_model_id THEN ARRAY[ARRAY[pin,pout]] END answer,
 dispatched_at dispatch FROM priced
 WHERE wanted OR (cache='hit' AND actual_model_id=%(model)s)
"""
_SINGLE_MODELS = """
, ranked AS (
 SELECT *, 1 rn, 1 n, (amount IS NOT NULL)::int known, amount subtotal
 FROM priced WHERE wanted AND model_id IS NOT NULL
)
"""
_REQUESTS = """
, reduced AS (
 SELECT id, created_at, actual_model_id, cache, difficulty, status, fallback_used, latency_ms,
 count(model_id) FILTER (WHERE wanted) n, count(amount) FILTER (WHERE wanted) known,
 count(tokens) FILTER (WHERE wanted) used, sum(pin) FILTER (WHERE wanted) pin,
 sum(pout) FILTER (WHERE wanted) pout, sum(tokens) FILTER (WHERE wanted) tokens,
 sum(amount) FILTER (WHERE wanted) subtotal,
 count(*) FILTER (WHERE aux AND wanted) classifiers, count(amount) FILTER (WHERE aux AND wanted) classified,
 sum(amount) FILTER (WHERE aux AND wanted) classifier_cost,
 CASE WHEN count(amount)=count(model_id) THEN sum(amount) END AS actual,
 (array_agg(ARRAY[pin,pout] ORDER BY attempt_number DESC)
    FILTER (WHERE NOT aux AND status='success' AND outcome='success' AND model_id=actual_model_id))[1:1] answer,
 (array_agg(dispatched_at ORDER BY attempt_number DESC) FILTER (WHERE NOT aux AND status='success' AND outcome='success' AND model_id=actual_model_id))[1] dispatch
 FROM priced
 GROUP BY id,created_at,actual_model_id,cache,difficulty,status,fallback_used,latency_ms
 HAVING %(model)s::text IS NULL OR bool_or(wanted) OR (cache='hit' AND actual_model_id=%(model)s)
"""
_TOTALS = """
), details AS (
 SELECT *, (created_at AT TIME ZONE 'UTC')::date AS day,
 CASE WHEN cache='hit' THEN 0 WHEN known=n THEN subtotal END exact,
 CASE WHEN cardinality(%(bounds)s::timestamptz[])>0 AND actual IS NOT NULL AND answer[1][1] IS NOT NULL
 THEN width_bucket(dispatch,%(bounds)s::timestamptz[]) END period
 FROM reduced
)
SELECT grouping(day,period) g, day,period, count(*) requests,
 coalesce(sum(n),0) attempts, coalesce(sum(used),0) used, coalesce(sum(known),0) priced,
 sum(pin) pin,sum(pout) pout,sum(tokens) tokens,
 coalesce(sum(subtotal),CASE WHEN bool_or(cache='hit') THEN 0 END) cost,
 count(exact) complete,sum(exact) whole,sum(latency_ms) ms,count(latency_ms) timed,
 percentile_disc(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY latency_ms) pct,
 count(*) FILTER (WHERE status='success') success, count(*) FILTER (WHERE status='error') errors,
 count(*) FILTER (WHERE status='cancelled') cancelled,count(*) FILTER (WHERE fallback_used) fallback,
 coalesce(sum(classifiers),0) classifiers,coalesce(sum(classified),0) classified,sum(classifier_cost) classifier_cost,
 min(dispatch) dispatch,sum(actual) actual,sum(answer[1][1]) answer_in,sum(answer[1][2]) answer_out
FROM details GROUP BY GROUPING SETS ((),(day),(period))
"""
_DISTRIBUTION = """
SELECT difficulty,actual_model_id model, count(*) n, max(created_at) newest,
 max(to_char(created_at,'YYYYMMDDHH24MISSUS') || id COLLATE "C") latest
FROM filtered r WHERE %(model)s::text IS NULL OR (cache='hit' AND actual_model_id=%(model)s)
 OR EXISTS (SELECT FROM calls a WHERE a.request_id=r.id AND a.model_id=%(model)s)
GROUP BY difficulty,actual_model_id ORDER BY newest DESC,latest DESC
"""
_CACHE = """
SELECT cache,count(*) n,percentile_disc(ARRAY[0.5,0.95]) WITHIN GROUP (ORDER BY latency_ms) pct
FROM filtered r WHERE %(model)s::text IS NULL OR (cache='hit' AND actual_model_id=%(model)s)
 OR EXISTS (SELECT FROM calls a WHERE a.request_id=r.id AND a.model_id=%(model)s)
GROUP BY cache
"""


def coverage(n, total):
    return dict(available=n, total=total)


def measurements(r, model=False):
    a, n = r["attempts"], r["requests"]
    p50, p95 = r["pct"] or (None, None)
    return dict(
        total_requests=n,
        total_attempts=a,
        prompt_tokens=r["pin"],
        completion_tokens=r["pout"],
        total_tokens=r["tokens"],
        total_cost_usd=r["cost"],
        average_cost_usd=r["whole"] / r["complete"] if r["complete"] else None,
        average_latency_ms=int(r["ms"]) / r["timed"] if r["timed"] else None,
        p50_latency_ms=p50,
        p95_latency_ms=p95,
        coverage=dict(
            tokens=coverage(r["used"], a),
            cost_attempts=coverage(r["priced"], a),
            cost_requests=coverage(r["complete"], n),
            latency=coverage(r["timed"], a if model else n),
        ),
    )


def providers(rows, lookup, model):
    if not lookup:
        return []
    selected = [r for r in rows if model is None or model == r["model_id"]]
    mapping = lookup({r["model_id"] for r in selected}) if selected else {}
    groups = defaultdict(list)
    for r in selected:
        groups[mapping.get(r["model_id"], (None, None))].append(r)
    out = []
    for (pid, name), group in groups.items():
        n = sum(r["attempts"] for r in group)
        used = sum(r["used"] for r in group)
        known = sum(r["priced"] for r in group)
        out.append(
            dict(
                provider_id=pid,
                provider_name=name,
                total_attempts=n,
                total_tokens=sum(r["tokens"] or 0 for r in group) if used else None,
                total_cost_usd=sum(r["cost"] or 0 for r in group) if known else None,
                coverage=dict(tokens=coverage(used, n), cost_attempts=coverage(known, n)),
            )
        )
    return sorted(out, key=lambda x: (-x["total_attempts"], x["provider_id"] or ""))


def compare(rows, pricing, candidates, compare_model, eligible):
    available = {}
    for model in [compare_model] if compare_model else candidates:
        n = tokens = 0
        estimated = actual = Decimal(0)
        for r in rows:
            if r["g"] != 2 or r["period"] is None:
                continue
            total = r["answer_in"] + r["answer_out"]
            usage = TokenUsage(prompt_tokens=r["answer_in"], completion_tokens=r["answer_out"], total_tokens=total)
            price = pricing.price_usage(model, usage, r["dispatch"])
            if price is not None:
                n += r["requests"]
                tokens += total
                estimated += price
                actual += r["actual"]
        if compare_model or tokens:
            available[model] = (estimated / tokens if tokens else 0, n, estimated, actual)
    chosen = max(available, key=lambda k: available[k][0], default=None)
    _, n, cost, actual = available.get(chosen, (0, 0, None, None))
    return dict(
        model_id=chosen,
        is_default=compare_model is None,
        candidate_model_ids=candidates,
        estimated_cost_usd=cost if n else None,
        actual_cost_usd=actual if n else None,
        coverage=coverage(n, eligible),
    )


def aggregate(url, scope, query, pricing, *, quality=None, provider_lookup=None, compare_model=None):
    periods = []
    bounds = set()
    for model, prices in pricing._by_model.items():
        for price in prices:
            periods.append(
                dict(
                    model_id=model,
                    lo=price.effective_from.isoformat(),
                    hi=price.effective_to.isoformat() if price.effective_to else None,
                    pin=str(price.input_usd_per_million),
                    pout=str(price.output_usd_per_million),
                )
            )
            bounds.add(price.effective_from)
            if price.effective_to:
                bounds.add(price.effective_to)
    params = dict(
        prices=Jsonb(periods),
        app=query.reporting_application_id,
        scope=sorted(scope) if scope is not None else None,
        start=query.start,
        end=query.end,
        before=query.recorded_before,
        model=query.model_id,
        recorded=pricing._use_recorded_cost,
        bounds=sorted(bounds),
    )
    with open_postgres(url) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        report_timeout(conn)
        conn.execute("SET LOCAL jit=off")
        # Concurrent parallel hash joins can exhaust Docker's shared memory
        # even when work_mem and total cgroup memory are within budget.
        conn.execute("SET LOCAL max_parallel_workers_per_gather=0")

        def fetch(statement):
            return conn.execute(_BASE + statement, params, prepare=False).fetchall()

        single = conn.execute("""
            SELECT NOT EXISTS(SELECT FROM request_auxiliary_calls)
               AND NOT EXISTS(SELECT FROM request_attempts WHERE attempt_number > 1) AS ok
        """).fetchone()["ok"]
        if quality is not None:
            scores = list(quality)
            return [
                ModelMetrics(
                    **measurements(row, True),
                    model_id=row["model_id"],
                    successful_attempts=row["success"],
                    failed_count=row["errors"],
                    timeout_count=row["timeout"],
                    cancelled_count=row["cancelled"],
                    error_rate=(row["errors"] + row["timeout"]) / row["attempts"],
                    quality=[q for q in scores if q.model_id == row["model_id"] and q.application_id in row["apps"]]
                    or None,
                )
                for row in fetch((_SINGLE_MODELS if single else _MODELS) + _MODEL_TOTALS)
            ]
        rows = fetch((_SINGLE if single else _REQUESTS) + _TOTALS)
        distribution = fetch(_DISTRIBUTION)
        cache = {r["cache"]: r for r in fetch(_CACHE)}
        # A model filter selects whole requests, including other attempts for comparison.
        model_rows = fetch(
            _PROVIDERS
            if query.model_id is None
            else _PROVIDERS.replace(
                "WHERE model_id IS NOT NULL",
                "WHERE model_id IS NOT NULL AND id IN (SELECT id FROM priced WHERE wanted)",
            )
        )
    counts = defaultdict(int)
    for r in distribution:
        counts[r["model"]] += r["n"]
    difficulty = {"easy": 0, "medium": 1, "hard": 2, None: 3}
    distribution.sort(key=lambda r: (difficulty[r["difficulty"]], r["model"] is None, r["model"] or ""))
    candidates = sorted({r["model_id"] for r in model_rows if r["generator"]} | {m for m in counts if m})
    daily = []
    for day in sorted((r for r in rows if r["g"] == 1), key=lambda r: r["day"]):
        daily.append(
            dict(
                date=day["day"],
                total_requests=day["requests"],
                total_cost_usd=day["cost"],
                total_tokens=day["tokens"],
                error_rate=day["errors"] / day["requests"],
                p95_latency_ms=(day["pct"] or [None, None])[1],
                coverage=measurements(day)["coverage"],
            )
        )

    def latency(key):
        p50, p95 = cache.get(key, {}).get("pct") or (None, None)
        return dict(p50_latency_ms=p50, p95_latency_ms=p95)

    hits, misses, bypasses = [cache.get(k, {}).get("n", 0) for k in ("hit", "miss", "bypass")]
    r = next(r for r in rows if r["g"] == 3)
    n = r["requests"]
    return MetricsSummary(
        **measurements(r),
        successful_requests=r["success"],
        error_count=r["errors"],
        cancelled_count=r["cancelled"],
        fallback_count=r["fallback"],
        success_rate=r["success"] / n if n else None,
        error_rate=r["errors"] / n if n else None,
        fallback_rate=r["fallback"] / n if n else None,
        classifier_cost_usd=0 if n and not r["classifiers"] else r["classifier_cost"],
        classifier_cost_coverage=coverage(r["classified"], r["classifiers"]),
        daily_metrics=daily,
        daily_requests=daily,
        model_distribution=[dict(model_id=m, request_count=c) for m, c in counts.items()],
        routing_distribution=[
            dict(difficulty=d["difficulty"], model_id=d["model"], request_count=d["n"]) for d in distribution
        ],
        provider_breakdown=providers(model_rows, provider_lookup, query.model_id),
        cost_comparison=compare(rows, pricing, candidates, compare_model, n - hits),
        cache=dict(
            hits=hits,
            misses=misses,
            bypasses=bypasses,
            hit_rate=hits / (hits + misses) if hits + misses else None,
            hit_latency=latency("hit"),
            miss_latency=latency("miss"),
        ),
    )
