"""Gói cấu hình mà Gateway Go nhận từ FastAPI (specs/013-go-gateway, FR-013-04, 05)."""

import os
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from src.config import get_settings
from src.db import migrate, open_postgres
from src.main import app
from src.services.internal_auth import AI_SERVICE, HEADER, ROUTER, TokenSigner, new_key_pair
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_store import read_active_guardrail_snapshots
from src.services.safety_rules import gateway_rules_fingerprint
from tests.contract.conftest import ADMIN, REASON, Harness, model_id

SIGNING, PUBLIC = new_key_pair("gateway")
# Chỉ hai hãng có key: ba hãng còn lại phải hiện là không gọi được.
KEYS = {"OPENAI_API_KEY": "synthetic-openai-value", "GEMINI_API_KEY": "synthetic-gemini-value",
        "ANTHROPIC_API_KEY": "", "DEEPSEEK_API_KEY": "", "DASHSCOPE_API_KEY": "", "GROQ_API_KEY": "synthetic-groq-value"}
SERVER = {"F01_MAX_INPUT_TOKENS": "20000", "F01_MAX_OUTPUT_TOKENS": "1024", "F01_DEFAULT_OUTPUT_TOKENS": "256",
          "F01_REQUEST_TIMEOUT_MS": "50000", "F01_ATTEMPT_TIMEOUT_MS": "15000", "F01_MAX_COST_USD": "0.05",
          "F01_RESPONSE_PII_FILTER": "mask", "F01_RESPONSE_PII_FILTER_OVERRIDES": "", "F01_EXTERNAL_EGRESS_APP_IDS": "",
          "F01_FAULT_INJECTION_APP_IDS": "", "F05_ROUTING_EXPERIMENT_LIVE_APPS": "", "LIVE_DEMO_ENABLED": "false"}
LUNA, GEMINI, DEEPSEEK = "gpt-5.6-luna", "gemini-3.1-flash-lite", "deepseek-v4-flash"


class Backend(Harness):
    def fetch(self, app_id: str, token: str | None = "", **headers: str):
        token = TokenSigner(SIGNING).sign(AI_SERVICE) if token == "" else token
        headers |= {HEADER: token} if token else {}
        return self.http.get(f"/internal/v1/gateway-config/{app_id}", headers=headers)

    def config(self, app_id: str) -> dict:
        response = self.fetch(app_id)
        assert response.status_code == 200, response.text
        return response.json()


@pytest.fixture
def backend(postgres_settings, monkeypatch, tmp_path):
    url = postgres_settings.database_url
    migrate(url)
    with open_postgres(url) as conn:
        conn.execute("UPDATE providers SET verified_at = now()")
        conn.execute("UPDATE models SET verified_at = now()")
    PostgresApplicationStore(url).add_user(*ADMIN, "platform_admin")
    for name, value in (KEYS | SERVER).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("INTERNAL_AUTH_PUBLIC_KEYS", PUBLIC)
    monkeypatch.setenv("POLICY_CACHE_TTL_S", "5")
    monkeypatch.setenv("REDIS_URL", os.getenv("P135_TEST_REDIS_URL", ""))
    monkeypatch.setenv("TRACE_ASYNC_ENABLED", "true")
    monkeypatch.setenv("TRACE_SPOOL_PATH", str(tmp_path / "traces.jsonl"))
    get_settings.cache_clear()
    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
        yield Backend(client, None, {"Authorization": f"Bearer {login.json()['access_token']}"})


def test_only_a_signed_internal_caller_gets_the_bundle(backend):
    target = backend.app(LUNA)

    assert backend.fetch(target.id).headers["cache-control"] == "no-store"
    for token in (None, "a.b.c", TokenSigner(SIGNING).sign(ROUTER), TokenSigner(new_key_pair("gateway")[0]).sign(AI_SERVICE)):
        response = backend.fetch(target.id, token, **target.headers)
        assert response.status_code == 401 and response.json()["error"]["code"] == "UNAUTHORIZED"
    # Đăng nhập dashboard cũng không thay được token nội bộ.
    assert backend.fetch(target.id, None, **backend.admin).status_code == 401


def test_keys_may_only_be_missing_in_development(backend, monkeypatch):
    target = backend.app(LUNA)
    monkeypatch.setenv("INTERNAL_AUTH_PUBLIC_KEYS", "")

    for environment, status in (("test", 401), ("development", 200)):
        monkeypatch.setenv("APP_ENV", environment)
        get_settings.cache_clear()
        assert backend.fetch(target.id, None).status_code == status


def test_unknown_disabled_or_unrouted_application(backend):
    unrouted = backend.manage("POST", "/applications", {"name": "No policy"})["id"]
    disabled = backend.app(LUNA).id
    assert backend.config(disabled)["models"]
    backend.manage("PATCH", f"/applications/{disabled}", {"status": "disabled"})

    for app_id in ("app_missing", disabled, unrouted):
        response = backend.fetch(app_id)
        assert response.status_code == 404 and response.json()["error"]["code"] == "NO_ROUTE"


def test_bundle_describes_the_active_policy(backend):
    target = backend.app(LUNA, GEMINI, policy={"fallback_on": ["timeout", "auth"], "injection_action": "block"})
    backend.guard(target, output_guard={"enabled": True, "blocked_keywords": ["secret-project"]})
    backend.guard(target, egress={"blocked_model_ids": [model_id(GEMINI)]})

    config = backend.config(target.id)

    record = app.state.gateway._read_snapshot(target.id)
    assert (config["application_id"], config["policy_version"]) == (target.id, record.version)
    assert config["config_hash"] == record.snapshot.config_hash and config["activation_id"] is None
    assert config["runtime_fingerprint"] == app.state.gateway.routing_fingerprint
    assert config["safety_rules"] == gateway_rules_fingerprint()
    assert config["fallback_on"] == ["timeout", "auth"] and config["injection_action"] == "block"
    assert config["objective"] == record.snapshot.smart_routing.model_dump(mode="json")
    assert config["allow_external_egress"] is True and config["response_pii_filter"] == "mask"
    assert config["unsupported"] == []
    active = read_active_guardrail_snapshots(app.state.gateway._database_url, target.id)
    assert len(active) == 2
    assert config["guardrails"] == [version.snapshot.model_dump(mode="json") for version in active]
    assert abs((datetime.now(UTC) - datetime.fromisoformat(config["loaded_at"])).total_seconds()) < 30


def test_bundle_never_contains_key_values(backend):
    text = backend.fetch(backend.app().id).text

    assert "OPENAI_API_KEY" in text
    for value in filter(None, KEYS.values()):
        assert value not in text


def test_models_match_what_the_python_gateway_binds(backend):
    target = backend.app(LUNA, DEEPSEEK)

    models = {model["id"]: model for model in backend.config(target.id)["models"]}

    gateway = app.state.gateway
    routing = gateway.plan_snapshot(gateway._read_snapshot(target.id), target.id, datetime.now(UTC), input_bound=100)
    assert {name for name, model in models.items() if model["vendor"]} == {m.model_id for m in routing.policy.models}
    luna = models[model_id(LUNA)]
    assert (luna["vendor"], luna["secret_ref"], luna["external"]) == ("openai", "OPENAI_API_KEY", True)
    assert luna["output_token_limit"] == 1024 and luna["capabilities"]["function_calling"] is True
    assert Decimal(luna["prices"][0]["price_in"]) > 0 and luna["prices"][0]["id"]
    # Hãng chưa có key: Go vẫn thấy model để báo đúng lý do loại, nhưng không gọi được.
    assert models[model_id(DEEPSEEK)]["vendor"] is None and models[model_id(DEEPSEEK)]["secret_ref"] is None


def test_application_that_may_not_call_providers(backend):
    without_egress = backend.config(backend.app(LUNA, egress=False).id)
    # Chưa kích hoạt được policy có ngưỡng chất lượng, nhưng Gateway Python vẫn không gọi model nào với policy này.
    gateway, target = app.state.gateway, backend.app(LUNA)
    approved = gateway._approved(target.id)
    floor = approved.policy.snapshot.constraints.model_copy(update={"quality_floor": 0.5})
    snapshot = approved.policy.snapshot.model_copy(update={"constraints": floor})
    with_floor = gateway._gateway_models(snapshot, approved)

    assert without_egress["allow_external_egress"] is False and without_egress["models"]
    assert not any(model["vendor"] or model["secret_ref"] for model in without_egress["models"])
    assert with_floor and not any(model.vendor or model.secret_ref for model in with_floor)


@pytest.mark.parametrize(("constraints", "expected"), [
    ({}, {"max_input_tokens": 20000, "request_timeout_ms": 50000, "attempt_timeout_ms": 15000, "max_cost_usd": "0.05"}),
    ({"max_input_tokens": 500, "max_latency_ms": 10000, "max_cost_per_request_usd": "0.01"},
     {"max_input_tokens": 500, "request_timeout_ms": 10000, "attempt_timeout_ms": 4000, "max_cost_usd": "0.01"}),
    ({"max_input_tokens": 90000, "max_latency_ms": 90000, "max_cost_per_request_usd": "5"},
     {"max_input_tokens": 20000, "request_timeout_ms": 50000, "attempt_timeout_ms": 15000, "max_cost_usd": "0.05"}),
], ids=["server", "policy", "policy-above-server"])
def test_smaller_limit_wins(backend, constraints, expected):
    assert backend.config(backend.app(LUNA, policy={"constraints": constraints}).id)["limits"] == expected


def test_reasons_go_must_hand_the_request_to_python(backend, monkeypatch):
    gateway = app.state.gateway
    plain, regex, cached, legacy, live, faulty = (backend.app(LUNA, policy=policy) for policy in (
        None, None, {"response_cache": {"enabled": True, "data_classification": "synthetic"}},
        {"smart_routing": None, "rules": [
            {"difficulty": level, "primary_model": model_id(LUNA), "fallback_models": [model_id(GEMINI)]}
            for level in ("easy", "medium", "hard")]},
        None, None,
    ))
    backend.guard(plain, content_filter={"enabled": False, "blocked_regexes": ["x+"]})
    backend.guard(regex, content_filter={"enabled": True, "blocked_regexes": ["x+"]})
    monkeypatch.setattr(gateway, "_live_experiment_apps", frozenset({live.id}))
    monkeypatch.setattr(gateway, "fault_injection_app_ids", frozenset({faulty.id}))

    reasons = {name: backend.config(target.id)["unsupported"] for name, target in (
        ("plain", plain), ("regex", regex), ("cached", cached), ("legacy", legacy), ("live", live), ("faulty", faulty))}

    assert reasons == {
        "plain": [], "regex": ["custom_regex"], "cached": ["response_cache"], "legacy": ["legacy_policy"],
        "live": ["routing_experiment"], "faulty": ["fault_injection"],
    }
    assert backend.config(cached.id)["activation_id"]

    # Không có luồng này thì trace Go gửi qua Redis nằm lại đó, không ai ghi vào PostgreSQL.
    monkeypatch.setattr(gateway, "trace_pipeline", None)
    assert backend.config(plain.id)["unsupported"] == ["trace_pipeline"]


def test_cache_bundle_preserves_old_gateway_fallback(backend, monkeypatch):
    assert "response_cache" not in backend.config(backend.app(LUNA).id)
    target = backend.app(LUNA, policy={"response_cache": {
        "enabled": True, "ttl_seconds": 73, "data_classification": "synthetic",
    }})
    backend.guard(target, content_filter={"enabled": True, "blocked_keywords": ["forbidden"]})
    gateway = app.state.gateway
    monkeypatch.setattr(gateway, "response_cache", None)
    assert backend.config(target.id)["response_cache"]["ready"] is False
    monkeypatch.setattr(gateway, "response_cache", object())
    bundle = backend.config(target.id)
    approved = gateway._approved(target.id)
    fingerprint = ":".join([gateway.routing_fingerprint, *(guard.config_hash for guard in approved.guards)])
    assert bundle["unsupported"] == ["response_cache"]
    assert bundle["policy_version"] == approved.policy.version
    assert bundle["activation_id"] == approved.activation
    assert bundle["response_cache"] == {
        "ready": True, "ttl_seconds": 73, "fingerprint": fingerprint,
        "auto_fingerprint": f"{fingerprint}:irt-attempt-timeout={bundle['limits']['attempt_timeout_ms']}",
    }


def test_vendor_without_a_go_adapter_only_matters_when_allowed(backend):
    with open_postgres(app.state.gateway._database_url) as conn:
        conn.execute("""
            INSERT INTO providers (id, name, base_url, secret_ref, kind, status, created_at, verified_at)
            VALUES ('groq', 'Groq', 'https://api.groq.com/openai/v1', 'GROQ_API_KEY', 'external', 'active', now(), now())
        """)
        conn.execute("""
            INSERT INTO models (id, provider_id, model_name, enabled, context_limit, capabilities, created_at, verified_at)
            VALUES ('groq-llama', 'groq', 'llama-4', true, 8192, '{"chat": true}', now(), now())
        """)
    everything, only_luna = backend.app(policy={"smart_routing": {}}), backend.app(LUNA)

    assert backend.config(everything.id)["unsupported"] == ["unsupported_vendor"]
    limited = backend.config(only_luna.id)
    assert limited["unsupported"] == []
    assert next(model for model in limited["models"] if model["id"] == "groq-llama")["vendor"] is None


@pytest.mark.skipif(not os.getenv("P135_TEST_REDIS_URL"), reason="Set P135_TEST_REDIS_URL")
def test_policy_change_moves_the_cache_version(backend):
    target = backend.app(LUNA)
    before = backend.config(target.id)
    assert backend.config(target.id) == before

    backend.change_policy(target, GEMINI)
    after = backend.config(target.id)

    assert before["cache_version_key"] == after["cache_version_key"] and before["cache_version"] != after["cache_version"]
    assert before["policy_version"] != after["policy_version"]
    stored = app.state.gateway.policy_cache.redis.get(after["cache_version_key"])
    assert stored.decode() == after["cache_version"]


def test_endpoint_is_not_advertised(backend):
    assert REASON and not any(path.startswith("/internal") for path in backend.http.get("/openapi.json").json()["paths"])
