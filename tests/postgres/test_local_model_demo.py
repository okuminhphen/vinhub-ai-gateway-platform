"""Default startup, real PostgreSQL and a synthetic provider HTTP boundary."""

import json
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openai import AsyncOpenAI

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.config import get_settings
from src.core.db import migrate, open_postgres
from src.gateway.live_demo import LiveDemoSettings
from src.main import app
from src.policy.local_catalog import demo_binding, load_demo_catalog, seed_demo_catalog


@pytest.fixture
def local_demo(monkeypatch, postgres_url):
    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    store.add_user("admin@demo.test", "synthetic-pass-123", "platform_admin")
    engineer = store.add_user("engineer@demo.test", "synthetic-pass-123", "ai_engineer")
    other = store.add_user("other@demo.test", "synthetic-pass-123", "ai_engineer")
    application = store.create_app(engineer, "IT Helpdesk", None)
    second = store.create_app(other, "Other application", None)
    config = LiveDemoSettings(_env_file=None, app_id=application.id, model="test-model",
                              price_in="0.05", price_out="0.40", quota_confirmed=True, egress_confirmed=True)
    version = seed_demo_catalog(postgres_url, config, "admin@demo.test")
    assert seed_demo_catalog(postgres_url, config, "admin@demo.test") == version
    calls = []

    async def reply(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={
            "id": "synthetic_completion", "object": "chat.completion", "created": 1, "model": "test-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "120"},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        })

    clients = []
    def client_factory(**kwargs):
        assert kwargs["max_retries"] == 0
        assert kwargs["timeout"] == 15
        client = AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)))
        clients.append(client)
        return client

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    monkeypatch.setenv("AUTH_SECRET", "synthetic-server-secret" * 3)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-provider-key")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("LIVE_DEMO_ENABLED", "true")
    for name in type(config).model_fields:
        if name == "enabled":
            continue
        value = getattr(config, name)
        if value is not None:
            monkeypatch.setenv(f"LIVE_DEMO_{name.upper()}", str(value))
        else:
            monkeypatch.delenv(f"LIVE_DEMO_{name.upper()}", raising=False)
    monkeypatch.setattr("src.main.AsyncOpenAI", client_factory)
    monkeypatch.setattr("src.main.LiveDemoSettings", lambda: LiveDemoSettings(_env_file=None))
    monkeypatch.setattr(app, "state", FastAPI().state)
    monkeypatch.setattr(app, "dependency_overrides", {})
    get_settings.cache_clear()
    try:
        yield store, application, second, config, version, calls
    finally:
        get_settings.cache_clear()


def login(client, email):
    result = client.post("/api/v1/auth/login", json={"email": email, "password": "synthetic-pass-123"})
    assert result.status_code == 200
    return {"Authorization": f"Bearer {result.json()['access_token']}"}


def test_catalog_seed_is_stable_and_app_scoped(local_demo, postgres_url):
    _, application, second, config, version, _ = local_demo
    snapshot, _ = load_demo_catalog(postgres_url, config)
    assert snapshot.app_id == application.id != second.id
    assert snapshot.version == version
    assert all(len(route) == 1 for route in snapshot.routes.values())
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT count(*) AS n FROM routing_policy_versions").fetchone()["n"] == 1
        assert conn.execute("SELECT secret_ref FROM providers").fetchone()["secret_ref"] == "OPENAI_API_KEY"
    assert demo_binding(config)[2] == version


def test_playground_persists_trace_and_key_survives_restart(local_demo, postgres_url):
    _, application, _, _, version, calls = local_demo
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        assert login(client, "admin@demo.test")
        key = client.post(f"/api/v1/applications/{application.id}/keys", headers=headers,
                          json={"name": "one-use"}).json()
        auth = {"Authorization": f"Bearer {key['key']}"}
        response = client.post(f"/api/v1/applications/{application.id}/playground", headers=headers,
                               json={"messages": [{"role": "user", "content": "Convert 2 hours. test@example.test"}]})
        assert response.status_code == 200
        result = response.json()
        request_id = result["gateway_metadata"]["request_id"]
        assert response.headers["x-request-id"] == request_id
        trace = client.get(f"/api/v1/requests/{request_id}", headers=headers)
        assert trace.status_code == 200
        assert trace.json()["routing"]["policy_version"] == version
        assert len(trace.json()["attempts"]) == 1
        assert trace.json()["usage"] == result["usage"]
        assert "[EMAIL_1_" in json.dumps(calls[0]) and "test@example.test" not in json.dumps(calls[0])
        with open_postgres(postgres_url) as conn:
            row = conn.execute("SELECT cost_usd FROM requests WHERE id = %s", (request_id,)).fetchone()
            assert str(row["cost_usd"]) == "0.0000013"
            assert conn.execute("SELECT count(*) AS n FROM request_attempts WHERE request_id = %s",
                                (request_id,)).fetchone()["n"] == 1
        listed = client.get(f"/api/v1/applications/{application.id}/keys", headers=headers).json()
        assert all("key" not in k and "key_hash" not in k for k in listed)
        assert client.post("/v1/chat/completions", headers=auth,
                           json={"model": "auto", "messages": [{"role": "user", "content": "Convert 2 hours"}]}).status_code == 200
        assert client.delete(f"/api/v1/keys/{key['id']}", headers=headers).status_code == 204
    count = len(calls)
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        assert client.get(f"/api/v1/applications/{application.id}", headers=headers).status_code == 200
        assert client.get(f"/api/v1/requests/{request_id}", headers=headers).status_code == 200
        assert client.post("/v1/chat/completions", headers=auth,
                           json={"model": "auto", "messages": [{"role": "user", "content": "Test"}]}).status_code == 401
    assert len(calls) == count


def test_denied_key_disabled_app_and_oversize_never_dispatch(local_demo):
    _, application, second, _, _, calls = local_demo
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        other_headers = login(client, "other@demo.test")
        body = {"messages": [{"role": "user", "content": "Convert 2 hours"}]}
        assert client.post(f"/api/v1/applications/{application.id}/playground",
                           headers=other_headers, json=body).status_code == 404
        assert client.post(f"/api/v1/applications/{second.id}/playground",
                           headers=headers, json=body).status_code == 404
        # A valid but unconfigured app has no route.
        assert client.post(f"/api/v1/applications/{second.id}/playground",
                           headers=other_headers, json=body).status_code == 503
        key = client.post(f"/api/v1/applications/{application.id}/keys", headers=headers,
                          json={"name": "disabled-app"}).json()
        auth = {"Authorization": f"Bearer {key['key']}"}
        oversized = {"messages": [{"role": "user", "content": "x" * 3000}]}
        assert client.post(f"/api/v1/applications/{application.id}/playground",
                           headers=headers, json=oversized).status_code == 400
        assert client.patch(f"/api/v1/applications/{application.id}",
                            headers=headers, json={"status": "disabled"}).status_code == 200
        assert client.post(f"/api/v1/applications/{application.id}/playground",
                           headers=headers, json=body).status_code == 409
        assert client.post("/v1/chat/completions", headers=auth, json={"model": "auto", **body}).status_code == 403
    assert calls == []


def test_timeout_produces_one_postgres_attempt(local_demo, monkeypatch):
    _, application, _, _, _, calls = local_demo

    async def timeout(_self, model_id, payload):
        calls.append("timeout")
        from src.gateway.prompt_routing import ProviderTimeoutError
        raise ProviderTimeoutError

    monkeypatch.setattr("src.gateway.live_demo.OpenAIDemoProvider.invoke", timeout)
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        result = client.post(f"/api/v1/applications/{application.id}/playground", headers=headers,
                             json={"messages": [{"role": "user", "content": "Convert 2 hours"}]})
        assert result.status_code == 503
        trace = client.get(f"/api/v1/requests/{result.headers['x-request-id']}", headers=headers)
        assert trace.status_code == 200
        assert [a["status"] for a in trace.json()["attempts"]] == ["timeout"]
    assert calls == ["timeout"]

def test_openai_timeout_falls_back_to_gemini_and_persists_both_attempts(local_demo, postgres_url, monkeypatch):
    _, application, _, config, _, _ = local_demo
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-key")
    version = seed_demo_catalog(postgres_url, config, "admin@demo.test", include_gemini=True)
    assert seed_demo_catalog(postgres_url, config, "admin@demo.test", include_gemini=True) == version
    snapshot, _ = load_demo_catalog(postgres_url, config, include_gemini=True)
    calls = []

    async def timeout(request):
        assert request.url.host == "api.openai.com"
        assert request.headers["authorization"] == "Bearer synthetic-provider-key"
        calls.append("openai")
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    async def reply(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
        assert request.headers["x-goog-api-key"] == "synthetic-gemini-key"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        assert body["generationConfig"]["maxOutputTokens"] == config.max_output_tokens
        assert body["systemInstruction"]["parts"] == [{"text": "Reply with the number."}]
        assert body["contents"][0]["role"] == "user"
        assert body["contents"][0]["parts"][0]["text"].startswith("Convert 2 hours. [EMAIL_1_")
        calls.append("gemini")
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "120"}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 2,
                              "thoughtsTokenCount": 1, "totalTokenCount": 13},
        })

    def openai_client(**kwargs):
        assert kwargs["max_retries"] == 0
        assert kwargs["timeout"] == 8
        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout)))

    http_client = httpx.AsyncClient

    def gemini_client(**kwargs):
        assert kwargs["timeout"] == 8
        return http_client(**kwargs, transport=httpx.MockTransport(reply))

    monkeypatch.setattr("src.main.AsyncOpenAI", openai_client)
    monkeypatch.setattr("src.main.AsyncClient", gemini_client)
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        result = client.post(
            f"/api/v1/applications/{application.id}/playground", headers=headers,
            json={"messages": [{"role": "system", "content": "Reply with the number."},
                               {"role": "user", "content": "Convert 2 hours. test@example.test"}]},
        )
        assert result.status_code == 200, result.json()
        request_id = result.headers["x-request-id"]
        trace = client.get(f"/api/v1/requests/{request_id}", headers=headers).json()
        assert trace["routing"]["policy_version"] == version
        assert trace["fallback_used"] is True
        assert [attempt["status"] for attempt in trace["attempts"]] == ["timeout", "success"]
        assert [attempt["model_id"] for attempt in trace["attempts"]] == list(snapshot.routes["easy"])
        assert trace["usage"]["total_tokens"] == 13
        assert trace["estimated_cost_usd"] is None
        assert Decimal(trace["attempts"][1]["estimated_cost_usd"]) == Decimal("0.0000105")
        with open_postgres(postgres_url) as conn:
            attempts = conn.execute(
                "SELECT status FROM request_attempts WHERE request_id = %s ORDER BY attempt_number",
                (request_id,),
            ).fetchall()
            assert [attempt["status"] for attempt in attempts] == ["timeout", "success"]
    assert calls == ["openai", "gemini"]

    monkeypatch.setenv("LIVE_DEMO_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")
        reloaded = client.get(f"/api/v1/requests/{request_id}", headers=headers).json()
        assert reloaded["attempts"] == trace["attempts"]


def test_classifier_routes_two_models_and_simulated_timeout_falls_back(local_demo, postgres_url, monkeypatch):
    """Small LLM label picks the cheap or strong model; the demo tag forces one labelled fallback."""
    _, application, _, config, _, _ = local_demo
    demo_env = {"HARD_MODEL": "hard-model", "HARD_PRICE_IN": "0.25", "HARD_PRICE_OUT": "2.00",
                "CLASSIFIER_MODEL": "classifier-model", "CLASSIFIER_PRICE_IN": "0.05", "CLASSIFIER_PRICE_OUT": "0.40",
                "FAULT_INJECTION": "true", "FAULT_DELAY_MS": "0"}
    for name, value in demo_env.items():
        monkeypatch.setenv(f"LIVE_DEMO_{name}", value)
    multi = LiveDemoSettings(_env_file=None)
    version = seed_demo_catalog(postgres_url, multi, "admin@demo.test")
    assert seed_demo_catalog(postgres_url, multi, "admin@demo.test") == version
    snapshot, _ = load_demo_catalog(postgres_url, multi)
    # The earlier single-model seed keeps its hashed ID; the new hard model gets a readable one.
    cheap, strong = demo_binding(config)[0], "openai-hard-model"
    assert snapshot.routes == {"easy": (cheap, strong), "medium": (strong, cheap), "hard": (strong, cheap)}
    sent = []

    async def reply(request):
        body = json.loads(request.content)
        if "response_format" in body:
            assert body["model"] == "classifier-model"
            prompt = body["messages"][1]["content"]
            assert "[simulate-timeout]" not in prompt and "test@example.test" not in prompt
            hard = "Compare" in prompt
            label = {"task_type": "reasoning" if hard else "conversion",
                     "difficulty": "hard" if hard else "easy", "confidence": 0.9 if hard else 0.95}
            content, usage = json.dumps(label), {"prompt_tokens": 80, "completion_tokens": 9, "total_tokens": 89}
        else:
            sent.append((body["model"], json.dumps(body["messages"])))
            content, usage = "OK", {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
        return httpx.Response(200, json={
            "id": "synthetic", "object": "chat.completion", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": usage,
        })

    def openai_client(**kwargs):
        assert kwargs["max_retries"] == 0
        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(reply)))

    monkeypatch.setattr("src.main.AsyncOpenAI", openai_client)
    with TestClient(app) as client:
        headers = login(client, "engineer@demo.test")

        def run(prompt):
            result = client.post(f"/api/v1/applications/{application.id}/playground", headers=headers,
                                 json={"messages": [{"role": "user", "content": prompt}]})
            assert result.status_code == 200, result.json()
            trace = client.get(f"/api/v1/requests/{result.headers['x-request-id']}", headers=headers).json()
            return result.json()["gateway_metadata"], trace

        meta, trace = run("Convert 2 hours to minutes for test@example.test")
        assert (meta["task_type"], meta["difficulty"], meta["classification_confidence"]) == ("conversion", "easy", 0.95)
        assert meta["routing_reason"] == "Small LLM classification" and meta["actual_model"] == cheap
        assert trace["classification"] == {"task_type": "conversion", "difficulty": "easy", "confidence": 0.95}

        meta, trace = run("Compare two rollout plans and recommend one")
        assert (meta["difficulty"], meta["actual_model"]) == ("hard", strong)
        assert trace["routing"]["reason"] == "Small LLM classification"

        meta, trace = run("[simulate-timeout] Convert 2 hours to minutes")
        assert meta["fallback_used"] is True and meta["actual_model"] == strong
        assert [(a["model_id"], a["status"], a["error_code"]) for a in trace["attempts"]] == [
            (cheap, "timeout", "SIMULATED_TIMEOUT"), (strong, "success", None)]
        # No tokens were sent on the simulated attempt, so the request keeps a complete cost.
        assert trace["attempts"][0]["usage"] == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        assert Decimal(trace["attempts"][0]["estimated_cost_usd"]) == 0
        assert meta["estimated_cost_usd"] is not None
        # Chi phí request gồm lượt classifier: 80 + 9 token ở 0,05/0,40 USD mỗi 1M token.
        (classifier,) = trace["auxiliary_calls"]
        assert classifier["model_id"] == "classifier-classifier-model"
        assert Decimal(classifier["estimated_cost_usd"]) == Decimal("0.0000076")
        assert Decimal(trace["estimated_cost_usd"]) == (
            Decimal(trace["attempts"][1]["estimated_cost_usd"]) + Decimal(classifier["estimated_cost_usd"]))
        assert len(trace["attempts"]) == 2
        request_id = meta["request_id"]
    # The simulated attempt never reached the provider; only the real models were called.
    assert [model for model, _ in sent] == ["test-model", "hard-model", "hard-model"]
    assert all("simulate-timeout" not in messages and "test@example.test" not in messages for _, messages in sent)
    with open_postgres(postgres_url) as conn:
        rows = conn.execute("SELECT error_code FROM request_attempts WHERE request_id = %s ORDER BY attempt_number",
                            (request_id,)).fetchall()
        assert [row["error_code"] for row in rows] == ["SIMULATED_TIMEOUT", None]
        stored = conn.execute("SELECT model_id, cost_usd FROM request_auxiliary_calls WHERE request_id = %s",
                              (request_id,)).fetchall()
        assert [(row["model_id"], row["cost_usd"]) for row in stored] == [
            ("classifier-classifier-model", Decimal("0.0000076"))]
        row = conn.execute("SELECT task_type, confidence, routing_reason FROM requests WHERE id = %s",
                           (request_id,)).fetchone()
        assert (row["task_type"], row["confidence"], row["routing_reason"]) == (
            "conversion", 0.95, "Small LLM classification")
