"""F04 PostgreSQL integrity, pagination and the existing F01/F02 Gateway path."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.errors import ForeignKeyViolation, UniqueViolation

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.db import open_postgres
from src.gateway.service import Gateway
from src.main import app
from src.models.f02 import CallerContext as GatewayCaller
from src.models.f02 import ChatMessage
from src.models.observability import RequestTrace
from src.observability.access import CallerContext
from src.observability.adapters.postgres_store import PostgresTraceStore
from src.observability.service import (
    TraceConflictError,
    TraceWriteError,
    VersionedPricing,
    ingest_trace,
    request_history,
)
from tests.fixtures.g1_integration_preview import DemoPolicies, DemoProvider


@pytest.fixture
def postgres_trace(postgres_url, postgres_catalog, f04_samples):
    applications = PostgresApplicationStore(postgres_url)
    admin = applications.find_user_by_email("admin@example.test")
    application_a = applications.create_app(admin, "IT Helpdesk", None)
    application_b = applications.create_app(admin, "HR Assistant", None)
    trace = RequestTrace.model_validate({
        **f04_samples["traces"][0],
        "application_id": application_a.id,
        "created_at": datetime.now(UTC) - timedelta(days=1),
    })
    return PostgresTraceStore(postgres_url), trace, application_b.id


def test_postgres_replay_is_atomic_and_preserves_missing_and_zero_latency(postgres_url, postgres_trace):
    store, trace, other_app = postgres_trace
    attempts = (
        trace.attempts[0].model_copy(update={"latency_ms": None}),
        trace.attempts[1].model_copy(update={"latency_ms": 0}),
    )
    trace = trace.model_copy(update={"latency_ms": None, "attempts": attempts})
    payload = trace.model_dump() | {"prompt": "synthetic private input", "response": "raw synthetic answer"}
    with ThreadPoolExecutor(max_workers=4) as executor:
        copies = list(executor.map(lambda _: ingest_trace(store, payload), range(8)))

    assert all(copy == trace for copy in copies)
    assert PostgresTraceStore(postgres_url).find(frozenset({trace.application_id}), trace.id) == trace
    assert store.find(frozenset({other_app}), trace.id) is None
    assert store.snapshot(frozenset()) == ()
    with pytest.raises(TraceConflictError):
        store.save(trace.model_copy(update={"application_id": other_app}))
    assert store.snapshot(None) == (trace,)
    with open_postgres(postgres_url) as conn:
        request = conn.execute("SELECT * FROM requests WHERE id = %s", (trace.id,)).fetchone()
        assert request["recorded_at"] > request["created_at"] == trace.created_at
        assert request["latency_ms"] is None and "prompt" not in request and "response" not in request
        rows = conn.execute("""
            SELECT latency_ms FROM request_attempts WHERE request_id = %s ORDER BY attempt_number
        """, (trace.id,)).fetchall()
        assert [row["latency_ms"] for row in rows] == [None, 0]
        with pytest.raises(UniqueViolation), conn.transaction():
            conn.execute("""
                INSERT INTO request_attempts (request_id, attempt_number, model_id, dispatched_at, status)
                VALUES (%s, 1, 'model_strong', now(), 'success')
            """, (trace.id,))
    assert store.find(None, trace.id) == trace


def test_postgres_rolls_back_all_rows_on_attempt_fk_failure(postgres_url, postgres_trace):
    store, trace, _ = postgres_trace
    unknown = trace.attempts[1].model_copy(update={"model_id": "model_not_in_catalog"})
    with pytest.raises(TraceWriteError, match="Could not commit request and attempts"):
        store.save(trace.model_copy(update={"attempts": (trace.attempts[0], unknown)}))

    assert store.find(None, trace.id) is None
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT count(*) AS total FROM request_attempts").fetchone()["total"] == 0
    assert store.save(trace) == trace


@pytest.mark.parametrize("field", ["app", "policy", "selected_model"])
def test_postgres_rejects_broken_request_references(postgres_trace, field):
    store, trace, _ = postgres_trace
    updates = {
        "app": {"application_id": "app_missing"},
        "policy": {"routing": trace.routing.model_copy(update={"policy_version": "policy_missing"})},
        "selected_model": {"routing": trace.routing.model_copy(update={"selected_model": "model_missing"})},
    }
    with pytest.raises(TraceWriteError):
        store.save(trace.model_copy(update=updates[field]))
    assert store.snapshot(None) == ()


def test_postgres_cursors_keep_app_scope_when_timestamps_tie(postgres_trace):
    store, trace, other_app = postgres_trace
    for request_id, app_id in (("req_z", trace.application_id), ("req_y", other_app), ("req_a", trace.application_id)):
        store.save(trace.model_copy(update={"id": request_id, "application_id": app_id, "latency_ms": 0}))

    caller = CallerContext(role="ai_engineer", application_ids={trace.application_id})
    pricing = VersionedPricing(())
    first = request_history(store, caller, pricing, limit=1)
    second = request_history(store, caller, pricing, limit=1, cursor=first.next_cursor)
    assert [item.id for item in first.items + second.items] == ["req_z", "req_a"]
    assert first.items[0].latency_ms == 0 and second.next_cursor is None
    admin = CallerContext(role="platform_admin")
    assert [item.id for item in request_history(store, admin, pricing).items] == ["req_z", "req_y", "req_a"]


def test_postgres_trace_restricts_wrong_price_model_and_cascades_attempts(postgres_url, postgres_trace):
    store, trace, _ = postgres_trace
    store.save(trace)
    with open_postgres(postgres_url) as conn:
        price = conn.execute("""
            INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
            VALUES ('model_balanced', now(), 1, 2) RETURNING id
        """).fetchone()
        with pytest.raises(ForeignKeyViolation), conn.transaction():
            conn.execute("""
                UPDATE request_attempts SET model_price_id = %s WHERE request_id = %s AND attempt_number = 1
            """, (price["id"], trace.id))
        conn.execute("DELETE FROM requests WHERE id = %s", (trace.id,))
        assert conn.execute("SELECT count(*) AS total FROM request_attempts").fetchone()["total"] == 0


def test_gateway_and_playground_read_durable_traces_with_f02_scope(postgres_settings, postgres_catalog, monkeypatch):
    monkeypatch.setattr(app, "state", FastAPI().state)
    applications = PostgresApplicationStore(postgres_settings.database_url)
    owner = applications.add_user("engineer.a@example.test", "synthetic-test-pass", "ai_engineer")
    other = applications.add_user("engineer.b@example.test", "synthetic-test-pass", "ai_engineer")

    with TestClient(app) as client:
        sources = app.state.observability_sources
        assert isinstance(sources.store, PostgresTraceStore)
        provider = DemoProvider(capture=True)
        gateway = Gateway(DemoPolicies(postgres_catalog), dict.fromkeys(postgres_catalog.store.providers, provider),
                          sources.store, sources.pricing)
        app.state.gateway = gateway

        def login(email):
            response = client.post("/api/v1/auth/login", json={"email": email, "password": "synthetic-test-pass"})
            assert response.status_code == 200
            return {"Authorization": f"Bearer {response.json()['access_token']}"}

        dashboard = login(owner.email)
        outside = login(other.email)
        admin = login("admin@example.test")
        app_id = client.post("/api/v1/applications", headers=dashboard, json={"name": "Scope A"}).json()["id"]
        client.post("/api/v1/applications", headers=outside, json={"name": "Scope B"})
        app_path = f"/api/v1/applications/{app_id}"
        key = client.post(f"{app_path}/keys", headers=dashboard, json={"name": "Trace test"}).json()["key"]
        key_headers = {"Authorization": f"Bearer {key}"}
        messages = [{"role": "user", "content": "Compare and analyze the options."}]
        success = client.post("/v1/chat/completions", headers=key_headers, json={"model": "auto", "messages": messages})
        fallback = client.post(f"{app_path}/playground", headers=dashboard, json={
            "messages": [
                {"role": "system", "content": "Contact example@example.test"},
                {"role": "user", "content": "[fallback] Compare and analyze the options."},
            ],
        })
        assert success.status_code == fallback.status_code == 200
        assert "[EMAIL]" in provider.calls[-1][1][0]["content"]
        for response, statuses in ((success, ["success"]), (fallback, ["timeout", "success"])):
            request_id = response.headers["x-request-id"]
            assert request_id == response.json()["gateway_metadata"]["request_id"]
            path = f"/api/v1/requests/{request_id}"
            detail = client.get(path, headers=dashboard)
            assert detail.status_code == 200 and "example@example.test" not in detail.text
            trace = detail.json()
            assert trace["application_id"] == app_id and trace["routing"]["policy_version"] == "policy_v1"
            assert [attempt["status"] for attempt in trace["attempts"]] == statuses
            assert trace["estimated_cost_usd"] is None
            assert client.get(path, headers=outside).status_code == 404
            assert client.get(path, headers=admin).status_code == 200

        async def provider_error(*_):
            raise RuntimeError("synthetic provider diagnostic")

        with monkeypatch.context() as patch:
            patch.setattr(provider, "invoke", provider_error)
            error = client.post("/v1/chat/completions", headers=key_headers, json={"model": "auto", "messages": messages})
        assert error.status_code == 502
        request_id = error.headers["x-request-id"]
        bad = client.get(f"/api/v1/requests/{request_id}", headers=dashboard)
        assert bad.json()["error_code"] == "PROVIDER_ERROR" and "synthetic provider diagnostic" not in bad.text

        async def cancel_route():
            dispatched = asyncio.Event()

            async def wait_forever(*_):
                dispatched.set()
                await asyncio.Future()

            with monkeypatch.context() as patch:
                patch.setattr(provider, "invoke", wait_forever)
                caller = GatewayCaller(application_id=app_id, key_id="key_fixture", source="gateway_key")
                running = asyncio.create_task(gateway.route(
                    caller, [ChatMessage(**messages[0])], None, request_id="req_postgres_cancel",
                ))
                try:
                    await asyncio.wait_for(dispatched.wait(), timeout=1)
                finally:
                    running.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await running

        client.portal.call(cancel_route)
        cancelled = client.get("/api/v1/requests/req_postgres_cancel", headers=dashboard).json()
        assert cancelled["status"] == "cancelled" and cancelled["attempts"][0]["status"] == "cancelled"
        assert client.get(f"/api/v1/requests?application_id={app_id}", headers=outside).status_code == 404
        all_rows = client.get("/api/v1/requests", headers=dashboard).json()["items"]
        assert len(all_rows) == 4 and all(row["application_id"] == app_id for row in all_rows)

        # An otherwise successful provider result cannot be published if its policy FK cannot be committed.
        missing_policy = replace(gateway.policies.get(app_id), version="policy_missing")
        with monkeypatch.context() as patch:
            patch.setattr(gateway.policies, "get", lambda _: missing_policy)
            failed_save = client.post(f"{app_path}/playground", headers=dashboard, json={"messages": messages})
        assert failed_save.status_code == 503
        assert failed_save.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
        failed_id = failed_save.headers["x-request-id"]
        assert failed_id == failed_save.json()["request_id"]
        assert client.get(f"/api/v1/requests/{failed_id}", headers=dashboard).status_code == 404
        del app.state.gateway

    with TestClient(app) as client:
        trace_path = f"/api/v1/requests/{fallback.headers['x-request-id']}"
        assert client.get(trace_path, headers=dashboard).json()["fallback_used"] is True
        assert client.get(trace_path, headers=outside).status_code == 404
