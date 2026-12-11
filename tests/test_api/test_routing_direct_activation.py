"""API tests for simplified app-scoped Routing Policy direct activation/rollback."""

from __future__ import annotations

import pytest
import pytest_asyncio

from src.api.admin_policy import PolicyServices, get_catalog_writer, get_policy_services
from src.api.deps import get_store
from src.main import app
from src.services.activation import UnconfiguredGateProvider
from src.services.applications import seed_store
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier


@pytest.fixture
def services(monkeypatch):
    # Explicitly use UnconfiguredGateProvider to prove direct activation works without F05 gate
    svc = PolicyServices(gate=UnconfiguredGateProvider(), verifier=SuccessfulCatalogVerifier())
    monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: svc)
    monkeypatch.setitem(app.dependency_overrides, get_catalog_writer, lambda: svc.catalog)
    return svc


@pytest_asyncio.fixture
async def admin_and_models(client, services, monkeypatch):
    store = seed_store()
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    resp = await client.post("/api/v1/auth/login", json={"email": "admin@example.test", "password": "admin-pass-123"})
    admin = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    apps = (await client.get("/api/v1/applications", headers=admin)).json()

    prov = (await client.post(
        "/api/v1/admin/providers",
        json={"name": "P1", "base_url": "https://p1.example.com", "secret_ref": "P1_KEY"},
        headers=admin,
    )).json()
    model_ids = []
    for name in ("fast", "balanced", "strong"):
        m = await client.post(
            "/api/v1/admin/models",
            json={"provider_id": prov["id"], "model_name": name, "price": {"price_in": "0.5", "price_out": "1.5"}},
            headers=admin,
        )
        assert m.status_code == 201
        model_ids.append(m.json()["id"])
    return admin, apps, model_ids


async def test_routing_policy_one_app_and_direct_activate_rollback(client, admin_and_models):
    admin, apps, (fast, balanced, strong) = admin_and_models
    app_id = apps[0]["id"]

    body = {
        "name": "App A Routing",
        "application_id": app_id,
        "rules": [
            {"difficulty": "easy", "primary_model": fast, "fallback_models": [balanced]},
            {"difficulty": "medium", "primary_model": balanced, "fallback_models": [strong]},
            {"difficulty": "hard", "primary_model": strong, "fallback_models": [balanced]},
        ],
    }
    r1 = await client.post("/api/v1/admin/routing-policies", headers=admin, json=body)
    assert r1.status_code == 201
    v1 = r1.json()

    # Second routing policy for the same app is rejected (1 App = 1 Policy)
    r_dup = await client.post("/api/v1/admin/routing-policies", headers=admin, json=body)
    assert r_dup.status_code == 409

    # Direct activate v1 WITHOUT evaluation_run_id
    act1 = await client.post(
        f"/api/v1/admin/routing-policies/{v1['id']}/activate",
        headers=admin,
        json={"version": v1["version"], "confirm": True, "reason": "Direct activation without held-out gate"},
    )
    assert act1.status_code == 200
    assert act1.json()["evaluation_run_id"] is None
    assert act1.json()["action"] == "activate"

    # Create v2 and direct activate
    r2 = await client.patch(
        f"/api/v1/admin/routing-policies/{v1['id']}",
        headers=admin,
        json={"name": "App A Routing v2"},
    )
    assert r2.status_code == 200
    v2 = r2.json()

    act2 = await client.post(
        f"/api/v1/admin/routing-policies/{v1['id']}/activate",
        headers=admin,
        json={"version": v2["version"], "confirm": True, "reason": "Promote v2 routing policy directly"},
    )
    assert act2.status_code == 200

    # Direct rollback to v1 WITHOUT evaluation_run_id
    rb = await client.post(
        f"/api/v1/admin/routing-policies/{v1['id']}/rollback",
        headers=admin,
        json={"version": v1["version"], "confirm": True, "reason": "Rollback to v1 directly after check"},
    )
    assert rb.status_code == 200
    assert rb.json()["action"] == "rollback"
    assert rb.json()["version"] == v1["version"]


@pytest.mark.parametrize("kind", ["routing", "guardrail"])
async def test_shared_policy_publish_assign_rollout_and_restore(client, admin_and_models, kind):
    admin, _, models = admin_and_models
    apps = []
    for name in ("Shared assignment A", "Shared assignment B"):
        response = await client.post("/api/v1/applications", headers=admin, json={"name": name})
        assert response.status_code == 201, response.text
        apps.append(response.json()["id"])
    app_a, app_b = apps
    path = f"/api/v1/admin/{kind}-policies"
    draft = {"name": "Shared defaults"}
    if kind == "routing":
        draft.update(scope="shared", smart_routing={"allowed_model_ids": models})
    response = await client.post(path, headers=admin, json=draft)
    assert response.status_code == 201, response.text
    v1 = response.json()
    assert v1["scope"] == "shared"

    async def deploy(version, app_ids):
        return await client.post(f"{path}/{v1['id']}/deploy", headers=admin, json={
            "version": version, "application_ids": app_ids, "confirm": True, "reason": "Confirm shared policy assignment",
        })

    async def active(app_id):
        response = await client.get(f"/api/v1/{kind}-policy/active", headers=admin, params={"application_id": app_id})
        assert response.status_code == 200, response.text
        return response.json()["active"]

    rejected = await deploy(v1["version"], [app_a, "missing-app"])
    assert rejected.status_code == 404
    policy = (await client.get(path, headers=admin)).json()["items"][0]
    assert policy["published_at"] is None
    assert await active(app_a) is None

    published = await deploy(v1["version"], [])
    assert published.status_code == 200, published.text
    assert published.json()["published_at"]
    assert await active(app_a) is None

    assigned = await deploy(v1["version"], apps)
    assert assigned.status_code == 200, assigned.text
    assert {item["application_id"] for item in assigned.json()["activations"]} == set(apps)
    assert (await deploy(v1["version"], apps)).json()["activations"] == []
    assert (await active(app_a))["version"] == (await active(app_b))["version"] == v1["version"]

    response = await client.patch(f"{path}/{v1['id']}", headers=admin, json={"name": "Shared defaults v2"})
    assert response.status_code == 200, response.text
    v2 = response.json()["version"]
    latest = await deploy(v2, [app_a])
    assert latest.status_code == 200, latest.text
    assert (await active(app_a))["version"] == v2
    assert (await active(app_b))["version"] == v1["version"]
    restored = await deploy(v1["version"], [app_a])
    assert restored.status_code == 200, restored.text
    assert restored.json()["activations"][0]["action"] == "rollback"
    assert (await active(app_a))["version"] == v1["version"]
    if kind == "guardrail":
        response = await client.post(path, headers=admin, json={"name": "Independent guardrail"})
        assert response.status_code == 201, response.text
        second = response.json()
        response = await client.post(f"{path}/{second['id']}/deploy", headers=admin, json={
            "version": second["version"], "application_ids": [app_a], "confirm": True,
            "reason": "Apply additional guardrail to app A",
        })
        assert response.status_code == 200, response.text
        assignments = (await client.get(path, headers=admin)).json()["active_versions"]
        assert {(row["application_id"], row["version"]) for row in assignments} == {
            (app_a, v1["version"]), (app_b, v1["version"]), (app_a, second["version"]),
        }
        listing = await client.get("/api/v1/guardrail-policy/active", headers=admin, params={"application_id": app_a})
        assert {item["version"] for item in listing.json()["active_versions"]} == {v1["version"], second["version"]}
        assert (await deploy(v2, [app_a])).json()["activations"][0]["previous_version"] == v1["version"]
        detach_url = f"{path}/{second['id']}/detach"
        detach_request = {
            "application_id": app_a, "version": second["version"], "confirm": True,
            "reason": "Remove additional guardrail from app A",
        }
        assert (await client.post(detach_url, headers=admin, json=detach_request | {"confirm": False})).status_code == 409
        detached = await client.post(detach_url, headers=admin, json=detach_request)
        assert detached.status_code == 200, detached.text
        assert detached.json()["action"] == "detach"
        assert (await active(app_a))["version"] == v2
        assert (await active(app_b))["version"] == v1["version"]


@pytest.mark.parametrize("reason", [
    "xác nhận jjjjj",                   # đúng chuỗi mentor thấy trên live (L135-310): trước đây lọt vì ≥ 10 ký tự
    "xác nhận kích hoạt jjjjj aaaa",    # đủ dài nhưng có từ gõ lặp
    "Kích hoạt v32",                    # quá ngắn
])
async def test_activation_rejects_unreadable_audit_reason_and_keeps_policy_inactive(client, admin_and_models, reason):
    admin, apps, (fast, balanced, strong) = admin_and_models
    created = await client.post("/api/v1/admin/routing-policies", headers=admin, json={
        "name": "Audit reason policy",
        "application_id": apps[0]["id"],
        "rules": [{"difficulty": d, "primary_model": fast, "fallback_models": [balanced]} for d in ("easy", "medium", "hard")],
    })
    assert created.status_code == 201
    policy = created.json()
    url = f"/api/v1/admin/routing-policies/{policy['id']}/activate"

    rejected = await client.post(url, headers=admin, json={"version": policy["version"], "confirm": True, "reason": reason})
    assert rejected.status_code == 422
    assert "reason" in rejected.text

    accepted = await client.post(url, headers=admin, json={
        "version": policy["version"], "confirm": True, "reason": "Kích hoạt policy demo sau khi kiểm tra trace",
    })
    assert accepted.status_code == 200
    assert accepted.json()["reason"] == "Kích hoạt policy demo sau khi kiểm tra trace"
