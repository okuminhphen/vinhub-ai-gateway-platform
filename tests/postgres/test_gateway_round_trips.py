"""F01 connection and statement counts for a single IRT auto request."""

from datetime import UTC, datetime
from time import monotonic

import psycopg
import pytest

from eval.scale_bench_server import run_as_develop
from src import db
from src.main import app
from src.services.postgres_policy_store import policy_transaction, read_catalog
from src.services.smart_routing.model_registry import DynamicModelRegistry
from tests.postgres.test_active_policy_gateway import EASY, pilot, send  # noqa: F401
from tests.postgres.test_f03_catalog import save_policy


class Counter:
    def __init__(self, monkeypatch):
        self.sessions = 0
        self.statements = 0
        connect, execute = db.connect, psycopg.Connection.execute

        def counting_connect(*args, **kwargs):
            self.sessions += 1
            return connect(*args, **kwargs)

        def counting_execute(conn, *args, **kwargs):
            self.statements += 1
            return execute(conn, *args, **kwargs)

        monkeypatch.setattr(db, "connect", counting_connect)
        monkeypatch.setattr(psycopg.Connection, "execute", counting_execute)


def activate_irt(pilot):  # noqa: F811
    draft = save_policy(pilot.client, pilot.admin, {
        "name": "IRT round trips", "application_id": pilot.app_id,
        "smart_routing": {"allowed_model_ids": [pilot.models["gpt-5-nano"], pilot.models["gpt-5-mini"]]},
        "constraints": {"max_cost_per_request_usd": "0.01"},
    })
    activated = pilot.client.post(
        f'/api/v1/admin/routing-policies/{draft["id"]}/activate', headers=pilot.admin,
        json={"version": draft["version"], "confirm": True, "reason": "Confirm IRT test policy"},
    )
    assert activated.status_code == 200, activated.text


@pytest.mark.parametrize(("legacy", "read_egress_from_database", "expected"), [
    (True, False, (7, 19)),
    (True, True, (8, 20)),
    (False, False, (4, 7)),
    (False, True, (4, 8)),
])
def test_irt_auto_connection_count(pilot, monkeypatch, legacy, read_egress_from_database, expected):  # noqa: F811
    activate_irt(pilot)
    if legacy:
        import src.api.gateway as gateway_api
        import src.services.active_gateway as active_gateway
        import src.services.smart_routing.irt_router as irt_router

        for module, name in ((gateway_api, "shared_connection"), (active_gateway, "shared_connection"),
                             (irt_router, "to_thread")):
            monkeypatch.setattr(module, name, getattr(module, name))
        monkeypatch.setattr(DynamicModelRegistry, "for_postgres", DynamicModelRegistry.__dict__["for_postgres"])
        run_as_develop()
        # Lifespan has already built the optimized registry. Swap only this test app's registry.
        monkeypatch.setattr(app.state.gateway.smart_router, "registry", DynamicModelRegistry.for_postgres(pilot.url))
    if read_egress_from_database:
        with db.open_postgres(pilot.url) as conn:
            conn.execute("UPDATE applications SET allow_external_egress = true WHERE id = %s", (pilot.app_id,))
        monkeypatch.setattr(app.state.gateway, "_egress_apps", frozenset())
    monkeypatch.setattr(app.state.gateway, "_experiment_misses", {pilot.app_id: monotonic() + 3600})
    assert send(pilot, EASY).status_code == 200
    router_calls = len(pilot.router.route_calls)
    counter = Counter(monkeypatch)
    response = send(pilot, EASY)
    assert response.status_code == 200
    assert len(pilot.router.route_calls) == router_calls + 1
    assert response.headers["x-routed-model"] in pilot.models.values()
    # Prints baseline and optimized observations when invoked with pytest -s.
    print(f"IRT auto: {counter.sessions} PostgreSQL borrows, {counter.statements} execute calls")
    assert (counter.sessions, counter.statements) == expected


def test_key_checks_share_connection_and_keep_both_refusals(pilot, monkeypatch):  # noqa: F811
    activate_irt(pilot)
    counter = Counter(monkeypatch)
    assert pilot.client.get("/v1/models", headers=pilot.gateway).status_code == 200
    assert counter.sessions == 2
    counter.sessions = 0
    assert pilot.client.get("/v1/models", headers={"Authorization": "Bearer invalid-test-key"}).status_code == 401
    assert counter.sessions == 1
    with db.open_postgres(pilot.url) as conn:
        conn.execute("UPDATE applications SET status = 'disabled' WHERE id = %s", (pilot.app_id,))
    counter.sessions = 0
    assert pilot.client.get("/v1/models", headers=pilot.gateway).status_code == 403
    assert counter.sessions == 1


def test_irt_registry_reads_current_catalog_in_one_statement(pilot, monkeypatch):  # noqa: F811
    at = datetime.now(UTC)
    with policy_transaction(pilot.url) as store:
        expected = DynamicModelRegistry(store).list_profiles(include_disabled=True, at=at)
    registry = DynamicModelRegistry.for_postgres(pilot.url)
    counter = Counter(monkeypatch)
    profiles = registry.list_profiles(include_disabled=True, at=at)
    assert (counter.sessions, counter.statements) == (1, 1)
    assert {profile.model_id: profile for profile in profiles} == {profile.model_id: profile for profile in expected}
    disabled = pilot.models["gpt-5-mini"]
    with db.open_postgres(pilot.url) as conn:
        conn.execute("UPDATE models SET enabled = false WHERE id = %s", (disabled,))
    assert disabled not in {profile.model_id for profile in registry.list_profiles(at=at)}


def test_catalog_orders_models_by_created_at_then_id(postgres_url):
    db.migrate(postgres_url)
    inserted = [
        ("order-test-later", datetime(2025, 1, 2, tzinfo=UTC)),
        ("order-test-z", datetime(2025, 1, 1, tzinfo=UTC)),
        ("order-test-a", datetime(2025, 1, 1, tzinfo=UTC)),
    ]
    expected = ["order-test-a", "order-test-z", "order-test-later"]
    with db.open_postgres(postgres_url) as conn:
        for model_id, created_at in inserted:
            conn.execute("""
                INSERT INTO models (id, provider_id, model_name, enabled, created_at)
                VALUES (%s, 'irt_openai', %s, true, %s)
            """, (model_id, model_id, created_at))
        for routable_only in (False, True):
            catalog = read_catalog(conn, routable_only=routable_only)
            assert [model.id for _, model in catalog if model.id in expected] == expected

    at = datetime.now(UTC)
    with policy_transaction(postgres_url) as store:
        full_profiles = DynamicModelRegistry(store).list_profiles(include_disabled=True, at=at)
    profiles = DynamicModelRegistry.for_postgres(postgres_url).list_profiles(include_disabled=True, at=at)
    assert [profile.model_id for profile in profiles] == [profile.model_id for profile in full_profiles]
