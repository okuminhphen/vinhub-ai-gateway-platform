"""PostgreSQL connection and startup migrations shared by the G1 stores."""

from collections.abc import Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext
from hashlib import sha256
from pathlib import Path
from threading import local
from typing import Any

from psycopg import Connection, connect
from psycopg.rows import DictRow, dict_row

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
CONNECT_TIMEOUT_SECONDS = 5

# Pool theo URL, chỉ tiến trình API bật lúc khởi động. CLI và test không bật nên vẫn mở kết nối riêng.
_pools: dict[str, Any] = {}
# Khối đồng bộ đang mở, giới hạn trong luồng sở hữu kết nối.
_shared = local()


def is_postgres(url: str) -> bool:
    return url.startswith(("postgresql://", "postgres://"))


def open_postgres(url: str) -> AbstractContextManager[Connection[DictRow]]:
    """Trả về kết nối dùng trong khối `with`: commit khi xong, rollback khi lỗi.

    Có pool cho URL này thì mượn kết nối và trả lại pool khi ra khỏi khối. Không có thì mở
    kết nối riêng và đóng khi ra khỏi khối. Chỉ dùng thiết lập ở mức giao dịch (`SET LOCAL`,
    `pg_advisory_xact_lock`) vì kết nối mượn từ pool còn được dùng lại.

    Bên trong `shared_connection(url)` thì trả về kết nối chung của khối đó, và việc commit hay
    rollback do khối đó quyết định.
    """
    scope = getattr(_shared, "scope", None)
    if scope is not None and scope["url"] == url:
        if scope["conn"] is None:
            scope["conn"] = scope["stack"].enter_context(_open(url))
        return nullcontext(scope["conn"])
    return _open(url)


def _open(url: str) -> AbstractContextManager[Connection[DictRow]]:
    pool = _pools.get(url)
    if pool is not None:
        return pool.connection()
    return connect(url, row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_SECONDS)


@contextmanager
def shared_connection(url: str) -> Iterator[None]:
    """Cho mọi `open_postgres(url)` trong khối này dùng chung một kết nối và một giao dịch.

    Dùng cho chuỗi lượt đọc liền nhau của một request, để mượn kết nối một lần thay vì mỗi lượt đọc
    một lần. Kết nối chỉ được mượn ở lượt đọc đầu tiên, commit khi khối kết thúc và rollback khi
    khối lỗi. Vì vậy:

    - Chỉ bọc các lượt đọc. Lượt ghi nằm trong khối chưa được commit cho tới khi khối kết thúc.
    - Một câu lệnh lỗi làm cả giao dịch hỏng, các lượt đọc sau đó trong khối cũng lỗi.
    - Chỉ mở khối trong hàm đồng bộ chạy trên một luồng. Khối lồng nhau dùng chung khối ngoài.
    """
    outer = getattr(_shared, "scope", None)
    if not is_postgres(url) or (outer is not None and outer["url"] == url):
        yield
        return
    with ExitStack() as stack:
        _shared.scope = {"url": url, "stack": stack, "conn": None}
        try:
            yield
        finally:
            _shared.scope = outer


def open_pool(url: str, *, min_size: int, max_size: int, timeout: float = 5.0) -> None:
    """Bật pool có trần cho `open_postgres(url)`.

    `max_size` là số kết nối tối đa tiến trình này giữ tới PostgreSQL. Khi chạy nhiều bản backend,
    tổng `max_size` của các bản phải nhỏ hơn `max_connections` của PostgreSQL. Lượt mượn chờ quá
    `timeout` giây nhận `PoolTimeout`, là một `OperationalError` nên API trả 503 như khi mất DB.
    """
    from psycopg_pool import ConnectionPool

    if url in _pools:
        return
    pool = ConnectionPool(
        url,
        kwargs={"row_factory": dict_row, "connect_timeout": CONNECT_TIMEOUT_SECONDS},
        min_size=min(min_size, max_size),
        max_size=max_size,
        timeout=timeout,
        # Kiểm tra kết nối lúc mượn để thay kết nối đã chết sau khi PostgreSQL khởi động lại.
        check=ConnectionPool.check_connection,
        open=False,
        name="p135-api",
    )
    pool.open()
    _pools[url] = pool


def close_pool(url: str) -> None:
    pool = _pools.pop(url, None)
    if pool is not None:
        pool.close()


def migrate(url: str) -> None:
    files = sorted(MIGRATIONS.glob("*.sql"))
    if not files:
        raise RuntimeError("Missing G1 database migrations")

    with open_postgres(url) as conn:
        # If several API processes start together, only one applies DDL.
        conn.execute("SELECT pg_advisory_xact_lock(135, 1)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        applied = {
            row["name"]: row["checksum"]
            for row in conn.execute("SELECT name, checksum FROM schema_migrations")
        }
        for file in files:
            script = file.read_text(encoding="utf-8")
            checksum = sha256(script.encode("utf-8")).hexdigest()
            if file.name in applied:
                if applied.pop(file.name) != checksum:
                    raise RuntimeError(f"G1 migration was modified: {file.name}")
                continue
            conn.execute(script)
            conn.execute("INSERT INTO schema_migrations (name, checksum) VALUES (%s, %s)", (file.name, checksum))
        if applied:
            raise RuntimeError("PostgreSQL has G1 migrations newer than this backend")
