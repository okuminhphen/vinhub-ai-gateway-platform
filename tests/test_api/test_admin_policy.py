"""API F03: phân quyền, hợp đồng lỗi, luồng tạo → validate → kích hoạt."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio

from src.api.admin_policy import PolicyServices, get_catalog_writer, get_policy_services
from src.api.deps import get_store
from src.config import Settings
from src.main import app
from src.models.policy import GateReport
from src.services.activation import FixtureGateProvider
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.applications import seed_store
from src.services.catalog_verification import CatalogVerifier
from src.services.observability import InMemoryTraceStore
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier


@pytest.fixture
def services(monkeypatch):
    svc = PolicyServices(gate=FixtureGateProvider(), verifier=SuccessfulCatalogVerifier())
    monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: svc)
    monkeypatch.setitem(app.dependency_overrides, get_catalog_writer, lambda: svc.catalog)
    return svc


@pytest_asyncio.fixture
async def auth_headers(client, monkeypatch):
    store = seed_store()
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)

    async def headers(email, password):
        response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    admin = await headers("admin@example.test", "admin-pass-123")
    engineer = await headers("engineer.a@example.test", "engineer-a-pass")
    admin_id = store.find_user_by_email("admin@example.test").id
    return admin, engineer, admin_id


async def _seed(client, admin):
    prov = (await client.post(
        "/api/v1/admin/providers",
        json={"name": "P1", "base_url": "https://p1", "secret_ref": "P1_KEY"}, headers=admin,
    )).json()
    ids = []
    for name in ("fast", "balanced", "strong"):
        r = await client.post(
            "/api/v1/admin/models",
            json={"provider_id": prov["id"], "model_name": name,
                  "price": {"price_in": "0.5", "price_out": "1.5"}},
            headers=admin,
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
        "constraints": {"max_cost_per_request_usd": "0.05"},
    }


async def test_requires_auth_and_admin_role(client, services, auth_headers):
    _, engineer, _ = auth_headers
    r = await client.get("/api/v1/admin/models")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"

    r = await client.get("/api/v1/admin/models", headers=engineer)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


async def test_policy_list_reports_limits_of_the_running_gateway(client, services, auth_headers, monkeypatch):
    admin, _, _ = auth_headers
    config = ActiveRoutingSettings(
        max_cost_usd="0.031", max_input_tokens=8192, request_timeout_ms=17300, attempt_timeout_ms=4100,
    )
    gateway = ActivePolicyGateway(Settings(_env_file=None), config, InMemoryTraceStore())
    monkeypatch.setattr(app.state, "gateway", gateway, raising=False)
    monkeypatch.setenv("F01_MAX_COST_USD", "0.07")
    monkeypatch.setenv("F01_MAX_INPUT_TOKENS", "16384")

    response = await client.get("/api/v1/admin/routing-policies", headers=admin)

    assert response.status_code == 200
    assert response.json()["runtime_limits"] == {
        "max_cost_usd": "0.031", "max_input_tokens": 8192, "request_timeout_ms": 17300, "attempt_timeout_ms": 4100,
    }


async def test_policy_list_uses_current_environment_without_an_active_gateway(client, services, auth_headers, monkeypatch):
    admin, _, _ = auth_headers
    monkeypatch.setattr(app.state, "gateway", None, raising=False)
    url = "/api/v1/admin/routing-policies"
    for cost, limit, request_ms, attempt_ms in (("0.012", 8192, 15000, 3300), ("0.023", 32768, 18000, 4200)):
        monkeypatch.setenv("F01_MAX_COST_USD", cost)
        monkeypatch.setenv("F01_MAX_INPUT_TOKENS", str(limit))
        monkeypatch.setenv("F01_REQUEST_TIMEOUT_MS", str(request_ms))
        monkeypatch.setenv("F01_ATTEMPT_TIMEOUT_MS", str(attempt_ms))
        response = await client.get(url, headers=admin)

        assert response.status_code == 200
        assert response.json()["runtime_limits"] == {
            "max_cost_usd": cost, "max_input_tokens": limit, "request_timeout_ms": request_ms, "attempt_timeout_ms": attempt_ms,
        }


async def test_admin_can_create_patch_and_clear_a_policy_input_limit(client, services, auth_headers):
    admin, _, _ = auth_headers
    body = _policy_body(await _seed(client, admin))
    path = "/api/v1/admin/routing-policies"
    created = await client.post(path, headers=admin, json={
        **body, "constraints": {**body["constraints"], "max_input_tokens": 4096},
    })
    assert created.status_code == 201
    assert created.json()["constraints"]["max_input_tokens"] == 4096
    policy_path = f"{path}/{created.json()['id']}"

    patched = await client.patch(policy_path, headers=admin, json={
        "constraints": {**body["constraints"], "max_input_tokens": 2048},
    })
    assert patched.status_code == 200
    assert patched.json()["constraints"]["max_input_tokens"] == 2048
    renamed = await client.patch(policy_path, headers=admin, json={"name": "Renamed limits policy"})
    assert renamed.status_code == 200
    assert renamed.json()["constraints"]["max_input_tokens"] == 2048

    cleared = await client.patch(policy_path, headers=admin, json={
        "constraints": {**body["constraints"], "max_input_tokens": None},
    })
    assert cleared.status_code == 200
    assert "max_input_tokens" not in cleared.json()["constraints"]


async def test_policy_runtime_limits_are_admin_only(client, services, auth_headers):
    _, engineer, _ = auth_headers

    response = await client.get("/api/v1/admin/routing-policies", headers=engineer)

    assert response.status_code == 403
    assert "runtime_limits" not in response.json()


async def test_gemini_key_is_rejected_without_echo_or_audit(client, services, auth_headers):
    admin, _, _ = auth_headers
    synthetic_key = "AQ." + "SyntheticKeyForRegression123456789"
    response = await client.post("/api/v1/admin/providers", headers=admin, json={
        "name": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "secret_ref": synthetic_key,
    })
    assert response.status_code == 422
    assert synthetic_key not in response.text
    assert not services.store.providers
    assert not services.store.audit


async def test_admin_registers_verified_groq_provider_and_qwen_model(client, services, auth_headers, monkeypatch):
    admin, engineer, _ = auth_headers
    key = "synthetic-groq-key"
    model_name = "qwen/qwen3.8-27b"
    settings = Settings(_env_file=None, groq_api_key=key)
    monkeypatch.setattr("src.services.catalog_verification.get_settings", lambda: settings)

    def respond(request):
        assert request.url.host == "api.groq.com"
        assert request.headers["authorization"] == f"Bearer {key}"
        if request.url.path == "/openai/v1/models":
            return httpx.Response(200, json={"data": [{"id": model_name}]})
        assert request.url.path == "/openai/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    services.catalog.verifier = CatalogVerifier(httpx.MockTransport(respond))
    provider_body = {"name": "Groq", "base_url": "https://api.groq.com/openai/v1", "secret_ref": "GROQ_API_KEY"}
    denied = await client.post("/api/v1/admin/providers", json=provider_body, headers=engineer)
    assert denied.status_code == 403
    provider = await client.post("/api/v1/admin/providers", json=provider_body, headers=admin)
    assert provider.status_code == 201
    assert key not in provider.text and provider.json()["verified_at"]
    provider_id = provider.json()["id"]
    models = await client.get(f"/api/v1/admin/providers/{provider_id}/available-models", headers=admin)
    assert models.status_code == 200 and models.json() == {"items": [{"id": model_name}]}
    model = await client.post("/api/v1/admin/models", headers=admin, json={
        "provider_id": provider_id, "model_name": model_name, "context_limit": 131072,
        "capabilities": {"max_output_tokens": 1024}, "price": {"price_in": "0.80", "price_out": "4.00"},
    })
    assert model.status_code == 201
    assert model.json()["verified_at"]


async def test_public_catalog_omits_provider_configuration(client, services, auth_headers):
    admin, _, _ = auth_headers
    await _seed(client, admin)
    r = await client.get("/api/v1/models", headers=admin)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 3
    assert "P1_KEY" not in r.text and "base_url" not in r.text
    assert items[0]["price_in"] == "0.50000000" or items[0]["price_in"] == "0.5"


async def test_create_validate_activate_flow(client, services, auth_headers):
    admin, engineer, admin_id = auth_headers
    ids = await _seed(client, admin)
    created = await client.post("/api/v1/admin/routing-policies", json=_policy_body(ids), headers=admin)
    assert created.status_code == 201
    policy = created.json()
    assert policy["status"] == "draft" and policy["constraints"]["max_cost_per_request_usd"] == "0.05"

    check = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/validate", headers=admin)
    assert check.json() == {"valid": True, "issues": []}

    act_body = {"version": policy["version"], "evaluation_run_id": "eval_1", "confirm": True, "reason": "Xác nhận cấu hình fixture"}
    r = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/activate", json=act_body, headers=admin)
    assert r.status_code == 409  # chưa có bằng chứng F05
    assert r.json()["error"]["details"]["reason"] == "EVIDENCE_MISSING"

    version = services.store.versions[policy["version"]]
    services.gate.add(GateReport(
        evaluation_run_id="eval_1", kind="regression", run_status="completed", status="pass",
        policy_version=version.version, config_hash=version.snapshot.config_hash,
        dataset_version="heldout_v1", held_out=True, criteria_version="c1",
        valid_until=datetime.now(UTC) + timedelta(hours=1),
    ))
    r = await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/activate", json=act_body, headers=admin)
    assert r.status_code == 200
    assert r.json()["actor_id"] == admin_id and r.json()["version"] == policy["version"]

    readable = (await client.get("/api/v1/applications", headers=engineer)).json()
    active = (await client.get(
        "/api/v1/routing-policy/active", params={"application_id": readable[0]["id"]}, headers=engineer,
    )).json()["active"]
    assert active["version"] == policy["version"]


async def test_validate_returns_actionable_issue(client, services, auth_headers):
    admin, _, _ = auth_headers
    ids = await _seed(client, admin)
    body = _policy_body(ids)
    body["rules"][0]["primary_model"] = "ghost"
    policy = (await client.post("/api/v1/admin/routing-policies", json=body, headers=admin)).json()
    result = (await client.post(f"/api/v1/admin/routing-policies/{policy['id']}/validate", headers=admin)).json()
    assert result["valid"] is False
    assert {"code": "MODEL_NOT_FOUND", "path": "rules[0].primary_model"}.items() <= result["issues"][0].items()


async def test_patch_creates_new_version_and_rejects_bad_schema(client, services, auth_headers):
    admin, _, _ = auth_headers
    ids = await _seed(client, admin)
    policy = (await client.post("/api/v1/admin/routing-policies", json=_policy_body(ids), headers=admin)).json()
    r = await client.patch(f"/api/v1/admin/routing-policies/{policy['id']}", json={"name": "Renamed"}, headers=admin)
    assert r.status_code == 200 and r.json()["version"] != policy["version"]

    bad = await client.post(
        "/api/v1/admin/providers",
        json={"name": "Leaky", "base_url": "https://example.test", "secret_ref": "sk-live-123"}, headers=admin,
    )
    assert bad.status_code == 422
    assert (await client.patch("/api/v1/admin/routing-policies/policy_999", json={}, headers=admin)).status_code == 404


@pytest.mark.parametrize("value", ["1536", True, False, 1536.5, 1536.0, 0, -1, None])
async def test_model_api_rejects_invalid_output_token_limit_at_capability(client, services, auth_headers, value):
    admin, _, _ = auth_headers
    model_id, *_ = await _seed(client, admin)
    provider_id = services.store.models[model_id].provider_id
    capabilities = {"chat": True, "max_output_tokens": value}

    created = await client.post("/api/v1/admin/models", headers=admin, json={
        "provider_id": provider_id, "model_name": "bad-limit", "capabilities": capabilities,
    })
    updated = await client.patch(f"/api/v1/admin/models/{model_id}", headers=admin, json={
        "capabilities": capabilities,
    })
    for response in (created, updated):
        assert response.status_code == 422, response.text
        assert response.json()["error"]["details"][0]["loc"] == ["body", "capabilities", "max_output_tokens"]
    assert "max_output_tokens" not in services.store.models[model_id].capabilities


async def test_model_api_accepts_optional_output_token_limit_and_other_capabilities(client, services, auth_headers):
    admin, _, _ = auth_headers
    model_id, *_ = await _seed(client, admin)
    capabilities = {"chat": True, "max_output_tokens": 1536, "modalities": ["text"]}

    created = await client.post("/api/v1/admin/models", headers=admin, json={
        "provider_id": services.store.models[model_id].provider_id,
        "model_name": "valid-limit", "capabilities": capabilities,
    })
    assert created.status_code == 201, created.text
    assert created.json()["capabilities"] == capabilities
    model_path = f"/api/v1/admin/models/{model_id}"
    updated = await client.patch(model_path, headers=admin, json={"capabilities": capabilities})
    assert updated.status_code == 200, updated.text
    assert updated.json()["capabilities"] == capabilities
    unchanged = await client.patch(model_path, headers=admin, json={"context_limit": 8192})
    assert unchanged.json()["capabilities"] == capabilities
    changed = await client.patch(model_path, headers=admin, json={"capabilities": {"chat": True}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["capabilities"] == {"chat": True}


async def test_policy_api_defaults_updates_and_keeps_fallback_errors(client, services, auth_headers):
    admin, _, _ = auth_headers
    ids = await _seed(client, admin)
    policy = (await client.post("/api/v1/admin/routing-policies", json=_policy_body(ids), headers=admin)).json()
    assert policy["fallback_on"] == ["timeout", "rate_limited", "server_error", "connection", "auth"]

    path = f"/api/v1/admin/routing-policies/{policy['id']}"
    narrowed = await client.patch(path, json={"fallback_on": ["server_error", "timeout"]}, headers=admin)
    assert narrowed.status_code == 200
    assert narrowed.json()["fallback_on"] == ["timeout", "server_error"]
    assert narrowed.json()["config_hash"] != policy["config_hash"]
    renamed = await client.patch(path, json={"name": "Renamed"}, headers=admin)
    assert renamed.json()["fallback_on"] == ["timeout", "server_error"]
    versions = (await client.get(path + "/versions", headers=admin)).json()["items"]
    assert [item["fallback_on"] for item in versions][-1] == policy["fallback_on"]


async def test_policy_api_creates_and_validates_explicit_auth_fallback(client, services, auth_headers):
    admin, _, _ = auth_headers
    ids = await _seed(client, admin)
    policies = "/api/v1/admin/routing-policies"
    created = await client.post(policies, json=_policy_body(ids) | {"fallback_on": ["auth"]}, headers=admin)
    assert created.status_code == 201, created.text
    policy = created.json()
    assert policy["fallback_on"] == ["auth"]
    validated = await client.post(f"{policies}/{policy['id']}/validate", params={"version": policy["version"]}, headers=admin)
    assert validated.status_code == 200 and validated.json()["valid"]
    versions = await client.get(f"{policies}/{policy['id']}/versions", headers=admin)
    assert versions.status_code == 200 and versions.json()["items"][0]["fallback_on"] == ["auth"]


@pytest.mark.parametrize("invalid", [["bad_request"], ["timeout", "http_400"], "timeout"])
async def test_policy_api_rejects_unsupported_fallback_errors(client, services, auth_headers, invalid):
    admin, _, _ = auth_headers
    ids = await _seed(client, admin)
    body = _policy_body(ids) | {"fallback_on": invalid}
    response = await client.post("/api/v1/admin/routing-policies", json=body, headers=admin)
    assert response.status_code == 422
    assert not services.store.versions


async def test_policy_api_reports_empty_fallback_errors_and_blocks_activation(client, services, auth_headers):
    admin, engineer, _ = auth_headers
    ids = await _seed(client, admin)
    body = _policy_body(ids) | {"fallback_on": []}
    assert (await client.post("/api/v1/admin/routing-policies", json=body, headers=engineer)).status_code == 403
    policy = (await client.post("/api/v1/admin/routing-policies", json=body, headers=admin)).json()
    path = f"/api/v1/admin/routing-policies/{policy['id']}"
    result = (await client.post(path + "/validate", headers=admin)).json()
    assert result["valid"] is False
    assert result["issues"][0]["code"] == "FALLBACK_ERRORS_EMPTY"

    version = services.store.versions[policy["version"]]
    services.gate.add(GateReport(
        evaluation_run_id="eval_empty", kind="regression", run_status="completed", status="pass",
        policy_version=version.version, config_hash=version.snapshot.config_hash,
        dataset_version="heldout_v1", held_out=True, criteria_version="c1",
        valid_until=datetime.now(UTC) + timedelta(hours=1),
    ))
    activation = await client.post(path + "/activate", headers=admin, json={
        "version": policy["version"], "evaluation_run_id": "eval_empty", "confirm": True, "reason": "Xác nhận cấu hình fixture",
    })
    assert activation.status_code == 400
    assert activation.json()["error"]["details"]["issues"][0]["code"] == "FALLBACK_ERRORS_EMPTY"
    assert not services.store.activations
