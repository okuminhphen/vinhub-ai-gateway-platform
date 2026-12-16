from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.evaluation.adapters.postgres_experiments import assign
from src.evaluation.experiments.service import summarize_assignments
from src.models.policy_optimization import PolicyReference
from src.models.routing_experiments import ExperimentInput, ExperimentManifest


def manifest(**options):
    return ExperimentManifest(
        policy_id="pol_B", version="policy_v2", held_out_run_id="eval_fixture", share_bps=5000,
        cost_cap_usd=Decimal("0.1"), ends_at=datetime.now(UTC) + timedelta(days=1),
        a=PolicyReference(policy_id="pol_A", version="policy_v1", config_hash="a"),
        b=PolicyReference(policy_id="pol_B", version="policy_v2", config_hash="b"), runtime_fingerprint="fixture",
        **{"min_samples_per_arm": 2, **options},
    )


def measurement(unit, arm, *, request_id=None, status="success", serve=None):
    return {"request_id": request_id or unit, "unit_hash": unit, "assigned_arm": arm, "served_arm": serve or arm, "status": status,
            "latency_ms": 100, "measured_cost": None, "fallback_used": False}


@pytest.mark.parametrize(("mode", "unit", "key_ids", "valid"), [
    ("live", "request", None, True),
    ("live", "request", [], True),
    ("live", "request", ["key_a"], True),
    ("live", "gateway_key", [], False),
    ("live", "gateway_key", ["key_a"], True),
    ("fixture", "request", [], True),
    ("fixture", "request", ["key_a"], False),
    ("fixture", "gateway_key", [], False),
])
def test_experiment_assignment_population(mode, unit, key_ids, valid):
    data = {
        "policy_id": "pol_B", "version": "policy_v2", "held_out_run_id": "eval_fixture",
        "share_bps": 5000, "cost_cap_usd": "0.1", "ends_at": datetime.now(UTC) + timedelta(days=1),
        "mode": mode, "assignment_unit": unit,
    }
    if key_ids is not None:
        data["eligible_key_ids"] = key_ids
    if valid:
        assert ExperimentInput.model_validate(data).eligible_key_ids == (key_ids or [])
    else:
        with pytest.raises(ValidationError):
            ExperimentInput.model_validate(data)


@pytest.mark.parametrize(("count_a", "count_b", "reasons", "delta"), [
    (30, 30, [], "0.0"),
    (29, 29, ["insufficient_units"], None),
    (54, 30, ["sample_ratio_mismatch"], None),
])
def test_live_request_report_counts_requests_and_warns_about_shared_clients(count_a, count_b, reasons, delta):
    rows = [measurement("shared_key", arm, request_id=f"{arm}{i}")
            for arm, count in (("A", count_a), ("B", count_b)) for i in range(count)]
    result = summarize_assignments(rows, manifest(mode="live", min_samples_per_arm=30))
    assert result["assignment_unit"] == "request"
    assert result["warnings"] == ["request_unit_shared_clients"]
    assert result["arms"]["A"]["assigned_units"] == count_a
    assert result["arms"]["B"]["assigned_units"] == count_b
    assert result["inconclusive"] == reasons
    assert result["primary_metric_delta_b_minus_a"] == delta


def test_assign_is_stable_and_counts_units_not_requests():
    assert assign("trial", "same", 5000) == assign("trial", "same", 5000)
    rows = [measurement(f"key_{arm}", arm, request_id=f"{arm}{i}") for arm in "AB" for i in range(30)]
    result = summarize_assignments(rows, manifest(mode="live", assignment_unit="gateway_key", eligible_key_ids=["key_A", "key_B"]))
    assert result["assignment_unit"] == "gateway_key"
    assert result["warnings"] == []
    assert result["arms"]["A"]["assigned_units"] == 1
    assert result["primary_metric_delta_b_minus_a"] is None
    assert "insufficient_units" in result["inconclusive"]


def test_sample_mismatch_and_served_arm_are_visible():
    rows = [measurement(f"a{i}", "A") for i in range(30)] + [measurement("b1", "B", status="error", serve="A")]
    result = summarize_assignments(rows, manifest())
    assert result["warnings"] == []
    assert result["sample_ratio_mismatch"]
    assert result["arms"]["B"]["error_rate"] == 1.0 and result["arms"]["B"]["served_requests"] == 0
    assert "incomplete_execution" in result["inconclusive"]



def test_cached_gate_is_rechecked_on_changed_evidence(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from src.gateway.active_gateway import ActivePolicyGateway

    gateway = ActivePolicyGateway.__new__(ActivePolicyGateway)
    gateway.routing_fingerprint = "runtime"
    gateway._experiment_gates = {}
    now = datetime.now(UTC)
    row = {"id": "experiment", "application_id": "app", "evidence_expiry": now + timedelta(hours=1)}
    conn = Mock()
    revisions = conn.execute.return_value.fetchone
    revisions.return_value = {"evidence_revision": "10", "approval_revision": "11"}
    verify = Mock(return_value=SimpleNamespace(valid_until=row["evidence_expiry"]))
    monkeypatch.setattr("src.evaluation.experiments.service.verify_production_gate", verify)
    for _ in range(2):
        gateway._check_experiment_gate(conn, row, SimpleNamespace(version="policy_v1"), manifest(), now)
    assert verify.call_count == 1
    revisions.return_value = {"evidence_revision": "12", "approval_revision": "11"}
    gateway._check_experiment_gate(conn, row, SimpleNamespace(version="policy_v1"), manifest(), now)
    assert verify.call_count == 2
