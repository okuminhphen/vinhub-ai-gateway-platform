"""Run the rollback preview through the F02, F03, F04 and F05 API boundaries."""

import pytest
from fastapi.testclient import TestClient

from tests.fixtures.g1_rollback_preview import (
    ADMIN_EMAIL,
    DEMO_PASSWORD,
    build_preview,
    require_acceptance_database,
)

ACTIVE = "/api/v1/routing-policy/active"


@pytest.fixture
def preview(postgres_settings):
    app, sample = build_preview(test_schema=True)
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": DEMO_PASSWORD})
        assert login.status_code == 200
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        yield client, sample


def change(client, sample, version, run_id, *, action="activate", confirm=True):
    return client.post(f"/api/v1/admin/routing-policies/{sample.policy_id}/{action}", json={
        "version": version, "evaluation_run_id": run_id, "confirm": confirm, "reason": "Xác nhận cấu hình fixture",
    })


def assert_playground_trace(client, sample, version):
    response = client.post(f"/api/v1/applications/{sample.app_id}/playground", json={
        "messages": [{"role": "user", "content": "Convert 2 hours to minutes."}],
    })
    assert response.status_code == 200, response.text
    assert response.json()["gateway_metadata"]["policy_version"] == version
    request_id = response.headers["x-request-id"]
    trace = client.get(f"/api/v1/requests/{request_id}")
    assert trace.status_code == 200
    assert trace.json()["routing"]["policy_version"] == version


def test_activation_and_explicit_rollback_record_trace_and_audit(preview):
    client, sample = preview
    for version, run_id, action in (
        (sample.version_a, sample.pass_a, "activate"),
        (sample.version_b, sample.pass_b, "activate"),
        (sample.version_a, sample.pass_a, "rollback"),
    ):
        response = change(client, sample, version, run_id, action=action)
        assert response.status_code == 200, response.text
        assert response.json()["action"] == action
        assert_playground_trace(client, sample, version)

    audit = client.get("/api/v1/admin/f03/audit").json()["items"]
    rollback = next(row for row in audit if row["action"] == "policy.rollback")
    assert rollback["before"] == {"active_version": sample.version_b}
    assert rollback["after"] == {"active_version": sample.version_a, "evaluation_run_id": sample.pass_a, "reason": "Xác nhận cấu hình fixture"}


@pytest.mark.parametrize(("run_field", "confirm", "reason"), [
    ("missing", True, "EVIDENCE_MISSING"),
    ("fail_a", True, "GATE_FAILED"),
    ("expired_a", True, "EVIDENCE_EXPIRED"),
    ("pass_a", False, "CONFIRMATION_REQUIRED"),
])
def test_rollback_rejection_keeps_active_version_and_history(preview, run_field, confirm, reason):
    client, sample = preview
    for version, run_id in ((sample.version_a, sample.pass_a), (sample.version_b, sample.pass_b)):
        response = change(client, sample, version, run_id)
        assert response.status_code == 200, response.text

    history_path = "/api/v1/admin/routing-policies/activations"
    history_before = client.get(history_path).json()
    response = change(client, sample, sample.version_a, getattr(sample, run_field), action="rollback", confirm=confirm)
    assert response.status_code == 409, response.text
    error = response.json()["error"]
    assert error["code"] == "CONFLICT"
    assert error["details"]["reason"] == reason
    assert client.get(ACTIVE, params={"application_id": sample.app_id}).json()["active"]["version"] == sample.version_b
    assert client.get(history_path).json() == history_before


@pytest.mark.parametrize("url", [
    "postgresql://127.0.0.1/p135",
    "postgresql://127.0.0.1/p135_test",
    "postgresql://remote.example.test/p135_acceptance",
    "postgresql://127.0.0.1/p135_acceptance?hostaddr=192.0.2.1",
    "postgresql://127.0.0.1/p135_acceptance?options=-csearch_path%3Dpublic",
])
def test_preview_rejects_unisolated_database(url):
    with pytest.raises(RuntimeError, match="p135_acceptance"):
        require_acceptance_database(url)


def test_preview_rejects_production_before_touching_postgres(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(RuntimeError, match="non-production"):
        build_preview()
