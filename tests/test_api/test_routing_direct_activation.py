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
