"""GET /ready và việc bật pool PostgreSQL trong lifespan."""

from contextlib import asynccontextmanager, contextmanager

import pytest
from fastapi import FastAPI
from psycopg import OperationalError

from src import main
from src.core.config import Settings

POSTGRES_URL = "postgresql://p135:fixture@127.0.0.1:15432/p135"


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


@pytest.fixture
def statements(monkeypatch):
    """Thay kết nối PostgreSQL bằng bản ghi nhận câu lệnh."""
    executed: list[str] = []

    @contextmanager
    def fake_connection(url):
        assert url == POSTGRES_URL
        yield type("Conn", (), {"execute": lambda self, statement: executed.append(statement)})()

    monkeypatch.setattr(main, "open_postgres", fake_connection)
    return executed


async def test_ready_checks_postgres_with_one_statement(client, monkeypatch, statements):
    monkeypatch.setattr(main, "get_settings", lambda: _settings(database_url=POSTGRES_URL))

    response = await client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}
    assert statements == ["SELECT 1"]


async def test_ready_returns_503_when_postgres_is_down(client, monkeypatch):
    def refuse(url):
        raise OperationalError("connection refused: host=db-internal password=secret")

    monkeypatch.setattr(main, "get_settings", lambda: _settings(database_url=POSTGRES_URL))
    monkeypatch.setattr(main, "open_postgres", refuse)

    response = await client.get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"
    # Không lộ thông tin kết nối trong phản hồi.
    assert "secret" not in response.text and "db-internal" not in response.text


async def test_ready_without_postgres_does_not_open_a_connection(client, monkeypatch):
    def forbidden(url):
        raise AssertionError("SQLite mode must not open PostgreSQL")

    monkeypatch.setattr(main, "get_settings", lambda: _settings(database_url="sqlite:///./data/app.db"))
    monkeypatch.setattr(main, "open_postgres", forbidden)

    response = await client.get("/ready")

    assert response.status_code == 200


async def test_health_stays_a_liveness_check_when_postgres_is_down(client, monkeypatch):
    def refuse(url):
        raise OperationalError("down")

    monkeypatch.setattr(main, "open_postgres", refuse)

    assert (await client.get("/health")).status_code == 200


@pytest.fixture
def pool_calls(monkeypatch):
    calls: list[tuple] = []

    @asynccontextmanager
    async def services(app):
        calls.append(("services", None))
        yield

    monkeypatch.setattr(main, "_services", services)
    monkeypatch.setattr(main, "open_pool", lambda url, **options: calls.append(("open", url, options)))
    monkeypatch.setattr(main, "close_pool", lambda url: calls.append(("close", url)))
    return calls


async def test_lifespan_opens_the_pool_before_services_and_closes_it_after(monkeypatch, pool_calls):
    monkeypatch.setattr(main, "get_settings", lambda: _settings(
        database_url=POSTGRES_URL, database_pool_max_size=6, database_pool_min_size=2,
        database_pool_timeout_seconds=3,
    ))

    async with main.lifespan(FastAPI()):
        assert pool_calls == [
            ("open", POSTGRES_URL, {"min_size": 2, "max_size": 6, "timeout": 3.0}),
            ("services", None),
        ]

    assert pool_calls[-1] == ("close", POSTGRES_URL)


async def test_lifespan_closes_the_pool_when_the_app_fails(monkeypatch, pool_calls):
    monkeypatch.setattr(main, "get_settings", lambda: _settings(database_url=POSTGRES_URL, database_pool_max_size=2))

    with pytest.raises(RuntimeError, match="boom"):
        async with main.lifespan(FastAPI()):
            raise RuntimeError("boom")

    assert pool_calls[-1] == ("close", POSTGRES_URL)


@pytest.mark.parametrize("overrides", [
    {"database_url": POSTGRES_URL},  # mặc định DATABASE_POOL_MAX_SIZE=0
    {"database_url": "sqlite:///./data/app.db", "database_pool_max_size": 5},
])
async def test_lifespan_leaves_the_pool_off_by_default_and_without_postgres(monkeypatch, pool_calls, overrides):
    monkeypatch.setattr(main, "get_settings", lambda: _settings(**overrides))

    async with main.lifespan(FastAPI()):
        pass

    assert pool_calls == [("services", None)]
