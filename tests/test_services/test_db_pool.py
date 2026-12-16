"""Pool PostgreSQL của tiến trình API: chọn pool hay kết nối riêng và cách dựng pool."""

import sys
from types import SimpleNamespace

import pytest

from src.core import db

URL = "postgresql://p135:fixture@127.0.0.1:15432/p135"


class FakePool:
    created: list["FakePool"] = []

    def __init__(self, conninfo, **options):
        self.conninfo = conninfo
        self.options = options
        self.opened = False
        self.closed = False
        FakePool.created.append(self)

    @staticmethod
    def check_connection(conn):  # cùng tên với hàm kiểm tra của psycopg_pool
        return None

    def open(self):
        self.opened = True

    def close(self):
        self.closed = True

    def connection(self):
        return ("pooled", self.conninfo)


@pytest.fixture
def fake_pool(monkeypatch):
    FakePool.created = []
    monkeypatch.setitem(sys.modules, "psycopg_pool", SimpleNamespace(ConnectionPool=FakePool))
    monkeypatch.setattr(db, "_pools", {})
    return FakePool


def test_open_postgres_opens_a_private_connection_without_a_pool(monkeypatch):
    calls = []
    monkeypatch.setattr(db, "_pools", {})
    monkeypatch.setattr(db, "connect", lambda url, **options: calls.append((url, options)) or "direct")

    assert db.open_postgres(URL) == "direct"
    assert calls == [(URL, {"row_factory": db.dict_row, "connect_timeout": db.CONNECT_TIMEOUT_SECONDS})]


def test_open_postgres_borrows_from_the_pool_of_the_same_url(fake_pool, monkeypatch):
    monkeypatch.setattr(db, "connect", lambda url, **options: "direct")
    db.open_pool(URL, min_size=1, max_size=4)

    assert db.open_postgres(URL) == ("pooled", URL)
    # URL khác, ví dụ schema riêng của test, không dùng nhờ pool này.
    assert db.open_postgres(URL + "_other") == "direct"


def test_open_pool_caps_connections_and_keeps_the_row_factory(fake_pool):
    db.open_pool(URL, min_size=8, max_size=3, timeout=2.5)

    (pool,) = fake_pool.created
    assert pool.opened
    assert pool.options["max_size"] == 3
    assert pool.options["min_size"] == 3  # không vượt trần
    assert pool.options["timeout"] == 2.5
    assert pool.options["open"] is False
    assert pool.options["check"] is fake_pool.check_connection
    assert pool.options["kwargs"] == {"row_factory": db.dict_row, "connect_timeout": db.CONNECT_TIMEOUT_SECONDS}


def test_open_pool_is_idempotent_and_close_pool_restores_private_connections(fake_pool, monkeypatch):
    monkeypatch.setattr(db, "connect", lambda url, **options: "direct")
    db.open_pool(URL, min_size=1, max_size=2)
    db.open_pool(URL, min_size=1, max_size=9)

    (pool,) = fake_pool.created
    db.close_pool(URL)
    db.close_pool(URL)  # đóng lần hai không lỗi

    assert pool.closed
    assert db.open_postgres(URL) == "direct"
