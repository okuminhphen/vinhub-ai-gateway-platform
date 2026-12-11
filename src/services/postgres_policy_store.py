"""Use the existing F03 domain services inside a PostgreSQL unit of work."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC
from uuid import uuid4

from psycopg import Connection
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from src.db import open_postgres
from src.models.guardrail import (
    GuardrailActivationRecord,
    GuardrailPolicyMeta,
    GuardrailPolicySnapshot,
    GuardrailPolicyVersion,
)
from src.models.policy import (
    ActivationRecord,
    AuditLog,
    Model,
    ModelPrice,
    PolicyMeta,
    PolicySnapshot,
    PolicyVersion,
    Provider,
)
from src.services.policy_store import PolicyStore


class PostgresPolicyStore(PolicyStore):
    """Transaction-local catalog and policy view shared by the F03 services."""

    def __init__(self, conn: Connection[DictRow]):
        super().__init__()
        self.conn = conn

    def audit_history(self, limit: int) -> list[AuditLog]:
        rows = self.conn.execute("""
            SELECT event FROM f03_audit_log ORDER BY created_at DESC, id DESC LIMIT %s
        """, (limit,))
        return [AuditLog.model_validate(row["event"]) for row in rows]

    def latest_regression(self, versions: list[str]) -> dict[str, dict]:
        if not versions:
            return {}
        rows = self.conn.execute("""
            SELECT DISTINCT ON (version) version, run_id, run_status, gate_status,
                valid_until, revoked_at, approved_by
            FROM (
                SELECT runs.payload #>> '{request,policy_version}' AS version, runs.run_id,
                    runs.status AS run_status, evidence.payload #>> '{regression,status}' AS gate_status,
                    (evidence.payload->>'valid_until')::timestamptz AS valid_until,
                    (evidence.payload->>'revoked_at')::timestamptz AS revoked_at,
                    configs.approved_by, runs.created_at
                FROM f05_runs runs
                LEFT JOIN f05_gate_evidence evidence USING (run_id)
                LEFT JOIN f05_configs configs ON configs.kind = 'criteria'
                    AND configs.version = runs.payload #>> '{request,criteria_version}'
                WHERE runs.payload #>> '{request,kind}' = 'regression'
                    AND runs.payload #>> '{request,policy_version}' = ANY(%s)
                UNION ALL
                SELECT records.policy_version AS version, records.run_id, 'completed' AS run_status,
                    records.evidence #>> '{regression,status}' AS gate_status,
                    (records.evidence->>'valid_until')::timestamptz,
                    (records.evidence->>'revoked_at')::timestamptz,
                    configs.approved_by, (records.evidence->>'started_at')::timestamptz
                FROM f05_regression_records records
                LEFT JOIN f05_configs configs ON configs.kind = 'criteria'
                    AND configs.version = records.evidence #>> '{binding,criteria_version}'
                WHERE records.policy_version = ANY(%s) AND records.retain_until > statement_timestamp()
            ) AS runs
            ORDER BY version, created_at DESC, run_id DESC, gate_status NULLS LAST
        """, (versions, versions)).fetchall()
        return {row["version"]: row for row in rows}

    def criteria_approver(self, version: str) -> str | None:
        row = self.conn.execute(
            "SELECT approved_by FROM f05_configs WHERE kind = 'criteria' AND version = %s FOR SHARE",
            (version,),
        ).fetchone()
        return row["approved_by"] if row else None

    def next_id(self, prefix: str) -> str:
        return f"{prefix}_{uuid4().hex}"


@contextmanager
def policy_transaction(url: str, *, write: bool = False) -> Iterator[PostgresPolicyStore]:
    with open_postgres(url) as conn:
        if write:
            # Serialize catalog and activation changes, including the legacy seed.
            conn.execute("SELECT pg_advisory_xact_lock(135, 2)")
        else:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        store = _load(conn)
        if not write:
            yield store
            return
        original_providers = store.providers.copy()
        original_models = store.models.copy()
        original_policies = {key: meta.name for key, meta in store.policies.items()}
        original_versions = {key: version.published_at for key, version in store.versions.items()}
        activation_count = len(store.activations)
        original_guardrail_policies = {key: meta.name for key, meta in store.guardrail_policies.items()}
        original_guardrail_versions = {key: version.published_at for key, version in store.guardrail_versions.items()}
        guardrail_activation_count = len(store.guardrail_activations)
        yield store
        _write_catalog(conn, store, original_providers, original_models)
        for ref, (provider_id, ciphertext) in store.new_provider_credentials.items():
            conn.execute("INSERT INTO provider_credentials (ref, provider_id, ciphertext) VALUES (%s, %s, %s)",
                         (ref, provider_id, ciphertext))
        _write_policies(conn, store, original_policies, original_versions)
        _write_guardrail_policies(conn, store, original_guardrail_policies, original_guardrail_versions)
        _write_history(conn, store, activation_count, guardrail_activation_count)


def _load(conn: Connection[DictRow]) -> PostgresPolicyStore:
    store = PostgresPolicyStore(conn)
    for row in conn.execute("SELECT * FROM providers ORDER BY created_at, id"):
        store.providers[row["id"]] = Provider.model_validate(row)
    for row in conn.execute("SELECT * FROM models ORDER BY created_at, id"):
        store.models[row["id"]] = Model.model_validate({**row, "prices": []})
    for row in conn.execute("SELECT * FROM model_prices ORDER BY effective_from, id"):
        store.models[row["model_id"]].prices.append(ModelPrice.model_validate(row))
    metas = {row["id"]: PolicyMeta.model_validate(row) for row in conn.execute("SELECT * FROM routing_policies")}
    seq = 0
    for row in conn.execute("SELECT * FROM routing_policy_versions ORDER BY seq"):
        seq = row["seq"]
        config = row["snapshot_config"]
        if "local_demo" in config:
            continue  # The legacy demo seed is read by its own Gateway mode.
        meta = metas[row["policy_id"]]
        meta.versions.append(row["version"])
        store.policies[meta.id] = meta
        store.versions[row["version"]] = _version_from_row(row)
    store._counters["policy_version"] = seq
    for row in conn.execute("SELECT application_id, version FROM f03_active_policy"):
        store.set_active(row["application_id"], row["version"])
    store.activations = [
        ActivationRecord.model_validate(row) for row in conn.execute("SELECT * FROM f03_activations ORDER BY sequence")
    ]
    g_metas = {
        row["id"]: GuardrailPolicyMeta.model_validate(row)
        for row in conn.execute("SELECT * FROM guardrail_policies ORDER BY created_at, id")
    }
    g_seq = 0
    for row in conn.execute("SELECT * FROM guardrail_policy_versions ORDER BY seq"):
        g_seq = row["seq"]
        meta = g_metas[row["policy_id"]]
        meta.versions.append(row["version"])
        store.guardrail_policies[meta.id] = meta
        store.guardrail_versions[row["version"]] = _guardrail_version_from_row(row)
    store._counters["guardrail_version"] = g_seq
    for row in conn.execute("SELECT application_id, policy_id, version FROM guardrail_active_policy"):
        store.set_guardrail_active(row["application_id"], row["policy_id"], row["version"])
    store.guardrail_activations = [
        GuardrailActivationRecord.model_validate(row)
        for row in conn.execute("SELECT * FROM guardrail_activations ORDER BY sequence")
    ]
    return store


_CATALOG_QUERY = """
    SELECT models.*, to_jsonb(providers) AS provider,
        COALESCE(
            (SELECT jsonb_agg(to_jsonb(mp) ORDER BY mp.effective_from, mp.id)
             FROM model_prices mp WHERE mp.model_id = models.id),
            '[]'::jsonb
        ) AS prices_json
    FROM models

    JOIN providers ON providers.id = models.provider_id
    WHERE NOT %s OR (models.enabled = true AND providers.status = 'active')
    ORDER BY models.created_at, models.id
"""


def read_catalog(conn: Connection[DictRow], *, routable_only: bool = False) -> list[tuple[Provider, Model]]:
    """Đọc model kèm provider và lịch sử giá bằng một câu lệnh.

    `routable_only` chỉ lấy model đang bật của provider đang active, là tập F01 được phép gọi.
    """
    rows = conn.execute(_CATALOG_QUERY, (routable_only,)).fetchall()
    return [
        (Provider.model_validate(row["provider"]), Model.model_validate({**row, "prices": row["prices_json"]}))
        for row in rows
    ]


@contextmanager
def catalog_view(url: str) -> Iterator[PolicyStore]:
    """Một bản chụp chỉ gồm provider, model và giá, cho bước chọn model của mỗi request (F01).

    `policy_transaction` nạp thêm mọi policy, phiên bản và lịch sử kích hoạt bằng hơn mười câu lệnh.
    Bước chọn model không dùng tới các phần đó, nên đọc riêng catalog bằng một câu lệnh rồi trả kết nối ngay.
    """
    with open_postgres(url) as conn:
        catalog = read_catalog(conn)
    store = PolicyStore()
    for provider, model in catalog:
        store.providers[provider.id] = provider
        store.models[model.id] = model
    yield store


def _guardrail_version_from_row(row: DictRow) -> GuardrailPolicyVersion:
    snapshot = GuardrailPolicySnapshot.model_validate(row["snapshot_config"])
    return GuardrailPolicyVersion.model_validate({
        "policy_id": row["policy_id"],
        "version": row["version"],
        "seq": row["seq"],
        "created_by": row["created_by"],
        "created_at": row["created_at"].astimezone(UTC),
        "snapshot": snapshot,
        "published_at": row.get("published_at"),
    })


def read_active_guardrail_snapshots(url: str, application_id: str) -> tuple[GuardrailPolicyVersion, ...]:
    """Read the application’s active guardrail policies in stable policy order."""
    with open_postgres(url) as conn:
        rows = conn.execute("""
            SELECT versions.*
            FROM applications AS apps
            JOIN guardrail_active_policy AS active ON active.application_id = apps.id
            JOIN guardrail_policy_versions AS versions ON versions.version = active.version
            WHERE apps.id = %s AND apps.status = 'active'
            ORDER BY active.policy_id
        """, (application_id,)).fetchall()
    return tuple(_guardrail_version_from_row(row) for row in rows)


def _version_from_row(row: DictRow) -> PolicyVersion:
    snapshot = PolicySnapshot.model_validate({
        **row["snapshot_config"], "rules": row["rules"], "constraints": row["constraints"],
    })
    return PolicyVersion.model_validate({**row, "created_at": row["created_at"].astimezone(UTC), "snapshot": snapshot})


def read_candidate_snapshot(url: str, policy_id: str, version: str) -> PolicyVersion | None:
    """F05 reads an exact saved candidate before building its execution binding."""
    with open_postgres(url) as conn:
        return read_candidate_in_transaction(conn, policy_id, version)


def read_candidate_in_transaction(conn: Connection[DictRow], policy_id: str, version: str) -> PolicyVersion | None:
    row = conn.execute("""
        SELECT * FROM routing_policy_versions
        WHERE policy_id = %s AND version = %s AND NOT (snapshot_config ? 'local_demo')
    """, (policy_id, version)).fetchone()
    return _version_from_row(row) if row else None


def read_active_snapshot(url: str, application_id: str) -> PolicyVersion | None:
    """F01 resolves one snapshot for an authenticated, active application."""
    with open_postgres(url) as conn:
        row = conn.execute("""
            SELECT versions.*, CASE WHEN activation.version = active.version THEN activation.id END AS activation_id
            FROM applications AS apps
            JOIN f03_active_policy AS active ON active.scope_key IN ('app:' || apps.id, 'global')
            JOIN routing_policy_versions AS versions ON versions.version = active.version
            LEFT JOIN LATERAL (
                SELECT id, version FROM f03_activations
                WHERE application_id = active.application_id
                ORDER BY sequence DESC LIMIT 1
            ) AS activation ON versions.snapshot_config #>> '{response_cache,enabled}' = 'true'
            WHERE apps.id = %s AND apps.status = 'active'
            ORDER BY (active.application_id IS NULL)
            LIMIT 1
        """, (application_id,)).fetchone()
    return _version_from_row(row) if row else None


def read_playground_preview(url: str, application_id: str, version: str) -> PolicyVersion | None:
    """Read an exact app-scoped candidate for local Playground requests."""
    with open_postgres(url) as conn:
        row = conn.execute("""
            SELECT versions.*
            FROM routing_policy_versions AS versions
            JOIN applications AS apps ON apps.id = versions.snapshot_config->>'application_id'
            WHERE versions.version = %s AND apps.id = %s AND apps.status = 'active'
                AND NOT (versions.snapshot_config ? 'local_demo')
        """, (version, application_id)).fetchone()
    return _version_from_row(row) if row else None


def _write_catalog(conn, store, original_providers, original_models) -> None:
    for key, provider in store.providers.items():
        if original_providers.get(key) == provider:
            continue
        conn.execute("""
            INSERT INTO providers (id, name, base_url, secret_ref, kind, status, created_at, verified_at, credential_last4)
            VALUES (%(id)s, %(name)s, %(base_url)s, %(secret_ref)s, %(kind)s, %(status)s, %(created_at)s,
                    %(verified_at)s, %(credential_last4)s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, base_url = EXCLUDED.base_url,
                secret_ref = EXCLUDED.secret_ref, status = EXCLUDED.status, verified_at = EXCLUDED.verified_at,
                credential_last4 = EXCLUDED.credential_last4
        """, provider.model_dump())
    for key, model in store.models.items():
        if original_models.get(key) == model:
            continue
        conn.execute("""
            INSERT INTO models
                (id, provider_id, model_name, display_name, description, enabled, context_limit,
                 capabilities, created_at, verified_at, metadata_source, metadata_updated_at)
            VALUES (%(id)s, %(provider_id)s, %(model_name)s, %(display_name)s, %(description)s, %(enabled)s,
                    %(context_limit)s, %(capabilities)s, %(created_at)s, %(verified_at)s,
                    %(metadata_source)s, %(metadata_updated_at)s)
            ON CONFLICT (id) DO UPDATE SET display_name = EXCLUDED.display_name,
                description = EXCLUDED.description, enabled = EXCLUDED.enabled,
                context_limit = EXCLUDED.context_limit, capabilities = EXCLUDED.capabilities,
                verified_at = EXCLUDED.verified_at, metadata_source = EXCLUDED.metadata_source,
                metadata_updated_at = EXCLUDED.metadata_updated_at
        """, {**model.model_dump(), "capabilities": Jsonb(model.capabilities)})
        for price in model.prices:
            if price.id is None:
                conn.execute("""
                    INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
                    VALUES (%s, %s, %s, %s)
                """, (model.id, price.effective_from, price.price_in, price.price_out))


def _write_policies(conn, store, original_policies, original_versions) -> None:
    for key, meta in store.policies.items():
        if original_policies.get(key) == meta.name:
            continue
        conn.execute("""
            INSERT INTO routing_policies (id, name, created_by, created_at)
            VALUES (%(id)s, %(name)s, %(created_by)s, %(created_at)s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
        """, meta.model_dump())
    for key, version in store.versions.items():
        if key in original_versions:
            if version.published_at != original_versions[key]:
                conn.execute("UPDATE routing_policy_versions SET published_at = %s WHERE version = %s",
                             (version.published_at, key))
            continue
        config = version.snapshot.model_dump(mode="json")
        conn.execute("""
            INSERT INTO routing_policy_versions
                (version, policy_id, seq, created_by, created_at, rules, constraints, snapshot_config, published_at)
            VALUES (%(version)s, %(policy_id)s, %(seq)s, %(created_by)s, %(created_at)s,
                    %(rules)s, %(constraints)s, %(config)s, %(published_at)s)
        """, {
            **version.model_dump(), "rules": Jsonb(config.pop("rules")),
            "constraints": Jsonb(config.pop("constraints")), "config": Jsonb(config),
        })


def _write_guardrail_policies(conn, store, original_policies, original_versions) -> None:
    for key, meta in store.guardrail_policies.items():
        if original_policies.get(key) == meta.name:
            continue
        conn.execute("""
            INSERT INTO guardrail_policies (id, application_id, name, created_by, created_at)
            VALUES (%(id)s, %(application_id)s, %(name)s, %(created_by)s, %(created_at)s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
        """, meta.model_dump())
    for key, version in store.guardrail_versions.items():
        if key in original_versions:
            if version.published_at != original_versions[key]:
                conn.execute("UPDATE guardrail_policy_versions SET published_at = %s WHERE version = %s",
                             (version.published_at, key))
            continue
        config = version.snapshot.model_dump(mode="json")
        conn.execute("""
            INSERT INTO guardrail_policy_versions
                (version, policy_id, seq, config_hash, snapshot_config, created_by, created_at, published_at)
            VALUES (%(version)s, %(policy_id)s, %(seq)s, %(config_hash)s, %(config)s, %(created_by)s, %(created_at)s,
                    %(published_at)s)
        """, {
            "version": version.version,
            "policy_id": version.policy_id,
            "seq": version.seq,
            "config_hash": version.snapshot.config_hash,
            "config": Jsonb(config),
            "created_by": version.created_by,
            "created_at": version.created_at,
            "published_at": version.published_at,
        })


def _write_history(conn, store, activation_count, guardrail_activation_count: int = 0) -> None:
    for record in store.activations[activation_count:]:
        scope = "global" if record.application_id is None else f"app:{record.application_id}"
        conn.execute("""
            INSERT INTO f03_active_policy (scope_key, application_id, version) VALUES (%s, %s, %s)
            ON CONFLICT (scope_key) DO UPDATE SET version = EXCLUDED.version
        """, (scope, record.application_id, record.version))
        conn.execute("""
            INSERT INTO f03_activations
                (id, action, policy_id, application_id, version, previous_version, actor_id, evaluation_run_id, created_at, reason)
            VALUES (%(id)s, %(action)s, %(policy_id)s, %(application_id)s, %(version)s,
                    %(previous_version)s, %(actor_id)s, %(evaluation_run_id)s, %(created_at)s, %(reason)s)
        """, record.model_dump())
    for record in store.guardrail_activations[guardrail_activation_count:]:
        if record.action == "detach":
            conn.execute("""
                DELETE FROM guardrail_active_policy WHERE application_id = %s AND policy_id = %s
            """, (record.application_id, record.policy_id))
        else:
            conn.execute("""
                INSERT INTO guardrail_active_policy (application_id, policy_id, version) VALUES (%s, %s, %s)
                ON CONFLICT (application_id, policy_id) DO UPDATE SET version = EXCLUDED.version
            """, (record.application_id, record.policy_id, record.version))
        conn.execute("""
            INSERT INTO guardrail_activations
                (id, action, policy_id, application_id, version, previous_version, actor_id, reason, created_at)
            VALUES (%(id)s, %(action)s, %(policy_id)s, %(application_id)s, %(version)s,
                    %(previous_version)s, %(actor_id)s, %(reason)s, %(created_at)s)
        """, record.model_dump())
    for row in store.audit:
        conn.execute("""
            INSERT INTO f03_audit_log (id, event, actor_id, created_at) VALUES (%s, %s, %s, %s)
        """, (row.id, Jsonb(row.model_dump(mode="json")), row.actor_id, row.created_at))
