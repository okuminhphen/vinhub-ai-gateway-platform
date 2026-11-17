from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.services.observability import get_trace, ingest_trace, request_history
from src.services.observability_access import CallerContext, NotFoundError


def test_history_filters_model_status_and_half_open_window(f04_store, f04_admin, f04_pricing):
    page = request_history(
        f04_store,
        f04_admin,
        f04_pricing,
        application_id="app_001",
        model_id="model_balanced",
        status="success",
        start=datetime(2026, 11, 16, 8, tzinfo=UTC),
        end=datetime(2026, 11, 16, 9, tzinfo=UTC),
    )
    assert [item.id for item in page.items] == ["req_002", "req_001"]
    assert page.next_cursor is None


def test_cursor_breaks_timestamp_ties_and_never_widens_scope(f04_store, f04_admin, f04_pricing):
    first = request_history(f04_store, f04_admin, f04_pricing, limit=1)
    second = request_history(f04_store, f04_admin, f04_pricing, limit=1, cursor=first.next_cursor)
    assert first.items[0].created_at == second.items[0].created_at
    assert [first.items[0].id, second.items[0].id] == ["req_005", "req_003"]
    third = request_history(f04_store, f04_admin, f04_pricing, limit=10, cursor=second.next_cursor)
    assert [item.id for item in third.items] == ["req_002", "req_001", "req_004"]
    assert third.next_cursor is None

    engineer = CallerContext(role="ai_engineer", application_ids={"app_001"})
    scoped = request_history(f04_store, engineer, f04_pricing, cursor=first.next_cursor)
    assert [item.id for item in scoped.items] == ["req_003", "req_002", "req_001"]
    with pytest.raises(NotFoundError):
        request_history(f04_store, engineer, f04_pricing, application_id="app_002", cursor=first.next_cursor)


def test_trace_detail_returns_ordered_metadata_only(f04_store, f04_samples, f04_admin, f04_pricing):
    trace_id = f"req_{uuid4().hex}"
    payload = {**f04_samples["traces"][0], "id": trace_id, "prompt": "synthetic private input"}
    payload["attempts"][0]["provider_error"] = "synthetic private error"
    ingest_trace(f04_store, payload)
    trace = get_trace(f04_store, f04_admin, f04_pricing, trace_id)
    assert [attempt.status for attempt in trace.attempts] == ["timeout", "success"]
    assert trace.routing.policy_version == "policy_v1"
    assert trace.model_dump(mode="json")["estimated_cost_usd"] == "0.0051"
    assert "synthetic private" not in trace.model_dump_json()
    assert get_trace(f04_store, f04_admin, f04_pricing, "req_004").latency_ms is None

    engineer_b = CallerContext(role="ai_engineer", application_ids={"app_002"})
    for outside in (trace_id, "req_missing"):
        with pytest.raises(NotFoundError):
            get_trace(f04_store, engineer_b, f04_pricing, outside)
