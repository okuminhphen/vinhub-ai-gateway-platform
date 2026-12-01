"""Cờ an toàn trong trace: allowlist, lưu và đọc (mentor K11)."""

import pytest
from pydantic import ValidationError

from src.models.observability import RequestTrace
from src.services.observability import InMemoryTraceStore, InvalidTraceError, TraceQuery, ingest_trace


def payload(**changes):
    return {
        "id": "req_flag", "application_id": "app_001", "created_at": "2026-11-16T08:00:00Z",
        "status": "success", **changes,
    }


def test_trace_defaults_to_no_safety_flags():
    assert RequestTrace.model_validate(payload()).safety_flags == ()


def test_flags_are_saved_read_and_filtered():
    store = InMemoryTraceStore()
    flagged = ingest_trace(store, payload(safety_flags=["prompt_injection", "prompt_injection"]))
    ingest_trace(store, payload(id="req_clean"))
    assert flagged.safety_flags == ("prompt_injection",)
    assert store.find({"app_001"}, "req_flag").safety_flags == ("prompt_injection",)
    assert [row.id for row in store.snapshot(None, TraceQuery(safety_flag="prompt_injection"))] == ["req_flag"]
    assert store.snapshot({"app_002"}, TraceQuery(safety_flag="prompt_injection")) == ()


@pytest.mark.parametrize("value", [["jailbreak"], ["prompt_injection", "private-canary@example.test"], [""], "prompt_injection"])
def test_values_outside_the_allowlist_are_rejected_without_echo(value):
    store = InMemoryTraceStore()
    with pytest.raises(InvalidTraceError):
        ingest_trace(store, payload(safety_flags=value))
    with pytest.raises(ValidationError) as error:
        RequestTrace.model_validate(payload(safety_flags=value))
    assert "private-canary" not in str(error.value)
    assert store.snapshot(None) == ()
