from datetime import UTC, datetime, timedelta

import pytest
from psycopg import OperationalError
from pydantic import ValidationError

from src.api.admin_policy import get_policy_gate
from src.main import app
from src.models.routing_experiments import ExperimentManifest
from src.services.activation import FixtureGateProvider
from tests.postgres.test_active_policy_gateway import EASY, activate_fixture, draft_for, pilot, send, trace_for  # noqa: F401
from tests.postgres.test_f03_catalog import gate_report


def start_fixture(pilot, monkeypatch, cap="1"):
    active = draft_for(pilot)
    activate_fixture(pilot.url, active)
    candidate = draft_for(pilot)
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    trial = pilot.client.post(path, headers=pilot.admin, json={
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "fixture_settle",
        "share_bps": 5000, "cost_cap_usd": cap, "ends_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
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

    monkeypatch.setattr("src.services.active_gateway.assign", force_a)
    monkeypatch.setattr("src.services.postgres_routing_experiments.assign", force_a)
    monkeypatch.setattr("src.services.postgres_observability.settle_trace", broken_settlement)
    response = send(pilot, EASY)
    assert response.is_success
    saved = trace_for(pilot, response)
    assert saved["experiment"]["served_arm"] == "A"
    assert saved["attempts"] and saved["auxiliary_calls"]
    assert "routing_experiment_settlement_failed" in caplog.text
    assert "private database diagnostic" not in caplog.text
