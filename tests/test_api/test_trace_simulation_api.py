"""Integration tests for FR-010 simulation, diagnostics & F03 draft bridge APIs."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from fastapi import Header
from httpx import ASGITransport, AsyncClient

from src.api.admin_policy import PolicyServices, get_policy_services
from src.api.deps import get_current_user, get_readable_app_ids
from src.api.observability import ObservabilitySources, get_caller
from src.main import app
from src.models.f02 import User
from src.models.observability import (
    ModelPrice,
    QualityScore,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    TokenUsage,
)
from src.models.policy import Actor, ModelCreate, PriceInput, ProviderCreate
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.observability_access import CallerContext
from src.services.policy_store import PolicyStore
from tests.fixtures.f03_catalog import successful_verifier

NOW = datetime.now(UTC)


@pytest_asyncio.fixture
async def sim_api_env(monkeypatch):
    store = InMemoryTraceStore()
    effective = NOW - timedelta(days=30)
    pricing = VersionedPricing(
        (
            ModelPrice(
                id=1, model_id="m_fast", effective_from=effective,
                input_usd_per_million=Decimal("0.30"), output_usd_per_million=Decimal("0.90"),
            ),
            ModelPrice(
                id=2, model_id="m_pro", effective_from=effective,
                input_usd_per_million=Decimal("6.00"), output_usd_per_million=Decimal("18.00"),
            ),
        )
    )
    quality = (
        QualityScore(application_id="app_alpha", model_id="m_fast", score=0.78, source="eval_v1"),
        QualityScore(application_id="app_alpha", model_id="m_pro", score=0.94, source="eval_v1"),
    )

    for i in range(4):
        ts = NOW - timedelta(hours=i + 1)
        usage = TokenUsage(prompt_tokens=800, completion_tokens=400, total_tokens=1200)
        model = "m_pro" if i < 2 else "m_fast"
        store.save(RequestTrace(
            id=f"req_alpha_{i}",
            application_id="app_alpha",
            created_at=ts,
            status="success",
            routing=RoutingMetadata(selected_model=model, actual_model=model, policy_version="v1"),
            attempts=(RequestAttempt(
                model_id=model, attempt_number=1, dispatched_at=ts, status="success",
                latency_ms=1200 if model == "m_pro" else 350, usage=usage,
            ),),
            usage=usage,
            latency_ms=1200 if model == "m_pro" else 350,
            routing_decision={
                "strategy": "dynamic_jev_routing:balanced",
                "selected_model": model,
                "routing_latency_ms": 35,
                "decision": {
                    "source": "jev",
                    "selection_probability": 0.9 if model == "m_pro" else 0.75,
                    "candidate_probabilities": {"m_fast": 0.75, "m_pro": 0.92},
                    "candidate_count": 2,
                },
            },
        ))

    # Add one failure trace in app_alpha and one in app_beta (for isolation testing)
    store.save(RequestTrace(
        id="req_alpha_err",
        application_id="app_alpha",
        created_at=NOW - timedelta(hours=2),
        status="error",
        error_code="GUARDRAIL_BLOCKED",
        latency_ms=20,
        safety_flags=("prompt_injection",),
    ))
    store.save(RequestTrace(
        id="req_beta_secret",
        application_id="app_beta",
        created_at=NOW - timedelta(hours=2),
        status="error",
        error_code="PROVIDER_ERROR",
        latency_ms=900,
        attempts=(RequestAttempt(
            model_id="m_pro", attempt_number=1, dispatched_at=NOW - timedelta(hours=2),
            status="error", latency_ms=900, error_code="PROVIDER_SERVER_ERROR",
        ),),
    ))

    # Seed F03 policy store with 2 verified models so draft creation works cleanly
    pstore = PolicyStore()
    psvc = PolicyServices(store=pstore, verifier=successful_verifier())
    admin_actor = Actor(id="u_admin", role="platform_admin")
    prov = psvc.catalog.create_provider(
        admin_actor,
        ProviderCreate(name="OpenAI", base_url="https://api.openai.com/v1", secret_ref="OPENAI_API_KEY"),
    )
    m_fast = psvc.catalog.create_model(
        admin_actor,
        ModelCreate(
            provider_id=prov.id, model_name="gpt-fast",
            price=PriceInput(price_in=Decimal("0.30"), price_out=Decimal("0.90")),
        ),
    )
    m_pro = psvc.catalog.create_model(
        admin_actor,
        ModelCreate(
            provider_id=prov.id, model_name="gpt-pro",
            price=PriceInput(price_in=Decimal("6.00"), price_out=Decimal("18.00")),
        ),
    )

    users = {
        "admin": (
            User(id="u_admin", email="admin@example.com", password_hash="fixture_hash", role="platform_admin", created_at=NOW),
            frozenset({"app_alpha", "app_beta"}),
            CallerContext(role="platform_admin", application_ids=frozenset()),
        ),
        "engineer_alpha": (
            User(id="u_eng", email="eng@example.com", password_hash="fixture_hash", role="ai_engineer", created_at=NOW),
            frozenset({"app_alpha"}),
            CallerContext(role="ai_engineer", application_ids=frozenset({"app_alpha"})),
        ),
    }

    def _resolve_token(authorization: str | None):
        if not authorization or not authorization.startswith("Bearer "):
            return None
        return users.get(authorization.removeprefix("Bearer "))

    def override_caller(authorization: str | None = Header(default=None)):
        entry = _resolve_token(authorization)
        return entry[2] if entry else None

    def override_user(authorization: str | None = Header(default=None)):
        entry = _resolve_token(authorization)
        if entry is None:
            from src.api.errors import ApiError
            raise ApiError(401, "UNAUTHORIZED", "Authentication required")
        return entry[0]

    def override_readable(authorization: str | None = Header(default=None)):
        entry = _resolve_token(authorization)
        return entry[1] if entry else frozenset()

    def override_policy_services():
        yield psvc

    sources = ObservabilitySources(
        store, pricing, frozenset({"app_alpha", "app_beta"}).__contains__, quality, None,
        provider_lookup=lambda ids: {mid: ("prov_1", "OpenAI") for mid in ids},
    )
    monkeypatch.setitem(app.dependency_overrides, get_caller, override_caller)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, override_user)
    monkeypatch.setitem(app.dependency_overrides, get_readable_app_ids, override_readable)
    monkeypatch.setitem(app.dependency_overrides, get_policy_services, override_policy_services)
    monkeypatch.setattr(app.state, "observability_sources", sources, raising=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield {"client": client, "pstore": pstore, "models": (m_fast.id, m_pro.id)}


@pytest.mark.asyncio
async def test_simulation_run_admin_and_engineer_scope(sim_api_env):
    client = sim_api_env["client"]

    # Admin runs simulation on app_alpha
    res = await client.post(
        "/api/v1/observability/simulations/run",
        headers={"Authorization": "Bearer admin"},
        json={"application_id": "app_alpha", "include_default_presets": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["application_id"] == "app_alpha"
    assert body["eligible_traces"] == 4
    assert body["excluded_trace_counts"]["guardrail_blocked"] == 1
    assert len(body["points"]) >= 5
    assert any(p["status"] == "frontier" for p in body["points"])

    # Engineer can run simulation on allowed app_alpha
    eng_ok = await client.post(
        "/api/v1/observability/simulations/run",
        headers={"Authorization": "Bearer engineer_alpha"},
        json={"application_id": "app_alpha", "include_default_presets": True},
    )
    assert eng_ok.status_code == 200

    # Engineer cannot access app_beta
    eng_denied = await client.post(
        "/api/v1/observability/simulations/run",
        headers={"Authorization": "Bearer engineer_alpha"},
        json={"application_id": "app_beta"},
    )
    assert eng_denied.status_code == 404


@pytest.mark.asyncio
async def test_simulation_rejects_unauthenticated_and_invalid_payload(sim_api_env):
    client = sim_api_env["client"]

    unauth = await client.post("/api/v1/observability/simulations/run", json={})
    assert unauth.status_code == 401

    bad = await client.post(
        "/api/v1/observability/simulations/run",
        headers={"Authorization": "Bearer admin"},
        json={
            "scenarios": [
                {"id": "dup", "name": "A", "kind": "fixed_model", "fixed_model_id": "m_fast"},
                {"id": "dup", "name": "B", "kind": "fixed_model", "fixed_model_id": "m_pro"},
            ]
        },
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_diagnostics_endpoint_isolates_traces_by_role(sim_api_env):
    client = sim_api_env["client"]

    # Engineer global query only sees app_alpha traces, never app_beta
    eng_res = await client.get(
        "/api/v1/observability/diagnostics",
        headers={"Authorization": "Bearer engineer_alpha"},
    )
    assert eng_res.status_code == 200
    eng_body = eng_res.json()
    all_ids = [tid for hs in eng_body["hotspots"] for tid in hs["evidence_trace_ids"]]
    assert "req_alpha_err" in all_ids
    assert "req_beta_secret" not in all_ids

    # Admin global query sees both apps
    adm_res = await client.get(
        "/api/v1/observability/diagnostics",
        headers={"Authorization": "Bearer admin"},
    )
    assert adm_res.status_code == 200
    adm_ids = [tid for hs in adm_res.json()["hotspots"] for tid in hs["evidence_trace_ids"]]
    assert "req_beta_secret" in adm_ids


@pytest.mark.asyncio
async def test_create_draft_from_simulation_admin_only_and_never_auto_activates(sim_api_env):
    client = sim_api_env["client"]
    pstore = sim_api_env["pstore"]
    m_fast, m_pro = sim_api_env["models"]

    payload = {
        "scenario_id": "preset_cost",
        "name": "Alpha Cost Frontier Draft",
        "objective": {
            "strategy": "cost_optimized",
            "suitability_weight": 0.30,
            "cost_weight": 0.55,
            "latency_weight": 0.15,
            "allowed_model_ids": [m_fast, m_pro],
        },
        "reason": "Selected from Pareto frontier: -42% cost with minimal suitability drop",
    }

    # Engineer is blocked with 403
    eng_res = await client.post(
        "/api/v1/admin/applications/app_alpha/simulations/create-draft",
        headers={"Authorization": "Bearer engineer_alpha"},
        json=payload,
    )
    assert eng_res.status_code == 403

    # Admin creates immutable F03 draft policy without activating production
    adm_res = await client.post(
        "/api/v1/admin/applications/app_alpha/simulations/create-draft",
        headers={"Authorization": "Bearer admin"},
        json=payload,
    )
    assert adm_res.status_code == 201
    created = adm_res.json()
    assert created["application_id"] == "app_alpha"
    assert created["status"] == "draft"
    assert created["smart_routing"]["strategy"] == "cost_optimized"
    assert pstore.active_for("app_alpha") is None

    # Second call creates a new version on the SAME app policy with blocked_model_ids translated to allowed_model_ids
    payload2 = {
        "scenario_id": "fix_block_pro",
        "name": "Alpha Exclude Pro Draft",
        "objective": {
            "strategy": "balanced",
            "suitability_weight": 0.70,
            "cost_weight": 0.20,
            "latency_weight": 0.10,
        },
        "blocked_model_ids": [m_pro],
        "reason": "Block unstable pro model based on diagnostics hotspot",
    }
    adm_res2 = await client.post(
        "/api/v1/admin/applications/app_alpha/simulations/create-draft",
        headers={"Authorization": "Bearer admin"},
        json=payload2,
    )
    assert adm_res2.status_code == 201
    created2 = adm_res2.json()
    assert created2["id"] == created["id"]
    assert created2["version"] != created["version"]
    assert created2["status"] == "draft"
    assert created2["smart_routing"]["allowed_model_ids"] == [m_fast]
    assert created2["rules"] == []

    # Blocking all catalog models returns 422 NO_ELIGIBLE_MODELS
    all_blocked = await client.post(
        "/api/v1/admin/applications/app_alpha/simulations/create-draft",
        headers={"Authorization": "Bearer admin"},
        json={**payload2, "blocked_model_ids": [m_fast, m_pro]},
    )
    assert all_blocked.status_code == 422


@pytest.mark.asyncio
async def test_diagnostics_rejects_window_exceeding_30_days(sim_api_env):
    client = sim_api_env["client"]
    start = (NOW - timedelta(days=45)).isoformat()
    end = NOW.isoformat()
    res = await client.get(
        "/api/v1/observability/diagnostics",
        headers={"Authorization": "Bearer admin"},
        params={"from": start, "to": end},
    )
    assert res.status_code == 422
