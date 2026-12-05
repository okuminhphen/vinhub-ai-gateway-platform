from datetime import UTC, datetime, timedelta

from src.db import open_postgres
from src.models.observability import RequestTrace
from src.services.observability_access import CallerContext
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_observability import PostgresTraceStore
from src.services.trace_diagnostics import trace_diagnostics


def test_postgres_diagnostics_use_app_and_half_open_windows(postgres_url, postgres_catalog, monkeypatch):
    apps = PostgresApplicationStore(postgres_url)
    admin = apps.find_user_by_email("admin@example.test")
    app_a = apps.create_app(admin, "Diagnostic fixture A", "")
    app_b = apps.create_app(admin, "Diagnostic fixture B", "")
    caller = CallerContext(role="ai_engineer", application_ids=frozenset({app_a.id}))
    store = PostgresTraceStore(postgres_url)
    end = datetime.now(UTC) - timedelta(minutes=1)
    at = end - timedelta(hours=1)

    traces = (
        ("baseline_start", app_a.id, at - timedelta(hours=1)),
        ("current_start", app_a.id, at),
        ("current_end", app_a.id, end),
        ("other_app", app_b.id, at),
        ("late_arrival", app_a.id, at),
    )
    for trace_id, app_id, timestamp in traces:
        store.save(RequestTrace(id=trace_id, application_id=app_id, created_at=timestamp,
                                status="error", error_code="NO_ROUTE"))
    now = datetime.now(UTC)
    with open_postgres(postgres_url) as conn:
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'late_arrival'", (now + timedelta(minutes=1),))

    report = trace_diagnostics(store, caller, app_a.id, end, 1, now=now)
    assert (report.baseline.traces_read, report.current.traces_read) == (1, 1)
    assert report.groups[0].trace_ids == ("current_start",)
    assert report.groups[0].status == "insufficient_sample"

    monkeypatch.setattr("src.services.trace_diagnostics._MAX_TRACES", 1)
    store.save(RequestTrace(id="extra_current", application_id=app_a.id, created_at=at + timedelta(seconds=1),
                            status="error", error_code="NO_ROUTE"))
    limited = trace_diagnostics(store, caller, app_a.id, end, 1, now=datetime.now(UTC))
    assert limited.current.traces_read == 1
    assert limited.current.truncated
    assert not limited.baseline.truncated
    assert limited.groups[0].trace_ids == ("extra_current",)
    assert limited.groups[0].status == "incomplete_data"
