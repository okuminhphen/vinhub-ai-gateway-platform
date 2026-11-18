from decimal import Decimal


def test_fallback_fixture_matches_contract(f04_samples):
    traces = [trace for trace in f04_samples["traces"] if trace["id"] == "req_001"]
    assert len(traces) == 1
    (trace,) = traces
    assert trace["fallback_used"]
    assert [row["attempt_number"] for row in trace["attempts"]] == [1, 2]
    assert [row["usage"]["total_tokens"] for row in trace["attempts"]] == [120, 470]
    assert [row["estimated_cost_usd"] for row in trace["attempts"]] == ["0.0009", "0.0042"]
    assert trace["usage"]["total_tokens"] == 470
    assert Decimal(trace["estimated_cost_usd"]) == Decimal("0.0051")


def test_fixture_has_distinct_app_scopes_and_outcomes(f04_samples):
    callers = f04_samples["callers"]
    assert callers["engineer_a"]["application_ids"] == ["app_001"]
    assert callers["engineer_b"]["application_ids"] == ["app_002"]
    assert callers["admin"]["role"] == "platform_admin"
    assert callers["anonymous"] is None
    traces = f04_samples["traces"]
    assert len({row["id"] for row in traces}) == len(traces)
    assert {row["application_id"] for row in traces} == {"app_001", "app_002"}
    assert {row["status"] for row in traces} == {"success", "error", "cancelled"}
    assert {row["model_id"] for trace in traces for row in trace["attempts"]} == {
        "model_strong",
        "model_balanced",
    }
    app_a = [row for row in traces if row["application_id"] == "app_001"]
    app_b = [row for row in traces if row["application_id"] == "app_002"]
    assert len(app_a) != len(app_b)
    assert any(row["latency_ms"] is None and row["usage"] is None for row in app_b)
    assert any(
        len(row["attempts"]) > 1
        and not row["fallback_used"]
        and len({attempt["model_id"] for attempt in row["attempts"]}) == 1
        for row in app_a
    )


def test_price_change_has_dispatches_on_both_sides(f04_samples):
    first, second = [row for row in f04_samples["prices"] if row["model_id"] == "model_balanced"]
    boundary = second["effective_from"]
    assert first["effective_to"] == boundary
    assert first["output_usd_per_million"] != second["output_usd_per_million"]
    dispatches = [
        attempt["dispatched_at"]
        for trace in f04_samples["traces"]
        for attempt in trace["attempts"]
        if attempt["model_id"] == "model_balanced"
    ]
    assert any(timestamp < boundary for timestamp in dispatches)
    assert boundary in dispatches
