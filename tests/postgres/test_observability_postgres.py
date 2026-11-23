"""PostgreSQL integration tests for F04 T025–T032 (traces, auth, F03 pricing, quality, alerts, retention)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from src.db import open_postgres
from src.main import app
from src.models.observability import (
    AlertThresholdConfig,
    AlertThresholdPatch,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    TokenUsage,
)
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.gateway import Gateway
from src.services.observability import (
    TraceConflictError,
    TraceWriteError,
    get_trace,
    ingest_trace,
    request_history,
)
from src.services.observability_access import CallerContext
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_observability import (
    PostgresAlertMonitor,
    PostgresQualityStore,
    PostgresTraceStore,
    PostgresVersionedPricing,
)
from src.services.prompt_routing import ProviderTimeoutError
from tests.postgres.test_f02_persistence import login


def _t(hour: int, minute: int = 0, second: int = 0, day: int = 16) -> datetime:
    return datetime(2026, 11, day, hour, minute, second, tzinfo=UTC)


def test_t025_atomic_save_rollback_replay_conflict_pagination_and_null_zero_latency(postgres_url, postgres_catalog):
    store = PostgresTraceStore(postgres_url)
    apps = PostgresApplicationStore(postgres_url)
    eng_a = apps.add_user("t025-a@example.test", "pass-a", "ai_engineer")
    eng_b = apps.add_user("t025-b@example.test", "pass-b", "ai_engineer")
    app_a = apps.create_app(eng_a, "App A", None)
    app_b = apps.create_app(eng_b, "App B", None)

    # Atomic rollback: invalid model_id on attempt 2 must roll back the request row too
    bad_trace = RequestTrace(
        id="req_rollback_1",
        application_id=app_a.id,
        created_at=_t(8, 0),
        status="error",
        attempts=(
            RequestAttempt(model_id="model_strong", attempt_number=1, dispatched_at=_t(8, 0), status="timeout"),
            RequestAttempt(model_id="nonexistent_model", attempt_number=2, dispatched_at=_t(8, 0, 1), status="error"),
        ),
    )
    with pytest.raises(TraceWriteError):
        store.save(bad_trace)
    assert store.find(None, "req_rollback_1") is None

    # Idempotent replay + conflict rejection + null and 0 latency preservation
    zero_trace = RequestTrace(
        id="req_zero_1",
        application_id=app_a.id,
        created_at=_t(8, 5),
        status="success",
        routing=RoutingMetadata(
            selected_model="model_balanced", actual_model="model_balanced", policy_version="policy_v1",
        ),
        attempts=(
            RequestAttempt(
                model_id="model_balanced",
                attempt_number=1,
                dispatched_at=_t(8, 5),
                status="success",
                latency_ms=0,
                usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            ),
        ),
        usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        latency_ms=0,
    )
    assert store.save(zero_trace) == zero_trace
    assert store.save(zero_trace) == zero_trace  # idempotent replay
    with pytest.raises(TraceConflictError):
        store.save(zero_trace.model_copy(update={"latency_ms": 10}))

    null_trace = RequestTrace(
        id="req_null_1",
        application_id=app_a.id,
        created_at=_t(8, 5),  # identical timestamp for cursor stability test
        status="cancelled",
        attempts=(
            RequestAttempt(
                model_id="model_strong", attempt_number=1, dispatched_at=_t(8, 5), status="cancelled", latency_ms=None,
            ),
        ),
        latency_ms=None,
    )
    other_app_trace = RequestTrace(
        id="req_other_1",
        application_id=app_b.id,
        created_at=_t(8, 5),
        status="success",
        latency_ms=42,
    )
    store.save(null_trace)
    store.save(other_app_trace)

    loaded_zero = store.find(None, "req_zero_1")
    loaded_null = store.find(None, "req_null_1")
    assert loaded_zero is not None and loaded_zero.latency_ms == 0 and loaded_zero.attempts[0].latency_ms == 0
    assert loaded_null is not None and loaded_null.latency_ms is None and loaded_null.attempts[0].latency_ms is None

    # Cursor pagination with equal timestamps scoped strictly to app A
    pricing = PostgresVersionedPricing(postgres_url, use_recorded_cost=True)
    caller_a = CallerContext(role="ai_engineer", application_ids={app_a.id})
    page1 = request_history(store, caller_a, pricing, limit=1)
    assert len(page1.items) == 1 and page1.next_cursor is not None
    page2 = request_history(store, caller_a, pricing, limit=1, cursor=page1.next_cursor)
    assert len(page2.items) == 1 and page2.next_cursor is None
    assert {page1.items[0].id, page2.items[0].id} == {"req_zero_1", "req_null_1"}


def test_t027_postgres_versioned_f03_pricing_boundaries_and_missing_price(postgres_url, postgres_catalog):
    store = PostgresTraceStore(postgres_url)
    apps = PostgresApplicationStore(postgres_url)
    eng = apps.add_user("t027@example.test", "pass", "ai_engineer")
    app_a = apps.create_app(eng, "Pricing App", None)

    t1 = _t(8, 0)
    t2 = _t(9, 0)
    t3 = _t(10, 0)
    with open_postgres(postgres_url) as conn:
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
            ("model_balanced", t1, Decimal("1.0"), Decimal("2.0")),
        )
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
            ("model_balanced", t2, Decimal("4.0"), Decimal("8.0")),
        )
        # Missing price starting at t3 -> attempts at >= t3 must be unpriced (None), NOT fall back to t2!
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, NULL, NULL)",
            ("model_balanced", t3),
        )

    usage = TokenUsage(prompt_tokens=500_000, completion_tokens=250_000, total_tokens=750_000)
    for req_id, dispatched in (("req_before_change", _t(8, 59, 59)), ("req_at_change", t2), ("req_unpriced", t3)):
        ingest_trace(
            store,
            {
                "id": req_id,
                "application_id": app_a.id,
                "created_at": dispatched,
                "status": "success",
                "routing": {"selected_model": "model_balanced", "actual_model": "model_balanced", "policy_version": "policy_v1"},
                "attempts": [
                    {
                        "model_id": "model_balanced",
                        "attempt_number": 1,
                        "dispatched_at": dispatched,
                        "status": "success",
                        "latency_ms": 50,
                        "usage": usage.model_dump(),
                    }
                ],
                "latency_ms": 50,
            },
        )

    pricing = PostgresVersionedPricing(postgres_url, use_recorded_cost=True)
    admin = CallerContext(role="platform_admin")
    before = get_trace(store, admin, pricing, "req_before_change")
    at_change = get_trace(store, admin, pricing, "req_at_change")
    unpriced = get_trace(store, admin, pricing, "req_unpriced")

    assert before.estimated_cost_usd == Decimal("1.0")
    assert at_change.estimated_cost_usd == Decimal("4.0")
    assert unpriced.estimated_cost_usd is None


def test_t026_t028_t029_playground_fallback_scoping_and_quality_on_postgres(postgres_settings, postgres_catalog):
    url = postgres_settings.database_url
    apps = PostgresApplicationStore(url)
    apps.add_user("pg-admin@example.test", "synthetic-test-pass", "platform_admin")
    eng_a = apps.add_user("pg-eng-a@example.test", "synthetic-test-pass", "ai_engineer")
    eng_b = apps.add_user("pg-eng-b@example.test", "synthetic-test-pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "App A PG", None)
    app_b = apps.create_app(eng_b, "App B PG", None)

    t0 = datetime(2026, 1, 1, tzinfo=UTC)
    with open_postgres(url) as conn:
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
            ("model_strong", t0, Decimal("2.0"), Decimal("6.0")),
        )
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
            ("model_balanced", t0, Decimal("1.0"), Decimal("3.0")),
        )

    class FallbackProvider:
        async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
            if model_id == "model_strong" and "[fallback]" in payload:
                raise ProviderTimeoutError("primary timeout")
            return ProviderCompletion(
                "Synthetic PG reply",
                usage=TokenUsage(prompt_tokens=100, completion_tokens=200, total_tokens=300),
            )

    def policy_for(app_id):
        return PolicySnapshot(
            version="policy_v1",
            app_id=app_id,
            models=(
                ModelCandidate("model_strong", "p1", True, 2000, 1.0),
                ModelCandidate("model_balanced", "p2", True, 2000, 0.5),
            ),
            routes={
                "easy": ("model_strong", "model_balanced"),
                "medium": ("model_strong", "model_balanced"),
                "hard": ("model_strong", "model_balanced"),
            },
            uncertain_difficulty="hard",
            max_latency_ms=10000,
            max_cost_units=10.0,
        )
    provider = FallbackProvider()
    traces = PostgresTraceStore(url)
    pricing = PostgresVersionedPricing(url, use_recorded_cost=True)

    with TestClient(app) as client:
        app.state.gateway = Gateway(
            {app_a.id: policy_for(app_a.id), app_b.id: policy_for(app_b.id)},
            {"p1": provider, "p2": provider},
            traces,
            pricing,
        )
        admin = login(client, "pg-admin@example.test")
        hdr_a = login(client, "pg-eng-a@example.test")
        hdr_b = login(client, "pg-eng-b@example.test")

        # Engineer A sends fallback request via Playground
        resp_a = client.post(
            f"/api/v1/applications/{app_a.id}/playground",
            headers=hdr_a,
            json={"messages": [{"role": "user", "content": "[fallback] Compare A and B for user@example.test"}]},
        )
        assert resp_a.status_code == 200, resp_a.text
        meta_a = resp_a.json()["gateway_metadata"]
        req_id_a = meta_a["request_id"]
        assert resp_a.headers["x-request-id"] == req_id_a
        assert meta_a["fallback_used"] is True
        assert meta_a["selected_model"] == "model_strong"
        assert meta_a["actual_model"] == "model_balanced"

        # Engineer B sends normal request via Playground
        resp_b = client.post(
            f"/api/v1/applications/{app_b.id}/playground",
            headers=hdr_b,
            json={"messages": [{"role": "user", "content": "Hello app B"}]},
        )
        assert resp_b.status_code == 200, resp_b.text
        req_id_b = resp_b.json()["gateway_metadata"]["request_id"]

        # Trace detail matches Playground request_id and shows 2 ordered attempts
        trace_a = client.get(f"/api/v1/requests/{req_id_a}", headers=hdr_a)
        assert trace_a.status_code == 200
        body_a = trace_a.json()
        assert body_a["id"] == req_id_a
        assert body_a["application_id"] == app_a.id
        assert body_a["routing"]["policy_version"] == "policy_v1"
        assert body_a["fallback_used"] is True
        assert body_a["pii_masked_count"] == 1
        assert [(att["model_id"], att["status"]) for att in body_a["attempts"]] == [
            ("model_strong", "timeout"),
            ("model_balanced", "success"),
        ]

        # Overview for Engineer A: 1 successful request with fallback, 2 attempts
        summary_a = client.get("/api/v1/metrics/summary", headers=hdr_a).json()
        assert summary_a["total_requests"] == 1
        assert summary_a["successful_requests"] == 1
        assert summary_a["fallback_count"] == 1
        assert summary_a["total_attempts"] == 2

        # Scoping: Engineer A cannot access App B trace or metrics (404); Admin sees both
        assert client.get(f"/api/v1/requests/{req_id_b}", headers=hdr_a).status_code == 404
        assert client.get("/api/v1/metrics/summary", params={"application_id": app_b.id}, headers=hdr_a).status_code == 404
        assert client.get("/api/v1/admin/alert-thresholds", headers=hdr_a).status_code == 403
        assert client.get("/api/v1/metrics/summary").status_code == 401
        assert client.get("/api/v1/metrics/summary", headers=admin).json()["total_requests"] == 2

        # T029: Publish F05 quality for App A + model_balanced; verify scoping and revoke
        qstore = PostgresQualityStore(url)
        now = datetime.now(UTC)
        qstore.save_observation(
            source="f05_run1_intelligent_router_model_balanced",
            application_id=app_a.id,
            model_id="model_balanced",
            score=0.95,
            strategy="intelligent_router",
            rubric_version="rubric_v1",
            dataset_version="ds_v1",
            evaluated_at=now - timedelta(minutes=5),
            valid_until=now + timedelta(days=7),
        )
        by_model_a = {row["model_id"]: row for row in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert by_model_a["model_balanced"]["quality"] == [{
            "application_id": app_a.id,
            "model_id": "model_balanced",
            "score": 0.95,
            "source": "f05_run1_intelligent_router_model_balanced",
        }]
        assert by_model_a["model_strong"]["quality"] is None
        by_model_b = {row["model_id"]: row for row in client.get("/api/v1/metrics/by-model", headers=hdr_b).json()}
        assert by_model_b["model_strong"]["quality"] is None

        # Revoking observation reverts quality back to None (N/A)
        assert qstore.revoke_observation("f05_run1_intelligent_router_model_balanced") is True
        by_model_a_after = {row["model_id"]: row for row in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert by_model_a_after["model_balanced"]["quality"] is None


def test_t030_t031_t032_postgres_alerts_late_grace_idempotency_and_retention(postgres_url, postgres_catalog):
    now = [_t(7, 0)]
    apps = PostgresApplicationStore(postgres_url)
    eng_a = apps.add_user("t031-a@example.test", "pass", "ai_engineer")
    eng_b = apps.add_user("t031-b@example.test", "pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "Alert App A", None)
    app_b = apps.create_app(eng_b, "Alert App B", None)

    with open_postgres(postgres_url) as conn:
        conn.execute(
            "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
            ("model_balanced", _t(0, 0), Decimal("1000.0"), Decimal("1000.0")),
        )

    traces = PostgresTraceStore(postgres_url)
    pricing = PostgresVersionedPricing(postgres_url, use_recorded_cost=True)
    monitor = PostgresAlertMonitor(postgres_url, traces, pricing, clock=lambda: now[0], late_grace_minutes=10)

    # Create cost + p95 latency thresholds for App A and a system-wide threshold
    cost_rule = monitor.create(
        AlertThresholdConfig(metric="total_cost_usd", threshold=Decimal("0.05"), application_id=app_a.id, window_hours=1)
    )
    latency_rule = monitor.create(
        AlertThresholdConfig(metric="p95_latency_ms", threshold=Decimal("500"), application_id=app_a.id, window_hours=1)
    )
    sys_rule = monitor.create(
        AlertThresholdConfig(metric="p95_latency_ms", threshold=Decimal("500"), application_id=None, window_hours=1)
    )
    assert len(monitor.list_thresholds()) == 3

    # Update threshold version during window -> 08:00-09:00 must still use v1
    now[0] = _t(8, 30)
    updated_latency = monitor.update(latency_rule.id, AlertThresholdPatch(threshold=Decimal("5000")))
    assert updated_latency.version == 2

    # Insert 1 trace in 08:00-09:00 with recorded_at = 09:10:00 (on grace boundary -> included!)
    # and 1 late trace in 08:00-09:00 with recorded_at = 09:10:01 (after grace boundary -> excluded from alert!)
    ingest_trace(
        traces,
        {
            "id": "req_alert_in_grace",
            "application_id": app_a.id,
            "created_at": _t(8, 40),
            "status": "success",
            "routing": {"selected_model": "model_balanced", "actual_model": "model_balanced", "policy_version": "policy_v1"},
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": _t(8, 40),
                "status": "success",
                "latency_ms": 800,
                "usage": {"prompt_tokens": 50, "completion_tokens": 50, "total_tokens": 100},
            }],
            "latency_ms": 850,
        },
    )
    ingest_trace(
        traces,
        {
            "id": "req_alert_late",
            "application_id": app_a.id,
            "created_at": _t(8, 45),
            "status": "success",
            "routing": {"selected_model": "model_balanced", "actual_model": "model_balanced", "policy_version": "policy_v1"},
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": _t(8, 45),
                "status": "success",
                "latency_ms": 9999,
                "usage": {"prompt_tokens": 50, "completion_tokens": 50, "total_tokens": 100},
            }],
            "latency_ms": 9999,
        },
    )
    with open_postgres(postgres_url) as conn:
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'req_alert_in_grace'", (_t(9, 10, 0),))
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'req_alert_late'", (_t(9, 10, 1),))

    # At 09:09:59 -> grace period has NOT elapsed yet
    now[0] = _t(9, 9, 59)
    assert monitor.evaluate() == ()

    # At 09:20:00 -> window 08:00-09:00 is evaluated using traces recorded <= 09:10:00 (cost=0.10, p95=850)
    now[0] = _t(9, 20, 0)
    created = monitor.evaluate()
    assert len(created) == 3
    by_rule = {alert.threshold_id: alert for alert in created}
    assert by_rule[cost_rule.id].measured_value == Decimal("0.1")
    assert by_rule[latency_rule.id].measured_value == Decimal("850")
    assert by_rule[latency_rule.id].threshold_version == 1
    assert by_rule[sys_rule.id].application_id is None

    # Idempotency: re-running job emits ZERO duplicates
    assert monitor.evaluate() == ()

    # Scope verification: Engineer A sees only App A's 2 alerts, Engineer B sees 0, Admin sees all 3
    admin = CallerContext(role="platform_admin")
    caller_a = CallerContext(role="ai_engineer", application_ids={app_a.id})
    caller_b = CallerContext(role="ai_engineer", application_ids={app_b.id})
    assert len(monitor.list_alerts(admin)) == 3
    assert len(monitor.list_alerts(caller_a)) == 2
    assert all(a.application_id == app_a.id for a in monitor.list_alerts(caller_a))
    assert monitor.list_alerts(caller_b) == ()

    # T032: 30-day retention deletes expired traces (cascading attempts) and expired alerts, keeps fresh ones
    fresh_time = _t(9, 20, 0) + timedelta(days=25)
    ingest_trace(
        traces,
        {
            "id": "req_fresh",
            "application_id": app_a.id,
            "created_at": fresh_time,
            "status": "success",
            "latency_ms": 100,
        },
    )
    purge_now = _t(9, 20, 1) + timedelta(days=30)
    assert traces.purge_expired(purge_now, retention_days=30) == 2
    assert traces.find(None, "req_alert_in_grace") is None
    assert traces.find(None, "req_fresh") is not None
    with open_postgres(postgres_url) as conn:
        attempts_left = conn.execute(
            "SELECT count(*) AS c FROM request_attempts WHERE request_id IN ('req_alert_in_grace', 'req_alert_late')"
        ).fetchone()["c"]
        assert attempts_left == 0

    assert monitor.purge_expired(purge_now, retention_days=30) == 3
    assert monitor.list_alerts(admin) == ()
    # Threshold versions still exist after alert purge
    assert len(monitor.list_thresholds()) == 3


def test_t031_delayed_alert_job_catches_up_closed_window_and_dedups_on_rerun(postgres_url, postgres_catalog):
    """Regression test: window 08:00-09:00 breaches threshold; first job run at 10:11 creates 1 alert, rerun creates 0."""
    now = [_t(7, 0)]
    apps = PostgresApplicationStore(postgres_url)
    eng_a = apps.add_user("t031-catchup@example.test", "pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "Catchup App", None)

    traces = PostgresTraceStore(postgres_url)
    pricing = PostgresVersionedPricing(postgres_url, use_recorded_cost=True)
    monitor = PostgresAlertMonitor(postgres_url, traces, pricing, clock=lambda: now[0], late_grace_minutes=10)
    rule = monitor.create(
        AlertThresholdConfig(metric="p95_latency_ms", threshold=Decimal("500"), application_id=app_a.id, window_hours=1)
    )

    # Window 08:00-09:00 has 1 in-grace breaching trace (850 ms) and 1 late trace (9999 ms recorded 09:10:01)
    ingest_trace(
        traces,
        {
            "id": "req_catchup_in_grace",
            "application_id": app_a.id,
            "created_at": _t(8, 30),
            "status": "success",
            "latency_ms": 850,
        },
    )
    ingest_trace(
        traces,
        {
            "id": "req_catchup_late",
            "application_id": app_a.id,
            "created_at": _t(8, 45),
            "status": "success",
            "latency_ms": 9999,
        },
    )
    with open_postgres(postgres_url) as conn:
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'req_catchup_in_grace'", (_t(9, 5, 0),))
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'req_catchup_late'", (_t(9, 10, 1),))

    # First run is delayed until 10:11 UTC -> must catch up [08:00, 09:00) and emit exactly 1 alert
    now[0] = _t(10, 11)
    first_run = monitor.evaluate()
    assert len(first_run) == 1
    alert = first_run[0]
    assert alert.threshold_id == rule.id
    assert alert.window_start == _t(8, 0)
    assert alert.window_end == _t(9, 0)
    assert alert.measured_value == Decimal("850")

    with open_postgres(postgres_url) as conn:
        cp = conn.execute(
            "SELECT last_evaluated_window_end FROM alert_evaluation_checkpoints WHERE window_hours = 1"
        ).fetchone()
        assert cp is not None and cp["last_evaluated_window_end"] == _t(10, 0)

    # Re-running at 10:11 and again at 10:15 creates ZERO new alerts
    assert monitor.evaluate() == ()
    now[0] = _t(10, 15)
    assert monitor.evaluate() == ()


def test_t029_f05_quality_returns_na_on_revision_change_share_revocation_coverage_and_expiry(
    postgres_settings, postgres_catalog
):
    """Regression test: changing F03 model revision (same model_id) or revoking F05 share returns N/A."""
    url = postgres_settings.database_url
    apps = PostgresApplicationStore(url)
    apps.add_user("q-admin@example.test", "synthetic-test-pass", "platform_admin")
    eng_a = apps.add_user("q-eng-a@example.test", "synthetic-test-pass", "ai_engineer")
    eng_b = apps.add_user("q-eng-b@example.test", "synthetic-test-pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "Quality App A", None)
    app_b = apps.create_app(eng_b, "Quality App B", None)

    traces = PostgresTraceStore(url)
    ingest_trace(
        traces,
        {
            "id": "req_q_model_a",
            "application_id": app_a.id,
            "created_at": datetime.now(UTC) - timedelta(minutes=2),
            "status": "success",
            "routing": {
                "selected_model": "model_balanced",
                "actual_model": "model_balanced",
                "policy_version": "policy_v1",
            },
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": datetime.now(UTC) - timedelta(minutes=2),
                "status": "success",
                "latency_ms": 100,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }],
            "latency_ms": 100,
        },
    )
    ingest_trace(
        traces,
        {
            "id": "req_q_model_b",
            "application_id": app_b.id,
            "created_at": datetime.now(UTC) - timedelta(minutes=2),
            "status": "success",
            "routing": {
                "selected_model": "model_balanced",
                "actual_model": "model_balanced",
                "policy_version": "policy_v1",
            },
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": datetime.now(UTC) - timedelta(minutes=2),
                "status": "success",
                "latency_ms": 100,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }],
            "latency_ms": 100,
        },
    )

    qstore = PostgresQualityStore(url)
    now = datetime.now(UTC)
    qstore.save_observation(
        source="f05_rev_v1_model_balanced",
        report_id="rep_rev_1",
        application_id=app_a.id,
        model_id="model_balanced",
        score=0.92,
        strategy="intelligent_router",
        rubric_version="rubric_v1",
        dataset_version="ds_v1",
        coverage_available=4,
        coverage_expected=4,
        min_samples=4,
        minimum_coverage=Decimal("1.0"),
        evaluated_at=now - timedelta(minutes=5),
        valid_until=now + timedelta(days=7),
    )

    with TestClient(app) as client:
        admin = login(client, "q-admin@example.test")
        hdr_a = login(client, "q-eng-a@example.test")
        hdr_b = login(client, "q-eng-b@example.test")

        # Valid published score visible to App A & Admin, hidden (None/N/A) from App B
        row_a = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert row_a["model_balanced"]["quality"] == [{
            "application_id": app_a.id,
            "model_id": "model_balanced",
            "score": 0.92,
            "source": "f05_rev_v1_model_balanced",
        }]
        row_admin = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=admin).json()}
        assert row_admin["model_balanced"]["quality"] == row_a["model_balanced"]["quality"]
        row_b = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_b).json()}
        assert row_b["model_balanced"]["quality"] is None

        # 1. Change model revision in F03 while keeping the exact same model_id -> old score must return None (N/A)
        with open_postgres(url) as conn:
            conn.execute(
                "UPDATE models SET capabilities = capabilities || '{\"max_output_tokens\": 8192}'::jsonb WHERE id = 'model_balanced'"
            )
        after_rev_change = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert after_rev_change["model_balanced"]["quality"] is None

        # Re-publish against the new model revision -> visible again
        qstore.save_observation(
            source="f05_rev_v2_model_balanced",
            report_id="rep_rev_2",
            application_id=app_a.id,
            model_id="model_balanced",
            score=0.94,
            strategy="intelligent_router",
            rubric_version="rubric_v1",
            dataset_version="ds_v1",
            coverage_available=4,
            coverage_expected=4,
            min_samples=4,
            minimum_coverage=Decimal("1.0"),
            evaluated_at=now - timedelta(minutes=2),
            valid_until=now + timedelta(days=7),
        )
        after_republish = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert after_republish["model_balanced"]["quality"][0]["score"] == 0.94

        # 2. Revoke F05 report share grant -> immediately returns None (N/A)
        assert qstore.revoke_report_share("rep_rev_2", app_a.id) is True
        after_share_revoke = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert after_share_revoke["model_balanced"]["quality"] is None

        # 3. Insufficient coverage or expired TTL also returns None (N/A)
        qstore.save_observation(
            source="f05_low_cov_model_balanced",
            report_id="rep_cov_1",
            application_id=app_a.id,
            model_id="model_balanced",
            score=0.99,
            strategy="intelligent_router",
            rubric_version="rubric_v1",
            dataset_version="ds_v1",
            coverage_available=2,
            coverage_expected=4,
            min_samples=4,
            minimum_coverage=Decimal("1.0"),
            evaluated_at=now - timedelta(minutes=2),
            valid_until=now + timedelta(days=7),
        )
        qstore.save_observation(
            source="f05_expired_model_balanced",
            report_id="rep_exp_1",
            application_id=app_a.id,
            model_id="model_balanced",
            score=0.99,
            strategy="intelligent_router",
            rubric_version="rubric_v1",
            dataset_version="ds_v1",
            coverage_available=4,
            coverage_expected=4,
            min_samples=4,
            minimum_coverage=Decimal("1.0"),
            evaluated_at=now - timedelta(days=10),
            published_at=now - timedelta(days=9),
            valid_until=now - timedelta(minutes=1),
        )
        after_invalid = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert after_invalid["model_balanced"]["quality"] is None
