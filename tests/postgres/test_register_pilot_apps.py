import pytest

from eval.register_pilot_apps import PILOT_APPS, register
from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.db import migrate, open_postgres


def test_register_preserves_apps_audit_and_no_gateway_keys(postgres_url):
    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    admin = store.add_user("router-admin@example.test", "fixture-only-password", "platform_admin")
    engineer = store.add_user("router-engineer@example.test", "fixture-only-password", "ai_engineer")
    other = store.add_user("router-other@example.test", "fixture-only-password", "platform_admin")
    with pytest.raises(ValueError, match="Admin"):
        register(postgres_url, engineer.id)
    assert register(postgres_url, admin.id) == dict.fromkeys(PILOT_APPS, "đã tạo")
    assert register(postgres_url, admin.id) == dict.fromkeys(PILOT_APPS, "đã có")
    with pytest.raises(ValueError, match="owner"):
        register(postgres_url, other.id)
    events = store.list_audit(10)
    assert {event.target_id for event in events} == PILOT_APPS.keys()
    assert len(events) == 2 and all(event.actor_id == admin.id for event in events)
    for app_id in PILOT_APPS:
        app = store.get_app(app_id)
        assert (app.status, app.owner_id) == ("active", admin.id)
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT count(*) AS n FROM api_keys").fetchone()["n"] == 0
