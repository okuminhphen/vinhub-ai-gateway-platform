"""Request assignment and atomic experiment spending ledger."""

from datetime import datetime
from decimal import Decimal
from hashlib import sha256

from src.models.observability import ExperimentAttribution
from src.models.routing_experiments import ExperimentManifest


def assign(experiment_id: str, unit: str, share_bps: int) -> tuple[str, str]:
    digest = sha256(f"{experiment_id}:{unit}".encode()).hexdigest()
    return ("B" if int(digest[:16], 16) % 10000 < share_bps else "A"), digest


def active_experiment(conn, app_id: str) -> dict | None:
    return conn.execute("""
        SELECT * FROM f05_routing_experiments WHERE application_id = %s AND status = 'running' FOR UPDATE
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
    exists = conn.execute("""
        SELECT 1 FROM f05_routing_assignments WHERE application_id = %s AND experiment_id = %s AND request_id = %s
    """, (app_id, experiment_id, request_id)).fetchone()
    served = "A"
    reason = None
    if exists:
        reason = "duplicate_request"
    elif assigned == "B":
        if manifest.ends_at <= now or row["evidence_expiry"] <= now:
            reason = "expired"
        elif amount is None or amount <= 0:
            reason = "candidate_unavailable"
        elif row["cost_committed"] + amount > manifest.cost_cap_usd:
            reason = "cost_cap"
        else:
            served = "B"
    ref = manifest.a if served == "A" else manifest.b
    attribution = ExperimentAttribution(
        experiment_id=experiment_id, assigned_arm=assigned, served_arm=served, served_policy_version=ref.version,
        served_config_hash=ref.config_hash, mismatch_reason=reason,
    )
    if exists:
        # A duplicate must not use a second reservation or override the original observation.
        return attribution
    conn.execute("""
        INSERT INTO f05_routing_assignments (application_id, experiment_id, request_id, unit_hash, assigned_arm,
            served_arm, served_policy_version, served_config_hash, mismatch_reason)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    """, (app_id, experiment_id, request_id, unit_hash, assigned, served, ref.version, ref.config_hash, reason))
    if reason:
        stop(conn, row, reason)
    if served == "B":
        conn.execute("""
            INSERT INTO f05_routing_reservations (application_id, experiment_id, request_id, reserved_usd, status)
            VALUES (%s, %s, %s, %s, 'reserved')
        """, (app_id, experiment_id, request_id, amount))
        conn.execute("""
            UPDATE f05_routing_experiments SET cost_committed = cost_committed + %s
            WHERE application_id = %s AND id = %s
        """, (amount, app_id, experiment_id))
    return attribution


def settle_trace(conn, trace) -> None:
    experiment = trace.experiment
    if experiment is None or experiment.mismatch_reason == "duplicate_request":
        return
    key = (trace.application_id, experiment.experiment_id, trace.id)
    row = conn.execute("""
        SELECT * FROM f05_routing_experiments WHERE application_id = %s AND id = %s FOR UPDATE
    """, key[:2]).fetchone()
    if row is None:
        return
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
        WHERE (application_id, experiment_id, request_id) = (%s, %s, %s) AND status = 'reserved'
        RETURNING reserved_usd
    """, (state, cost, *key)).fetchone()
    if settled is None:
        return
    if no_dispatch or cost is not None:
        delta = (Decimal(0) if no_dispatch else cost) - settled["reserved_usd"]
        conn.execute("""
            UPDATE f05_routing_experiments SET cost_committed = cost_committed + %s
            WHERE application_id = %s AND id = %s
        """, (delta, *key[:2]))
    if row["status"] != "running":
        return
    manifest = ExperimentManifest.model_validate(row["manifest"])
    if row["cost_committed"] + (delta if no_dispatch or cost is not None else 0) >= manifest.cost_cap_usd:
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
