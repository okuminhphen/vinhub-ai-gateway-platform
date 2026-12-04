import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from math import ceil
from statistics import median
from threading import Barrier
from time import perf_counter
from uuid import uuid4

from src.api.admin_policy import get_policy_gate
from src.db import open_postgres
from src.main import app
from src.services.activation import FixtureGateProvider
from src.services.gateway import Gateway
from src.services.postgres_routing_experiments import assign
from src.services.rate_limit import SlidingWindowRateLimiter
from tests.postgres.test_active_policy_gateway import EASY, activate_fixture, draft_for, pilot, send, trace_for  # noqa: F401
from tests.postgres.test_f03_catalog import gate_report


def test_fixture_trial_gate_cache_and_concurrent_cost_cap(pilot, monkeypatch):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = draft_for(pilot)
    client, admin = pilot.client, pilot.admin
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    data = {
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "fixture_gate",
        "share_bps": 9999, "cost_cap_usd": "0.01", "ends_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    response = client.post(path, headers=admin, json=data)
    assert response.status_code == 201, response.text
    trial = response.json()
    confirm = {"confirm": True, "manifest_version": 1, "reason": "Approve fixture trial for verification"}
    headers = {**admin, "Idempotency-Key": "start_trial"}
    start = f"{path}/{trial['id']}/start"
    assert client.post(start, headers=headers, json=confirm).status_code == 409
    gate = gate_report(candidate, "unused").model_copy(update={"evaluation_run_id": "fixture_gate"})
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _: FixtureGateProvider([gate]))
    response = client.post(start, headers=headers, json=confirm)
    assert response.status_code == 200, response.text

    included = [uuid4() for _ in range(10)]
    chosen = iter(value for value in included if assign(trial["id"], f"req_{value.hex}", 9999)[0] == "B")
    both_dispatched = Barrier(2)

    async def complete_after_both_admissions(**kwargs):
        await asyncio.to_thread(both_dispatched.wait, 5)
        return await pilot.llm.complete(**kwargs)

    with monkeypatch.context() as patch:
        patch.setattr("src.services.gateway.uuid4", lambda: next(chosen))
        patch.setattr("litellm.acompletion", complete_after_both_admissions)
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = list(pool.map(lambda _: send(pilot, EASY), range(2)))

    assert all(item.is_success for item in requests), [item.status_code for item in requests]
    traces = [trace_for(pilot, item) for item in requests]
    expected_b = [item for item in traces if assign(trial["id"], item["id"], 9999)[0] == "B"]
    assert expected_b
    served = [item for item in expected_b if item["experiment"]["served_arm"] == "B"]
    assert len(served) == 1
    assert served[0]["routing"]["policy_version"] == candidate["version"]
    assert all(item["cache_bypass_reason"] == "experiment" for item in traces)
    assert len(pilot.llm.calls) == 2
    report = client.get(f"{path}/{trial['id']}", headers=admin).json()
    assert report["status"] == "stopped"
    assert report["stop_reason"] == "cost_cap"
    assert "insufficient_units" in report["results"]["inconclusive"]
    after = trace_for(pilot, send(pilot, EASY))
    assert after["experiment"] is None and after["routing"]["policy_version"] == old["version"]


def test_live_trial_requires_opt_in(pilot):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = draft_for(pilot)
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    payload = {
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "missing",
        "mode": "live", "assignment_unit": "gateway_key", "eligible_key_ids": [f"key_{i}" for i in range(3)],
        "share_bps": 5000, "min_samples_per_arm": 5, "cost_cap_usd": "0.01",
        "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    rejected = pilot.client.post(path, headers=pilot.admin, json=payload)
    assert rejected.status_code == 422
    assert rejected.json()["error"]["details"] == {"required_keys": 10, "provided_keys": 3}
    result = pilot.client.post(path, headers=pilot.admin, json={**payload, "eligible_key_ids": [f"key_{i}" for i in range(10)]})
    assert result.status_code == 201
    start = pilot.client.post(f"{path}/{result.json()['id']}/start",
                             headers={**pilot.admin, "Idempotency-Key": "live_start"},
                             json={"confirm": True, "manifest_version": 1, "reason": "Approve live trial with fixture"})
    assert start.status_code == 409 and start.json()["error"]["code"] == "EXPERIMENT_OPT_IN_REQUIRED"
    # Start must independently reject a previously saved underpowered draft.
    with open_postgres(pilot.url) as conn:
        conn.execute("""
            UPDATE f05_routing_experiments SET manifest = jsonb_set(manifest, '{min_samples_per_arm}', '6')
            WHERE id = %s
        """, (result.json()["id"],))
    rejected_start = pilot.client.post(f"{path}/{result.json()['id']}/start",
                                       headers={**pilot.admin, "Idempotency-Key": "underpowered_start"},
                                       json={"confirm": True, "manifest_version": 1, "reason": "Review live fixture"})
    assert rejected_start.status_code == 422
    assert rejected_start.json()["error"]["code"] == "EXPERIMENT_UNDERPOWERED"




def test_measure_gateway_with_and_without_experiment(pilot, monkeypatch):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = draft_for(pilot)
    client, admin = pilot.client, pilot.admin
    gateway = app.state.gateway
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"

    monkeypatch.setitem(app.state._state, "gateway_rate_limiter", SlidingWindowRateLimiter(0))

    def timed(_=None):
        start = perf_counter()
        response = send(pilot, EASY)
        assert response.is_success
        return (perf_counter() - start) * 1000

    def measure(concurrency):
        if concurrency == 1:
            timings = [timed() for _ in range(12)]
        else:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                timings = list(pool.map(timed, range(concurrency)))
        return round(median(timings), 1), round(sorted(timings)[ceil(.95 * len(timings)) - 1], 1)

    with monkeypatch.context() as patch:
        patch.setattr(gateway, "_experiment_routing", Gateway._experiment_routing.__get__(gateway))
        without = measure(1)
        without_concurrent = measure(20)
    data = {
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "fixture_latency",
        "share_bps": 5000, "cost_cap_usd": "1", "ends_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    trial = client.post(path, headers=admin, json=data).json()
    report = gate_report(candidate, "unused").model_copy(update={"evaluation_run_id": "fixture_latency"})
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _: FixtureGateProvider([report]))
    start = client.post(f"{path}/{trial['id']}/start", headers={**admin, "Idempotency-Key": "measurement"},
                        json={"confirm": True, "manifest_version": 1, "reason": "Measure latency with fixture"})
    assert start.is_success, start.text
    with_experiment = measure(1)
    with_concurrent = measure(20)
    assert client.get(f"{path}/{trial['id']}", headers=admin).json()["status"] == "running"
    print(f"Gateway fixture, 12 requests per mode, p50/p95 ms: off={without}, on={with_experiment}")

    print(f"Gateway fixture, 20 concurrent requests per mode, p50/p95 ms: off={without_concurrent}, on={with_concurrent}")


def test_arm_a_finishes_while_experiment_ledger_is_locked(pilot, monkeypatch):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = draft_for(pilot)
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    body = {
        "policy_id": candidate["id"], "version": candidate["version"], "held_out_run_id": "fixture_a",
        "share_bps": 5000, "cost_cap_usd": "1", "ends_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
    }
    trial = pilot.client.post(path, headers=pilot.admin, json=body).json()
    evidence = gate_report(candidate, "unused").model_copy(update={"evaluation_run_id": "fixture_a"})
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _: FixtureGateProvider([evidence]))
    started = pilot.client.post(f"{path}/{trial['id']}/start",
                               headers={**pilot.admin, "Idempotency-Key": "fixture-a"},
                               json={"confirm": True, "manifest_version": 1, "reason": "Check parallel A dispatch"})
    assert started.is_success
    def force_a(*_):
        return "A", "fixture_a"
    monkeypatch.setattr("src.services.active_gateway.assign", force_a)
    monkeypatch.setattr("src.services.postgres_routing_experiments.assign", force_a)
    with ThreadPoolExecutor(max_workers=2) as pool, open_postgres(pilot.url) as conn:
        conn.execute("SELECT 1 FROM f05_routing_experiments WHERE id = %s FOR NO KEY UPDATE", (trial["id"],))
        pending = [pool.submit(send, pilot, EASY) for _ in range(2)]
        for future in pending:
            response = future.result(timeout=4)
            assert response.is_success
            assert trace_for(pilot, response)["experiment"]["served_arm"] == "A"
