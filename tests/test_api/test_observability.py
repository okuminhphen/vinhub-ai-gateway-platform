"""API F04/F05: quyền, hợp đồng, luồng benchmark → report → alert."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.api.admin_policy import PolicyServices, get_policy_services
from src.main import app
from src.models.evaluation import CaseOutcome
from src.models.monitoring import AttemptInput, RequestInput
from src.services.monitoring import StaticAppAccess

ADMIN = {"x-user-id": "admin_1", "x-user-role": "platform_admin"}
ENG_A = {"x-user-id": "eng_a", "x-user-role": "ai_engineer"}
ENG_B = {"x-user-id": "eng_b", "x-user-role": "ai_engineer"}


class EchoStrategy:
    async def run(self, case):
        return CaseOutcome(answer=case.reference, model_id="m1", cost_usd=Decimal("0.01"), latency_ms=50, safe=True)


class EchoFactory:
    def fixed(self, model_id):
        return EchoStrategy()

    def routing(self, snapshot):
        return EchoStrategy()


@pytest.fixture
def svc():
    s = PolicyServices(
        access=StaticAppAccess({"eng_a": {"app_a"}, "eng_b": {"app_b"}}), strategies=EchoFactory()
    )
    app.dependency_overrides[get_policy_services] = lambda: s
    yield s
    app.dependency_overrides.pop(get_policy_services, None)


def _seed_requests(svc):
    now = datetime.now(UTC)
    for rid, application in (("ra", "app_a"), ("rb", "app_b")):
        svc.monitoring.record_request(RequestInput(
            id=rid, application_id=application, created_at=now, status="success", latency_ms=900,
            attempts=[AttemptInput(model_id="m1", dispatched_at=now, status="success", latency_ms=900)],
            actual_model_id="m1",
        ))


async def test_metrics_and_traces_respect_app_scope(client, svc):
    _seed_requests(svc)
    mine = (await client.get("/api/v1/metrics/summary", headers=ENG_A)).json()
    assert mine["requests"] == 1 and mine["total_cost_usd"] is None  # thiếu giá → N/A, không phải 0
    assert (await client.get("/api/v1/metrics/summary", headers=ADMIN)).json()["requests"] == 2
    assert (await client.get("/api/v1/requests/ra", headers=ENG_A)).status_code == 200
    denied = await client.get("/api/v1/requests/rb", headers=ENG_A)
    assert denied.status_code == 404 and denied.json()["error"]["code"] == "NOT_FOUND"
    listing = (await client.get("/api/v1/requests", headers=ENG_A)).json()
    assert [r["id"] for r in listing["items"]] == ["ra"] and listing["next_cursor"] is None
    assert (await client.get("/api/v1/metrics/summary?application_id=app_b", headers=ENG_A)).status_code == 404


async def test_alert_threshold_flow_and_permissions(client, svc):
    _seed_requests(svc)
    body = {"metric": "avg_latency_ms", "threshold": "500", "window_minutes": 60, "application_id": "app_a"}
    assert (await client.post("/api/v1/admin/alert-thresholds", json=body, headers=ENG_A)).status_code == 403
    created = await client.post("/api/v1/admin/alert-thresholds", json=body, headers=ADMIN)
    assert created.status_code == 201
    fired = (await client.post("/api/v1/admin/alerts/evaluate", headers=ADMIN)).json()["items"]
    assert len(fired) == 1 and Decimal(fired[0]["measured_value"]) == 900
    assert len((await client.get("/api/v1/alerts", headers=ENG_A)).json()["items"]) == 1
    assert (await client.get("/api/v1/alerts", headers=ENG_B)).json()["items"] == []


async def test_evaluation_run_share_and_engineer_view(client, svc):
    cases = [{"id": "c1", "prompt": "q", "reference": "a"}]
    ds = (await client.post("/api/v1/admin/evaluation/datasets",
                            json={"name": "d", "version": "1", "cases": cases}, headers=ADMIN)).json()
    prov = (await client.post("/api/v1/admin/providers", json={"name": "P", "base_url": "u", "secret_ref": "K"}, headers=ADMIN)).json()
    ids = []
    for name in ("a", "b", "c"):
        ids.append((await client.post("/api/v1/admin/models", json={
            "provider_id": prov["id"], "model_name": name, "price": {"price_in": "1", "price_out": "1"}}, headers=ADMIN)).json()["id"])
    rules = [{"difficulty": d, "primary_model": ids[i], "fallback_models": [ids[(i + 1) % 3]]} for i, d in enumerate(("easy", "medium", "hard"))]
    policy = (await client.post("/api/v1/admin/routing-policies", json={"name": "P", "rules": rules}, headers=ADMIN)).json()

    run_body = {"kind": "benchmark", "dataset_id": ds["id"], "policy_version": policy["version"], "baseline_model_id": ids[0]}
    assert (await client.post("/api/v1/admin/evaluation/runs", json=run_body, headers=ENG_A)).status_code == 403
    run = (await client.post("/api/v1/admin/evaluation/runs", json=run_body, headers=ADMIN)).json()
    assert run["status"] == "completed" and run["results"]["intelligent_routing"]["quality"] == 1.0

    assert (await client.get(f"/api/v1/evaluation/reports/{run['id']}", headers=ENG_A)).status_code == 404
    shared = await client.post(f"/api/v1/admin/evaluation/runs/{run['id']}/share", json=["app_a"], headers=ADMIN)
    assert shared.status_code == 200
    assert (await client.get(f"/api/v1/evaluation/reports/{run['id']}", headers=ENG_A)).status_code == 200
    assert (await client.get(f"/api/v1/evaluation/reports/{run['id']}", headers=ENG_B)).status_code == 404


async def test_run_without_f01_strategies_returns_501_not_fake_numbers(client):
    unconfigured = PolicyServices()
    app.dependency_overrides[get_policy_services] = lambda: unconfigured
    try:
        ds = (await client.post("/api/v1/admin/evaluation/datasets",
                                json={"name": "d", "version": "1", "cases": [{"id": "c", "prompt": "p"}]}, headers=ADMIN)).json()
        prov = (await client.post("/api/v1/admin/providers", json={"name": "P", "base_url": "u", "secret_ref": "K"}, headers=ADMIN)).json()
        mid = (await client.post("/api/v1/admin/models", json={"provider_id": prov["id"], "model_name": "m", "price": {"price_in": "1", "price_out": "1"}}, headers=ADMIN)).json()["id"]
        rules = [{"difficulty": d, "primary_model": mid} for d in ("easy", "medium", "hard")]
        pol = (await client.post("/api/v1/admin/routing-policies", json={"name": "P", "rules": rules}, headers=ADMIN)).json()
        r = await client.post("/api/v1/admin/evaluation/runs", json={
            "kind": "benchmark", "dataset_id": ds["id"], "policy_version": pol["version"], "baseline_model_id": mid}, headers=ADMIN)
        assert r.status_code == 501 and r.json()["error"]["code"] == "NOT_IMPLEMENTED"
    finally:
        app.dependency_overrides.pop(get_policy_services, None)
