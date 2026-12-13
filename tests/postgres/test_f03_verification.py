"""F03 verification through Admin endpoints backed by PostgreSQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from src.api.admin_policy import get_catalog_verifier
from src.main import app
from src.services.catalog_verification import CatalogVerifier
from src.services.postgres_applications import PostgresApplicationStore
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver
from tests.postgres.test_f02_persistence import login
from tests.postgres.test_f03_catalog import fixture_rows

PROVIDERS = "/api/v1/admin/providers"
OPENAI = {
    "name": "OpenAI fixture",
    "base_url": "https://api.openai.com/v1",
    "secret_ref": "OPENAI_API_KEY",
}


def test_missing_server_credential_cannot_save_provider(postgres_settings, monkeypatch):
    monkeypatch.setattr(postgres_settings, "openai_api_key", "")
    with TestClient(app) as client:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        admin = login(client, ADMIN)
        rejected = client.post(PROVIDERS, headers=admin, json=OPENAI)
        assert rejected.status_code == 422, rejected.text
        assert rejected.json()["error"]["code"] == "CREDENTIAL_MISSING"
        assert fixture_rows(client.get(PROVIDERS, headers=admin)) == []

MODELS = "/api/v1/admin/models"
AUDIT = "/api/v1/admin/f03/audit"
POLICIES = "/api/v1/admin/routing-policies"
GEMINI = {
    "name": "Gemini fixture",
    "base_url": "https://generativelanguage.googleapis.com/v1beta",
    "secret_ref": "GEMINI_API_KEY",
}
ADMIN = "verify-admin@example.test"
ENGINEER = "verify-engineer@example.test"
OPENAI_KEY = "synthetic-openai-verification"
GEMINI_KEY = "synthetic-gemini-verification"


def model_request(provider_id, name):
    return {
        "provider_id": provider_id, "model_name": name, "context_limit": 8192,
        "capabilities": {"chat": True, "max_output_tokens": 1536},
        "price": {"price_in": "0.05", "price_out": "0.40"},
    }


def register_user(store, email, role):
    store.add_user(email, "synthetic-test-pass", role)


@pytest.mark.parametrize("fetch_remote", [False, True])
def test_refresh_model_metadata_persists_and_returns_profile(postgres_settings, postgres_catalog, monkeypatch,
                                                            fetch_remote):
    parts = urlsplit(postgres_settings.database_url)
    options = parse_qs(parts.query)
    options["options"][0] += " -c lock_timeout=1s"
    query = urlencode(options, doseq=True, quote_via=quote)
    monkeypatch.setattr(postgres_settings, "database_url", parts._replace(query=query).geturl())

    async def fetch_metadata(_resolver, model_name):
        assert fetch_remote and model_name == "model_economy"
        return {"description": "Remote model description", "vision": True}

    refreshing = Event()
    resume = Event()
    enrich = ModelMetadataResolver.enrich_catalog_fields

    def pause_refresh(resolver, model_name, **kwargs):
        refreshing.set()
        assert resume.wait(timeout=10)
        return enrich(resolver, model_name, **kwargs)

    monkeypatch.setattr(ModelMetadataResolver, "fetch_openrouter_model", fetch_metadata)
    monkeypatch.setattr(ModelMetadataResolver, "enrich_catalog_fields", pause_refresh)
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as workers:
        admin = login(client, "admin@example.test")
        path = f"{MODELS}/model_economy/refresh-metadata"
        refresh = workers.submit(client.post, path, headers=admin, params={"fetch_remote": fetch_remote})
        try:
            assert refreshing.wait(timeout=5)
            session = workers.submit(login, client, "admin@example.test").result(timeout=4)
            dashboard = workers.submit(client.get, "/api/v1/applications", headers=session).result(timeout=4)
            assert dashboard.status_code == 200
        finally:
            resume.set()
        refreshed = refresh.result(timeout=5)
        assert refreshed.status_code == 200, refreshed.text
        model = refreshed.json()["model"]
        assert model["metadata_updated_at"]
        assert refreshed.json()["profile"]["model_id"] == model["id"] == "model_economy"
        if fetch_remote:
            assert model["metadata_source"] == "openrouter"
            assert model["description"] == "Remote model description"
            assert model["capabilities"]["vision"] is True
        listed = fixture_rows(client.get(MODELS, headers=admin))
        assert model in listed


def test_refresh_model_metadata_requires_admin_and_existing_model(postgres_settings):
    with TestClient(app) as client:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        register_user(store, ENGINEER, "ai_engineer")
        path = f"{MODELS}/missing-model/refresh-metadata"
        assert client.post(path, headers=login(client, ENGINEER)).status_code == 403
        assert client.post(path, headers=login(client, ADMIN)).status_code == 404


def test_verify_catalog_then_validate_and_require_production_gate(postgres_settings, monkeypatch, caplog):
    monkeypatch.setattr(postgres_settings, "openai_api_key", OPENAI_KEY)
    monkeypatch.setattr(postgres_settings, "gemini_api_key", GEMINI_KEY)
    openai_outcomes = iter(("bad_key", "timeout", "success", "success"))
    calls = []

    def upstream(request):
        calls.append((request.method, str(request.url)))
        body = json.loads(request.content) if request.content else None
        if request.url.host == "api.openai.com":
            assert request.headers["authorization"] == f"Bearer {OPENAI_KEY}"
            assert "x-goog-api-key" not in request.headers and not request.url.query
            if request.method == "GET":
                assert request.url.path == "/v1/models"
                outcome = next(openai_outcomes)
                if outcome == "bad_key":
                    return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": OPENAI_KEY}})
                if outcome == "timeout":
                    raise httpx.ReadTimeout(f"synthetic {OPENAI_KEY}", request=request)
                return httpx.Response(200, json={"data": []})
            assert request.url.path == "/v1/chat/completions"
            assert body["messages"] == [{"role": "user", "content": "Reply with OK only."}]
            assert body["max_completion_tokens"] == 1536
            if body["model"] == "gpt-5-mini-unauthorized":
                return httpx.Response(403, json={"error": {"message": OPENAI_KEY}})
            assert body["model"] == "gpt-5-nano"
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"] == GEMINI_KEY
        assert "authorization" not in request.headers and not request.url.query
        if request.method == "GET":
            assert request.url.path == "/v1beta/models"
            return httpx.Response(200, json={"models": []})
        assert request.url.path == "/v1beta/models/gemini-2.5-flash:generateContent"
        assert body["generationConfig"]["maxOutputTokens"] == 1536
        assert body["contents"][0]["parts"] == [{"text": "Reply with OK only."}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "OK"}]}}]})

    monkeypatch.setitem(
        app.dependency_overrides, get_catalog_verifier, lambda: CatalogVerifier(httpx.MockTransport(upstream)),
    )
    with TestClient(app) as client:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        register_user(store, ENGINEER, "ai_engineer")
        admin, engineer = login(client, ADMIN), login(client, ENGINEER)
        assert client.post(PROVIDERS, headers=engineer, json=OPENAI).status_code == 403
        assert client.post(MODELS, headers=engineer, json=model_request("none", "gpt-5-nano")).status_code == 403
        assert client.patch(PROVIDERS + "/none", headers=engineer, json={"verify": True}).status_code == 403
        assert client.patch(MODELS + "/none", headers=engineer, json={"verify": True}).status_code == 403
        assert not calls

        for status, code, retryable in ((422, "CREDENTIAL_INVALID", False), (504, "PROVIDER_TIMEOUT", True)):
            rejected = client.post(PROVIDERS, headers=admin, json=OPENAI)
            assert rejected.status_code == status, rejected.text
            error = rejected.json()["error"]
            assert error["code"] == code
            assert error["details"] == {"field": "secret_ref", "retryable": retryable}
            assert OPENAI_KEY not in rejected.text
            assert fixture_rows(client.get(PROVIDERS, headers=admin)) == []
            assert client.get(AUDIT, headers=admin).json()["items"] == []

        added = client.post(PROVIDERS, headers=admin, json=OPENAI)
        assert added.status_code == 201, added.text
        primary = added.json()
        assert primary["verified_at"] and primary["secret_ref"] == "OPENAI_API_KEY"
        rejected_model = client.post(MODELS, headers=admin, json=model_request(primary["id"], "gpt-5-mini-unauthorized"))
        assert rejected_model.status_code == 422, rejected_model.text
        assert rejected_model.json()["error"]["code"] == "PROVIDER_PERMISSION_DENIED"
        assert rejected_model.json()["error"]["details"]["field"] == "model_name"
        assert OPENAI_KEY not in rejected_model.text
        assert fixture_rows(client.get(MODELS, headers=admin)) == []
        before_unsupported = list(calls)
        unsupported = model_request(primary["id"], "gpt-5-nano")
        unsupported["capabilities"]["chat"] = False
        rejected_chat = client.post(MODELS, headers=admin, json=unsupported)
        assert rejected_chat.status_code == 422, rejected_chat.text
        assert rejected_chat.json()["error"]["details"]["field"] == "capabilities.chat"
        assert calls == before_unsupported
        assert fixture_rows(client.get(MODELS, headers=admin)) == []
        incomplete = model_request(primary["id"], "gpt-5-nano") | {"price": None}
        before_incomplete = list(calls)
        rejected_config = client.post(MODELS, headers=admin, json=incomplete)
        assert rejected_config.json()["error"]["details"]["field"] == "price"
        assert calls == before_incomplete

        second = client.post(PROVIDERS, headers=admin, json=GEMINI)
        assert second.status_code == 201, second.text
        assert second.json()["verified_at"]
        model_ids = []
        for provider, model in ((primary, "gpt-5-nano"), (second.json(), "gemini-2.5-flash")):
            saved = client.post(MODELS, headers=admin, json=model_request(provider["id"], model))
            assert saved.status_code == 201, saved.text
            assert saved.json()["verified_at"]
            assert OPENAI_KEY not in saved.text and GEMINI_KEY not in saved.text
            model_ids.append(saved.json()["id"])

        policy = client.post(POLICIES, headers=admin, json={
            "name": "Verified model candidate",
            "rules": [
                {"difficulty": d, "primary_model": model_ids[0], "fallback_models": [model_ids[1]]}
                for d in ("easy", "medium", "hard")
            ],
        })
        assert policy.status_code == 201, policy.text
        path = f"{POLICIES}/{policy.json()['id']}"
        assert client.post(path + "/validate", headers=admin).json() == {"valid": True, "issues": []}
        candidate_hash = policy.json()["config_hash"]
        blocked = client.post(path + "/activate", headers=admin, json={
            "version": policy.json()["version"], "evaluation_run_id": "missing", "confirm": True, "reason": "Xác nhận cấu hình fixture",
        })
        assert blocked.status_code == 409 and blocked.json()["error"]["details"]["reason"] == "EVIDENCE_MISSING"

        refreshed = client.patch(f"{PROVIDERS}/{primary['id']}", headers=admin, json={"verify": True})
        assert refreshed.status_code == 200, refreshed.text
        models = fixture_rows(client.get(MODELS, headers=admin))
        assert next(model for model in models if model["id"] == model_ids[0])["verified_at"] is None
        validation = client.post(path + "/validate", headers=admin).json()
        assert validation["valid"] is False
        assert {issue["code"] for issue in validation["issues"]} == {"MODEL_NOT_VERIFIED"}
        rechecked = client.patch(f"{MODELS}/{model_ids[0]}", headers=admin, json={"verify": True})
        assert rechecked.status_code == 200 and rechecked.json()["verified_at"]
        assert client.post(path + "/validate", headers=admin).json()["valid"]
        assert client.get(POLICIES, headers=admin).json()["items"][0]["config_hash"] == candidate_hash
        audit = client.get(AUDIT, headers=admin).text
        for credential in (OPENAI_KEY, GEMINI_KEY, "OPENAI_API_KEY", "GEMINI_API_KEY"):
            assert credential not in audit
        assert OPENAI_KEY not in caplog.text and GEMINI_KEY not in caplog.text


@pytest.mark.parametrize("operation", ["create-provider", "verify-provider", "create-model", "verify-model", "failed-model"])
def test_probe_releases_write_lock_and_rechecks_catalog(postgres_settings, monkeypatch, operation):
    monkeypatch.setattr(postgres_settings, "openai_api_key", OPENAI_KEY)
    waiting, release = Event(), Event()
    armed = False

    def upstream(request):
        if armed and not waiting.is_set():
            waiting.set()
            assert release.wait(timeout=15), "Concurrent writes did not finish before release"
            if operation == "failed-model":
                return httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED"}})
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setitem(
        app.dependency_overrides, get_catalog_verifier, lambda: CatalogVerifier(httpx.MockTransport(upstream)),
    )
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as pool:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        admin = login(client, ADMIN)
        provider = client.post(PROVIDERS, headers=admin, json=OPENAI).json()
        model = client.post(MODELS, headers=admin, json=model_request(provider["id"], "gpt-5-nano")).json()
        provider_path, model_path = f"{PROVIDERS}/{provider['id']}", f"{MODELS}/{model['id']}"
        new_model = model_request(provider["id"], "gpt-5-mini")
        second_provider = OPENAI | {"name": "Second OpenAI"}

        def probe():
            if operation == "create-provider":
                return client.post(PROVIDERS, headers=admin, json=second_provider)
            if operation == "verify-provider":
                return client.patch(provider_path, headers=admin, json={"verify": True})
            if operation == "create-model":
                return client.post(MODELS, headers=admin, json=new_model)
            return client.patch(model_path, headers=admin, json={"verify": True})

        def write_in_parallel():
            if operation == "create-provider":
                return client.post(PROVIDERS, headers=admin, json=second_provider)
            if operation in {"verify-provider", "create-model"}:
                return client.patch(provider_path, headers=admin, json={"status": "disabled"})
            if operation == "verify-model":
                return client.patch(model_path, headers=admin, json={"context_limit": 4096})
            return client.patch(model_path, headers=admin, json={"enabled": False})

        armed = True
        pending = pool.submit(probe)
        try:
            assert waiting.wait(timeout=10), "Probe did not reach upstream"
            concurrent_write = pool.submit(write_in_parallel).result(timeout=5)
            assert concurrent_write.is_success, concurrent_write.text
            audit_count = len(client.get(AUDIT, headers=admin).json()["items"])
            assert not pending.done()
        finally:
            release.set()
        result = pending.result(timeout=10)
        assert len(client.get(AUDIT, headers=admin).json()["items"]) == audit_count
        error = result.json()["error"]
        if operation == "create-provider":
            assert result.status_code == 409 and error["details"]["reason"] == "DUPLICATE_PROVIDER"
            assert len(fixture_rows(client.get(PROVIDERS, headers=admin))) == 2
        elif operation == "failed-model":
            assert result.status_code == 422 and error["code"] == "PROVIDER_PERMISSION_DENIED"
        else:
            assert result.status_code == 409, result.text
            assert error["details"]["reason"] == "CATALOG_CHANGED_DURING_VERIFICATION"
        models = fixture_rows(client.get(MODELS, headers=admin))
        assert len(models) == 1
        expected_verified_at = None if operation == "verify-model" else model["verified_at"]
        assert models[0]["verified_at"] == expected_verified_at
        providers = fixture_rows(client.get(PROVIDERS, headers=admin))
        assert next(row for row in providers if row["id"] == provider["id"])["verified_at"] == provider["verified_at"]


def test_discover_models_for_verified_provider_and_create_selected_model(postgres_settings, monkeypatch):
    monkeypatch.setattr(postgres_settings, "openai_api_key", OPENAI_KEY)
    monkeypatch.setattr(postgres_settings, "gemini_api_key", GEMINI_KEY)
    requests = []

    def upstream(request):
        requests.append(request)
        if request.url.host == "api.openai.com":
            assert request.headers["authorization"] == f"Bearer {OPENAI_KEY}"
            if request.method == "GET":
                return httpx.Response(200, json={"data": [
                    {"id": "gpt-5-nano", "owned_by": OPENAI_KEY},
                    {"id": "gpt-5-nano"}, {"id": "invalid/path"},
                ]})
            assert json.loads(request.content)["model"] == "gpt-5-nano"
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"] == GEMINI_KEY
        if request.url.params.get("pageToken"):
            assert request.url.params["pageToken"] == "page-two"
            return httpx.Response(200, json={"models": [
                {"name": "models/gemini-3.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
            ]})
        return httpx.Response(200, json={
            "models": [{"name": "models/embedding-only", "supportedGenerationMethods": ["embedContent"]}],
            "nextPageToken": "page-two",
        })

    monkeypatch.setitem(
        app.dependency_overrides, get_catalog_verifier, lambda: CatalogVerifier(httpx.MockTransport(upstream)),
    )
    with TestClient(app) as client:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        register_user(store, ENGINEER, "ai_engineer")
        admin, engineer = login(client, ADMIN), login(client, ENGINEER)
        for data, expected in ((OPENAI, "gpt-5-nano"), (GEMINI, "gemini-3.5-flash-lite")):
            saved = client.post(PROVIDERS, headers=admin, json=data)
            assert saved.status_code == 201, saved.text
            provider = saved.json()["id"]
            path = f"{PROVIDERS}/{provider}/available-models"
            count = len(requests)
            assert client.get(path, headers=engineer).status_code == 403
            assert len(requests) == count

            response = client.get(path, headers=admin)
            assert response.status_code == 200, response.text
            assert response.json() == {"items": [{"id": expected}]}
            if data is OPENAI:
                created = client.post(MODELS, headers=admin, json=model_request(provider, response.json()["items"][0]["id"]))
                assert created.status_code == 201, created.text
                assert created.json()["verified_at"]

            assert client.patch(f"{PROVIDERS}/{provider}", headers=admin, json={"status": "disabled"}).is_success
            count = len(requests)
            assert client.get(path, headers=admin).json()["error"]["code"] == "PROVIDER_NOT_VERIFIED"
            assert len(requests) == count
