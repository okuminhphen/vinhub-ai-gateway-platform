from datetime import UTC, datetime, timedelta

import pytest

from tests.fixtures.trace_analysis import seed_gemini_incident

PATH = "/api/v1/metrics/trace-diagnostics"


@pytest.mark.parametrize("role", ["admin", "engineer_a"])
async def test_trace_diagnostics_returns_only_the_requested_app(f04_http_client, f04_store, role):
    end = datetime.now(UTC)
    seed_gemini_incident(f04_store, end)
    headers = {"Authorization": f"Bearer {role}"}
    response = await f04_http_client.get(PATH, params={"application_id": "app_001", "end": end.isoformat(), "window_hours": 1},
                                         headers=headers)
    assert response.status_code == 200
    first = response.json()["groups"][0]
    assert first["status"] == "increased"
    assert "outside_app" not in first["trace_ids"]
    assert (await f04_http_client.get(f"/api/v1/requests/{first['trace_ids'][0]}", headers=headers)).status_code == 200


async def test_trace_diagnostics_accepts_twenty_four_hour_window(f04_http_client):
    end = datetime.now(UTC)
    response = await f04_http_client.get(
        PATH, params={"application_id": "app_001", "end": end.isoformat(), "window_hours": 24},
        headers={"Authorization": "Bearer admin"},
    )
    assert response.status_code == 200
    current = response.json()["current"]
    assert datetime.fromisoformat(current["end"]) - datetime.fromisoformat(current["start"]) == timedelta(days=1)


async def test_trace_diagnostics_does_not_reveal_app_outside_scope(f04_http_client):
    end = datetime.now(UTC).isoformat()
    for app_id in ("app_002", "missing"):
        response = await f04_http_client.get(PATH, params={"application_id": app_id, "end": end},
                                             headers={"Authorization": "Bearer engineer_a"})
        assert response.status_code == 404


@pytest.mark.parametrize("params", [{}, {"window_hours": 7}, {"end": "2026-12-05"},
                                   {"end": "2026-12-05T10:00:00"}, {"end": "1700000000"},
                                   {"end": "0001-01-01T00:00:00Z"}])
async def test_trace_diagnostics_validates_parameters(f04_http_client, params):
    query = {"application_id": "app_001"}
    if params:
        query.update({"end": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(), **params})
    response = await f04_http_client.get(PATH, params=query, headers={"Authorization": "Bearer admin"})
    assert response.status_code == 422
