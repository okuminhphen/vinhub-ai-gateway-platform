"""Pool thật trên PostgreSQL: giữ trần kết nối, dùng lại kết nối và trả 503 khi hết chỗ."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from psycopg import OperationalError

from src.core import db
from src.core.db import close_pool, open_pool, open_postgres

pytest.importorskip("psycopg_pool")


@pytest.fixture
def pooled_url(postgres_url):
    try:
        yield postgres_url
    finally:
        close_pool(postgres_url)  # đóng trước khi fixture xoá schema


def _backend_pid(url: str) -> int:
    with open_postgres(url) as conn:
        return conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]


def test_pool_serves_many_threads_with_at_most_max_size_connections(pooled_url):
    open_pool(pooled_url, min_size=1, max_size=2)

    with ThreadPoolExecutor(max_workers=8) as threads:
        pids = set(threads.map(_backend_pid, [pooled_url] * 40))

    assert 1 <= len(pids) <= 2


def test_pooled_connection_commits_on_exit_and_rolls_back_on_error(pooled_url):
    open_pool(pooled_url, min_size=1, max_size=1)
    with open_postgres(pooled_url) as conn:
        conn.execute("CREATE TABLE pool_probe (value int)")
        conn.execute("INSERT INTO pool_probe VALUES (1)")

    with pytest.raises(RuntimeError), open_postgres(pooled_url) as conn:
        conn.execute("INSERT INTO pool_probe VALUES (2)")
        raise RuntimeError("abort")

    # Cùng một kết nối được dùng lại: lượt lỗi phải rollback sạch, lượt đầu đã commit.
    with open_postgres(pooled_url) as conn:
        assert [row["value"] for row in conn.execute("SELECT value FROM pool_probe")] == [1]


def test_borrow_times_out_with_operational_error_when_the_pool_is_exhausted(pooled_url):
    open_pool(pooled_url, min_size=1, max_size=1, timeout=0.3)

    with open_postgres(pooled_url), pytest.raises(OperationalError), open_postgres(pooled_url):
        pytest.fail("the second borrow must not get a connection")

    # Kết nối đã trả về pool vẫn dùng được.
    assert _backend_pid(pooled_url) > 0


def test_concurrent_borrowers_wait_for_a_free_connection(pooled_url):
    open_pool(pooled_url, min_size=1, max_size=2, timeout=5)
    start = Barrier(6)

    def work(_):
        start.wait()
        with open_postgres(pooled_url) as conn:
            conn.execute("SELECT pg_sleep(0.05)")
        return True

    with ThreadPoolExecutor(max_workers=6) as threads:
        assert all(threads.map(work, range(6)))


def test_close_pool_returns_to_private_connections(pooled_url):
    open_pool(pooled_url, min_size=1, max_size=1)
    pooled = _backend_pid(pooled_url)
    assert _backend_pid(pooled_url) == pooled

    close_pool(pooled_url)

    assert pooled_url not in db._pools
    assert _backend_pid(pooled_url) != _backend_pid(pooled_url)
