from datetime import UTC, datetime, timedelta

from src.models.observability import RequestAttempt, RequestTrace
from src.services.observability import TraceStore

END = datetime(2026, 12, 5, 10, tzinfo=UTC)


def incident_trace(
    request_id: str, at: datetime, *, app_id: str = "app_001", error=None, recovered: bool = False,
) -> RequestTrace:
    first = RequestAttempt(
        attempt_number=1, model_id="model_gemini", dispatched_at=at,
        status="error" if error else "success", error_code=error,
    )
    fallback = RequestAttempt(
        attempt_number=2, model_id="model_groq", dispatched_at=at + timedelta(seconds=1), status="success",
    )
    return RequestTrace(
        id=request_id, application_id=app_id, created_at=at,
        status="error" if error and not recovered else "success",
        attempts=(first, fallback) if recovered else (first,), fallback_used=recovered,
    )


def seed_gemini_incident(store: TraceStore, end: datetime = END) -> None:
    for index in range(20):
        baseline = end - timedelta(minutes=90, seconds=index)
        current = end - timedelta(minutes=30, seconds=index)
        store.save(incident_trace(f"baseline_{index}", baseline))
        store.save(incident_trace(
            f"current_{index}", current, error="PROVIDER_RATE_LIMITED" if index < 8 else None,
            recovered=index < 8,
        ))
    store.save(incident_trace("outside_app", end - timedelta(minutes=15), app_id="app_002",
                              error="PROVIDER_RATE_LIMITED"))
