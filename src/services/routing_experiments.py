"""Admin review, held-out checks and comparable experiment reports."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import ceil
from uuid import uuid4

from psycopg.types.json import Jsonb

from src.models.policy import Actor, PolicySnapshot, PolicyVersion
from src.models.routing_experiments import ExperimentAction, ExperimentInput, ExperimentManifest
from src.services.activation import ActivationService
from src.services.evaluation_gate import GateResolver
from src.services.f03_evidence import F05GateProvider
from src.services.policy_optimization import reference
from src.services.policy_store import PolicyError, not_found
from src.services.postgres_policy_optimization import conflict
from src.services.postgres_regression import PostgresRegressionStore
from src.services.postgres_routing_experiments import stop
from src.services.prompt_routing import redact_pii


def live_apps(settings) -> frozenset[str]:
    return frozenset(app.strip() for app in settings.f05_routing_experiment_live_apps.split(",") if app.strip())


def verify_production_gate(conn, candidate: PolicyVersion, run_id: str, fingerprint: str, at: datetime):
    records = PostgresRegressionStore(conn, lock_reads=True)
    approval = records.approval_for(candidate)
    if approval is None or approval.request.execution_profile != "live_f01_v1":
        raise conflict("EVIDENCE_MISSING", "A live_f01_v1 held-out regression is required.")
    provider = F05GateProvider(GateResolver(records, routing_fingerprint=fingerprint), records.approval_for)
    report = provider.get_report(run_id, candidate=candidate, now=at)
    if report is None:
        raise conflict("EVIDENCE_MISSING", "No approved held-out evidence.")
    return report


def select_experiment(conn, app_id: str, experiment_id: str, *, lock: bool = False) -> dict:
    sql = "SELECT * FROM f05_routing_experiments WHERE application_id = %s AND id = %s"
    row = conn.execute(sql + (" FOR NO KEY UPDATE" if lock else ""), (app_id, experiment_id)).fetchone()
    if row is None:
        raise not_found("routing experiment")
    return row


def check_live_population(body: ExperimentInput) -> None:
    if body.mode != "live" or body.assignment_unit != "gateway_key":
        return
    smaller_arm_bps = min(body.share_bps, 10000 - body.share_bps)
    required = ceil(10000 * max(5, body.min_samples_per_arm) / smaller_arm_bps)
    provided = len(set(body.eligible_key_ids))
    if provided < required:
        raise PolicyError(
            422, "EXPERIMENT_UNDERPOWERED", f"Live A/B cần tối thiểu {required} Gateway key khác nhau với cấu hình này.",
            {"required_keys": required, "provided_keys": provided},
        )


def create_experiment(conn, actor: Actor, app_id: str, body: ExperimentInput, policies, activation, fingerprint: str):
    check_live_population(body)
    active = activation.get_active_version(app_id)
    candidate = policies.get_version(actor, body.policy_id, body.version)
    now = policies.store.now()
    if (active is None or candidate.snapshot.application_id != app_id or candidate.version == active.version
            or any(item.version == candidate.version for item in policies.store.activations)):
        raise conflict("EXPERIMENT_SCOPE", "B must be an unactivated draft for this application.")
    if not now < body.ends_at <= now + timedelta(days=14):
        raise PolicyError(422, "INVALID_EXPERIMENT_WINDOW", "End time must be within the next 14 days.")
    manifest = ExperimentManifest(**body.model_dump(), a=reference(active), b=reference(candidate),
                                  runtime_fingerprint=fingerprint)
    experiment_id = f"experiment_{uuid4().hex}"
    return conn.execute("""
        INSERT INTO f05_routing_experiments (application_id, id, actor_id, manifest)
        VALUES (%s, %s, %s, %s) RETURNING *
    """, (app_id, experiment_id, actor.id, Jsonb(manifest.model_dump(mode="json")))).fetchone()


def decide_experiment(
    conn, actor: Actor, app_id: str, experiment_id: str, action: str, body: ExperimentAction, key: str,
    policies, activation: ActivationService, fingerprint: str, settings,
) -> dict:
    conn.execute("SELECT pg_advisory_xact_lock(136, hashtext(%s))", (app_id,))
    row = select_experiment(conn, app_id, experiment_id, lock=True)
    manifest = ExperimentManifest.model_validate(row["manifest"])
    digest = PolicySnapshot.compute_hash(body.model_dump(mode="json"))
    existing = conn.execute("""
        SELECT experiment_id, action, input_hash FROM f05_routing_experiment_actions
        WHERE application_id = %s AND actor_id = %s AND idempotency_key = %s
    """, (app_id, actor.id, key)).fetchone()
    if existing:
        if existing != {"experiment_id": experiment_id, "action": action, "input_hash": digest}:
            raise conflict("IDEMPOTENCY_CONFLICT", "The key was used for another experiment decision.")
        return row
    if action == "start":
        if row["status"] != "draft" or manifest.version_number != body.manifest_version:
            raise conflict("EXPERIMENT_STALE", "This experiment is no longer a current draft.")
        check_live_population(manifest)
        now = policies.store.now()
        if manifest.ends_at <= now or manifest.runtime_fingerprint != fingerprint:
            raise conflict("EXPERIMENT_STALE", "The runtime fingerprint or experiment window changed.")
        if reference(activation.get_active_version(app_id)) != manifest.a:
            raise conflict("EXPERIMENT_STALE", "The effective A policy changed.")
        candidate = policies.get_version(actor, manifest.b.policy_id, manifest.b.version)
        if (reference(candidate) != manifest.b or not policies.check_snapshot(candidate.snapshot).valid
                or not policies.matches_catalog(candidate.snapshot)
                or any(item.version == candidate.version for item in policies.store.activations)):
            raise conflict("EXPERIMENT_STALE", "The B snapshot is no longer eligible.")
        if manifest.mode == "fixture":
            if settings.app_env != "test":
                raise conflict("FIXTURE_DISABLED", "Fixture experiments require an isolated test environment.")
        else:
            if app_id not in live_apps(settings):
                raise conflict("EXPERIMENT_OPT_IN_REQUIRED", "Live routing experiments are disabled for this app.")
            if manifest.eligible_key_ids:
                keys = conn.execute("""
                    SELECT id FROM api_keys WHERE application_id = %s AND id = ANY(%s) AND revoked_at IS NULL
                        AND (expires_at IS NULL OR expires_at > statement_timestamp())
                """, (app_id, manifest.eligible_key_ids)).fetchall()
                if {item["id"] for item in keys} != set(manifest.eligible_key_ids):
                    raise conflict("EXPERIMENT_SCOPE", "The experiment includes an invalid Gateway key ID.")
        evidence_expiry = manifest.ends_at
        if manifest.held_out_run_id is not None:
            evidence = (
                activation.check_release_evidence(candidate, manifest.held_out_run_id) if manifest.mode == "fixture"
                else verify_production_gate(conn, candidate, manifest.held_out_run_id, fingerprint, now)
            )
            if (activation.criteria_approver and evidence.criteria_version
                    and activation.criteria_approver(evidence.criteria_version) == actor.id):
                raise conflict("SECOND_APPROVER_REQUIRED", "Use an Admin who did not approve the evaluation criteria.")
            evidence_expiry = evidence.valid_until
        conn.execute("""
            UPDATE f05_routing_experiments SET status = 'completed', ended_at = statement_timestamp(), stop_reason = 'ended'
            WHERE application_id = %s AND status = 'running'
              AND (manifest->>'ends_at')::timestamptz <= statement_timestamp()
        """, (app_id,))
        if conn.execute("""
            SELECT 1 FROM f05_routing_experiments WHERE application_id = %s AND status = 'running'
        """, (app_id,)).fetchone():
            raise conflict("EXPERIMENT_ALREADY_RUNNING", "Stop the other experiment for this application first.")
        conn.execute("""
            UPDATE f05_routing_experiments SET status = 'running', started_at = statement_timestamp(),
                evidence_expiry = %s WHERE application_id = %s AND id = %s
        """, (evidence_expiry, app_id, experiment_id))
    else:
        if row["status"] != "running":
            raise conflict("EXPERIMENT_NOT_RUNNING", "This experiment is not running.")
        stop(conn, row, "admin_stop")
    conn.execute("""
        INSERT INTO f05_routing_experiment_actions
            (application_id, experiment_id, actor_id, idempotency_key, input_hash, action, reason)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (app_id, experiment_id, actor.id, key, digest, action, redact_pii(body.reason)))
    return select_experiment(conn, app_id, experiment_id)


def summarize_assignments(rows: list[dict], manifest: ExperimentManifest) -> dict:
    unit_field = "request_id" if manifest.assignment_unit == "request" else "unit_hash"
    units = defaultdict(set)
    for row in rows:
        units[row["assigned_arm"]].add(row[unit_field])
    total_units = len(units["A"] | units["B"])
    share = manifest.share_bps / 10000
    expected_b = share * total_units
    expected_a = (1 - share) * total_units
    srm = bool(units["A"] & units["B"])
    if min(expected_a, expected_b) >= 5:
        chi_squared = ((len(units["A"]) - expected_a) ** 2 / expected_a
                       + (len(units["B"]) - expected_b) ** 2 / expected_b)
        srm = srm or chi_squared > 6.635
    arms = {}
    for arm in "AB":
        assigned = [row for row in rows if row["assigned_arm"] == arm]
        completed = [row for row in assigned if row["status"] in ("success", "error")]
        timed = sorted(row["latency_ms"] for row in completed if row["latency_ms"] is not None)
        costs = [row["measured_cost"] for row in completed if row["measured_cost"] is not None]
        arms[arm] = {
            "assigned_requests": len(assigned), "assigned_units": len(units[arm]),
            "served_requests": sum(row["served_arm"] == arm for row in rows),
            "mismatches": sum(row["served_arm"] != arm for row in assigned),
            "completed": len(completed), "cost_coverage": len(costs), "latency_coverage": len(timed),
            "error_rate": sum(row["status"] == "error" for row in completed) / len(completed) if completed else None,
            "fallback_rate": sum(bool(row["fallback_used"]) for row in completed) / len(completed) if completed else None,
            "p95_ms": timed[ceil(len(timed) * .95) - 1] if timed else None,
            "cost_per_request": str(sum(costs) / len(costs)) if costs else None, "quality": None,
        }
    reasons = []
    if srm:
        reasons.append("sample_ratio_mismatch")
    for arm in arms.values():
        if arm["assigned_units"] < manifest.min_samples_per_arm or min(expected_a, expected_b) < 5:
            reasons.append("insufficient_units")
        if arm["completed"] < arm["assigned_requests"] or arm["mismatches"]:
            reasons.append("incomplete_execution")
        if (manifest.primary_metric == "cost_per_request" and arm["completed"] != arm["cost_coverage"]
                or manifest.primary_metric == "p95_ms" and arm["completed"] != arm["latency_coverage"]):
            reasons.append("missing_metric_coverage")
    main = manifest.primary_metric
    a, b = (arms[arm][main] for arm in "AB")
    warnings = ["request_unit_shared_clients"] if manifest.mode == "live" and manifest.assignment_unit == "request" else []
    return {"assignment_unit": manifest.assignment_unit, "warnings": warnings,
            "arms": arms, "sample_ratio_mismatch": srm, "inconclusive": list(dict.fromkeys(reasons)),
            "primary_metric_delta_b_minus_a": None if reasons or a is None or b is None
            else str(Decimal(str(b)) - Decimal(str(a)))}


def experiment_report(conn, row: dict) -> dict:
    manifest = ExperimentManifest.model_validate(row["manifest"])
    if row["status"] == "running":
        now = datetime.now(UTC)
        if manifest.ends_at <= now:
            row = {**row, "status": "completed", "stop_reason": "ended"}
        elif row["evidence_expiry"] <= now:
            row = {**row, "status": "stopped", "stop_reason": "evidence_expired"}
    samples = conn.execute("""
        SELECT * FROM f05_routing_assignments WHERE application_id = %s AND experiment_id = %s
        ORDER BY request_id LIMIT 10001
    """, (row["application_id"], row["id"])).fetchall()
    data = summarize_assignments(samples[:10000], manifest)
    if len(samples) > 10000:
        data["inconclusive"].append("report_sample_truncated")
        data["primary_metric_delta_b_minus_a"] = None
    ledger = conn.execute("""
        SELECT count(*) FILTER (WHERE status = 'reserved') AS pending,
               count(*) FILTER (WHERE status = 'unknown_usage') AS unknown_usage
        FROM f05_routing_reservations WHERE application_id = %s AND experiment_id = %s
    """, (row["application_id"], row["id"])).fetchone()
    data["reservations"] = ledger
    data["cost_coverage_complete"] = (
        not any(ledger.values()) and all(arm["completed"] == arm["cost_coverage"] for arm in data["arms"].values())
    )
    if manifest.primary_metric == "cost_per_request" and not data["cost_coverage_complete"]:
        if "missing_metric_coverage" not in data["inconclusive"]:
            data["inconclusive"].append("missing_metric_coverage")
        data["primary_metric_delta_b_minus_a"] = None
    data["conclusion"] = "inconclusive" if data["inconclusive"] else "measured"
    return {**row, "cost_committed": str(row["cost_committed"]), "results": data}

