"""Pool PostgreSQL của tiến trình API: chọn pool hay kết nối riêng và cách dựng pool."""

import sys
from types import SimpleNamespace

import pytest

from src import db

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


class FakeConnection:
    """Kết nối giả dùng trong khối `with`: ghi lại lúc mở và cách kết thúc giao dịch."""

    def __init__(self, log: list[str]):
        self.log = log

    def __enter__(self):
        self.log.append("open")
        return self

    def __exit__(self, exc_type, *_):
        self.log.append("rollback" if exc_type else "commit")
        return False


@pytest.fixture
def connections(monkeypatch):
    log: list[str] = []
    monkeypatch.setattr(db, "_pools", {})
    monkeypatch.setattr(db, "connect", lambda url, **options: FakeConnection(log))
    return log


def test_shared_connection_serves_every_read_in_the_block_with_one_transaction(connections):
    with db.shared_connection(URL):
        with db.open_postgres(URL) as first:
            pass
        assert connections == ["open"]  # ra khỏi khối con chưa kết thúc giao dịch
        with db.open_postgres(URL) as second:
            pass

    assert first is second
    assert connections == ["open", "commit"]
    # Ra khỏi khối chung thì mỗi lượt lại có kết nối riêng như cũ.
    with db.open_postgres(URL) as later:
        pass
    assert later is not first
    assert connections == ["open", "commit", "open", "commit"]


def test_shared_connection_opens_nothing_until_the_first_read(connections):
    with db.shared_connection(URL):
        pass

    assert connections == []


def test_shared_connection_rolls_back_when_the_block_fails(connections):
    with pytest.raises(RuntimeError), db.shared_connection(URL):
        with db.open_postgres(URL):
            pass
        raise RuntimeError("abort")

    assert connections == ["open", "rollback"]


def test_shared_connection_borrows_from_the_pool_once(fake_pool, monkeypatch):
    borrowed = []
    monkeypatch.setattr(fake_pool, "connection", lambda self: borrowed.append(1) or FakeConnection([]))
    db.open_pool(URL, min_size=1, max_size=1)

    with db.shared_connection(URL):
        for _ in range(3):
            with db.open_postgres(URL):
                pass

    assert borrowed == [1]


def test_shared_connection_only_covers_its_own_url_and_thread(connections):
    from threading import Thread

    seen = []
    with db.shared_connection(URL):
        with db.open_postgres(URL) as shared:
            pass
        with db.open_postgres(URL + "_other") as other:
            pass

        def elsewhere():
            with db.open_postgres(URL) as conn:
                seen.append(conn)

        thread = Thread(target=elsewhere)
        thread.start()
        thread.join()

    assert other is not shared
    assert seen[0] is not shared


def test_nested_shared_connection_joins_the_outer_block(connections):
    with db.shared_connection(URL):
        with db.open_postgres(URL) as outer:
            pass
        with db.shared_connection(URL), db.open_postgres(URL) as inner:
            pass
        assert connections == ["open"]

    assert inner is outer
    assert connections == ["open", "commit"]


def test_shared_connection_is_a_no_op_without_postgres(connections):
    with db.shared_connection("sqlite:///:memory:"):
        pass

    assert connections == []
