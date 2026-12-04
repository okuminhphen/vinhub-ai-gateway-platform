from datetime import UTC, datetime, timedelta
from decimal import Decimal

from src.models.policy_optimization import PolicyReference
from src.models.routing_experiments import ExperimentManifest
from src.services.postgres_routing_experiments import assign
from src.services.routing_experiments import summarize_assignments


def manifest():
    return ExperimentManifest(
        policy_id="pol_B", version="policy_v2", held_out_run_id="eval_fixture", share_bps=5000,
        cost_cap_usd=Decimal("0.1"), ends_at=datetime.now(UTC) + timedelta(days=1), min_samples_per_arm=2,
        a=PolicyReference(policy_id="pol_A", version="policy_v1", config_hash="a"),
        b=PolicyReference(policy_id="pol_B", version="policy_v2", config_hash="b"), runtime_fingerprint="fixture",
    )


def measurement(unit, arm, *, status="success", serve=None):
    return {"unit_hash": unit, "assigned_arm": arm, "served_arm": serve or arm, "status": status,
            "latency_ms": 100, "measured_cost": None, "fallback_used": False}


def test_assign_is_stable_and_counts_units_not_requests():
    assert assign("trial", "same", 5000) == assign("trial", "same", 5000)
    rows = [measurement("unit_a", "A")] * 30 + [measurement("unit_b", "B")] * 30
    result = summarize_assignments(rows, manifest())
    assert result["arms"]["A"]["assigned_units"] == 1
    assert result["primary_metric_delta_b_minus_a"] is None
    assert "insufficient_units" in result["inconclusive"]


def test_sample_mismatch_and_served_arm_are_visible():
    rows = [measurement(f"a{i}", "A") for i in range(30)] + [measurement("b1", "B", status="error", serve="A")]
    result = summarize_assignments(rows, manifest())
    assert result["sample_ratio_mismatch"]
    assert result["arms"]["B"]["error_rate"] == 1.0 and result["arms"]["B"]["served_requests"] == 0
    assert "incomplete_execution" in result["inconclusive"]



def test_cached_gate_is_rechecked_on_changed_evidence(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from src.services.active_gateway import ActivePolicyGateway

    gateway = ActivePolicyGateway.__new__(ActivePolicyGateway)
    gateway.routing_fingerprint = "runtime"
    gateway._experiment_gates = {}
    now = datetime.now(UTC)
    row = {"id": "experiment", "application_id": "app", "evidence_expiry": now + timedelta(hours=1)}
    conn = Mock()
    revisions = conn.execute.return_value.fetchone
    revisions.return_value = {"evidence_revision": "10", "approval_revision": "11"}
    verify = Mock(return_value=SimpleNamespace(valid_until=row["evidence_expiry"]))
    monkeypatch.setattr("src.services.routing_experiments.verify_production_gate", verify)
    for _ in range(2):
        gateway._check_experiment_gate(conn, row, SimpleNamespace(version="policy_v1"), manifest(), now)
    assert verify.call_count == 1
    revisions.return_value = {"evidence_revision": "12", "approval_revision": "11"}
    gateway._check_experiment_gate(conn, row, SimpleNamespace(version="policy_v1"), manifest(), now)
    assert verify.call_count == 2
