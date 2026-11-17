"""API F03: phân quyền, hợp đồng lỗi, luồng tạo → validate → kích hoạt."""

from datetime import UTC, datetime, timedelta

import pytest

from src.api.admin_policy import PolicyServices, get_policy_services
from src.main import app
from src.models.policy import GateReport
from src.services.activation import FixtureGateProvider

ADMIN = {"x-user-id": "admin_1", "x-user-role": "platform_admin"}
ENGINEER = {"x-user-id": "eng_1", "x-user-role": "ai_engineer"}


@pytest.fixture
def services():
    svc = PolicyServices(gate=FixtureGateProvider())
    app.dependency_overrides[get_policy_services] = lambda: svc
    yield svc
    app.dependency_overrides.pop(get_policy_services, None)


async def _seed(client):
    prov = (await client.post(
        "/api/v1/admin/providers",
        json={"name": "P1", "base_url": "https://p1", "secret_ref": "P1_KEY"}, headers=ADMIN,
    )).json()
    ids = []
    for name in ("fast", "balanced", "strong"):
        r = await client.post(
            "/api/v1/admin/models",
            json={"provider_id": prov["id"], "model_name": name,
                  "price": {"price_in": "0.5", "price_out": "1.5"}},
            headers=ADMIN,
        )
        assert r.status_code == 201
        ids.append(r.json()["id"])
    return ids


def _policy_body(ids):
    fast, balanced, strong = ids
    return {
        "name": "Default Routing Policy",
        "rules": [
            {"difficulty": "easy", "primary_model": fast, "fallback_models": [balanced]},
            {"difficulty": "medium", "primary_model": balanced, "fallback_models": [strong]},
            {"difficulty": "hard", "primary_model": strong, "fallback_models": [balanced]},
        ],
        "constraints": {"quality_floor": 0.85, "max_cost_per_request_usd": "0.05"},
    }


async def test_requires_auth_and_admin_role(client, services):
    r = await client.get("/api/v1/admin/models")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"

    r = await client.get("/api/v1/admin/models", headers=ENGINEER)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


async def test_engineer_sees_only_public_model_info(client, services):
    await _seed(client)
    r = await client.get("/api/v1/models", headers=ENGINEER)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 3
    assert "P1_KEY" not in r.text and "base_url" not in r.text
    assert items[0]["price_in"] == "0.50000000" or items[0]["price_in"] == "0.5"


async def test_create_validate_activate_flow(client, services):
    ids = await _seed(client)
    created = await client.post("/api/v1/admin/routing-policies", json=_policy_body(ids), headers=ADMIN)
    assert created.status_code == 201
    policy = created.json()
    assert policy["status"] == "draft" and policy["constraints"]["max_cost_per_request_usd"] == "0.05"

    check = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/validate", headers=ADMIN)
    assert check.json() == {"valid": True, "issues": []}

    act_body = {"version": policy["version"], "evaluation_run_id": "eval_1", "confirm": True}
    r = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/activate", json=act_body, headers=ADMIN)
    assert r.status_code == 409  # chưa có bằng chứng F05
    assert r.json()["error"]["details"]["reason"] == "EVIDENCE_MISSING"

    version = services.store.versions[policy["version"]]
    services.gate.add(GateReport(
        evaluation_run_id="eval_1", kind="regression", run_status="completed", status="pass",
        policy_version=version.version, config_hash=version.snapshot.config_hash,
        dataset_version="heldout_v1", held_out=True, criteria_version="c1",
        valid_until=datetime.now(UTC) + timedelta(hours=1),
    ))
    r = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/activate", json=act_body, headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["actor_id"] == "admin_1" and r.json()["version"] == policy["version"]

    active = (await client.get("/api/v1/routing-policy/active", headers=ENGINEER)).json()["active"]
    assert active["version"] == policy["version"]


async def test_validate_returns_actionable_issue(client, services):
    ids = await _seed(client)
    body = _policy_body(ids)
    body["rules"][0]["primary_model"] = "ghost"
    policy = (await client.post("/api/v1/admin/routing-policies", json=body, headers=ADMIN)).json()
    result = (await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/validate", headers=ADMIN)).json()
    assert result["valid"] is False
    assert {"code": "MODEL_NOT_FOUND", "path": "rules[0].primary_model"}.items() <= result["issues"][0].items()


async def test_patch_creates_new_version_and_rejects_bad_schema(client, services):
    ids = await _seed(client)
    policy = (await client.post("/api/v1/admin/routing-policies", json=_policy_body(ids), headers=ADMIN)).json()
    r = await client.patch(f"/api/v1/admin/routing-policies/{policy['id']}", json={"name": "Renamed"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["version"] != policy["version"]

    bad = await client.post(
        "/api/v1/admin/providers",
        json={"name": "Leaky", "base_url": "u", "secret_ref": "sk-live-123"}, headers=ADMIN,
    )
    assert bad.status_code == 422
    assert (await client.patch("/api/v1/admin/routing-policies/policy_999", json={}, headers=ADMIN)).status_code == 404
