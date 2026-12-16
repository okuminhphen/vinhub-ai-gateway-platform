"""PostgreSQL integration tests for Feature 009 (migration 016 & per-app egress)."""

from __future__ import annotations

from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.config import Settings
from src.core.db import migrate, open_postgres
from src.gateway.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.observability.service import InMemoryTraceStore


def test_migration_016_and_application_egress_persistence(postgres_url: str) -> None:
    migrate(postgres_url)
    with open_postgres(postgres_url) as conn:
        col = conn.execute(
            """
            SELECT column_name, column_default
            FROM information_schema.columns
            WHERE table_name = 'applications' AND column_name = 'allow_external_egress'
            """,
        ).fetchone()
    assert col is not None
    assert "false" in str(col["column_default"]).lower()

    store = PostgresApplicationStore(postgres_url)
    eng = store.add_user("f09-pg-eng@example.com", "TestPass123!", "ai_engineer")

    app_default = store.create_app(eng, "Egress Default Off", "desc")
    assert app_default.allow_external_egress is False
    assert store.get_app(app_default.id).allow_external_egress is False

    app_enabled_init = store.create_app(eng, "Egress Init On", "desc", allow_external_egress=True)
    assert app_enabled_init.allow_external_egress is True
    assert store.get_app(app_enabled_init.id).allow_external_egress is True

    # Enable via update_app
    turned_on = store.update_app(app_default, allow_external_egress=True)
    assert turned_on.allow_external_egress is True

    # Omit allow_external_egress -> keeps current True value
    renamed = store.update_app(turned_on, name="Egress Still On")
    assert renamed.allow_external_egress is True
    assert store.get_app(app_default.id).allow_external_egress is True

    # Disable via update_app
    turned_off = store.update_app(renamed, allow_external_egress=False)
    assert turned_off.allow_external_egress is False
    assert store.get_app(app_default.id).allow_external_egress is False


def test_active_policy_gateway_app_allows_egress_respects_column_and_status(postgres_url: str) -> None:
    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    eng = store.add_user("f09-pg-gw@example.com", "TestPass123!", "ai_engineer")
    app_rec = store.create_app(eng, "GW Egress Check", "desc", allow_external_egress=False)

    gateway = ActivePolicyGateway(
        Settings(_env_file=None, database_url=postgres_url),
        ActiveRoutingSettings(_env_file=None, external_egress_app_ids=""),
        InMemoryTraceStore(),
    )

    assert gateway._app_allows_egress(app_rec.id) is False

    enabled = store.update_app(app_rec, allow_external_egress=True)
    assert gateway._app_allows_egress(enabled.id) is True

    disabled = store.update_app(enabled, status="disabled")
    assert gateway._app_allows_egress(disabled.id) is False

    reactivated_off = store.update_app(disabled, status="active", allow_external_egress=False)
    assert gateway._app_allows_egress(reactivated_off.id) is False
