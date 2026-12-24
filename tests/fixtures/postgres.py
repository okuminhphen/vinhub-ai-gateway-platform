"""Isolated PostgreSQL schemas for the G1 integration suite."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from src.config import get_settings
from src.db import migrate, open_postgres
from src.models.policy import Actor
from src.services.postgres_applications import PostgresApplicationStore
from tests.fixtures.g1_integration_preview import build_demo_policy


@contextmanager
def isolated_schema() -> Iterator[str]:
    """DSN of a throwaway schema in the test database. The schema is dropped on exit."""
    url = os.environ["P135_TEST_POSTGRES_URL"]
    schema_name = f"g1_test_{uuid4().hex}"
    schema = sql.Identifier(schema_name)
    with open_postgres(url) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    parts = urlsplit(url)
    options = dict(parse_qsl(parts.query))
    options["options"] = f"-csearch_path={schema_name}"
    scoped_url = urlunsplit(parts._replace(query=urlencode(options)))
    # Startup consumes the DSN without dependency overrides. libpq's options
    # select a separate schema on every connection, including in child processes.
    try:
        yield scoped_url
    finally:
        with open_postgres(url) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


@pytest.fixture
def postgres_url():
    if not os.getenv("P135_TEST_POSTGRES_URL"):
        pytest.skip("Set P135_TEST_POSTGRES_URL to a dedicated PostgreSQL test database")
    with isolated_schema() as url:
        yield url


@pytest.fixture
def postgres_settings(monkeypatch, postgres_url):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", postgres_url)
    get_settings.cache_clear()
    try:
        yield get_settings()
    finally:
        get_settings.cache_clear()


@pytest.fixture
def postgres_catalog(postgres_url):
    """Populate synthetic F03 references using the same catalog and snapshots as the local demo."""
    migrate(postgres_url)
    store = PostgresApplicationStore(postgres_url)
    admin = store.add_user("admin@example.test", "synthetic-test-pass", "platform_admin")
    services, _ = build_demo_policy(Actor(id=admin.id, role=admin.role))
    with open_postgres(postgres_url) as conn, conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO providers (id, name, base_url, secret_ref, kind, status, created_at)
            VALUES (%(id)s, %(name)s, %(base_url)s, %(secret_ref)s, %(kind)s, %(status)s, %(created_at)s)
        """, [provider.model_dump() for provider in services.store.providers.values()])
        cursor.executemany("""
            INSERT INTO models (id, provider_id, model_name, enabled, context_limit, capabilities, created_at)
            VALUES (%(id)s, %(provider_id)s, %(model_name)s, %(enabled)s, %(context_limit)s,
                    %(capabilities)s, %(created_at)s)
        """, [model.model_dump() | {"capabilities": Jsonb(model.capabilities)} for model in services.store.models.values()])
        cursor.executemany("""
            INSERT INTO routing_policies (id, name, created_by, created_at)
            VALUES (%(id)s, %(name)s, %(created_by)s, %(created_at)s)
        """, [meta.model_dump() for meta in services.store.policies.values()])
        versions = []
        for version in services.store.versions.values():
            snapshot = version.snapshot.model_dump(mode="json")
            versions.append(version.model_dump() | {
                "rules": Jsonb(snapshot.pop("rules")),
                "constraints": Jsonb(snapshot.pop("constraints")),
                "snapshot": Jsonb(snapshot),
            })
        cursor.executemany("""
            INSERT INTO routing_policy_versions (version, policy_id, seq, created_by, created_at,
                                                 rules, constraints, snapshot_config)
            VALUES (%(version)s, %(policy_id)s, %(seq)s, %(created_by)s, %(created_at)s,
                    %(rules)s, %(constraints)s, %(snapshot)s)
        """, versions)
    return services
