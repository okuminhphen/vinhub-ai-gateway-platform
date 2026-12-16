"""Verify catalog key isolation using PostgreSQL and an HTTP provider fixture."""

from types import SimpleNamespace

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.config import get_settings
from src.core.db import migrate, open_postgres
from src.gateway.active_gateway import ActiveRoutingSettings, resolve_classifier_api_key
from src.main import app
from src.policy.api import get_catalog_verifier
from src.policy.catalog_verification import CatalogVerifier
from tests.postgres.test_active_policy_gateway import activate_fixture
from tests.postgres.test_f02_persistence import login
from tests.postgres.test_f03_catalog import policy_body, save_policy
from tests.postgres.test_f03_verification import (
    ADMIN,
    ENGINEER,
    MODELS,
    OPENAI,
    PROVIDERS,
    model_request,
    register_user,
)


def test_provider_keys_stay_separate_and_rotate_only_after_verification(postgres_settings, monkeypatch):
    monkeypatch.setenv("PROVIDER_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-legacy-provider-key")
    get_settings.cache_clear()
    keys = ["synthetic-project-first-1111", "synthetic-project-second-2222", "synthetic-project-next-3333"]
    rejected = "synthetic-rejected-provider-key"
    model_calls = []

    def upstream(request):
        key = request.headers["authorization"].removeprefix("Bearer ")
        assert request.url.host == "api.openai.com"
        if key == rejected:
            return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": key}})
        if key not in keys:
            raise AssertionError("Expected the configured fixture key for this connection")
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "gpt-5-nano"}]})
        model_calls.append(key)
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setitem(app.dependency_overrides, get_catalog_verifier,
                        lambda: CatalogVerifier(httpx.MockTransport(upstream)))
    with TestClient(app) as client:
        store = PostgresApplicationStore(postgres_settings.database_url)
        register_user(store, ADMIN, "platform_admin")
        register_user(store, ENGINEER, "ai_engineer")
        admin, engineer = login(client, ADMIN), login(client, ENGINEER)

        def create(name, key, headers=admin):
            return client.post(PROVIDERS, headers=headers, json={**OPENAI, "name": name, "api_key": key})

        assert create("Forbidden provider", keys[0], engineer).status_code == 403
        first, second = [create(f"OpenAI project {n}", key) for n, key in enumerate(keys[:2])]
        assert [first.status_code, second.status_code] == [201, 201]
        assert [first.json()["credential_last4"], second.json()["credential_last4"]] == ["1111", "2222"]
        classifier = ActiveRoutingSettings(
            classifier_model="gpt-5-nano", classifier_provider_id=second.json()["id"],
            classifier_price_in="0.05", classifier_price_out="0.40",
        )
        assert resolve_classifier_api_key(get_settings(), classifier) == keys[1]
        assert resolve_classifier_api_key(get_settings(), classifier.model_copy(
            update={"classifier_provider_id": "unknown"},
        )) == ""
        assert resolve_classifier_api_key(get_settings(), classifier.model_copy(
            update={"classifier_provider_id": ""},
        )) == "synthetic-legacy-provider-key"
        for response in (first, second):
            model = client.post(MODELS, headers=admin, json=model_request(response.json()["id"], "gpt-5-nano"))
            assert model.status_code == 201
        assert model_calls == keys[:2]

        path = f"{PROVIDERS}/{first.json()['id']}"
        failure = client.patch(path, headers=admin, json={"api_key": rejected})
        assert failure.status_code == 422
        assert failure.json()["error"]["code"] == "CREDENTIAL_INVALID"
        restored = client.get(PROVIDERS, headers=admin)
        assert next(p for p in restored.json()["items"] if p["id"] == first.json()["id"]) == first.json()
        rotated = client.patch(path, headers=admin, json={"api_key": keys[2]})
        assert rotated.status_code == 200
        assert rotated.json()["credential_last4"] == "3333"
        audit = client.get("/api/v1/admin/f03/audit", headers=admin)
        for response in (first, second, failure, restored, rotated, audit):
            assert all(key not in response.text for key in (*keys, rejected))

    with open_postgres(postgres_settings.database_url) as conn:
        rows = conn.execute("SELECT ciphertext FROM provider_credentials").fetchall()
    assert len(rows) == 3
    assert all(key.encode() not in row["ciphertext"] for key in keys for row in rows)


def test_gateway_uses_pinned_provider_key_and_blocks_replacement_on_active_provider(postgres_settings, monkeypatch):
    url = postgres_settings.database_url
    migrate(url)
    users = PostgresApplicationStore(url)
    register_user(users, ADMIN, "platform_admin")
    engineer = users.add_user(ENGINEER, "synthetic-test-pass", "ai_engineer")
    application = users.create_app(engineer, "Isolated provider keys", None)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", application.id)
    monkeypatch.setenv("F01_CLASSIFIER_MODEL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-legacy-provider-key")
    monkeypatch.setenv("PROVIDER_CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    primary_key = "synthetic-primary-key-1111"
    fallback_key = "synthetic-fallback-key-2222"
    calls = []

    def upstream(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "gpt-5-nano"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    async def complete(*, api_key, **_options):
        calls.append(api_key)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="120"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2, total_tokens=12),
        )

    monkeypatch.setitem(app.dependency_overrides, get_catalog_verifier,
                        lambda: CatalogVerifier(httpx.MockTransport(upstream)))
    monkeypatch.setattr("litellm.acompletion", complete)
    with TestClient(app) as client:
        admin, dashboard = login(client, ADMIN), login(client, ENGINEER)
        providers, models = [], []
        for name, key in (("OpenAI primary", primary_key), ("OpenAI fallback", fallback_key)):
            created = client.post(PROVIDERS, headers=admin, json={**OPENAI, "name": name, "api_key": key})
            assert created.status_code == 201
            providers.append(created.json())
            model = client.post(MODELS, headers=admin, json=model_request(created.json()["id"], "gpt-5-nano"))
            assert model.status_code == 201
            models.append(model.json())
        draft = save_policy(client, admin, policy_body(models, application_id=application.id))
        activate_fixture(url, draft)
        changed = client.patch(f"{PROVIDERS}/{providers[0]['id']}", headers=admin,
                               json={"api_key": "synthetic-new-active-key-3333"})
        assert changed.status_code == 409
        assert changed.json()["error"]["details"]["reason"] == "PROVIDER_ACTIVE"
        response = client.post(f"/api/v1/applications/{application.id}/playground", headers=dashboard, json={
            "messages": [{"role": "user", "content": "Convert 2 hours to minutes. Reply with the number only."}],
        })
        assert response.status_code == 200
        if calls != [primary_key]:
            raise AssertionError("Expected the pinned provider credential")
