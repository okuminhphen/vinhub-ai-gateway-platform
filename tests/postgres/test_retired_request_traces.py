"""Retired configuration keeps traces addressable with the original read permissions."""

from datetime import UTC, datetime
from secrets import token_urlsafe

from scripts.retire_apps import retire_applications
from src.db import open_postgres
from src.models.observability import RequestAttempt, RequestTrace, RoutingMetadata
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_observability import PostgresTraceStore
from tests.postgres.test_f02_persistence import login, running_backend


def test_deleted_app_and_policy_trace_can_still_be_read(postgres_url, postgres_catalog):
    apps = PostgresApplicationStore(postgres_url)
    owner = apps.add_user("archive-owner@example.test", "synthetic-test-pass", "ai_engineer")
    other = apps.add_user("archive-other@example.test", "synthetic-test-pass", "ai_engineer")
    app = apps.create_app(owner, "Retired app", None)
    live = apps.create_app(owner, "Current app", None)
    other_live = apps.create_app(other, "Other current app", None)
    now = datetime.now(UTC)
    trace = RequestTrace(
        id="req_retired", application_id=app.id, created_at=now, status="success", latency_ms=23,
        routing=RoutingMetadata(
            selected_model="model_balanced", actual_model="model_balanced", policy_version="policy_v1",
        ),
        attempts=(RequestAttempt(
            model_id="model_balanced", attempt_number=1, dispatched_at=now,
            status="success", latency_ms=23,
        ),),
    )
    store = PostgresTraceStore(postgres_url)
    store.save(trace)
    store.save(RequestTrace(id="req_current", application_id=live.id, created_at=now,
                            status="cancelled", latency_ms=900))
    # The historical request has its own total latency, while each attempt keeps its latency.
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            UPDATE routing_policy_versions
            SET snapshot_config = jsonb_set(snapshot_config, '{application_id}', to_jsonb(%s::text))
            WHERE policy_id = (SELECT policy_id FROM routing_policy_versions WHERE version = 'policy_v1')
            """, (app.id,))
        assert retire_applications(conn, [app.id], reporting_app_ids=[other_live.id])
        moved = conn.execute("SELECT application_id, reporting_application_id FROM requests WHERE id=%s",
                             (trace.id,)).fetchone()
        assert moved == {"application_id": app.id, "reporting_application_id": other_live.id}
        assert conn.execute("SELECT 1 FROM routing_policy_versions WHERE version='policy_v1'").fetchone() is None
    with running_backend(postgres_url, token_urlsafe(32)) as client:
        owner_token, other_token = login(client, owner.email), login(client, other.email)
        assert client.get(f"/api/v1/applications/{app.id}", headers=owner_token).status_code == 404
        detail = client.get("/api/v1/requests/req_retired", headers=owner_token)
        assert detail.status_code == 200
        assert detail.json()["application_id"] == other_live.id
        assert detail.json()["names"]["applications"] == {}
        assert detail.json()["routing"]["policy_version"] == "policy_v1"
        assert detail.json()["attempts"][0]["latency_ms"] == 23
        assert client.get("/api/v1/requests/req_retired", headers=other_token).status_code == 404
        filtered = client.get("/api/v1/requests", params={"application_id": other_live.id}, headers=other_token)
        assert filtered.json()["items"] == []
        former_scope = client.get("/api/v1/requests", params={"application_id": app.id}, headers=owner_token)
        assert [row["id"] for row in former_scope.json()["items"]] == [trace.id]
        assert former_scope.json()["names"]["applications"] == {}
        admin_token = login(client, "admin@example.test")
        admin_detail = client.get("/api/v1/requests/req_retired", headers=admin_token)
        assert admin_detail.json()["names"]["applications"] == {other_live.id: other_live.name}
        summary = client.get("/api/v1/metrics/summary", params={"application_id": other_live.id}, headers=admin_token)
        assert summary.status_code == 200
        assert summary.json()["total_requests"] == 1
        assert summary.json()["p95_latency_ms"] == 23



def test_retirement_keeps_global_policy(postgres_url, postgres_catalog):
    apps = PostgresApplicationStore(postgres_url)
    owner = apps.add_user("archive-global@example.test", "synthetic-test-pass", "ai_engineer")
    app = apps.create_app(owner, "App using global policy", None)
    with open_postgres(postgres_url) as conn:
        conn.execute("INSERT INTO f03_active_policy (scope_key, version) VALUES ('global', 'policy_v1')")
        assert retire_applications(conn, [app.id], reporting_app_ids=[]) == []
        assert conn.execute("SELECT 1 FROM applications WHERE id=%s", (app.id,)).fetchone() is None
        assert conn.execute("SELECT version FROM f03_active_policy WHERE scope_key='global'").fetchone() == {
            "version": "policy_v1",
        }




def test_retirement_balances_requests_and_preserves_metadata(postgres_url, postgres_catalog):
    apps = PostgresApplicationStore(postgres_url)
    owner = apps.add_user("balance@example.test", "synthetic-test-pass", "ai_engineer")
    source = apps.create_app(owner, "Old app", None)
    targets = [apps.create_app(owner, name, None).id for name in ("New A", "New B")]
    now = datetime.now(UTC)
    traces = PostgresTraceStore(postgres_url)
    for i in range(5):
        traces.save(RequestTrace(id=f"req_{i}", application_id=source.id, created_at=now,
                                 status="cancelled", latency_ms=i + 10))
    with open_postgres(postgres_url) as conn:
        retire_applications(conn, [source.id], reporting_app_ids=targets)
        rows = conn.execute("""
            SELECT id, application_id, reporting_application_id, latency_ms
            FROM requests ORDER BY id
            """).fetchall()
        assert [r["latency_ms"] for r in rows] == [10, 11, 12, 13, 14]
        assert {r["application_id"] for r in rows} == {source.id}
        assert [r["reporting_application_id"] for r in rows] == [sorted(targets)[i % 2] for i in range(5)]
