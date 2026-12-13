from decimal import Decimal

import pytest

from src.services.observability import ingest_trace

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
    assert trace["recorded_cost_usd"] == trace["estimated_cost_usd"]
    assert [(a["attempt_number"], a["status"]) for a in trace["attempts"]] == [(1, "timeout"), (2, "success")]


@pytest.mark.parametrize(("winning_usage", "subtotal"), [
    ({"prompt_tokens": 120, "completion_tokens": 350, "total_tokens": 470}, Decimal("0.0042")),
    ({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}, Decimal(0)),
    (None, None),
])
async def test_incomplete_cost_shows_the_same_recorded_subtotal_in_history_and_trace(
    f04_http_client, f04_store, f04_samples, winning_usage, subtotal,
):
    source = next(trace for trace in f04_samples["traces"] if trace["id"] == "req_001")
    ingest_trace(f04_store, {
        **source,
        "id": "req_partial_cost",
        "estimated_cost_usd": None,
        "attempts": [
            {**source["attempts"][0], "usage": None, "estimated_cost_usd": None},
            {**source["attempts"][1], "usage": winning_usage, "estimated_cost_usd": None},
        ],
    })
    headers = {"Authorization": "Bearer engineer_a"}
    history = await f04_http_client.get(HISTORY, headers=headers)
    detail = await f04_http_client.get(f"{HISTORY}/req_partial_cost", headers=headers)
    assert history.is_success and detail.is_success
    item = next(row for row in history.json()["items"] if row["id"] == "req_partial_cost")
    for payload in (item, detail.json()):
        assert payload["estimated_cost_usd"] is None
        recorded = payload["recorded_cost_usd"]
        assert (Decimal(recorded) if recorded is not None else None) == subtotal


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


@pytest.fixture
def flagged_traces(f04_store):
    """Một request bị gắn cờ ở mỗi app, cùng thời điểm với dữ liệu mẫu."""
    for request_id, app_id in (("req_flag_a", "app_001"), ("req_flag_b", "app_002")):
        ingest_trace(f04_store, {
            "id": request_id, "application_id": app_id, "created_at": "2026-11-16T08:30:00Z",
            "status": "success", "safety_flags": ["prompt_injection"],
        })


@pytest.mark.parametrize(("caller", "expected"), [
    ("engineer_a", ["req_flag_a"]), ("engineer_b", ["req_flag_b"]), ("admin", ["req_flag_b", "req_flag_a"]),
])
async def test_safety_flag_filter_stays_in_app_scope(f04_http_client, flagged_traces, caller, expected):
    headers = {"Authorization": f"Bearer {caller}"}
    response = await f04_http_client.get(HISTORY, params={"safety_flag": "prompt_injection"}, headers=headers)
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == expected


async def test_safety_flag_filter_pages_and_combines_with_app_filter(f04_http_client, flagged_traces):
    headers = {"Authorization": "Bearer admin"}
    params = {"safety_flag": "prompt_injection", "limit": 1}
    first = (await f04_http_client.get(HISTORY, params=params, headers=headers)).json()
    second = (await f04_http_client.get(HISTORY, params=params | {"cursor": first["next_cursor"]}, headers=headers)).json()
    assert [first["items"][0]["id"], second["items"][0]["id"]] == ["req_flag_b", "req_flag_a"]
    assert second["next_cursor"] is None
    outside = await f04_http_client.get(
        HISTORY, params=params | {"application_id": "app_002"}, headers={"Authorization": "Bearer engineer_a"},
    )
    assert outside.status_code == 404


async def test_trace_detail_shows_safety_flags_only_in_scope(f04_http_client, flagged_traces):
    headers = {"Authorization": "Bearer engineer_a"}
    flagged = await f04_http_client.get(f"{HISTORY}/req_flag_a", headers=headers)
    assert flagged.json()["safety_flags"] == ["prompt_injection"]
    assert (await f04_http_client.get(f"{HISTORY}/req_001", headers=headers)).json()["safety_flags"] == []
    assert (await f04_http_client.get(f"{HISTORY}/req_flag_b", headers=headers)).status_code == 404


async def test_safety_flag_outside_allowlist_is_422(f04_http_client, flagged_traces):
    headers = {"Authorization": "Bearer admin"}
    response = await f04_http_client.get(HISTORY, params={"safety_flag": "private-canary"}, headers=headers)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "SCHEMA_VALIDATION_ERROR"
    assert "private-canary" not in response.text
    assert (await f04_http_client.get(HISTORY, params={"safety_flag": "prompt_injection"})).status_code == 401

