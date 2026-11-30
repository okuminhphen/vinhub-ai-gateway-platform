"""PostgreSQL integration tests for F04 T025–T032 (traces, auth, F03 pricing, quality, alerts, retention)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier

import httpx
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
from src.services.langfuse_telemetry import LangfuseOtlpHttpSink, LangfuseSettings, LangfuseTelemetryExporter
from src.services.observability import (
    TraceConflictError,
    TraceWriteError,
    get_trace,
    ingest_trace,
    request_history,
)
from src.services.observability_access import CallerContext, NotFoundError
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


@pytest.fixture
def legacy_quality_projection(monkeypatch):
    class LegacyQualityStore(PostgresQualityStore):
        def list_active(self, scope):
            return super().list_active(scope, include_legacy=True)

    monkeypatch.setattr("src.main.PostgresQualityStore", LegacyQualityStore)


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


@pytest.mark.parametrize("collector_error", [None, httpx.ConnectError, httpx.ReadTimeout],
                         ids=["collector-ok", "collector-error", "collector-timeout"])
def test_t026_t028_t029_playground_fallback_scoping_and_quality_on_postgres(
    postgres_settings, postgres_catalog, collector_error, monkeypatch, legacy_quality_projection,
):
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

    exported = []

    def collect(request):
        exported.append(request.content)
        if collector_error:
            raise collector_error("synthetic collector failure")
        return httpx.Response(200, json={})

    settings = LangfuseSettings(enabled=True, host="http://collector.invalid")
    with (
        httpx.Client(transport=httpx.MockTransport(collect)) as transport,
        TestClient(app) as client,
        monkeypatch.context() as patch,
    ):
        telemetry = LangfuseTelemetryExporter(settings, sink=LangfuseOtlpHttpSink(settings, client=transport))
        patch.setattr(app.state, "gateway", Gateway(
            {app_a.id: policy_for(app_a.id), app_b.id: policy_for(app_b.id)},
            {"p1": provider, "p2": provider},
            traces,
            pricing,
            telemetry=telemetry,
        ), raising=False)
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
        (day_a,) = summary_a["daily_metrics"]
        assert day_a["date"] == body_a["created_at"][:10]
        assert day_a["total_requests"] == 1
        assert day_a["total_tokens"] == 300
        assert Decimal(day_a["total_cost_usd"]) == Decimal("0.0007")
        assert day_a["p95_latency_ms"] == body_a["latency_ms"]
        assert day_a["coverage"]["cost_attempts"] == {"available": 1, "total": 2}
        providers_a = {item["provider_name"]: item for item in summary_a["provider_breakdown"]}
        assert providers_a["demo-alpha"]["total_attempts"] == 1
        assert providers_a["demo-alpha"]["total_cost_usd"] is None
        assert providers_a["demo-beta"]["total_attempts"] == 1
        assert providers_a["demo-beta"]["total_tokens"] == 300
        assert Decimal(providers_a["demo-beta"]["total_cost_usd"]) == Decimal("0.0007")
        filtered = client.get("/api/v1/metrics/summary", params={"model_id": "model_strong"}, headers=hdr_a).json()
        assert filtered["daily_metrics"][0]["total_requests"] == 1
        assert filtered["daily_metrics"][0]["total_tokens"] is None
        assert [item["provider_name"] for item in filtered["provider_breakdown"]] == ["demo-alpha"]

        # Scoping: Engineer A cannot access App B trace or metrics (404); Admin sees both
        assert client.get(f"/api/v1/requests/{req_id_b}", headers=hdr_a).status_code == 404
        assert client.get("/api/v1/metrics/summary", params={"application_id": app_b.id}, headers=hdr_a).status_code == 404
        assert client.get("/api/v1/admin/alert-thresholds", headers=hdr_a).status_code == 403
        assert client.get("/api/v1/metrics/summary").status_code == 401
        summary_b = client.get("/api/v1/metrics/summary", headers=hdr_b).json()
        assert [item["provider_name"] for item in summary_b["provider_breakdown"]] == ["demo-alpha"]
        summary_admin = client.get("/api/v1/metrics/summary", headers=admin).json()
        assert summary_admin["total_requests"] == sum(day["total_requests"] for day in summary_admin["daily_metrics"]) == 2
        assert sum(item["total_attempts"] for item in summary_admin["provider_breakdown"]) == 3
        telemetry.flush()
        telemetry.close()
        assert telemetry.error_count == (2 if collector_error else 0)
        assert len(exported) == 2
        assert req_id_a.encode() in exported[0]
        assert b"user@example.test" not in exported[0]
        assert b"Compare A and B" not in exported[0]
        assert b"Synthetic PG reply" not in exported[0]

        # T029: Publish F05 quality for App A + model_balanced; verify scoping and revoke
        qstore = PostgresQualityStore(url)
        now = datetime.now(UTC)
        qstore.save_observation(
            source="f05_run1_intelligent_router_model_balanced",
            report_id="rep_run_1",
            grant_id=qstore.grant_report_share("rep_run_1", app_a.id, granted_by="test_admin"),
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
            "source_type": "live",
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
    postgres_settings, postgres_catalog, legacy_quality_projection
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
        grant_id=qstore.grant_report_share("rep_rev_1", app_a.id, granted_by="test_admin"),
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
            "source_type": "live",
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
            grant_id=qstore.grant_report_share("rep_rev_2", app_a.id, granted_by="test_admin"),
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
            grant_id=qstore.grant_report_share("rep_cov_1", app_a.id, granted_by="test_admin"),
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
            grant_id=qstore.grant_report_share("rep_exp_1", app_a.id, granted_by="test_admin"),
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


def _run_pg_benchmark(
    url: str,
    app_id: str,
    *,
    now: datetime,
):
    from src.models.evaluation import (
        BaselineSnapshot,
        CandidateSnapshot,
        DatasetVersion,
        EvaluationCase,
        ExecutionSettings,
        Message,
        ModelBinding,
        Predicate,
        RubricDimension,
        RubricVersion,
        RunRequest,
    )
    from src.models.observability import ModelPrice
    from src.services.evaluation_live import IsolatedGatewayExecutor
    from src.services.evaluation_repository import InMemoryEvaluationRepository
    from src.services.evaluation_runner import EvaluationRunner
    from src.services.evaluation_scoring import RuleScorer

    class _Provider:
        async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
            return ProviderCompletion("180", usage=TokenUsage(prompt_tokens=20, completion_tokens=5, total_tokens=25))

    qstore = PostgresQualityStore(url)
    bal_rev, bal_hash = qstore.current_binding("model_balanced")
    str_rev, str_hash = qstore.current_binding("model_strong")
    bindings = (
        ModelBinding(model_id="model_balanced", revision=bal_rev, configuration_hash=bal_hash),
        ModelBinding(model_id="model_strong", revision=str_rev, configuration_hash=str_hash),
    )
    policy = PolicySnapshot(
        version="policy_v1",
        app_id=app_id,
        models=(
            ModelCandidate("model_balanced", "p1", True, 2000, 0.5),
            ModelCandidate("model_strong", "p1", True, 2000, 1.0),
        ),
        routes={
            "easy": ("model_balanced", "model_strong"),
            "medium": ("model_balanced", "model_strong"),
            "hard": ("model_strong", "model_balanced"),
        },
        uncertain_difficulty="hard",
        max_latency_ms=10000,
        max_cost_units=10.0,
        allow_external_egress=True,
    )
    dataset = DatasetVersion(
        dataset_id="ds_pg_rev",
        version="v1",
        kind="development",
        owner_id="admin_1",
        source_ref="pg_test",
        license_ref="internal",
        cases=(
            EvaluationCase(
                case_id="case_1",
                lineage_group="lin_1",
                application_id=app_id,
                messages=(Message(role="user", content="Convert 3 hours to minutes: 3"),),
                predicates=(Predicate(kind="contains", value="180"),),
                task_type="conversion",
                difficulty="easy",
            ),
        ),
        status="draft",
        created_at=now,
    )
    rubric = RubricVersion(
        version="rubric_v1",
        status="draft",
        scorer_type="rule",
        scorer_version="rule_fixture_v1",
        dimensions=(RubricDimension(name="accuracy", minimum=0.0, maximum=1.0, weight=Decimal(1), normalization="linear"),),
    )
    prices = (
        ModelPrice(
            id=1, model_id="model_balanced", effective_from=now - timedelta(days=1),
            input_usd_per_million=Decimal("0.5"), output_usd_per_million=Decimal("1.5"),
        ),
        ModelPrice(
            id=2, model_id="model_strong", effective_from=now - timedelta(days=1),
            input_usd_per_million=Decimal("2.0"), output_usd_per_million=Decimal("6.0"),
        ),
    )
    repo = InMemoryEvaluationRepository(clock=lambda: now)
    repo.put_dataset(dataset)
    repo.publish_dataset("ds_pg_rev", "v1")
    repo.put_config("rubric", "rubric_v1", rubric)
    repo.approve_config("rubric", "rubric_v1")
    runner = EvaluationRunner(
        repo,
        IsolatedGatewayExecutor(policy, {"p1": _Provider()}, allowed_external_egress_apps={app_id}),
        RuleScorer(),
        baseline=BaselineSnapshot(
            baseline_model_id="model_strong",
            scope=(app_id,),
            model_revisions=(bindings[1],),
            effective_config={"model": "model_strong"},
        ),
        candidate=CandidateSnapshot(
            policy_id="policy_001",
            policy_version="policy_v1",
            scope=(app_id,),
            model_revisions=bindings,
            effective_config={"policy": "policy_v1"},
        ),
        rubric=rubric,
        prices=prices,
        scope=(app_id,),
        clock=lambda: now,
        profile="live_v1",
        settings=ExecutionSettings(temperature=0, max_output_tokens=128, timeout_ms=5000),
        execution_mode="live",
    )
    run = runner.submit(
        RunRequest(
            kind="benchmark",
            dataset_id="ds_pg_rev",
            dataset_version="v1",
            baseline_model_id="model_strong",
            policy_id="policy_001",
            policy_version="policy_v1",
            rubric_version="rubric_v1",
            execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner.work(run.run_id) is True
    completed = repo.run(run.run_id)
    assert completed.report is not None
    return completed.report, repo.results(run.run_id)


def test_t029_publish_uses_run_snapshot_revision_rejects_stale_and_allows_price_only_change(
    postgres_settings, postgres_catalog, legacy_quality_projection
):
    """Benchmark at revision A -> capability changes to revision B BEFORE publish -> score of A is N/A for B;
    price-only change keeps valid score."""
    from src.services.evaluation_live import publish_benchmark_quality

    url = postgres_settings.database_url
    apps = PostgresApplicationStore(url)
    eng_a = apps.add_user("rev-snap-a@example.test", "synthetic-test-pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "Revision Snap App", None)
    now = datetime.now(UTC)

    traces = PostgresTraceStore(url)
    ingest_trace(
        traces,
        {
            "id": "req_rev_snap_1",
            "application_id": app_a.id,
            "created_at": now - timedelta(minutes=1),
            "status": "success",
            "routing": {
                "selected_model": "model_balanced",
                "actual_model": "model_balanced",
                "policy_version": "policy_v1",
            },
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": now - timedelta(minutes=1),
                "status": "success",
                "latency_ms": 80,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }],
            "latency_ms": 80,
        },
    )

    qstore = PostgresQualityStore(url)
    rev_a, hash_a = qstore.current_binding("model_balanced")

    # 1. Run benchmark while catalog is at revision A
    report_a, rows_a = _run_pg_benchmark(url, app_a.id, now=now - timedelta(seconds=30))

    # 2. Mutate model capabilities to revision B BEFORE publishing revision A's report
    with open_postgres(url) as conn:
        conn.execute(
            "UPDATE models SET capabilities = capabilities || '{\"max_output_tokens\": 4096}'::jsonb WHERE id = 'model_balanced'"
        )
    rev_b, _ = qstore.current_binding("model_balanced")
    assert rev_b != rev_a

    # 3. Publish report A now -> must pin revision A from snapshot, NOT live revision B
    grant_a = qstore.grant_report_share(report_a.report_id, app_a.id, granted_by="test_admin")
    published_a = publish_benchmark_quality(qstore, report_a, rows_a, application_id=app_a.id, grant_id=grant_a)
    assert len(published_a) == 1
    with open_postgres(url) as conn:
        stored = conn.execute(
            "SELECT model_revision, model_configuration_hash FROM f04_quality_observations WHERE source = %s",
            (published_a[0].source,),
        ).fetchone()
        assert stored["model_revision"] == rev_a
        assert stored["model_configuration_hash"] == hash_a

    # 4. Tampered CaseResult actual_model_revision must be rejected on publish
    tampered = tuple(
        row.model_copy(update={"actual_model_revision": "rev_tampered"}) if row.strategy == "intelligent_router" else row
        for row in rows_a
    )
    with pytest.raises(ValueError, match="mismatch"):
        publish_benchmark_quality(qstore, report_a, tampered, application_id=app_a.id, grant_id=grant_a)

    with TestClient(app) as client:
        hdr_a = login(client, "rev-snap-a@example.test")

        # Revision A's score MUST show N/A (None) when live model is at revision B
        by_model_stale = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert by_model_stale["model_balanced"]["quality"] is None

        # 5. Run & publish fresh benchmark at revision B -> visible
        report_b, rows_b = _run_pg_benchmark(url, app_a.id, now=now - timedelta(seconds=10))
        grant_b = qstore.grant_report_share(report_b.report_id, app_a.id, granted_by="test_admin")
        publish_benchmark_quality(qstore, report_b, rows_b, application_id=app_a.id, grant_id=grant_b)
        by_model_b = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert by_model_b["model_balanced"]["quality"][0]["score"] == 1.0

        # 6. Price-only change in model_prices MUST keep revision B's quality score valid
        with open_postgres(url) as conn:
            conn.execute(
                "INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)",
                ("model_balanced", now + timedelta(minutes=5), Decimal("9.99"), Decimal("19.99")),
            )
        by_model_price_changed = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}
        assert by_model_price_changed["model_balanced"]["quality"][0]["score"] == 1.0


def test_t029_revoke_and_reshare_creates_new_grant_and_keeps_old_score_na_until_republished(
    postgres_settings, postgres_catalog, legacy_quality_projection
):
    """Publish -> revoke -> re-share issues a NEW grant_id; old score remains N/A until freshly published under new grant."""
    from src.services.evaluation_live import publish_benchmark_quality

    url = postgres_settings.database_url
    apps = PostgresApplicationStore(url)
    eng_a = apps.add_user("reshare-a@example.test", "synthetic-test-pass", "ai_engineer")
    app_a = apps.create_app(eng_a, "Reshare App", None)
    now = datetime.now(UTC)

    traces = PostgresTraceStore(url)
    ingest_trace(
        traces,
        {
            "id": "req_reshare_1",
            "application_id": app_a.id,
            "created_at": now - timedelta(minutes=1),
            "status": "success",
            "routing": {
                "selected_model": "model_balanced",
                "actual_model": "model_balanced",
                "policy_version": "policy_v1",
            },
            "attempts": [{
                "model_id": "model_balanced",
                "attempt_number": 1,
                "dispatched_at": now - timedelta(minutes=1),
                "status": "success",
                "latency_ms": 80,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }],
            "latency_ms": 80,
        },
    )

    qstore = PostgresQualityStore(url)
    report, rows = _run_pg_benchmark(url, app_a.id, now=now - timedelta(seconds=20))

    with TestClient(app) as client:
        hdr_a = login(client, "reshare-a@example.test")

        with pytest.raises(NotFoundError):
            publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id="grant_unknown")

        # 1. Share and publish under grant_1.
        grant_1 = qstore.grant_report_share(report.report_id, app_a.id, granted_by="test_admin")
        first_pub = publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id=grant_1)
        assert {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}[
            "model_balanced"
        ]["quality"][0]["score"] == 1.0

        # 2. Revoke share -> returns N/A (None)
        assert qstore.revoke_report_share(report.report_id, app_a.id) is True
        assert {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}[
            "model_balanced"
        ]["quality"] is None

        with pytest.raises(NotFoundError):
            publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id=grant_1)

        # 3. Re-share -> MUST create a NEW grant_id and keep old score N/A until freshly published
        grant_2 = qstore.grant_report_share(report.report_id, app_a.id, granted_by="admin_reshare")
        assert grant_2 != grant_1
        with open_postgres(url) as conn:
            grants = {
                row["grant_id"]: row["revoked_at"]
                for row in conn.execute(
                    "SELECT grant_id, revoked_at FROM f05_report_shares WHERE report_id = %s AND application_id = %s",
                    (report.report_id, app_a.id),
                )
            }
            assert grants[grant_1] is not None
            assert grants[grant_2] is None
        assert {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}[
            "model_balanced"
        ]["quality"] is None

        with pytest.raises(NotFoundError):
            publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id=grant_1)

        # 4. Fresh publish under grant_2 -> becomes visible again with a new observation source
        second_pub = publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id=grant_2)
        assert second_pub[0].source != first_pub[0].source
        visible = {r["model_id"]: r for r in client.get("/api/v1/metrics/by-model", headers=hdr_a).json()}[
            "model_balanced"
        ]["quality"]
        assert visible is not None and visible[0]["score"] == 1.0 and visible[0]["source"] == second_pub[0].source
        assert publish_benchmark_quality(
            qstore, report, rows, application_id=app_a.id, grant_id=grant_2
        ) == second_pub

        assert qstore.revoke_observation(second_pub[0].source)
        with pytest.raises(NotFoundError):
            publish_benchmark_quality(qstore, report, rows, application_id=app_a.id, grant_id=grant_2)
        assert qstore.list_active(frozenset({app_a.id})) == ()


def test_concurrent_report_shares_return_one_active_grant(postgres_url, postgres_catalog, monkeypatch):
    apps = PostgresApplicationStore(postgres_url)
    admin = apps.add_user("concurrent-share@example.test", "synthetic-test-pass", "platform_admin")
    application = apps.create_app(admin, "Concurrent share", None)
    store = PostgresQualityStore(postgres_url)
    simultaneous_insert = Barrier(2, timeout=10)

    class ShareConnection:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, query, params):
            if "INSERT INTO f05_report_shares" in query:
                simultaneous_insert.wait()
            return self.connection.execute(query, params)

    @contextmanager
    def share_connection(url):
        with open_postgres(url) as conn:
            yield ShareConnection(conn)

    monkeypatch.setattr("src.services.postgres_observability.open_postgres", share_connection)

    def share():
        return store.grant_report_share("report_1", application.id, granted_by=admin.id)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(share)
        second = executor.submit(share)
        first_id, second_id = first.result(), second.result()

    assert first_id == second_id
    with open_postgres(postgres_url) as conn:
        grants = conn.execute(
            "SELECT grant_id FROM f05_report_shares WHERE report_id = %s AND application_id = %s",
            ("report_1", application.id),
        ).fetchall()
    assert grants == [{"grant_id": first_id}]


def test_migration_005_upgrades_develop_schema_and_is_idempotent(postgres_url):
    """Verify clean upgrade from develop (001-004) with existing data to consolidated 005_f04_alerts.sql."""
    from hashlib import sha256

    from src.db import MIGRATIONS, migrate

    # 1. Simulate a develop database at migrations 001..004 with pre-existing F02/F03/F04 data
    develop_files = sorted(f for f in MIGRATIONS.glob("*.sql") if f.name < "005_")
    assert [f.name for f in develop_files] == [
        "001_f02_f03.sql",
        "002_f04_traces.sql",
        "003_f03_active_and_audit.sql",
        "004_f03_catalog_verification.sql",
    ]
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            CREATE TABLE schema_migrations (
                name text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        for file in develop_files:
            script = file.read_text(encoding="utf-8")
            conn.execute(script)
            conn.execute(
                "INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)",
                (file.name, sha256(script.encode("utf-8")).hexdigest()),
            )
        conn.execute(
            "INSERT INTO users (id, email, role, password_hash) VALUES ('usr_mig', 'mig@example.test', 'ai_engineer', 'hash')"
        )
        conn.execute(
            "INSERT INTO applications (id, owner_id, name, status) VALUES ('app_mig', 'usr_mig', 'Pre-005 App', 'active')"
        )
        conn.execute(
            "INSERT INTO providers (id, name, base_url, secret_ref, kind, status) "
            "VALUES ('prov_mig', 'Prov', 'https://api.openai.com/v1', 'OPENAI_API_KEY', 'external', 'active')"
        )
        conn.execute(
            "INSERT INTO models (id, provider_id, model_name, enabled) VALUES ('model_mig', 'prov_mig', 'gpt-4o-mini', true)"
        )
        conn.execute(
            "INSERT INTO requests (id, application_id, created_at, status, latency_ms) "
            "VALUES ('req_pre_005', 'app_mig', %s, 'success', 42)",
            (_t(8, 0),),
        )

    # 2. Upgrade to 005 and verify repeated migrate() is idempotent
    migrate(postgres_url)
    migrate(postgres_url)

    with open_postgres(postgres_url) as conn:
        applied = [row["name"] for row in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
        assert "005_f04_alerts.sql" in applied
        # Existing pre-005 trace survived intact
        pre_trace = conn.execute("SELECT id, latency_ms FROM requests WHERE id = 'req_pre_005'").fetchone()
        assert pre_trace == {"id": "req_pre_005", "latency_ms": 42}
        # All 6 new 005 tables and the partial unique index exist
        for table_name in (
            "alert_thresholds",
            "alert_threshold_versions",
            "alert_evaluation_checkpoints",
            "alerts",
            "f05_report_shares",
            "f04_quality_observations",
        ):
            assert conn.execute("SELECT to_regclass(%s) AS t", (table_name,)).fetchone()["t"] is not None
        idx = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'f05_report_shares' AND indexname = 'f05_report_shares_active_uidx'"
        ).fetchone()
        assert idx is not None


def test_summary_daily_utc_bounds_zero_missing_and_percentile(postgres_settings, postgres_catalog):
    url = postgres_settings.database_url
    apps = PostgresApplicationStore(url)
    user = apps.add_user("f04-trends@example.test", "synthetic-test-pass", "ai_engineer")
    app_id = apps.create_app(user, "UTC trends", None).id
    traces = PostgresTraceStore(url)
    before = _t(23, 59, 59, day=15)
    start = _t(0)
    middle = _t(12)
    next_day = _t(0, day=17)
    end = _t(0, day=18)
    for index, (created, latency, measured) in enumerate([
        (before, 9999, False), (start, 0, True), (middle, 89, False),
        (next_day, None, False), (end, 9999, False),
    ]):
        traces.save(RequestTrace(
            id=f"req_utc_trends_{index}",
            application_id=app_id,
            created_at=created,
            status="success" if measured else "error",
            latency_ms=latency,
            attempts=(RequestAttempt(
                attempt_number=1,
                model_id="model_balanced",
                dispatched_at=created,
                status="success" if measured else "error",
                usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0) if measured else None,
                estimated_cost_usd=Decimal(0) if measured else None,
            ),),
        ))

    with TestClient(app) as client:
        headers = login(client, "f04-trends@example.test")
        response = client.get("/api/v1/metrics/summary", headers=headers, params={
            "from": "2026-11-16T07:00:00+07:00", "to": "2026-11-18",
        })
        assert response.status_code == 200
        summary = response.json()
        assert summary["daily_requests"] == [
            {"date": "2026-11-16", "total_requests": 2}, {"date": "2026-11-17", "total_requests": 1},
        ]
        first, second = summary["daily_metrics"]
        assert first["p95_latency_ms"] == 89 and first["error_rate"] == 0.5
        assert first["total_tokens"] == 0 and Decimal(first["total_cost_usd"]) == 0
        assert first["coverage"]["tokens"] == {"available": 1, "total": 2}
        assert second["p95_latency_ms"] is second["total_cost_usd"] is second["total_tokens"] is None
        assert second["error_rate"] == 1.0
        assert client.get("/api/v1/metrics/summary", headers=headers).json()["total_requests"] == 5
        empty = client.get("/api/v1/metrics/summary", params={"from": "2026-11-19"}, headers=headers).json()
        assert empty["total_requests"] == 0
        assert empty["daily_metrics"] == empty["provider_breakdown"] == []
        assert empty["error_rate"] is empty["total_tokens"] is None


def test_f04_schedule_cli_runs_both_jobs_twice(postgres_url, postgres_catalog):
    apps = PostgresApplicationStore(postgres_url)
    owner = apps.add_user("f04-schedule@example.test", "synthetic-test-pass", "ai_engineer")
    scoped_app = apps.create_app(owner, "Scheduler test", None)
    traces = PostgresTraceStore(postgres_url)
    pricing = PostgresVersionedPricing(postgres_url)
    now = datetime.now(UTC)
    end = (now - timedelta(minutes=10)).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=1)
    monitor = PostgresAlertMonitor(postgres_url, traces, pricing, clock=lambda: start)
    rule = monitor.create(AlertThresholdConfig(
        application_id=scoped_app.id, metric="p95_latency_ms", threshold=Decimal(50), window_hours=1,
    ))
    for identifier, created in [("req_schedule_keep", start + timedelta(minutes=5)),
                                ("req_schedule_expire", now - timedelta(days=31))]:
        traces.save(RequestTrace(
            id=identifier, application_id=scoped_app.id, created_at=created, status="success", latency_ms=80,
            attempts=(RequestAttempt(
                model_id="model_balanced", attempt_number=1, dispatched_at=created, status="success",
            ),),
        ))
    with open_postgres(postgres_url) as conn:
        conn.execute("UPDATE requests SET recorded_at = %s WHERE id = 'req_schedule_keep'", (end,))

    script = Path(__file__).resolve().parents[2] / "scripts" / "run_f04_jobs.py"
    result = subprocess.run(
        [sys.executable, str(script), "schedule", "--alert-every-seconds", "1",
         "--purge-every-seconds", "2", "--runs", "2", "--late-grace-minutes", "10", "--retention-days", "30"],
        capture_output=True, text=True, cwd=script.parents[1], timeout=45,
        env=os.environ | {"DATABASE_URL": postgres_url, "APP_ENV": "test"},
    )
    assert result.returncode == 0, result.stderr
    records = [json.loads(line) for line in result.stdout.splitlines()]
    evaluations = [item for item in records if item["command"] == "evaluate-alerts"]
    purges = [item for item in records if item["command"] == "purge-expired"]
    assert [item["created_count"] for item in evaluations] == [1, 0]
    assert [item["deleted_traces"] for item in purges] == [1, 0]
    for entries, seconds in [(evaluations, 1), (purges, 2)]:
        elapsed = datetime.fromisoformat(entries[1]["run_at"]) - datetime.fromisoformat(entries[0]["run_at"])
        assert elapsed.total_seconds() >= seconds
    (alert,) = monitor.list_alerts(CallerContext(role="platform_admin"), scoped_app.id)
    assert alert.threshold_id == rule.id and alert.measured_value == Decimal(80)
    assert traces.find(None, "req_schedule_expire") is None
    assert len(traces.find(None, "req_schedule_keep").attempts) == 1
    with open_postgres(postgres_url) as conn:
        assert not conn.execute(
            "SELECT 1 FROM request_attempts WHERE request_id = 'req_schedule_expire'"
        ).fetchone()


def test_classifier_calls_round_trip_with_request_cost_and_model_filter(postgres_url, postgres_catalog):
    """F04: lượt classifier lưu ở bảng riêng, đọc lại cùng trace, được lọc theo model và cộng vào chi phí."""
    store = PostgresTraceStore(postgres_url)
    apps = PostgresApplicationStore(postgres_url)
    app = apps.create_app(apps.add_user("cls-cost@example.test", "pass-cls", "ai_engineer"), "Classifier App", None)
    classifier = RequestAttempt(
        model_id="classifier-gpt-5-4-nano", attempt_number=1, dispatched_at=_t(10, 0), status="success",
        latency_ms=650, usage=TokenUsage(prompt_tokens=1000, completion_tokens=50, total_tokens=1050),
        estimated_cost_usd=Decimal("0.00007"),
    )
    answer = RequestAttempt(
        model_id="model_balanced", attempt_number=1, dispatched_at=_t(10, 0, 1), status="success",
        latency_ms=900, usage=TokenUsage(prompt_tokens=100, completion_tokens=100, total_tokens=200),
        estimated_cost_usd=Decimal("0.00195"),
    )
    trace = RequestTrace(
        id="req_cls_pg_1", application_id=app.id, created_at=_t(10, 0), status="success",
        routing=RoutingMetadata(selected_model="model_balanced", actual_model="model_balanced", policy_version="policy_v1"),
        attempts=(answer,), auxiliary_calls=(classifier,),
        usage=answer.usage, estimated_cost_usd=Decimal("0.00202"), latency_ms=1700,
    )
    assert store.save(trace) == trace
    assert store.save(trace) == trace  # Ghi lặp so cả lượt phụ.
    with pytest.raises(TraceConflictError):
        store.save(trace.model_copy(update={"auxiliary_calls": ()}))

    loaded = store.find(None, "req_cls_pg_1")
    assert loaded == trace
    caller = CallerContext(role="platform_admin")
    priced = get_trace(store, caller, PostgresVersionedPricing(postgres_url), "req_cls_pg_1")
    assert priced.auxiliary_calls[0].estimated_cost_usd == Decimal("0.00007")
    assert priced.estimated_cost_usd == Decimal("0.00202")
    by_classifier = request_history(
        store, caller, PostgresVersionedPricing(postgres_url), model_id="classifier-gpt-5-4-nano",
    )
    assert [item.id for item in by_classifier.items] == ["req_cls_pg_1"]
    # Bộ lọc trạng thái lượt gọi chỉ xét chuỗi fallback, không xét lượt phân loại.
    filtered = request_history(
        store, caller, PostgresVersionedPricing(postgres_url), model_id="classifier-gpt-5-4-nano", attempt_status="success",
    )
    assert filtered.items == []

    assert store.purge_expired(_t(10, 0) + timedelta(days=31)) >= 1
    with open_postgres(postgres_url) as conn:
        left = conn.execute("SELECT count(*) AS n FROM request_auxiliary_calls").fetchone()
    assert left["n"] == 0
