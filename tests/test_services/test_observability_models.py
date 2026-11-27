from datetime import UTC
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.observability import RequestTrace, RoutingMetadata


@pytest.mark.parametrize(
    ("actual", "fallback", "expected"),
    [
        (None, (), {"primary"}),
        ("backup", ("backup", "secondary"), {"primary", "backup", "secondary"}),
    ],
)
def test_routing_model_ids_include_each_referenced_model(actual, fallback, expected):
    routing = RoutingMetadata(
        selected_model="primary", actual_model=actual, fallback_models=fallback, policy_version="v1",
    )
    assert routing.model_ids == expected


def test_parses_fixture_and_preserves_missing_and_zero_measurements(f04_samples):
    fallback, retry, cancelled, error, free = [RequestTrace.model_validate(row) for row in f04_samples["traces"]]
    assert fallback.created_at.tzinfo == UTC
    assert fallback.estimated_cost_usd == Decimal("0.0051")
    assert fallback.usage.total_tokens == 470
    assert retry.attempts[0].latency_ms == 0
    assert cancelled.routing is None and cancelled.usage is None
    assert error.latency_ms is None and error.estimated_cost_usd is None
    assert free.estimated_cost_usd == Decimal("0")


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("status",), "timeout"),
        (("attempts", 0, "status"), "pending"),
        (("attempts", 0, "attempt_number"), 0),
        (("attempts", 1, "attempt_number"), 1),
        (("attempts", 1, "attempt_number"), 3),
        (("attempts", 0, "dispatched_at"), None),
        (("attempts", 0, "dispatched_at"), "2026-11-16T08:00:01"),
        (("created_at",), 1794816000),
        (("latency_ms",), -1),
        (("latency_ms",), 1.5),
        (("estimated_cost_usd",), "nan"),
        (("attempts", 0, "estimated_cost_usd"), "-0.1"),
        (("attempts", 0, "error_code"), "GATEWAY_TIMEOUT"),
        (("error_code",), "ATTEMPT_TIMEOUT"),
        (("attempts", 0, "usage", "total_tokens"), 999),
        (("classification", "difficulty"), "advanced"),
    ],
)
def test_rejects_invalid_trace_metadata(f04_samples, path, value):
    trace = f04_samples["traces"][0]
    field = trace
    for key in path[:-1]:
        field = field[key]
    field[path[-1]] = value

    with pytest.raises(ValidationError):
        RequestTrace.model_validate(trace)
