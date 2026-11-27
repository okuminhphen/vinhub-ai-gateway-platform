"""F02 login and Playground HTTP routes against the F04 trace fixture port."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import get_store
from src.main import app
from tests.fixtures.g1_integration_preview import configure_demo


@pytest.fixture
def gateway_client(monkeypatch):
    # Keep the main app routes and middleware. Isolate injected sources per test.
    monkeypatch.setattr(app, "dependency_overrides", {})
    monkeypatch.setattr(app, "state", FastAPI().state)
    configure_demo(app)
    with TestClient(app) as client:
        yield client


def login(client, email, password):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def own_app(client, headers):
    response = client.get("/api/v1/applications", headers=headers)
    assert response.status_code == 200 and len(response.json()) == 1
    return response.json()[0]["id"]


def send(client, app_id, headers, prompt):
    response = client.post(
        f"/api/v1/applications/{app_id}/playground",
        json={"messages": [{"role": "user", "content": prompt}]},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    metadata = response.json()["gateway_metadata"]
    assert metadata["request_id"] == response.headers["x-request-id"]
    return metadata


def test_f02_playground_links_to_success_and_fallback_traces(gateway_client):
    client = gateway_client
    engineer = login(client, "engineer.a@example.test", "engineer-a-pass")
    app_id = own_app(client, engineer)

    for prompt, expected in (("Synthetic success", ["success"]), ("[fallback] Synthetic timeout", ["timeout", "success"])):
        metadata = send(client, app_id, engineer, prompt)
        response = client.get(f"/api/v1/requests/{metadata['request_id']}", headers=engineer)
        assert response.status_code == 200, response.text
        trace = response.json()
        assert trace["id"] == metadata["request_id"] and trace["application_id"] == app_id
        assert trace["routing"]["policy_version"] == metadata["policy_version"]
        assert trace["routing"]["actual_model"] == metadata["actual_model"]
        assert trace["estimated_cost_usd"] == metadata["estimated_cost_usd"]
        assert trace["status"] == "success"
        assert trace["names"]["applications"] == {app_id: "IT Helpdesk"}
        assert set(trace["names"]["models"]) == {attempt["model_id"] for attempt in trace["attempts"]}
        if trace["fallback_used"]:
            assert trace["names"]["models"] == {"model_strong": "Strong Model", "model_balanced": "Balanced Model"}
        assert [attempt["status"] for attempt in trace["attempts"]] == expected
        assert prompt not in response.text and "[MOCK]" not in response.text


def test_f02_grants_scope_trace_history_metrics_and_alert_admin(gateway_client):
    client = gateway_client
    admin = login(client, "admin@example.test", "admin-pass-123")
    a = login(client, "engineer.a@example.test", "engineer-a-pass")
    b = login(client, "engineer.b@example.test", "engineer-b-pass")
    app_a, app_b = own_app(client, a), own_app(client, b)
    id_a = send(client, app_a, a, "[fallback] Synthetic A")["request_id"]
    id_b = send(client, app_b, b, "Synthetic B")["request_id"]
    for actor, own, other, other_app in ((a, id_a, id_b, app_b), (b, id_b, id_a, app_a)):
        history = client.get("/api/v1/requests", headers=actor)
        assert [row["id"] for row in history.json()["items"]] == [own]
        assert set(history.json()["names"]["applications"]) == {history.json()["items"][0]["application_id"]}
        assert other_app not in history.json()["names"]["applications"]
        summary = client.get("/api/v1/metrics/summary", headers=actor)
        assert summary.json()["total_requests"] == 1
        for path in ("/requests", "/metrics/summary", "/metrics/by-model", "/alerts"):
            assert client.get(f"/api/v1{path}", params={"application_id": other_app}, headers=actor).status_code == 404
        foreign = client.get(f"/api/v1/requests/{other}", headers=actor)
        missing = client.get("/api/v1/requests/req_missing", headers=actor)
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json()["error"] == missing.json()["error"]
        assert client.get("/api/v1/admin/alert-thresholds", headers=actor).status_code == 403

    assert client.get("/api/v1/metrics/summary", headers=admin).json()["total_requests"] == 2
    assert client.get("/api/v1/admin/alert-thresholds", headers=admin).status_code == 200
    assert client.get(f"/api/v1/requests/{id_b}", headers=admin).status_code == 200


def test_observability_requires_a_dashboard_session(gateway_client):
    for path in ("/metrics/summary", "/requests", "/alerts", "/admin/alert-thresholds"):
        url = f"/api/v1{path}"
        assert gateway_client.get(url).status_code == 401
        assert gateway_client.get(url, headers={"Authorization": "Bearer engineer_a"}).status_code == 401


def test_existing_session_loses_trace_access_when_app_read_is_revoked(gateway_client):
    client = gateway_client
    engineer = login(client, "engineer.a@example.test", "engineer-a-pass")
    admin = login(client, "admin@example.test", "admin-pass-123")
    app_id = own_app(client, engineer)
    request_id = send(client, app_id, engineer, "Synthetic request")["request_id"]
    trace = f"/api/v1/requests/{request_id}"
    assert client.get(trace, headers=engineer).status_code == 200

    store = app.dependency_overrides[get_store]()
    user_id = client.get("/api/v1/auth/me", headers=engineer).json()["id"]
    assert store.members.pop((app_id, user_id)).can_read
    assert client.get("/api/v1/auth/me", headers=engineer).status_code == 200
    assert client.get(trace, headers=engineer).status_code == 404
    history = client.get("/api/v1/requests", headers=engineer).json()
    assert history["items"] == []
    assert history["names"] == {"applications": {}, "models": {}}
    assert client.get(trace, headers=admin).status_code == 200
