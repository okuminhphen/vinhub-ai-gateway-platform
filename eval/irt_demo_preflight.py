"""Read-only checks shared by the IRT paid demo and its local Gateway launcher."""

from hashlib import sha256
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
import psycopg
from psycopg.rows import dict_row

from src.db import MIGRATIONS, is_postgres
from src.models.policy import PolicyVersion
from src.services.smart_routing.irt_router import ROUTER_PROVIDER_IDS

REQUIRED_MIGRATIONS = ("027_irt_router_v3.sql", "028_drop_pre_irt_catalog.sql")
LOCAL_ROUTER_URL = "http://127.0.0.1:8090"
DEMO_GATEWAY_URL = "http://127.0.0.1:8010"


class DemoError(ValueError):
    pass


def local_database_url(values: dict, database: str) -> str:
    if not database:
        raise DemoError("Chọn tên DB IRT bằng --database.")
    user, password = values.get("POSTGRES_USER") or "p135", values.get("POSTGRES_PASSWORD")
    if not password:
        raise DemoError("File .env gốc thiếu POSTGRES_PASSWORD.")
    try:
        port = int(values.get("POSTGRES_PORT") or 5432)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise DemoError("POSTGRES_PORT phải là số cổng hợp lệ.") from None
    credentials = f"{quote(user, safe='')}:{quote(password, safe='')}"
    return f"postgresql://{credentials}@127.0.0.1:{port}/{quote(database, safe='')}?hostaddr=127.0.0.1"


def readonly_url(dsn: str) -> str:
    if not is_postgres(dsn):
        raise DemoError("Demo cần PostgreSQL của Gateway.")
    parts = urlsplit(dsn)
    params = parse_qsl(parts.query, keep_blank_values=True)
    options = " ".join(value for name, value in params if name == "options")
    params = [(name, value) for name, value in params if name not in {"options", "connect_timeout"}]
    params.extend([
        ("options", f"{options} -cdefault_transaction_read_only=on".strip()),
        ("connect_timeout", "5"),
    ])
    return urlunsplit(parts._replace(query=urlencode(params, quote_via=quote)))


def read_demo_database(conn, *, for_startup: bool = False) -> dict[str, tuple[str, str]]:
    """Return model ID to (provider ID, API name) for enabled IRT chat models."""
    exists = conn.execute("SELECT to_regclass('schema_migrations') IS NOT NULL AS present").fetchone()["present"]
    applied = {}
    if exists:
        applied = {row["name"]: row["checksum"] for row in conn.execute("SELECT name, checksum FROM schema_migrations")}
    missing_irt = [name for name in REQUIRED_MIGRATIONS if name not in applied]
    if missing_irt:
        raise DemoError("DB thiếu migration IRT: " + ", ".join(missing_irt) + ". Chọn một DB IRT đã có sẵn.")
    if for_startup:
        code = {path.name: sha256(path.read_text(encoding="utf-8").encode()).hexdigest()
                for path in MIGRATIONS.glob("*.sql")}
        if newer := sorted(applied.keys() - code.keys()):
            raise DemoError("DB có migration ngoài phiên bản backend này: " + ", ".join(newer))
        if pending := sorted(code.keys() - applied.keys()):
            raise DemoError("DB còn migration chưa áp dụng. Dừng để Gateway không tự thay đổi schema: " + ", ".join(pending))
        if any(applied[name] != checksum for name, checksum in code.items()):
            raise DemoError("Checksum migration của DB khác với worktree. Hãy chọn DB khớp bản backend.")

    rows = conn.execute("""
        SELECT m.id, m.provider_id, m.model_name FROM models m JOIN providers p ON p.id = m.provider_id
        WHERE m.enabled AND p.status = 'active' AND m.provider_id = ANY(%s) AND starts_with(m.id, 'irt_')
          AND coalesce(m.capabilities->>'chat', 'true') <> 'false'
    """, (list(ROUTER_PROVIDER_IDS),)).fetchall()
    if not rows:
        raise DemoError("DB không có model chat irt_* đang bật của provider IRT active.")
    return {row["id"]: (row["provider_id"], row["model_name"]) for row in rows}


def read_irt_catalog(dsn: str, *, for_startup: bool = False) -> dict[str, tuple[str, str]]:
    try:
        with psycopg.connect(readonly_url(dsn), row_factory=dict_row) as conn:
            return read_demo_database(conn, for_startup=for_startup)
    except psycopg.Error as error:
        raise DemoError(f"Không đọc được DB của Gateway ({type(error).__name__}).") from None


def policy_model_ids(policy: PolicyVersion | None, catalog: dict[str, tuple[str, str]]) -> set[str]:
    # A persisted snapshot has a shared objective. The running Gateway chooses the router implementation.
    if policy is None or (objective := policy.snapshot.smart_routing) is None:
        return set()
    return {
        model_id for model_id, (provider_id, _) in catalog.items()
        if (not objective.allowed_model_ids or model_id in objective.allowed_model_ids)
        and (not objective.allowed_provider_ids or provider_id in objective.allowed_provider_ids)
    }


def get_ok(client: httpx.Client, url: str, label: str, **kwargs) -> httpx.Response:
    try:
        response = client.get(url, **kwargs)
    except httpx.HTTPError as error:
        raise DemoError(f"Không gọi được {label} ({type(error).__name__}).") from None
    if response.status_code != 200:
        raise DemoError(f"{label} trả HTTP {response.status_code}.")
    return response


def router_model_names(client: httpx.Client, router_url: str) -> set[str]:
    health = get_ok(client, f"{router_url}/health", "Router IRT /health")
    try:
        payload = health.json()
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            raise ValueError
        order = payload.get("order_cheap_to_expensive")
        disabled = payload.get("disabled_models") or []
        if not isinstance(order, list) or not isinstance(disabled, list):
            raise ValueError
        available = {name for name in order if isinstance(name, str)}.difference(
            name for name in disabled if isinstance(name, str)
        )
    except ValueError:
        raise DemoError("Router IRT /health không báo sẵn sàng hoặc thiếu danh sách model.") from None

    response = get_ok(client, f"{router_url}/models", "Router IRT /models")
    try:
        body = response.json()
        models = body.get("models") if isinstance(body, dict) else None
        if not isinstance(models, list):
            raise ValueError
    except ValueError:
        raise DemoError("Router IRT /models trả catalog không hợp lệ.") from None
    return {
        entry["api_model"] for entry in models
        if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"] in available
        and entry.get("enabled") is not False and isinstance(entry.get("api_model"), str) and entry["api_model"]
    }
