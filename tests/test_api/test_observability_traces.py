import pytest

HISTORY = "/api/v1/requests"


async def test_fallback_trace_matches_contract(f04_http_client):
    response = await f04_http_client.get(f"{HISTORY}/req_001", headers={"Authorization": "Bearer engineer_a"})
    assert response.status_code == 200
    trace = response.json()
    assert trace["id"] == "req_001"
    assert trace["routing"]["policy_version"] == "policy_v1"
    assert trace["routing"]["actual_model"] == "model_balanced"
    assert trace["usage"]["total_tokens"] == 470
    assert trace["estimated_cost_usd"] == "0.0051"
    assert [(a["attempt_number"], a["status"]) for a in trace["attempts"]] == [(1, "timeout"), (2, "success")]


@pytest.mark.parametrize("path", [HISTORY, f"{HISTORY}/req_001"])
async def test_trace_routes_require_authentication(f04_http_client, path):
    assert (await f04_http_client.get(path)).status_code == 401


async def test_out_of_scope_trace_and_missing_trace_return_same_error(f04_http_client):
    headers = {"Authorization": "Bearer engineer_a"}
    outside = await f04_http_client.get(f"{HISTORY}/req_004", headers=headers)
    missing = await f04_http_client.get(f"{HISTORY}/req_missing", headers=headers)
    forced = await f04_http_client.get(HISTORY, params={"application_id": "app_002"}, headers=headers)
    assert outside.status_code == missing.status_code == forced.status_code == 404
    assert outside.json()["error"] == missing.json()["error"] == forced.json()["error"]


@pytest.mark.parametrize("cursor_owner", ["admin", "engineer_b"])
async def test_cursor_from_other_scope_is_reauthorized(f04_http_client, cursor_owner):
    first = await f04_http_client.get(HISTORY, params={"limit": 1}, headers={"Authorization": f"Bearer {cursor_owner}"})
    assert first.status_code == 200
    cursor = first.json()["next_cursor"]
    assert cursor
    scoped = await f04_http_client.get(
        HISTORY, params={"cursor": cursor}, headers={"Authorization": "Bearer engineer_a"}
    )
    assert scoped.status_code == 200
    assert [row["id"] for row in scoped.json()["items"]] == ["req_003", "req_002", "req_001"]


async def test_admin_reads_both_apps_and_invalid_cursor_is_422(f04_http_client):
    headers = {"Authorization": "Bearer admin"}
    response = await f04_http_client.get(HISTORY, headers=headers)
    assert response.status_code == 200
    assert {item["application_id"] for item in response.json()["items"]} == {"app_001", "app_002"}
    assert (await f04_http_client.get(f"{HISTORY}/req_004", headers=headers)).json()["latency_ms"] is None
    invalid = await f04_http_client.get(HISTORY, params={"cursor": "bad-cursor"}, headers=headers)
    assert invalid.status_code == 422


async def test_trace_filters_require_the_same_attempt_and_preserve_app_scope(f04_http_client):
    headers = {"Authorization": "Bearer engineer_a"}
    params = {"status": "success", "fallback_used": True, "attempt_status": "timeout"}
    result = await f04_http_client.get(HISTORY, params=params, headers=headers)
    assert [row["id"] for row in result.json()["items"]] == ["req_001"]
    trace = (await f04_http_client.get(f"{HISTORY}/req_001", headers=headers)).json()
    timeout, success = trace["attempts"]
    assert timeout["model_id"] != success["model_id"]
    assert timeout["error_code"]
    timeout_only = params | {"model_id": timeout["model_id"], "attempt_error_code": timeout["error_code"]}
    assert [row["id"] for row in (await f04_http_client.get(HISTORY, params=timeout_only, headers=headers)).json()["items"]] == [
        "req_001",
    ]
    for extra in ({"model_id": success["model_id"]}, {"fallback_used": False}, {"error_code": "PROVIDER_ERROR"}):
        response = await f04_http_client.get(HISTORY, params=params | extra, headers=headers)
        assert response.json()["items"] == []
    assert (await f04_http_client.get(
        HISTORY, params=params | {"application_id": "app_002"}, headers=headers,
    )).status_code == 404


async def test_trace_filters_validate_typed_codes(f04_http_client):
    headers = {"Authorization": "Bearer engineer_a"}
    for params in ({"error_code": "ATTEMPT_TIMEOUT"}, {"attempt_error_code": "NO_ROUTE"}, {"attempt_status": "retry"}):
        assert (await f04_http_client.get(HISTORY, params=params, headers=headers)).status_code == 422
