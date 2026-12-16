"""Idempotent F03 catalog for the single-application development demo."""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from psycopg.types.json import Jsonb

from src.core.db import open_postgres
from src.gateway.live_demo import GEMINI_BASE_URL, GEMINI_MODEL, GEMINI_PRICE_IN, GEMINI_PRICE_OUT, LiveDemoSettings
from src.models.observability import ModelPrice
from src.models.routing import ModelCandidate, PolicySnapshot
from src.observability.service import VersionedPricing, classifier_model_identifier

PROVIDER_ID = "local_demo_openai"
OPENAI_BASE_URL = "https://api.openai.com/v1"
GEMINI_PROVIDER_ID = "local_demo_gemini"
DIFFICULTIES = ("easy", "medium", "hard")
# Routing and demo controls stay out of the version fingerprint; the hard model enters it explicitly below.
_RUNTIME_ONLY = {
    "enabled", "quota_confirmed", "egress_confirmed", "hard_model", "hard_price_in", "hard_price_out",
    "hard_max_output_tokens",
    "classifier_model", "classifier_timeout_ms", "classifier_price_in", "classifier_price_out",
    "confidence_threshold", "fault_injection", "fault_delay_ms",
}


@dataclass(frozen=True)
class DemoModel:
    id: str
    provider_id: str
    provider_name: str
    base_url: str
    secret_ref: str
    model_name: str
    price_in: Decimal
    price_out: Decimal
    reservation: Decimal


def demo_binding(config: LiveDemoSettings, *, include_gemini: bool = False) -> tuple[str, str, str, dict]:
    values = config.model_dump(mode="json", exclude=_RUNTIME_ONLY)
    if config.hard_model:
        values["hard"] = {
            "model": config.hard_model,
            "price_in": str(config.hard_price_in),
            "price_out": str(config.hard_price_out),
            "max_output_tokens": config.hard_max_output_tokens,
        }
    if include_gemini:
        if config.reserved_cost + config.hard_reserved_cost + config.gemini_reserved_cost > config.max_cost_usd:
            raise ValueError("The demo request cost limit must cover every attempt")
        values["gemini"] = {
            "model": GEMINI_MODEL,
            "price_in": str(GEMINI_PRICE_IN),
            "price_out": str(GEMINI_PRICE_OUT),
            "thinking_level": "MINIMAL",
            "attempt_timeout_ms": config.provider_timeout_ms(True),
        }
    fingerprint = sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:24]
    app_hash = sha256(config.app_id.encode()).hexdigest()[:16]
    model_hash = sha256(config.model.encode()).hexdigest()[:16]
    return f"local_model_{model_hash}", f"local_policy_{app_hash}", f"local_v_{fingerprint}", values


def _readable_id(vendor: str, model_name: str) -> str:
    return f"{vendor}-" + re.sub(r"[^A-Za-z0-9_-]", "-", model_name)


def _models(config: LiveDemoSettings, openai_model_id: str, include_gemini: bool) -> tuple[DemoModel, ...]:
    """Catalog models in route order: default model, optional hard model, optional Gemini.

    The single-model demo keeps its original hashed ID. The multi-model demo
    uses readable IDs so the trace shows which model answered. Seeding and
    loading resolve IDs by (provider, model name), so an earlier seed keeps
    its ID instead of conflicting with UNIQUE(provider_id, model_name).
    """
    multi = bool(config.hard_model)
    models = [DemoModel(
        _readable_id("openai", config.model) if multi else openai_model_id, PROVIDER_ID, "Local OpenAI demo",
        OPENAI_BASE_URL, "OPENAI_API_KEY", config.model, config.price_in, config.price_out, config.reserved_cost,
    )]
    if multi:
        models.append(DemoModel(
            _readable_id("openai", config.hard_model), PROVIDER_ID, "Local OpenAI demo", OPENAI_BASE_URL,
            "OPENAI_API_KEY", config.hard_model, config.hard_price_in, config.hard_price_out,
            config.hard_reserved_cost,
        ))
    if include_gemini:
        gemini_hash = sha256(f"gemini:{GEMINI_MODEL}".encode()).hexdigest()[:16]
        models.append(DemoModel(
            _readable_id("google", GEMINI_MODEL) if multi else f"local_model_{gemini_hash}", GEMINI_PROVIDER_ID,
            "Local Gemini demo", GEMINI_BASE_URL, "GEMINI_API_KEY", GEMINI_MODEL, GEMINI_PRICE_IN,
            GEMINI_PRICE_OUT, config.gemini_reserved_cost,
        ))
    return tuple(models)


def _routes(model_ids: list[str], multi: bool) -> dict[str, tuple[str, ...]]:
    """easy tries the default model first; medium and hard try the hard model first when configured."""
    if not multi:
        return {difficulty: tuple(model_ids) for difficulty in DIFFICULTIES}
    fast, strong, *rest = model_ids
    return {"easy": (fast, strong, *rest), "medium": (strong, fast, *rest), "hard": (strong, fast, *rest)}


def _resolved_id(conn, model: DemoModel) -> str | None:
    row = conn.execute("SELECT id FROM models WHERE provider_id = %s AND model_name = %s",
                       (model.provider_id, model.model_name)).fetchone()
    return row["id"] if row else None


def seed_demo_catalog(url: str, config: LiveDemoSettings, admin_email: str, *, include_gemini: bool = False) -> str:
    model_id, policy_id, version, values = demo_binding(config, include_gemini=include_gemini)
    models = _models(config, model_id, include_gemini)
    resolved: list[str] = []
    with open_postgres(url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(135, 2)")
        admin = conn.execute("SELECT id FROM users WHERE email = %s AND role = 'platform_admin'",
                             (admin_email.strip().lower(),)).fetchone()
        application = conn.execute("SELECT id FROM applications WHERE id = %s AND status = 'active'",
                                   (config.app_id,)).fetchone()
        if not admin or not application:
            raise ValueError("An existing Admin and active demo application are required")
        if conn.execute("SELECT version FROM routing_policy_versions WHERE version = %s", (version,)).fetchone():
            return version
        effective_from = datetime.now(UTC)
        for model in models:
            conn.execute("""
                INSERT INTO providers (id, name, base_url, secret_ref, kind, status)
                VALUES (%s, %s, %s, %s, 'external', 'active')
                ON CONFLICT (id) DO NOTHING
            """, (model.provider_id, model.provider_name, model.base_url, model.secret_ref))
            if _resolved_id(conn, model) is None:
                conn.execute("""
                    INSERT INTO models (id, provider_id, model_name, enabled, context_limit, capabilities)
                    VALUES (%s, %s, %s, true, %s, %s)
                """, (model.id, model.provider_id, model.model_name, config.max_input_tokens, Jsonb({"chat": True})))
            catalog_id = _resolved_id(conn, model)
            resolved.append(catalog_id)
            conn.execute("""
                INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)
            """, (catalog_id, effective_from, model.price_in, model.price_out))
        conn.execute("""
            INSERT INTO routing_policies (id, name, created_by) VALUES (%s, 'Local app demo', %s)
            ON CONFLICT (id) DO NOTHING
        """, (policy_id, admin["id"]))
        seq = conn.execute("SELECT coalesce(max(seq), 0) + 1 AS next FROM routing_policy_versions").fetchone()["next"]
        rules = [{"difficulty": difficulty, "primary_model": route[0], "fallback_models": list(route[1:])}
                 for difficulty, route in _routes(resolved, bool(config.hard_model)).items()]
        conn.execute("""
            INSERT INTO routing_policy_versions
                (version, policy_id, seq, created_by, rules, constraints, snapshot_config)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (version, policy_id, seq, admin["id"], Jsonb(rules),
              Jsonb({"max_cost_per_request_usd": str(config.max_cost_usd),
                     "max_latency_ms": config.request_timeout_ms}),
              Jsonb({"local_demo": values, "price_effective_from": effective_from.isoformat()})))
    return version


def openai_model_names(policy: PolicySnapshot, config: LiveDemoSettings) -> dict[str, str]:
    """Map catalog IDs of the OpenAI provider to the model names they were seeded with, in route order."""
    names = [config.model, *([config.hard_model] if config.hard_model else [])]
    ids = [model.model_id for model in policy.models if model.provider_id == PROVIDER_ID]
    return dict(zip(ids, names, strict=True))


def load_demo_catalog(
    url: str, config: LiveDemoSettings, *, include_gemini: bool = False,
) -> tuple[PolicySnapshot, VersionedPricing]:
    model_id, _, version, values = demo_binding(config, include_gemini=include_gemini)
    models = _models(config, model_id, include_gemini)
    missing_catalog = "Seed the matching local F03 catalog before enabling the demo"
    prices = []
    resolved: list[str] = []
    with open_postgres(url) as conn:
        version_row = conn.execute(
            "SELECT snapshot_config FROM routing_policy_versions WHERE version = %s", (version,),
        ).fetchone()
        if not version_row or version_row["snapshot_config"].get("local_demo") != values:
            raise ValueError(missing_catalog)
        effective_from = datetime.fromisoformat(version_row["snapshot_config"]["price_effective_from"])
        for model in models:
            catalog_id = _resolved_id(conn, model)
            row = conn.execute("""
                SELECT m.enabled, m.model_name, p.id AS provider_id, p.status, p.secret_ref, p.base_url,
                       mp.price_in, mp.price_out
                FROM models m JOIN providers p ON p.id = m.provider_id
                JOIN model_prices mp ON mp.model_id = m.id AND mp.effective_from = %s
                WHERE m.id = %s
            """, (effective_from, catalog_id)).fetchone()
            if (not row or not row["enabled"] or row["model_name"] != model.model_name
                    or row["provider_id"] != model.provider_id or row["status"] != "active"
                    or row["secret_ref"] != model.secret_ref or row["base_url"] != model.base_url
                    or row["price_in"] != model.price_in or row["price_out"] != model.price_out):
                raise ValueError(missing_catalog)
            resolved.append(catalog_id)
            prices.append(ModelPrice(
                model_id=catalog_id, effective_from=effective_from,
                input_usd_per_million=row["price_in"], output_usd_per_million=row["price_out"],
            ))
    if config.classifier_model:
        prices.append(ModelPrice(
            model_id=classifier_model_identifier(config.classifier_model), effective_from=effective_from,
            input_usd_per_million=config.classifier_price_in, output_usd_per_million=config.classifier_price_out,
        ))
    timeout = config.provider_timeout_ms(include_gemini)
    candidates = tuple(ModelCandidate(catalog_id, model.provider_id, True, timeout, float(model.reservation))
                       for catalog_id, model in zip(resolved, models, strict=True))
    policy = PolicySnapshot(
        version=version, app_id=config.app_id, models=candidates,
        routes=_routes(resolved, bool(config.hard_model)), uncertain_difficulty="hard",
        max_latency_ms=config.request_timeout_ms, max_cost_units=float(config.max_cost_usd),
        allow_external_egress=True,
    )
    return policy, VersionedPricing(prices, use_recorded_cost=True)
