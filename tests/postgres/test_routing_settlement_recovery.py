from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from psycopg import OperationalError
from pydantic import ValidationError

from src.core.db import open_postgres
from src.evaluation.adapters.postgres_experiments import recover_reservations, reserve
from src.main import app
from src.models.observability import RequestTrace
from src.models.routing_experiments import ExperimentManifest
from src.observability.adapters.postgres_store import PostgresTraceStore
from src.policy.activation import FixtureGateProvider
from src.policy.api import get_policy_gate
from tests.postgres.test_active_policy_gateway import EASY, activate_fixture, draft_for, pilot, send, trace_for  # noqa: F401
from tests.postgres.test_f03_catalog import change_policy, gate_report


def start_fixture(pilot, monkeypatch, cap="1", metric="error_rate"):  # noqa: F811
    active = draft_for(pilot)
    activate_fixture(pilot.url, active)
    candidate = change_policy(pilot.client, pilot.admin, active, name="Settlement candidate")
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    trial = pilot.client.post(path, headers=pilot.admin, json={
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "fixture_settle",
        "share_bps": 5000, "cost_cap_usd": cap, "primary_metric": metric, "ends_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }).json()
    evidence = gate_report(candidate, "unused").model_copy(update={"evaluation_run_id": "fixture_settle"})
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _: FixtureGateProvider([evidence]))
    started = pilot.client.post(f"{path}/{trial['id']}/start",
                               headers={**pilot.admin, "Idempotency-Key": "start-fixture"},
                               json={"confirm": True, "manifest_version": 1, "reason": "Test settlement recovery"})
    assert started.is_success
    return f"{path}/{trial['id']}"


@pytest.mark.parametrize("kind", ["database", "validation"])
def test_gateway_preserves_f04_trace_when_experiment_settlement_fails(pilot, monkeypatch, caplog, kind):  # noqa: F811
    start_fixture(pilot, monkeypatch)

    def force_a(*_):
        return "A", "fixture_a"

    def broken_settlement(*_):
        if kind == "database":
            raise OperationalError("private database diagnostic")
        with pytest.raises(ValidationError) as error:
            ExperimentManifest.model_validate({})
        raise error.value

    monkeypatch.setattr("src.gateway.active_gateway.assign", force_a)
    monkeypatch.setattr("src.evaluation.adapters.postgres_experiments.assign", force_a)
    monkeypatch.setattr("src.observability.adapters.postgres_store.settle_trace", broken_settlement)
    response = send(pilot, EASY)
    assert response.is_success
    saved = trace_for(pilot, response)
    assert saved["experiment"]["served_arm"] == "A"
    assert saved["attempts"] and saved["auxiliary_calls"]
    assert "routing_experiment_settlement_failed" in caplog.text
    assert "private database diagnostic" not in caplog.text


def test_expired_reservations_keep_unknown_spend_and_report_missing_coverage(pilot, monkeypatch):  # noqa: F811
    path = start_fixture(pilot, monkeypatch, cap="0.03", metric="cost_per_request")
    trial_id = path.rsplit("/", 1)[1]

    def force_b(*_):
        return "B", "fixture_b"

    monkeypatch.setattr("src.evaluation.adapters.postgres_experiments.assign", force_b)
    now = datetime.now(UTC)
    with open_postgres(pilot.url) as conn:
        row = conn.execute("SELECT * FROM f05_routing_experiments WHERE id = %s", (trial_id,)).fetchone()
        manifest = ExperimentManifest.model_validate(row["manifest"])
        for request in ("req_missing", "req_in_time", "req_reconcile"):
            attribution = reserve(conn, row, manifest, request, request, Decimal("0.01"), now)
            assert attribution.served_arm == "B"
    assert recover_reservations(pilot.url) == {"reconciled": 0, "unknown_usage": 0}
    store = PostgresTraceStore(pilot.url)
    for request in ("req_in_time", "req_reconcile"):
        trace = RequestTrace(
            id=request, application_id=pilot.app_id, created_at=now, status="success",
            latency_ms=250, estimated_cost_usd=Decimal("0.001"), experiment=attribution,
        )
        with monkeypatch.context() as patch:
            if request == "req_reconcile":
                def fail(*_):
                    raise OperationalError("synthetic lost settlement")

                patch.setattr("src.observability.adapters.postgres_store.settle_trace", fail)
            store.save(trace)
    with open_postgres(pilot.url) as conn:
        conn.execute("UPDATE f05_routing_reservations SET created_at = clock_timestamp() - interval '200 seconds'")
    assert recover_reservations(pilot.url) == {"reconciled": 1, "unknown_usage": 1}
    assert recover_reservations(pilot.url) == {"reconciled": 0, "unknown_usage": 0}
    report = pilot.client.get(path, headers=pilot.admin).json()
    assert Decimal(report["cost_committed"]) == Decimal("0.012")
    assert report["results"]["reservations"] == {"pending": 0, "unknown_usage": 1}
    assert report["results"]["cost_coverage_complete"] is False
    assert report["results"]["primary_metric_delta_b_minus_a"] is None
    assert "missing_metric_coverage" in report["results"]["inconclusive"]
