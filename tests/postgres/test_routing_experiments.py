import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from itertools import islice
from math import ceil
from statistics import median
from threading import Barrier
from time import perf_counter
from uuid import uuid4

import pytest

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.db import open_postgres
from src.evaluation.adapters.postgres_experiments import assign
from src.evaluation.adapters.postgres_regression import PostgresRegressionStore
from src.evaluation.gate import RegressionApproval
from src.gateway.rate_limit import SlidingWindowRateLimiter
from src.gateway.service import Gateway
from src.main import app
from src.policy.activation import FixtureGateProvider
from src.policy.adapters.postgres_store import read_candidate_snapshot
from src.policy.api import get_policy_gate
from tests.fixtures.f05.f03_gate import server_binding
from tests.fixtures.f05.runtime import build_runtime, regression_request
from tests.postgres.test_active_policy_gateway import EASY, activate_fixture, draft_for, pilot, send, trace_for  # noqa: F401
from tests.postgres.test_f03_catalog import change_policy, gate_report, save_policy


def test_opt_in_starts_irt_live_without_evidence_and_serves_b(pilot, monkeypatch):  # noqa: F811
    nano, mini = pilot.models["gpt-5-nano"], pilot.models["gpt-5-mini"]
    old = save_policy(pilot.client, pilot.admin, {
        "name": "IRT trial", "application_id": pilot.app_id,
        "smart_routing": {"strategy": "balanced", "allowed_model_ids": [nano]},
    })
    activate_fixture(pilot.url, old)
    patched = pilot.client.patch(f'/api/v1/admin/routing-policies/{old["id"]}', headers=pilot.admin, json={
        "smart_routing": {"strategy": "cost_optimized", "allowed_model_ids": [nano, mini]},
    })
    assert patched.status_code == 200
    candidate = patched.json()
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    created = pilot.client.post(path, headers=pilot.admin, json={
        "policy_id": candidate["id"], "version": candidate["version"], "mode": "live",
        # The trial needs to cover the default 0.10 USD reservation for its first B request.
        "share_bps": 9999, "cost_cap_usd": "0.20", "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    })
    assert created.status_code == 201
    trial = created.json()
    start = f'{path}/{trial["id"]}/start'
    headers = {**pilot.admin, "Idempotency-Key": "direct_irt_start"}
    body = {"confirm": True, "manifest_version": 1, "reason": "Admin reviewed IRT trial configuration"}
    assert pilot.client.post(start, headers=headers, json={**body, "reason": "too short"}).status_code == 422
    assert pilot.client.post(start, headers=headers, json=body).json()["error"]["code"] == "EXPERIMENT_OPT_IN_REQUIRED"
    monkeypatch.setattr(pilot.settings, "f05_routing_experiment_live_apps", pilot.app_id)
    monkeypatch.setattr(app.state.gateway, "_live_experiment_apps", frozenset({pilot.app_id}))
    running = pilot.client.post(start, headers=headers, json=body)
    assert running.status_code == 200 and running.json()["status"] == "running"
    assert running.json()["evidence_expiry"] == trial["manifest"]["ends_at"]
    request_id = next(f"req_{value}" for value in range(100) if assign(trial["id"], f"req_{value}", 9999)[0] == "B")
    monkeypatch.setattr("src.gateway.api.new_request_id", lambda: request_id)
    pilot.router.pick = "gpt-5-mini"
    result = send(pilot, EASY)
    trace = trace_for(pilot, result)
    assert trace["experiment"]["served_arm"] == "B"
    assert trace["routing"]["policy_version"] == candidate["version"]
    assert trace["routing"]["actual_model"] == mini
    # Router IRT nhận chế độ suy từ chiến lược của nhánh B: cost_optimized → tiet_kiem.
    assert trace["routing_decision"]["strategy"].endswith(":tiet_kiem")
    assert pilot.router.route_calls[-1]["mode"] == "tiet_kiem"


def test_fixture_trial_gate_cache_and_concurrent_cost_cap(pilot, monkeypatch):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = change_policy(pilot.client, pilot.admin, old, name="Experiment candidate")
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
        patch.setattr("src.gateway.service.uuid4", lambda: next(chosen))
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
    candidate = change_policy(pilot.client, pilot.admin, old, name="Experiment candidate")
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


@pytest.fixture
def request_trial(pilot, monkeypatch):  # noqa: F811
    active = draft_for(pilot)
    activate_fixture(pilot.url, active)
    draft = change_policy(pilot.client, pilot.admin, active, name="Live candidate")
    candidate = read_candidate_snapshot(pilot.url, draft["id"], draft["version"])
    fingerprint = app.state.gateway.routing_fingerprint
    runtime = build_runtime(
        app_ids=(pilot.app_id,),
        policy_binding=(candidate.policy_id, candidate.version, candidate.snapshot.config_hash),
        routing_fingerprint=fingerprint,
    )
    runtime.clock.value = datetime.now(UTC) - timedelta(minutes=2)
    runtime.runner.execution_mode = "live"
    runtime.runner.profile = "live_f01_v1"
    for outcome in runtime.executor.outcomes.values():
        outcome["latency_source"] = "gateway"
    request = regression_request(
        policy_id=candidate.policy_id, policy_version=candidate.version, execution_profile=runtime.runner.profile,
    )
    approval = RegressionApproval(request, server_binding(runtime), candidate.snapshot.config_hash)
    runtime.runner.regression_approval = approval
    run = runtime.runner.submit(request, actor_id=draft["created_by"])
    assert runtime.runner.work(run.run_id)
    completed, evidence = runtime.repository.gate_record(run.run_id)
    assert evidence.regression.status == "pass" and evidence.eligible_for_production
    with open_postgres(pilot.url) as conn:
        store = PostgresRegressionStore(conn)
        store.approve(approval)
        store.save(completed, evidence, runtime.repository.results(run.run_id))

    monkeypatch.setattr(pilot.settings, "f05_routing_experiment_live_apps", pilot.app_id)
    monkeypatch.setattr(app.state.gateway, "_live_experiment_apps", frozenset({pilot.app_id}))
    monkeypatch.setitem(app.state._state, "gateway_rate_limiter", SlidingWindowRateLimiter(0))
    path = f"/api/v1/admin/applications/{pilot.app_id}/routing-experiments"
    body = {
        "policy_id": draft["id"], "version": draft["version"], "held_out_run_id": run.run_id,
        "mode": "live", "assignment_unit": "request", "share_bps": 5000, "cost_cap_usd": "1",
        "ends_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    return path, body, active["version"]


def create_request_trial(routing_fixture, path, body):
    response = routing_fixture.client.post(path, headers=routing_fixture.admin, json=body)
    assert response.status_code == 201, response.text
    return f"{path}/{response.json()['id']}", response.json()


def start_request_trial(routing_fixture, path, *, key="request_trial_start"):
    return routing_fixture.client.post(
        f"{path}/start", headers={**routing_fixture.admin, "Idempotency-Key": key},
        json={"confirm": True, "manifest_version": 1, "reason": "Approve request trial with synthetic held-out evidence"},
    )


def request_ids_for(trial, arm, count=1):
    ids = (f"req_{i:032x}" for i in range(count * 10 + 100))
    matching = (request_id for request_id in ids
                if assign(trial["id"], request_id, trial["manifest"]["share_bps"])[0] == arm)
    return list(islice(matching, count))


def test_live_request_trial_with_one_key_measures_both_arms_and_excludes_playground(pilot, request_trial, monkeypatch):  # noqa: F811
    path, body, active_version = request_trial
    with open_postgres(pilot.url) as conn:
        assert conn.execute("SELECT count(*) AS n FROM api_keys WHERE application_id = %s", (pilot.app_id,)).fetchone()["n"] == 1
    trial_path, trial = create_request_trial(pilot, path, body)
    with monkeypatch.context() as patch:
        patch.setattr(pilot.settings, "f05_routing_experiment_live_apps", "")
        rejected = start_request_trial(pilot, trial_path)
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "EXPERIMENT_OPT_IN_REQUIRED"
    start = start_request_trial(pilot, trial_path)
    assert start.status_code == 200, start.text
    playground = send(pilot, EASY, playground=True)
    assert playground.is_success, playground.text
    preview_trace = trace_for(pilot, playground)
    assert preview_trace["experiment"] is None and preview_trace["routing"]["policy_version"] == active_version

    for arm, version in (("A", active_version), ("B", body["version"])):
        ids = request_ids_for(trial, arm, 30)
        assert len(ids) == 30
        with monkeypatch.context() as patch:
            patch.setattr("src.gateway.api.new_request_id", iter(ids).__next__)
            for request_id in ids:
                response = send(pilot, EASY)
                assert response.is_success and response.headers["x-request-id"] == request_id, response.text
                trace = trace_for(pilot, response)
                assert trace["experiment"]["assigned_arm"] == trace["experiment"]["served_arm"] == arm
                assert trace["routing"]["policy_version"] == version
                assert trace["cache_bypass_reason"] == "experiment"
    assert len(pilot.llm.calls) == 61
    report = pilot.client.get(trial_path, headers=pilot.admin).json()
    results = report["results"]
    assert report["status"] == "running"
    assert results["assignment_unit"] == "request"
    assert results["warnings"] == ["request_unit_shared_clients"]
    assert results["inconclusive"] == []
    assert results["primary_metric_delta_b_minus_a"] == "0.0"
    assert [results["arms"][arm]["assigned_units"] for arm in "AB"] == [30, 30]


def test_live_request_trial_allowlist_validates_keys_and_excludes_unlisted_key(pilot, request_trial, monkeypatch):  # noqa: F811
    path, body, active_version = request_trial
    keys = PostgresApplicationStore(pilot.url)
    eligible, raw_key = keys.create_key(keys.get_app(pilot.app_id), "Second synthetic key")
    invalid_path, _ = create_request_trial(pilot, path, {**body, "eligible_key_ids": ["key_missing"]})
    rejected = start_request_trial(pilot, invalid_path)
    assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "EXPERIMENT_SCOPE"

    trial_path, trial = create_request_trial(pilot, path, {**body, "eligible_key_ids": [eligible.id]})
    start = start_request_trial(pilot, trial_path)
    assert start.status_code == 200, start.text
    request_id, other_id = request_ids_for(trial, "B", 2)
    monkeypatch.setattr("src.gateway.api.new_request_id", iter([request_id, other_id]).__next__)
    unlisted = trace_for(pilot, send(pilot, EASY))
    assert unlisted["experiment"] is None and unlisted["routing"]["policy_version"] == active_version
    report = pilot.client.get(trial_path, headers=pilot.admin).json()
    assert all(report["results"]["arms"][arm]["assigned_requests"] == 0 for arm in "AB")
    pilot.gateway = {"Authorization": f"Bearer {raw_key}"}
    included = trace_for(pilot, send(pilot, EASY))
    assert included["experiment"]["served_arm"] == "B"


@pytest.mark.parametrize(("block", "reason"), [("cap", "cost_cap"), ("revoked", "candidate_unavailable")])
def test_live_request_trial_blocks_b_on_cost_cap_or_revoked_gate(pilot, request_trial, monkeypatch, block, reason):  # noqa: F811
    path, body, active_version = request_trial
    missing_path, _ = create_request_trial(pilot, path, {**body, "held_out_run_id": "eval_missing"})
    rejected = start_request_trial(pilot, missing_path)
    assert rejected.status_code == 409
    assert rejected.json()["error"]["message"] == "Bằng chứng hồi quy F05 không đủ điều kiện."
    if block == "cap":
        body = {**body, "cost_cap_usd": "0.005"}
    trial_path, trial = create_request_trial(pilot, path, body)
    start = start_request_trial(pilot, trial_path)
    assert start.status_code == 200, start.text
    ids = request_ids_for(trial, "B", 3)
    monkeypatch.setattr("src.gateway.api.new_request_id", iter(ids).__next__)
    if block == "revoked":
        # Exercise revocation after a successful B request has populated the cache.
        first = trace_for(pilot, send(pilot, EASY))
        assert first["experiment"]["served_arm"] == "B"
        with open_postgres(pilot.url) as conn:
            conn.execute("DELETE FROM f05_regression_approvals WHERE policy_version = %s", (body["version"],))
    denied = trace_for(pilot, send(pilot, EASY))
    assert denied["experiment"]["assigned_arm"] == "B" and denied["experiment"]["served_arm"] == "A"
    assert denied["experiment"]["mismatch_reason"] == reason
    assert denied["routing"]["policy_version"] == active_version
    report = pilot.client.get(trial_path, headers=pilot.admin).json()
    assert report["status"] == "stopped" and report["stop_reason"] == reason
    if block == "cap":
        assert report["results"]["arms"]["B"]["served_requests"] == 0
    after = trace_for(pilot, send(pilot, EASY))
    assert after["experiment"] is None and after["routing"]["policy_version"] == active_version


def test_measure_gateway_with_and_without_experiment(pilot, monkeypatch):  # noqa: F811
    old = draft_for(pilot)
    activate_fixture(pilot.url, old)
    candidate = change_policy(pilot.client, pilot.admin, old, name="Experiment candidate")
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
    candidate = change_policy(pilot.client, pilot.admin, old, name="Experiment candidate")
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
    monkeypatch.setattr("src.gateway.active_gateway.assign", force_a)
    monkeypatch.setattr("src.evaluation.adapters.postgres_experiments.assign", force_a)
    with ThreadPoolExecutor(max_workers=2) as pool, open_postgres(pilot.url) as conn:
        conn.execute("SELECT 1 FROM f05_routing_experiments WHERE id = %s FOR NO KEY UPDATE", (trial["id"],))
        pending = [pool.submit(send, pilot, EASY) for _ in range(2)]
        for future in pending:
            response = future.result(timeout=4)
            assert response.is_success
            assert trace_for(pilot, response)["experiment"]["served_arm"] == "A"
