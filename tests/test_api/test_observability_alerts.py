from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.models.observability import AlertThresholdConfig

THRESHOLDS = "/api/v1/admin/alert-thresholds"
ALERTS = "/api/v1/alerts"
ADMIN = {"Authorization": "Bearer admin"}
ENGINEER_A = {"Authorization": "Bearer engineer_a"}
ENGINEER_B = {"Authorization": "Bearer engineer_b"}
EXAMPLE = {"metric": "total_cost_usd", "threshold": "0.001", "application_id": "app_001", "window_hours": 1}


async def test_admin_creates_edits_and_disables_threshold(f04_http_client):
    created = await f04_http_client.post(THRESHOLDS, json=EXAMPLE, headers=ADMIN)
    assert created.status_code == 201
    rule = created.json()
    assert rule["metric"] == "total_cost_usd" and rule["unit"] == "USD"
    assert rule["version"] == 1 and rule["enabled"]
    path = f"{THRESHOLDS}/{rule['id']}"
    changed = await f04_http_client.patch(path, json={"threshold": "0.003", "window_hours": 24}, headers=ADMIN)
    assert changed.status_code == 200 and changed.json()["version"] == 2
    assert Decimal(changed.json()["threshold"]) == Decimal("0.003")
    disabled = await f04_http_client.patch(path, json={"enabled": False}, headers=ADMIN)
    assert disabled.status_code == 200 and not disabled.json()["enabled"]
    assert disabled.json()["version"] == 3 and disabled.json()["window_hours"] == 24
    retry = await f04_http_client.patch(path, json={"enabled": False}, headers=ADMIN)
    assert retry.json() == disabled.json()
    result = await f04_http_client.get(THRESHOLDS, headers=ADMIN)
    assert result.status_code == 200 and result.json() == [disabled.json()]


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", THRESHOLDS, None),
        ("POST", THRESHOLDS, EXAMPLE),
        ("PATCH", f"{THRESHOLDS}/unknown", {"enabled": False}),
    ],
)
async def test_management_routes_enforce_roles(f04_http_client, method, path, payload):
    anonymous = await f04_http_client.request(method, path, json=payload)
    assert anonymous.status_code == 401
    refused = await f04_http_client.request(method, path, json=payload, headers=ENGINEER_A)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "FORBIDDEN"


async def test_alerts_apply_app_and_system_scope(f04_http_client, f04_alert_monitor, f04_clock):
    for app_id in (None, "app_001"):
        f04_alert_monitor.create(
            AlertThresholdConfig(
                metric="p95_latency_ms",
                threshold=Decimal("100"),
                application_id=app_id,
            )
        )
    f04_clock.now = datetime(2026, 11, 16, 9, tzinfo=UTC)
    f04_alert_monitor.evaluate()
    assert (await f04_http_client.get(ALERTS)).status_code == 401
    admin = await f04_http_client.get(ALERTS, headers=ADMIN)
    assert {row["application_id"] for row in admin.json()} == {None, "app_001"}
    engineer = await f04_http_client.get(ALERTS, headers=ENGINEER_A)
    (alert,) = engineer.json()
    assert alert["application_id"] == "app_001" and alert["unit"] == "ms"
    assert alert["window_end"] == "2026-11-16T09:00:00Z"
    assert alert["measured_value"] == "11620"
    assert (await f04_http_client.get(ALERTS, headers=ENGINEER_B)).json() == []
    outside = await f04_http_client.get(ALERTS, params={"application_id": "app_002"}, headers=ENGINEER_A)
    absent = await f04_http_client.get(ALERTS, params={"application_id": "unknown"}, headers=ENGINEER_A)
    assert outside.status_code == absent.status_code == 404
    assert outside.json()["error"] == absent.json()["error"]
    empty = await f04_http_client.get(ALERTS, params={"from": "2026-11-17"}, headers=ADMIN)
    assert empty.status_code == 200 and empty.json() == []
    changed = await f04_http_client.patch(
        f"{THRESHOLDS}/{alert['threshold_id']}",
        json={"threshold": "12000"},
        headers=ADMIN,
    )
    assert changed.status_code == 200
    assert (await f04_http_client.get(ALERTS, headers=ENGINEER_A)).json() == [alert]


@pytest.mark.parametrize(
    "invalid",
    [
        {"threshold": "0"},
        {"threshold": "-1"},
        {"threshold": "NaN"},
        {"window_hours": 6},
        {"window_hours": True},
        {"enabled": "yes"},
        {"metric": "total_tokens"},
        {"unit": "ms"},
    ],
)
async def test_threshold_contract_rejects_invalid_input(f04_http_client, invalid):
    invalid = await f04_http_client.post(THRESHOLDS, json={**EXAMPLE, **invalid}, headers=ADMIN)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "SCHEMA_VALIDATION_ERROR"


async def test_admin_checks_app_existence_and_rejects_null_and_empty_patch(f04_http_client):
    unknown = await f04_http_client.post(THRESHOLDS, json={**EXAMPLE, "application_id": "unknown"}, headers=ADMIN)
    assert unknown.status_code == 404
    assert (
        await f04_http_client.patch(f"{THRESHOLDS}/unknown", json={"threshold": "1"}, headers=ADMIN)
    ).status_code == 404
    rule = await f04_http_client.post(THRESHOLDS, json=EXAMPLE, headers=ADMIN)
    path = f"{THRESHOLDS}/{rule.json()['id']}"
    for payload in ({}, {"threshold": None}, {"unit": "ms"}):
        response = await f04_http_client.patch(path, json=payload, headers=ADMIN)
        assert response.status_code == 422
    assert (await f04_http_client.get(THRESHOLDS, headers=ADMIN)).json()[0]["version"] == 1
