"""PostgreSQL connection and startup migrations shared by the G1 stores."""

from hashlib import sha256
from pathlib import Path

from psycopg import Connection, connect
from psycopg.rows import DictRow, dict_row

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def is_postgres(url: str) -> bool:
    return url.startswith(("postgresql://", "postgres://"))


def open_postgres(url: str) -> Connection[DictRow]:
    return connect(url, row_factory=dict_row, connect_timeout=5)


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
