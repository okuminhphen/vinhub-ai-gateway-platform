"""POST /v1/route: định tuyến không gọi model, cho client tự gọi provider bằng key của người dùng."""

from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.main import app
from tests.fixtures.g1_integration_preview import configure_demo

HARD = [{"role": "user", "content": "Compare and analyze the trade-offs of these two architectures."}]


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.setattr(app, "dependency_overrides", {})
    monkeypatch.setattr(app, "state", FastAPI().state)
    provider = configure_demo(app, capture=True)
    with TestClient(app) as client:
        session = client.post(
            "/api/v1/auth/login", json={"email": "engineer.a@example.test", "password": "engineer-a-pass"}
        ).json()
        dashboard = {"Authorization": f"Bearer {session['access_token']}"}
        application = client.post("/api/v1/applications", json={"name": "Route pilot"}, headers=dashboard).json()
        key = client.post(
            f"/api/v1/applications/{application['id']}/keys", json={"name": "Route key"}, headers=dashboard
        ).json()
        yield client, provider, {"Authorization": f"Bearer {key['key']}"}


def test_route_returns_decision_without_calling_any_provider(pilot):
    client, provider, gateway = pilot
    response = client.post("/v1/route", headers=gateway, json={"messages": HARD})

    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "request_id", "provider", "model", "fallbacks", "reason", "task_type", "difficulty", "confidence",
        "policy_version",
    }
    assert body["model"] and body["provider"] and body["policy_version"]
    assert body["model"] not in body["fallbacks"]
    assert response.headers["x-routed-model"] == body["model"]
    assert response.headers["x-request-id"] == body["request_id"]
    available = {m["id"] for m in client.get("/v1/models", headers=gateway).json()["data"]}
    assert {body["model"], *body["fallbacks"]} <= available
    assert provider.calls == []


def test_route_matches_the_model_chat_completions_would_try_first(pilot):
    client, provider, gateway = pilot
    decision = client.post("/v1/route", headers=gateway, json={"messages": HARD}).json()
    completion = client.post("/v1/chat/completions", headers=gateway, json={"model": "auto", "messages": HARD})
    assert completion.status_code == 200, completion.text
    assert completion.json()["gateway_metadata"]["selected_model"] == decision["model"]
    assert decision["difficulty"] == completion.json()["gateway_metadata"]["difficulty"]


def test_route_filters_by_the_callers_providers(pilot):
    client, _, gateway = pilot
    response = client.post("/v1/route", headers=gateway, json={"messages": HARD, "providers": ["gemini"]})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NO_ROUTE"


def test_route_returns_provider_model_names_and_keeps_fallbacks_on_one_provider(pilot, monkeypatch):
    client, provider, gateway = pilot
    service = app.state.gateway
    original = service._resolve

    async def with_names(caller, messages, at):
        routing = await original(caller, messages, at)
        ids = [model.model_id for model in routing.policy.models]
        names = {model_id: ("openai", f"gpt-test-{i}") for i, model_id in enumerate(ids)}
        names[ids[-1]] = ("gemini", "gemini-test")  # khác provider nên không được vào chuỗi dự phòng openai
        return replace(routing, model_names=names)

    monkeypatch.setattr(service, "_resolve", with_names)
    body = client.post("/v1/route", headers=gateway, json={"messages": HARD, "providers": ["openai"]}).json()
    assert body["provider"] == "openai"
    assert body["model"].startswith("gpt-test-")
    assert all(name.startswith("gpt-test-") for name in body["fallbacks"])
    assert provider.calls == []


def test_route_requires_a_gateway_key(pilot):
    client, _, _ = pilot
    response = client.post("/v1/route", json={"messages": HARD})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    ("payload", "status", "code"),
    [
        ({"messages": [{"role": "system", "content": "Only a system message"}]}, 400, "VALIDATION_ERROR"),
        ({"messages": []}, 422, "SCHEMA_VALIDATION_ERROR"),
        ({"messages": HARD, "providers": ["unknown"]}, 422, "SCHEMA_VALIDATION_ERROR"),
        # Không có trường nào để gửi key provider: field lạ bị từ chối.
        ({"messages": HARD, "api_key": "sk-should-never-be-sent"}, 422, "SCHEMA_VALIDATION_ERROR"),
        ({"messages": HARD, "temperature": 0.2}, 422, "SCHEMA_VALIDATION_ERROR"),
    ],
)
def test_route_validates_the_request(pilot, payload, status, code):
    client, provider, gateway = pilot
    response = client.post("/v1/route", headers=gateway, json=payload)
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert provider.calls == []
