"""API tests for Dynamic Smart Routing policies and Model Capability Registry endpoints."""

from __future__ import annotations

import pytest
import pytest_asyncio

from src.applications.deps import get_store
from src.applications.service import seed_store
from src.main import app
from src.policy.activation import UnconfiguredGateProvider
from src.policy.api import PolicyServices, get_catalog_writer, get_policy_services
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier


@pytest.fixture
def services(monkeypatch):
    svc = PolicyServices(gate=UnconfiguredGateProvider(), verifier=SuccessfulCatalogVerifier())
    monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: svc)
    monkeypatch.setitem(app.dependency_overrides, get_catalog_writer, lambda: svc.catalog)
    return svc


@pytest_asyncio.fixture
async def admin_ctx(client, services, monkeypatch):
    store = seed_store()
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    resp = await client.post("/api/v1/auth/login", json={"email": "admin@example.test", "password": "admin-pass-123"})
    admin = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    apps = (await client.get("/api/v1/applications", headers=admin)).json()

    prov = (await client.post(
        "/api/v1/admin/providers",
        json={"name": "OpenAI", "base_url": "https://api.openai.com/v1", "secret_ref": "OPENAI_API_KEY"},
        headers=admin,
    )).json()
    m1 = (await client.post(
        "/api/v1/admin/models",
        json={"provider_id": prov["id"], "model_name": "gpt-4o-mini", "price": {"price_in": "0.15", "price_out": "0.60"}},
        headers=admin,
    )).json()
    m2 = (await client.post(
        "/api/v1/admin/models",
        json={"provider_id": prov["id"], "model_name": "gpt-4o", "price": {"price_in": "2.50", "price_out": "10.00"}},
        headers=admin,
    )).json()
    return admin, apps, m1, m2


async def test_model_capabilities_and_metadata_refresh_endpoints(client, admin_ctx):
    admin, _, m1, _ = admin_ctx

    caps = await client.get("/api/v1/admin/models/capabilities", headers=admin)
    assert caps.status_code == 200
    items = caps.json()["items"]
    assert len(items) == 2
    mini = next(i for i in items if i["model_id"] == m1["id"])
    assert mini["capabilities"]["function_calling"] is True
    assert mini["capabilities"]["vision"] is True
    assert mini["performance"]["average_latency_ms"] is None
    assert "OPENAI_API_KEY" not in caps.text

    refreshed = await client.post(f"/api/v1/admin/models/{m1['id']}/refresh-metadata", headers=admin)
    assert refreshed.status_code == 200
    assert refreshed.json()["profile"]["model_id"] == m1["id"]


async def test_dynamic_smart_routing_policy_without_tiers(client, admin_ctx):
    admin, apps, m1, m2 = admin_ctx
    app_id = apps[0]["id"]

    # Create dynamic smart routing policy with EMPTY rules (no Easy/Medium/Hard!)
    created = await client.post(
        "/api/v1/admin/routing-policies",
        headers=admin,
        json={
            "name": "Dynamic Jev Policy",
            "application_id": app_id,
            "rules": [],
            "smart_routing": {
                "strategy": "balanced",
                "suitability_weight": 0.5,
                "cost_weight": 0.3,
                "latency_weight": 0.2,
                "allowed_model_ids": [],
                "allowed_provider_ids": [],
                "max_estimated_cost_usd": "0.02",
                "min_selection_probability": 0.4,
                "explicit_fallback_models": [m1["id"]],
            },
        },
    )
    assert created.status_code == 201
    v1 = created.json()
    assert v1["smart_routing"]["strategy"] == "balanced"
    assert v1["rules"] == []

    # Validate succeeds without tier rules
    val = await client.post(f"/api/v1/admin/routing-policies/{v1['id']}/validate?version={v1['version']}", headers=admin)
    assert val.status_code == 200
    assert val.json()["valid"] is True

    # Activate directly
    act = await client.post(
        f"/api/v1/admin/routing-policies/{v1['id']}/activate",
        headers=admin,
        json={"version": v1["version"], "confirm": True, "reason": "Activate dynamic Jev smart routing"},
    )
    assert act.status_code == 200
    assert act.json()["action"] == "activate"
