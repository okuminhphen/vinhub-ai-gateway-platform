import pytest

SUMMARY = "/api/v1/metrics/summary"
BY_MODEL = "/api/v1/metrics/by-model"


async def test_main_app_rejects_fixture_credentials(client):
    response = await client.get(SUMMARY, headers={"Authorization": "Bearer admin"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    ("name", "total", "cost"),
    [
        ("engineer_a", 3, "0.00768"),
        ("engineer_b", 2, "0"),
        ("admin", 5, "0.00768"),
    ],
)
async def test_metrics_are_scoped_without_app_filter(f04_http_client, name, total, cost):
    response = await f04_http_client.get(SUMMARY, headers={"Authorization": f"Bearer {name}"})
    assert response.status_code == 200
    body = response.json()
    assert body["total_requests"] == total
    assert body["total_cost_usd"] == cost


@pytest.mark.parametrize("endpoint", [SUMMARY, BY_MODEL])
async def test_metrics_reject_missing_auth_and_outside_app(f04_http_client, endpoint):
    assert (await f04_http_client.get(endpoint)).status_code == 401
    headers = {"Authorization": "Bearer engineer_a"}
    outside = await f04_http_client.get(endpoint, params={"application_id": "app_002"}, headers=headers)
    unknown = await f04_http_client.get(endpoint, params={"application_id": "app_unknown"}, headers=headers)
    assert outside.status_code == unknown.status_code == 404
    assert outside.json()["error"] == unknown.json()["error"]
    admin = await f04_http_client.get(
        endpoint, params={"application_id": "app_unknown"}, headers={"Authorization": "Bearer admin"}
    )
    assert admin.status_code == 404 and admin.json()["error"] == unknown.json()["error"]


async def test_model_and_date_filters_and_scoped_quality(f04_http_client):
    headers = {"Authorization": "Bearer engineer_a"}
    params = {"from": "2026-11-16T08:00:00Z", "to": "2026-11-16T09:00:00Z", "model_id": "model_balanced"}
    response = await f04_http_client.get(BY_MODEL, params=params, headers=headers)
    assert response.status_code == 200
    (item,) = response.json()
    assert item["total_requests"] == 2
    assert item["total_attempts"] == 3
    assert item["total_tokens"] == 770
    assert item["quality"][0]["source"] == "fixture_eval"
    assert item["quality"][0]["application_id"] == "app_001"
    day = await f04_http_client.get(SUMMARY, params={"from": "2026-11-16", "to": "2026-11-17"}, headers=headers)
    assert day.status_code == 200 and day.json()["total_requests"] == 3
    empty = await f04_http_client.get(SUMMARY, params={"from": "2026-11-17", "to": "2026-11-18"}, headers=headers)
    assert empty.status_code == 200 and empty.json()["p95_latency_ms"] is None
    assert empty.json()["total_requests"] == 0
    invalid = await f04_http_client.get(SUMMARY, params={"from": "2026-11-16T08:00:00"}, headers=headers)
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "SCHEMA_VALIDATION_ERROR"
