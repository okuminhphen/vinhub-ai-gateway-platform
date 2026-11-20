"""Idempotent F03 catalog for the single-application development demo."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from psycopg.types.json import Jsonb

from src.db import open_postgres
from src.models.observability import ModelPrice
from src.models.routing import ModelCandidate, PolicySnapshot
from src.services.live_demo import GEMINI_BASE_URL, GEMINI_MODEL, GEMINI_PRICE_IN, GEMINI_PRICE_OUT, LiveDemoSettings
from src.services.observability import VersionedPricing

PROVIDER_ID = "local_demo_openai"
OPENAI_BASE_URL = "https://api.openai.com/v1"
GEMINI_PROVIDER_ID = "local_demo_gemini"
DIFFICULTIES = ("easy", "medium", "hard")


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
    values = config.model_dump(mode="json", exclude={"enabled", "quota_confirmed", "egress_confirmed"})
    if include_gemini:
        if config.reserved_cost + config.gemini_reserved_cost > config.max_cost_usd:
            raise ValueError("The demo request cost limit must cover both attempts")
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


def _models(config: LiveDemoSettings, openai_model_id: str, include_gemini: bool) -> tuple[DemoModel, ...]:
    openai = DemoModel(
        openai_model_id, PROVIDER_ID, "Local OpenAI demo", OPENAI_BASE_URL, "OPENAI_API_KEY",
        config.model, config.price_in, config.price_out, config.reserved_cost,
    )
    if not include_gemini:
        return (openai,)
    gemini_hash = sha256(f"gemini:{GEMINI_MODEL}".encode()).hexdigest()[:16]
    gemini = DemoModel(
        f"local_model_{gemini_hash}", GEMINI_PROVIDER_ID, "Local Gemini demo", GEMINI_BASE_URL, "GEMINI_API_KEY",
        GEMINI_MODEL, GEMINI_PRICE_IN, GEMINI_PRICE_OUT, config.gemini_reserved_cost,
    )
    return openai, gemini


def seed_demo_catalog(url: str, config: LiveDemoSettings, admin_email: str, *, include_gemini: bool = False) -> str:
    model_id, policy_id, version, values = demo_binding(config, include_gemini=include_gemini)
    models = _models(config, model_id, include_gemini)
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
            conn.execute("""
                INSERT INTO models (id, provider_id, model_name, enabled, context_limit, capabilities)
                VALUES (%s, %s, %s, true, %s, %s) ON CONFLICT (id) DO NOTHING
            """, (model.id, model.provider_id, model.model_name, config.max_input_tokens, Jsonb({"chat": True})))
            conn.execute("""
                INSERT INTO model_prices (model_id, effective_from, price_in, price_out) VALUES (%s, %s, %s, %s)
            """, (model.id, effective_from, model.price_in, model.price_out))
        conn.execute("""
            INSERT INTO routing_policies (id, name, created_by) VALUES (%s, 'Local app demo', %s)
            ON CONFLICT (id) DO NOTHING
        """, (policy_id, admin["id"]))
        seq = conn.execute("SELECT coalesce(max(seq), 0) + 1 AS next FROM routing_policy_versions").fetchone()["next"]
        fallback_ids = [model.id for model in models[1:]]
        rules = [{"difficulty": difficulty, "primary_model": model_id, "fallback_models": fallback_ids}
                 for difficulty in DIFFICULTIES]
        conn.execute("""
            INSERT INTO routing_policy_versions
                (version, policy_id, seq, created_by, rules, constraints, snapshot_config)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (version, policy_id, seq, admin["id"], Jsonb(rules),
              Jsonb({"max_cost_per_request_usd": str(config.max_cost_usd),
                     "max_latency_ms": config.request_timeout_ms}),
              Jsonb({"local_demo": values, "price_effective_from": effective_from.isoformat()})))
    return version


def load_demo_catalog(
    url: str, config: LiveDemoSettings, *, include_gemini: bool = False,
) -> tuple[PolicySnapshot, VersionedPricing]:
    model_id, _, version, values = demo_binding(config, include_gemini=include_gemini)
    models = _models(config, model_id, include_gemini)
    missing_catalog = "Seed the matching local F03 catalog before enabling the demo"
    prices = []
    with open_postgres(url) as conn:
        version_row = conn.execute(
            "SELECT snapshot_config FROM routing_policy_versions WHERE version = %s", (version,),
        ).fetchone()
        if not version_row or version_row["snapshot_config"].get("local_demo") != values:
            raise ValueError(missing_catalog)
        effective_from = datetime.fromisoformat(version_row["snapshot_config"]["price_effective_from"])
        for model in models:
            row = conn.execute("""
                SELECT m.enabled, m.model_name, p.id AS provider_id, p.status, p.secret_ref, p.base_url,
                       mp.price_in, mp.price_out
                FROM models m JOIN providers p ON p.id = m.provider_id
                JOIN model_prices mp ON mp.model_id = m.id AND mp.effective_from = %s
                WHERE m.id = %s
            """, (effective_from, model.id)).fetchone()
            if (not row or not row["enabled"] or row["model_name"] != model.model_name
                    or row["provider_id"] != model.provider_id or row["status"] != "active"
                    or row["secret_ref"] != model.secret_ref or row["base_url"] != model.base_url
                    or row["price_in"] != model.price_in or row["price_out"] != model.price_out):
                raise ValueError(missing_catalog)
            prices.append(ModelPrice(
                model_id=model.id, effective_from=effective_from,
                input_usd_per_million=row["price_in"], output_usd_per_million=row["price_out"],
            ))
    timeout = config.provider_timeout_ms(include_gemini)
    candidates = tuple(ModelCandidate(model.id, model.provider_id, True, timeout, float(model.reservation))
                       for model in models)
    route = tuple(model.id for model in models)
    policy = PolicySnapshot(
        version=version, app_id=config.app_id, models=candidates,
        routes={difficulty: route for difficulty in DIFFICULTIES}, uncertain_difficulty="hard",
        max_latency_ms=config.request_timeout_ms, max_cost_units=float(config.max_cost_usd),
        allow_external_egress=True,
    )
    return policy, VersionedPricing(prices, use_recorded_cost=True)
