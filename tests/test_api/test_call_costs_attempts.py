"""F01/F04: call_costs của Playground nêu model và mã lỗi từng lượt gọi (mentor 07/12, P1 fallback âm thầm)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.main import app
from tests.fixtures.g1_integration_preview import configure_demo


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.setattr(app, "dependency_overrides", {})
    monkeypatch.setattr(app, "state", FastAPI().state)
    configure_demo(app, capture=True)
    with TestClient(app) as client:
        session = client.post(
            "/api/v1/auth/login", json={"email": "engineer.a@example.test", "password": "engineer-a-pass"}
        ).json()
        dashboard = {"Authorization": f"Bearer {session['access_token']}"}
        application = client.post("/api/v1/applications", json={"name": "Call costs"}, headers=dashboard).json()
        key = client.post(
            f"/api/v1/applications/{application['id']}/keys", json={"name": "Key"}, headers=dashboard
        ).json()
        yield client, dashboard, application["id"], {"Authorization": f"Bearer {key['key']}"}


def _playground(client, dashboard, app_id, content):
    return client.post(
        f"/api/v1/applications/{app_id}/playground", headers=dashboard,
        json={"model": "auto", "messages": [{"role": "user", "content": content}]},
    )


def test_playground_fallback_lists_model_status_and_error_per_attempt(pilot):
    client, dashboard, app_id, _ = pilot
    response = _playground(client, dashboard, app_id, "Compare and analyze the options. [fallback]")
    assert response.status_code == 200
    meta = response.json()["gateway_metadata"]
    assert meta["fallback_used"] is True
    generation = meta["call_costs"]["generation"]
    assert len(generation) >= 2
    assert generation[0]["model_id"] != generation[-1]["model_id"]
    assert generation[0]["status"] != "success" and generation[0]["error_code"] is not None
    assert generation[-1]["status"] == "success" and generation[-1]["error_code"] is None
    assert generation[-1]["model_id"] == meta["actual_model"]
    assert all({"model_id", "status", "error_code", "estimated_cost_usd"} <= set(call) for call in generation)
    trace = client.get(f"/api/v1/requests/{meta['request_id']}", headers=dashboard)
    assert trace.is_success
    assert [call["latency_ms"] for call in generation] == [
        attempt["latency_ms"] for attempt in trace.json()["attempts"]
    ]
    assert meta["recorded_cost_usd"] == trace.json()["recorded_cost_usd"]


def test_playground_without_fallback_has_single_attempt_without_error(pilot):
    client, dashboard, app_id, _ = pilot
    response = _playground(client, dashboard, app_id, "Hello there")
    assert response.status_code == 200
    generation = response.json()["gateway_metadata"]["call_costs"]["generation"]
    assert len(generation) == 1
    assert generation[0]["status"] == "success"
    assert generation[0]["error_code"] is None
    assert generation[0]["model_id"]
    assert generation[0]["latency_ms"] >= 0


def test_gateway_key_response_never_exposes_call_costs(pilot):
    client, _, _, gateway = pilot
    response = client.post(
        "/v1/chat/completions", headers=gateway,
        json={"model": "auto", "messages": [{"role": "user", "content": "Compare and analyze the options. [fallback]"}]},
    )
    assert response.status_code == 200
    assert "call_costs" not in response.json()["gateway_metadata"]
    assert "recorded_cost_usd" not in response.json()["gateway_metadata"]
