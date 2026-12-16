"""Request assignment and atomic experiment spending ledger."""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256

from src.core.db import open_postgres
from src.models.observability import ExperimentAttribution
from src.models.routing_experiments import ExperimentManifest

# F01 allows up to 120 seconds, with 30 seconds for final trace persistence.
RESERVATION_GRACE_SECONDS = 150


def assign(experiment_id: str, unit: str, share_bps: int) -> tuple[str, str]:
    digest = sha256(f"{experiment_id}:{unit}".encode()).hexdigest()
    return ("B" if int(digest[:16], 16) % 10000 < share_bps else "A"), digest


def active_experiment(conn, app_id: str) -> dict | None:
    return conn.execute("""
        SELECT * FROM f05_routing_experiments WHERE application_id = %s AND status = 'running'
    """, (app_id,)).fetchone()


def stop(conn, row: dict, reason: str, *, completed: bool = False) -> None:
    conn.execute("""
        UPDATE f05_routing_experiments SET status = %s, stop_reason = %s, ended_at = statement_timestamp()
        WHERE application_id = %s AND id = %s AND status = 'running'
    """, ("completed" if completed else "stopped", reason, row["application_id"], row["id"]))


def reserve(
    conn, row: dict, manifest: ExperimentManifest, request_id: str, unit: str,
    amount: Decimal | None, now: datetime,
) -> ExperimentAttribution:
    app_id, experiment_id = row["application_id"], row["id"]
    assigned, unit_hash = assign(experiment_id, unit, manifest.share_bps)
    # Claim the request before changing the ledger. A uses only the assignment row.
    inserted = conn.execute("""
        INSERT INTO f05_routing_assignments (application_id, experiment_id, request_id, unit_hash, assigned_arm,
            served_arm, served_policy_version, served_config_hash)
        VALUES (%s, %s, %s, %s, %s, 'A', %s, %s)
        ON CONFLICT (application_id, experiment_id, request_id) DO NOTHING RETURNING request_id
    """, (app_id, experiment_id, request_id, unit_hash, assigned, manifest.a.version, manifest.a.config_hash)).fetchone()
    served = "A"
    reason = None
    if inserted is None:
        reason = "duplicate_request"
    elif assigned == "B":
        if manifest.ends_at <= now or row["evidence_expiry"] <= now:
            reason = "expired"
        elif amount is None or amount <= 0:
            reason = "candidate_unavailable"
        else:
            charged = conn.execute("""
                UPDATE f05_routing_experiments SET cost_committed = cost_committed + %s
                WHERE application_id = %s AND id = %s AND status = 'running'
                    AND clock_timestamp() < LEAST(evidence_expiry, %s)
                    AND cost_committed + %s <= %s
                RETURNING id
            """, (amount, app_id, experiment_id, manifest.ends_at, amount, manifest.cost_cap_usd)).fetchone()
            if charged:
                served = "B"
                conn.execute("""
                    INSERT INTO f05_routing_reservations (application_id, experiment_id, request_id, reserved_usd, status)
                    VALUES (%s, %s, %s, %s, 'reserved')
                """, (app_id, experiment_id, request_id, amount))
            else:
                current = active_experiment(conn, app_id)
                if current is None or current["id"] != experiment_id:
                    reason = "experiment_not_running"
                elif current["cost_committed"] + amount > manifest.cost_cap_usd:
                    reason = "cost_cap"
                else:
                    reason = "expired"
        if reason == "cost_cap":
            # Freeing another reservation can restore headroom before this statement gets the row.
            conn.execute("""
                UPDATE f05_routing_experiments SET status = 'stopped', stop_reason = 'cost_cap',
                    ended_at = statement_timestamp()
                WHERE application_id = %s AND id = %s AND status = 'running'
                    AND cost_committed + %s > %s
            """, (app_id, experiment_id, amount, manifest.cost_cap_usd))
        elif reason and reason != "experiment_not_running":
            stop(conn, row, reason)
        ref = manifest.b if served == "B" else manifest.a
        conn.execute("""
            UPDATE f05_routing_assignments
            SET served_arm = %s, served_policy_version = %s, served_config_hash = %s, mismatch_reason = %s
            WHERE (application_id, experiment_id, request_id) = (%s, %s, %s)
        """, (served, ref.version, ref.config_hash, reason, app_id, experiment_id, request_id))
    ref = manifest.b if served == "B" else manifest.a
    return ExperimentAttribution(
        experiment_id=experiment_id, assigned_arm=assigned, served_arm=served, served_policy_version=ref.version,
        served_config_hash=ref.config_hash, mismatch_reason=reason,
    )


def settle_trace(conn, trace) -> None:
    experiment = trace.experiment
    if experiment is None or experiment.mismatch_reason == "duplicate_request":
        return
    key = (trace.application_id, experiment.experiment_id, trace.id)
    cost = trace.estimated_cost_usd
    changed = conn.execute("""
        UPDATE f05_routing_assignments SET status = %s, latency_ms = %s, measured_cost = %s, fallback_used = %s
        WHERE (application_id, experiment_id, request_id) = (%s, %s, %s) AND status IS NULL
    """, (trace.status, trace.latency_ms, cost, trace.fallback_used, *key))
    if not changed.rowcount or experiment.served_arm != "B":
        return
    no_dispatch = bool(trace.error_code == "SAFETY_BLOCKED")
    state = "released_before_dispatch" if no_dispatch else ("settled" if cost is not None else "unknown_usage")
    settled = conn.execute("""
        UPDATE f05_routing_reservations SET status = %s, measured_cost = %s
        WHERE (application_id, experiment_id, request_id) = (%s, %s, %s) AND (status = 'reserved' OR (status = 'unknown_usage' AND %s))
        RETURNING reserved_usd
    """, (state, cost, *key, no_dispatch or cost is not None)).fetchone()
    if settled is None:
        return
    paid = Decimal(0) if no_dispatch else cost
    delta = paid - settled["reserved_usd"] if paid is not None else Decimal(0)
    row = conn.execute("""
        UPDATE f05_routing_experiments SET cost_committed = cost_committed + %s
        WHERE application_id = %s AND id = %s RETURNING *
    """, (delta, *key[:2])).fetchone()
    if row is None or row["status"] != "running":
        return
    manifest = ExperimentManifest.model_validate(row["manifest"])
    if row["cost_committed"] >= manifest.cost_cap_usd:
        stop(conn, row, "cost_cap")
        return
    sample = conn.execute("""
        SELECT count(*) AS n, count(*) FILTER (WHERE status = 'error') AS errors
        FROM f05_routing_assignments WHERE application_id = %s AND experiment_id = %s
            AND served_arm = 'B' AND status IN ('success', 'error')
    """, key[:2]).fetchone()
    if (sample["n"] >= manifest.min_samples_per_arm
            and Decimal(sample["errors"]) / sample["n"] > manifest.max_b_error_rate):
        stop(conn, row, "b_error_guardrail")


def recover_reservations(url: str, *, limit: int = 100) -> dict[str, int]:
    from src.observability.adapters.postgres_store import PostgresTraceStore

    with open_postgres(url) as conn:
        expired = conn.execute("""
            SELECT application_id, experiment_id, request_id
            FROM f05_routing_reservations
            WHERE status = 'reserved' AND created_at < statement_timestamp() - make_interval(secs => %s)
            ORDER BY created_at LIMIT %s
        """, (RESERVATION_GRACE_SECONDS, limit)).fetchall()
    traces = PostgresTraceStore(url)
    reconciled = unknown = 0
    for row in expired:
        app_id, experiment_id, request_id = row["application_id"], row["experiment_id"], row["request_id"]
        trace = traces.find(frozenset({app_id}), request_id)
        with open_postgres(url) as conn:
            if trace and trace.experiment and trace.experiment.experiment_id == experiment_id:
                settle_trace(conn, trace)
                reconciled += 1
            else:
                unknown += conn.execute("""
                    UPDATE f05_routing_reservations SET status = 'unknown_usage'
                    WHERE (application_id, experiment_id, request_id) = (%s, %s, %s) AND status = 'reserved'
                """, (app_id, experiment_id, request_id)).rowcount
            conn.execute("""
                UPDATE f05_routing_experiments SET status = 'stopped', stop_reason = 'cost_cap',
                    ended_at = statement_timestamp()
                WHERE application_id = %s AND id = %s AND status = 'running'
                    AND cost_committed >= (manifest->>'cost_cap_usd')::numeric
            """, (app_id, experiment_id))
    return {"reconciled": reconciled, "unknown_usage": unknown}
