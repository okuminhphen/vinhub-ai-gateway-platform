from concurrent.futures import ThreadPoolExecutor

import pytest

from src.services.observability import (
    InMemoryTraceStore,
    InvalidTraceError,
    TraceConflictError,
    ingest_trace,
)


def test_recording_failure_leaves_no_orphan_and_can_be_retried(f04_samples):
    class FailingStore(InMemoryTraceStore):
        should_fail = True

        def _stage_attempts(self, attempts):
            for attempt in attempts:
                if attempt.attempt_number == 2 and self.should_fail:
                    raise OSError("simulated attempt write failure")
                yield attempt

    store = FailingStore()
    payload = f04_samples["traces"][0]
    with pytest.raises(OSError, match="simulated attempt write failure"):
        ingest_trace(store, payload)
    assert store.snapshot(None) == ()

    store.should_fail = False
    recorded = ingest_trace(store, payload)
    assert store.snapshot(None) == (recorded,)
    assert len(recorded.attempts) == 2


def test_replay_is_idempotent_even_with_concurrent_writes(f04_samples):
    store = InMemoryTraceStore()
    payload = f04_samples["traces"][0]
    with ThreadPoolExecutor(max_workers=4) as executor:
        copies = list(executor.map(lambda _: ingest_trace(store, payload), range(8)))
    assert store.snapshot(None) == (copies[0],)
    assert all(copy == copies[0] for copy in copies)
    assert sum(attempt.usage.total_tokens for attempt in store.snapshot(None)[0].attempts) == 590


def test_conflicting_request_id_keeps_original_and_has_safe_diagnostic(f04_samples):
    store = InMemoryTraceStore()
    payload = f04_samples["traces"][0]
    original = ingest_trace(store, payload)
    conflicting = {**payload, "application_id": "app_002", "prompt": "synthetic private input"}
    with pytest.raises(TraceConflictError, match="Conflicting trace for an existing request ID") as error:
        ingest_trace(store, conflicting)
    assert "synthetic private input" not in str(error.value)
    assert store.snapshot(None) == (original,)


def test_cancelled_request_is_retained_before_dispatch(f04_samples):
    store = InMemoryTraceStore()
    cancelled = ingest_trace(store, f04_samples["traces"][2])
    assert cancelled.status == "cancelled"
    assert cancelled.attempts == ()
    assert store.snapshot(None) == (cancelled,)


def test_ingest_keeps_only_safe_metadata_at_all_levels(f04_samples):
    store = InMemoryTraceStore()
    payload = f04_samples["traces"][0]
    expected = ingest_trace(store, payload).model_dump(mode="json")
    payload.update(prompt="raw synthetic prompt", response="raw synthetic response", key="synthetic key")
    payload["classification"]["pii"] = "person@example.test"
    payload["routing"]["provider_credentials"] = "synthetic credentials"
    payload["attempts"][0]["provider_error"] = "raw provider error"
    payload["attempts"][0]["usage"]["extra"] = "synthetic sensitive value"

    clean = ingest_trace(store, payload)
    assert clean.model_dump(mode="json") == expected
    assert store.snapshot(None) == (clean,)


@pytest.mark.parametrize("field", ["reason", "error_code"])
def test_sensitive_text_in_known_diagnostic_fields_is_rejected(f04_samples, field):
    store = InMemoryTraceStore()
    payload = f04_samples["traces"][0]
    target = payload["routing"] if field == "reason" else payload["attempts"][0]
    target[field] = "provider says person@example.test: synthetic credential"
    with pytest.raises(InvalidTraceError, match="Invalid trace metadata") as error:
        ingest_trace(store, payload)
    assert "person@example.test" not in str(error.value)
    assert store.snapshot(None) == ()
