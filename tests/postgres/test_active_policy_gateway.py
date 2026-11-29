"""F01 T023 through the normal FastAPI startup, F03 policy and F04 PostgreSQL traces."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from src.api.admin_policy import PolicyServices
from src.config import get_settings
from src.db import migrate, open_postgres
from src.main import app
from src.models.observability import TokenUsage
from src.models.policy import ActivateRequest, Actor
from src.services.activation import FixtureGateProvider
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.observability import classifier_model_identifier
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_observability import PostgresTraceStore
from src.services.postgres_policy_store import policy_transaction, read_candidate_snapshot
from src.services.prompt_classifier import LLMClassification
from tests.postgres.test_f02_persistence import login
from tests.postgres.test_f03_catalog import change_policy, gate_report, save_policy

ADMIN = "t023-admin@example.test"
ENGINEER = "t023-engineer@example.test"
EASY = "Convert 2 hours to minutes. Reply with the number only."
MEDIUM = "Sort these names and then count them: Lan, Minh, An."
HARD = "Compare PostgreSQL and MongoDB for an internal ticketing system and recommend one in 5 short bullet points."


class SyntheticLLM:
    def __init__(self):
        self.classification = LLMClassification("conversion", "easy", 0.95)
        self.classifier_inputs = []
        self.calls = []
        self.before_reply = None
        self.failure = None

    async def classify(self, prompt):
        self.classifier_inputs.append(prompt)
        if self.classification is None:
            raise ValueError("synthetic classifier failure")
        return self.classification

    async def complete(self, *, api_key, **options):
        self.calls.append(options)
        if self.before_reply:
            switch = self.before_reply
            self.before_reply = None
            await asyncio.to_thread(switch)
        if self.failure == "timeout":
            from litellm import Timeout

            self.failure = None
            raise Timeout(message="synthetic timeout", model=options["model"], llm_provider="openai")
        if self.failure in ("rate_limit", "unauthorized"):
            from litellm import AuthenticationError, RateLimitError

            error = RateLimitError if self.failure == "rate_limit" else AuthenticationError
            self.failure = None
            raise error(message="synthetic upstream detail", model=options["model"], llm_provider="openai")
        answer = {"openai/gpt-5-nano": "120", "openai/gpt-5-mini": "PostgreSQL suits relational ticket data.",
                  "gemini/gemini-3.5-flash-lite": "Synthetic Gemini reply"}[options["model"]]
        finish_reason = "stop"
        if self.failure in ("length", "empty"):
            answer = ""
            if self.failure == "length":
                finish_reason = "length"
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=answer), finish_reason=finish_reason)],
            usage=SimpleNamespace(prompt_tokens=20, completion_tokens=40, total_tokens=60),
        )


def activate_fixture(url, draft):
    evidence = gate_report(draft, "active_" + draft["version"])
    with policy_transaction(url, write=True) as store:
        services = PolicyServices(store=store, gate=FixtureGateProvider([evidence]))
        return services.activation.activate(
            Actor(id=draft["created_by"], role="platform_admin"), draft["id"],
            ActivateRequest(version=draft["version"], evaluation_run_id=evidence.evaluation_run_id, confirm=True),
        )


@pytest.fixture
def pilot(postgres_settings, monkeypatch, mock_catalog_verification):
    url = postgres_settings.database_url
    migrate(url)
    users = PostgresApplicationStore(url)
    users.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
    engineer = users.add_user(ENGINEER, "synthetic-test-pass", "ai_engineer")
    application = users.create_app(engineer, "F01 routing", None)
    _, key = users.create_key(application, "Application key")
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", application.id)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai-f01")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-gemini-f01")
    get_settings.cache_clear()
    synthetic = SyntheticLLM()
    monkeypatch.setattr("src.main.OpenAIPromptClassifier", lambda *_args, **_kwargs: synthetic)
    monkeypatch.setattr("litellm.acompletion", synthetic.complete)
    with TestClient(app) as client:
        admin, dashboard = login(client, ADMIN), login(client, ENGINEER)
        models = {}
        for provider, endpoint, ref, names in (
            ("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY", ("gpt-5-nano", "gpt-5-mini")),
            ("Gemini", "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY",
             ("gemini-3.5-flash-lite",)),
        ):
            created = client.post("/api/v1/admin/providers", headers=admin, json={
                "name": provider, "base_url": endpoint, "secret_ref": ref,
            })
            assert created.is_success, created.text
            for name in names:
                output_cap = 1536 if name == "gpt-5-mini" else 256
                model = client.post("/api/v1/admin/models", headers=admin, json={
                    "provider_id": created.json()["id"], "model_name": name, "context_limit": 8192,
                    "capabilities": {"max_output_tokens": output_cap} if name == "gpt-5-nano" else {
                        "chat": True, "max_output_tokens": output_cap,
                    },
                    "price": {"price_in": "1", "price_out": "2"},
                })
                assert model.is_success, model.text
                models[name] = model.json()["id"]
        yield SimpleNamespace(
            client=client, url=url, admin=admin, dashboard=dashboard, app_id=application.id, llm=synthetic,
            gateway={"Authorization": f"Bearer {key}"}, models=models,
        )


def draft_for(pilot, *, max_cost="0.01", global_scope=False):
    nano = pilot.models["gpt-5-nano"]
    mini = pilot.models["gpt-5-mini"]
    gemini = pilot.models["gemini-3.5-flash-lite"]
    rules = [
        {"difficulty": difficulty, "primary_model": primary, "fallback_models": [gemini]}
        for difficulty, primary in (("easy", nano), ("medium", mini), ("hard", mini))
    ]
    rules += [
        rule | {"task_type": "coding", "primary_model": nano if rule["difficulty"] == "hard" else mini}
        for rule in rules
    ]
    return save_policy(pilot.client, pilot.admin, {
        "name": "T023 policy", "application_id": None if global_scope else pilot.app_id,
        "rules": rules, "uncertain_difficulty": "hard",
        "constraints": {"max_cost_per_request_usd": max_cost},
    })


def send(pilot, prompt, *, playground=False, model="auto"):
    messages = [{"role": "user", "content": prompt}]
    if playground:
        return pilot.client.post(
            f"/api/v1/applications/{pilot.app_id}/playground", headers=pilot.dashboard, json={"messages": messages},
        )
    return pilot.client.post(
        "/v1/chat/completions", headers=pilot.gateway, json={"messages": messages, "model": model},
    )


def trace_for(pilot, response):
    trace = pilot.client.get(f"/api/v1/requests/{response.headers['x-request-id']}", headers=pilot.dashboard)
    assert trace.is_success, trace.text
    return trace.json()


@pytest.mark.parametrize(("environment", "expired", "global_scope"), [
    ("development", False, False),
    ("development", True, False),
    ("production", False, False),
    ("development", False, True),
])
def test_draft_preview_is_limited_to_local_app_playground(
    pilot, postgres_settings, monkeypatch, environment, expired, global_scope,
):
    draft = draft_for(pilot, global_scope=global_scope)
    config = ActiveRoutingSettings(
        playground_preview_version=draft["version"],
        playground_preview_until=datetime.now(UTC) + timedelta(minutes=-1 if expired else 5),
    )
    gateway = ActivePolicyGateway(
        postgres_settings.model_copy(update={"app_env": environment}), config,
        PostgresTraceStore(pilot.url), classifier=pilot.llm,
    )
    path = f"/api/v1/applications/{pilot.app_id}/playground"
    payload = {"messages": [{"role": "user", "content": EASY}]}
    with monkeypatch.context() as patch:
        patch.setattr(app.state, "gateway", gateway)
        loopback = TestClient(app, client=("127.0.0.1", 50100))
        try:
            response = loopback.post(path, headers=pilot.dashboard, json=payload)
            if environment == "development" and not expired and not global_scope:
                assert response.status_code == 200, response.text
                request_id = response.headers["x-request-id"]
                trace = pilot.client.get(f"/api/v1/requests/{request_id}", headers=pilot.dashboard)
                assert trace.json()["routing"]["policy_version"] == draft["version"]
            else:
                assert response.status_code == 503, response.text
        finally:
            loopback.close()
        assert send(pilot, EASY, playground=True).status_code == 503
        assert send(pilot, EASY).status_code == 503
    with open_postgres(pilot.url) as conn:
        assert conn.execute("SELECT 1 FROM f03_active_policy").fetchone() is None


def test_auto_routes_from_postgres_share_playground_and_gateway(pilot):
    assert send(pilot, EASY, playground=True).json()["error"]["code"] == "NO_ROUTE"
    assert not pilot.llm.calls and not pilot.llm.classifier_inputs
    draft = draft_for(pilot, global_scope=True)
    activate_fixture(pilot.url, draft)

    for prompt, task, difficulty, model in (
        (EASY, "conversion", "easy", "gpt-5-nano"),
        (MEDIUM, "extraction", "medium", "gpt-5-mini"),
        (HARD, "reasoning", "hard", "gpt-5-mini"),
        (EASY, "coding", "easy", "gpt-5-mini"),
    ):
        pilot.llm.classification = LLMClassification(task, difficulty, 0.91)
        response = send(pilot, prompt, playground=prompt != HARD)
        assert response.is_success, response.text
        result = response.json()
        meta = result["gateway_metadata"]
        assert (meta["task_type"], meta["difficulty"], meta["classification_confidence"]) == (task, difficulty, 0.91)
        assert meta["policy_version"] == draft["version"]
        assert meta["selected_model"] == meta["actual_model"] == pilot.models[model]
        assert result["choices"][0]["message"]["content"]
        trace = trace_for(pilot, response)
        assert trace["routing"]["actual_model"] == pilot.models[model]
        assert trace["attempts"][0]["model_price_id"] is not None
        assert pilot.llm.calls[-1]["max_completion_tokens"] == (1536 if model == "gpt-5-mini" else 256)

    # Lượt classifier được ghi riêng và tính theo F01_CLASSIFIER_PRICE_* của gateway đang chạy.
    routing = ActiveRoutingSettings()
    pilot.llm.classification = LLMClassification("conversion", "easy", 0.91, usage=TokenUsage(
        prompt_tokens=1000, completion_tokens=10, total_tokens=1010))
    trace = trace_for(pilot, send(pilot, EASY))
    (classifier,) = trace["auxiliary_calls"]
    expected = (1000 * routing.classifier_price_in + 10 * routing.classifier_price_out) / Decimal(1_000_000)
    assert classifier["model_id"] == classifier_model_identifier(routing.classifier_model)
    assert classifier["status"] == "success" and Decimal(classifier["estimated_cost_usd"]) == expected
    assert Decimal(trace["estimated_cost_usd"]) == Decimal(trace["attempts"][0]["estimated_cost_usd"]) + expected
    assert trace["routing"]["fallback_models"] == []

    pilot.llm.classification = LLMClassification("coding", "easy", 0.2)
    low_confidence = send(pilot, EASY).json()["gateway_metadata"]
    assert low_confidence["difficulty"] == "hard"
    assert low_confidence["selected_model"] == pilot.models["gpt-5-mini"]
    pilot.llm.classification = None
    safe = send(pilot, EASY)
    assert safe.json()["gateway_metadata"]["difficulty"] == "hard"
    classified = len(pilot.llm.classifier_inputs)
    listed = pilot.client.get("/v1/models", headers=pilot.gateway)
    assert {model["id"] for model in listed.json()["data"]} == {"auto", *pilot.models.values()}
    explicit = send(pilot, EASY, model=pilot.models["gemini-3.5-flash-lite"])
    assert explicit.is_success, explicit.text
    assert len(pilot.llm.classifier_inputs) == classified
    assert send(pilot, EASY, model="foreign-model").status_code == 403


def test_active_switch_during_timeout_keeps_original_fallback_and_trace(pilot, monkeypatch):
    from src.services import active_gateway

    original_reader = active_gateway.read_active_snapshot
    reads = []

    def read(url, app_id):
        reads.append(app_id)
        return original_reader(url, app_id)

    monkeypatch.setattr(active_gateway, "read_active_snapshot", read)
    first = draft_for(pilot)
    activate_fixture(pilot.url, first)
    changed = [
        rule | {"primary_model": pilot.models["gpt-5-mini"]} if rule["task_type"] == "default" else rule
        for rule in first["rules"]
    ]
    next_policy = change_policy(pilot.client, pilot.admin, first, rules=changed)
    pilot.llm.before_reply = lambda: activate_fixture(pilot.url, next_policy)
    pilot.llm.failure = "timeout"
    prompt = EASY + " Context email: mai@example.test"
    before = send(pilot, prompt, playground=True)
    after = send(pilot, prompt)
    assert before.is_success and after.is_success
    assert reads == [pilot.app_id, pilot.app_id]
    first_trace, second_trace = trace_for(pilot, before), trace_for(pilot, after)
    assert first_trace["routing"]["policy_version"] == first["version"]
    assert [attempt["status"] for attempt in first_trace["attempts"]] == ["timeout", "success"]
    history = "/api/v1/requests"
    filters = {"fallback_used": True, "attempt_status": "timeout", "status": "success"}
    response = pilot.client.get(history, headers=pilot.dashboard, params=filters)
    assert response.is_success, response.text
    assert [item["id"] for item in response.json()["items"]] == [first_trace["id"]]
    filters["model_id"] = pilot.models["gemini-3.5-flash-lite"]
    assert pilot.client.get(history, headers=pilot.dashboard, params=filters).json()["items"] == []
    assert first_trace["routing"]["selected_model"] == pilot.models["gpt-5-nano"]
    assert first_trace["routing"]["actual_model"] == pilot.models["gemini-3.5-flash-lite"]
    assert second_trace["routing"]["policy_version"] == next_policy["version"]
    assert second_trace["routing"]["actual_model"] == pilot.models["gpt-5-mini"]
    for sent in pilot.llm.calls:
        assert "[EMAIL]" in sent["messages"][-1]["content"]
        assert "mai@example.test" not in sent["messages"][-1]["content"]
    assert all("mai@example.test" not in prompt for prompt in pilot.llm.classifier_inputs)
    print("F01 policy switch request IDs:", before.headers["x-request-id"], after.headers["x-request-id"])


@pytest.mark.parametrize(("failure", "terminal", "attempt_error"), [
    ("length", "OUTPUT_TOKEN_LIMIT", "OUTPUT_TOKEN_LIMIT"),
    ("empty", "EMPTY_COMPLETION", "EMPTY_COMPLETION"),
    ("timeout", "NO_ROUTE", "ATTEMPT_TIMEOUT"),
])
def test_terminal_output_errors_or_budget_exhaustion_do_not_call_fallback(pilot, failure, terminal, attempt_error):
    # Both models fit separately, but after a billed reservation for the first the second cannot fit.
    draft = draft_for(pilot, max_cost="0.0016" if failure == "timeout" else "0.01")
    activate_fixture(pilot.url, draft)
    pilot.llm.failure = failure
    result = send(pilot, EASY)
    assert result.json()["error"]["code"] == terminal
    assert len(pilot.llm.calls) == 1
    assert [attempt["error_code"] for attempt in trace_for(pilot, result)["attempts"]] == [attempt_error]


def test_active_policy_checks_egress_and_rejects_stale_catalog_binding(pilot):
    draft = draft_for(pilot, global_scope=True)
    activate_fixture(pilot.url, draft)
    users = PostgresApplicationStore(pilot.url)
    engineer = users.find_user_by_email(ENGINEER)
    other = users.create_app(engineer, "Egress not approved", None)
    blocked = pilot.client.post(f"/api/v1/applications/{other.id}/playground", headers=pilot.dashboard, json={
        "messages": [{"role": "user", "content": EASY}],
    })
    assert blocked.json()["error"]["code"] == "NO_ROUTE"
    assert not pilot.llm.calls and not pilot.llm.classifier_inputs

    nano = pilot.models["gpt-5-nano"]
    update = pilot.client.patch(f"/api/v1/admin/models/{nano}", headers=pilot.admin, json={"context_limit": 4096})
    assert update.is_success
    assert send(pilot, EASY, model=nano).status_code == 403
    assert not pilot.llm.calls and not pilot.llm.classifier_inputs
    auto = send(pilot, EASY)
    assert auto.is_success
    assert auto.json()["gateway_metadata"]["actual_model"] == pilot.models["gemini-3.5-flash-lite"]


def test_terminal_output_trace_distinguishes_length_and_empty(pilot):
    draft = draft_for(pilot)
    activate_fixture(pilot.url, draft)
    for failure in ("length", "empty"):
        pilot.llm.failure = failure
        result = send(pilot, HARD)
        trace = trace_for(pilot, result)
        assert trace["attempts"][0]["usage"]["completion_tokens"] == 40
        assert trace["attempts"][0]["estimated_cost_usd"] is not None
        assert trace["routing"]["policy_version"] == draft["version"]


def test_future_price_update_keeps_active_playground_binding_and_price(pilot):
    draft = draft_for(pilot)
    activate_fixture(pilot.url, draft)
    nano = pilot.models["gpt-5-nano"]
    before = send(pilot, EASY, playground=True)
    assert before.is_success, before.text
    original = trace_for(pilot, before)
    assert original["routing"]["actual_model"] == nano
    assert original["attempts"][0]["model_price_id"] is not None

    later = datetime.now(UTC) + timedelta(days=1)
    update = pilot.client.patch(f"/api/v1/admin/models/{nano}", headers=pilot.admin, json={
        "price": {"price_in": "100", "price_out": "200", "effective_from": later.isoformat()},
    })
    assert update.is_success, update.text
    assert len(update.json()["prices"]) == 2
    after = send(pilot, EASY, playground=True)
    assert after.is_success, after.text
    trace = trace_for(pilot, after)
    assert trace["routing"]["policy_version"] == original["routing"]["policy_version"] == draft["version"]
    assert trace["routing"]["selected_model"] == trace["routing"]["actual_model"] == nano
    assert len(trace["attempts"]) == 1 and not trace["fallback_used"]
    assert trace["attempts"][0]["model_price_id"] == original["attempts"][0]["model_price_id"]
    assert trace["attempts"][0]["estimated_cost_usd"] == original["attempts"][0]["estimated_cost_usd"]
    assert [call["model"] for call in pilot.llm.calls] == ["openai/gpt-5-nano"] * 2

    # A newly saved candidate sees the new price and must use the existing review gate.
    revised = change_policy(pilot.client, pilot.admin, draft, name="Future pricing")
    pinned = read_candidate_snapshot(pilot.url, draft["id"], draft["version"])
    proposed = read_candidate_snapshot(pilot.url, revised["id"], revised["version"])
    old_model = next(model for model in pinned.snapshot.models if model.id == nano)
    new_model = next(model for model in proposed.snapshot.models if model.id == nano)
    assert old_model.catalog_revision != new_model.catalog_revision
    assert old_model.price_at(later).id == original["attempts"][0]["model_price_id"]
    assert new_model.price_at(later).id != old_model.price_at(later).id
    assert proposed.snapshot.config_hash != pinned.snapshot.config_hash
    denied = pilot.client.post(f"/api/v1/admin/routing-policies/{revised['id']}/activate", headers=pilot.admin, json={
        "version": revised["version"], "evaluation_run_id": "eval_missing", "confirm": True,
    })
    assert denied.status_code == 409
    assert denied.json()["error"]["details"]["reason"] == "EVIDENCE_MISSING"


def test_legacy_output_token_limit_is_reported_before_activation(pilot):
    mini = pilot.models["gpt-5-mini"]
    with open_postgres(pilot.url) as conn:
        conn.execute("UPDATE models SET capabilities = %s WHERE id = %s",
                     (Jsonb({"chat": True, "max_output_tokens": "1536"}), mini))
    draft = draft_for(pilot)
    path = f"/api/v1/admin/routing-policies/{draft['id']}"
    result = pilot.client.post(path + "/validate", headers=pilot.admin)
    assert result.status_code == 200, result.text
    assert not result.json()["valid"]
    issues = result.json()["issues"]
    assert len(issues) == 1
    assert issues[0]["code"] == "MODEL_OUTPUT_TOKEN_LIMIT_INVALID"
    assert issues[0]["path"] == f"models[{mini}].capabilities.max_output_tokens"
    assert mini in issues[0]["message"] and "max_output_tokens" in issues[0]["message"]
    denied = pilot.client.post(path + "/activate", headers=pilot.admin, json={
        "version": draft["version"], "evaluation_run_id": "eval_missing", "confirm": True,
    })
    assert denied.status_code == 400
    assert denied.json()["error"]["details"]["issues"] == issues

    model_path = f"/api/v1/admin/models/{mini}"
    patched = pilot.client.patch(model_path, headers=pilot.admin, json={
        "capabilities": {"chat": True, "max_output_tokens": 1536}, "verify": True,
    })
    assert patched.is_success, patched.text
    revised = change_policy(pilot.client, pilot.admin, draft, name="Correct output limit")
    assert pilot.client.post(path + "/validate", headers=pilot.admin).json()["valid"]
    activate_fixture(pilot.url, revised)
    pilot.llm.classification = LLMClassification("reasoning", "hard", 0.95)
    completion = send(pilot, HARD, playground=True)
    assert completion.is_success, completion.text
    assert completion.json()["gateway_metadata"]["actual_model"] == mini
    assert pilot.llm.calls[-1]["model"] == "openai/gpt-5-mini"
    assert pilot.llm.calls[-1]["max_completion_tokens"] == 1536

def test_legacy_active_keeps_route_while_new_draft_requires_verified_models(pilot):
    draft = draft_for(pilot)
    activate_fixture(pilot.url, draft)
    model_id = pilot.models["gpt-5-nano"]
    with open_postgres(pilot.url) as conn:
        # Recreate the schema on develop before the verification columns existed.
        conn.execute("ALTER TABLE models DROP COLUMN verified_at")
        conn.execute("ALTER TABLE providers DROP COLUMN verified_at")
        conn.execute("DELETE FROM schema_migrations WHERE name = '004_f03_catalog_verification.sql'")
    migrate(pilot.url)

    pilot.llm.classification = LLMClassification("general", "easy", 0.99)
    result = send(pilot, EASY, playground=True)
    assert result.is_success, result.text
    routing = result.json()["gateway_metadata"]
    assert routing["actual_model"] == model_id and routing["policy_version"] == draft["version"]

    path = f"/api/v1/admin/routing-policies/{draft['id']}/validate"
    assert pilot.client.post(path, headers=pilot.admin).json()["valid"]
    revised = change_policy(pilot.client, pilot.admin, draft, name="Fresh but uses legacy models")
    assert revised["version"] != draft["version"] and revised["config_hash"] == draft["config_hash"]
    validation = pilot.client.post(path, headers=pilot.admin).json()
    assert validation["valid"] is False
    assert {issue["code"] for issue in validation["issues"]} == {"PROVIDER_NOT_VERIFIED", "NO_FALLBACK_AVAILABLE"}


def test_legacy_non_chat_model_is_rejected_until_chat_config_is_fixed(pilot):
    primary = pilot.models["gpt-5-nano"]
    with open_postgres(pilot.url) as conn:
        row = conn.execute(
            "UPDATE models SET capabilities = capabilities || %s WHERE id = %s RETURNING verified_at",
            (Jsonb({"chat": False}), primary),
        ).fetchone()
        assert row["verified_at"] is not None

    draft = draft_for(pilot)
    path = f"/api/v1/admin/routing-policies/{draft['id']}/validate"
    result = pilot.client.post(path, headers=pilot.admin).json()
    assert result["valid"] is False
    assert [issue["path"] for issue in result["issues"] if issue["code"] == "MODEL_CHAT_UNSUPPORTED"] == [
        f"models[{primary}].capabilities.chat",
    ]

    model_path = f"/api/v1/admin/models/{primary}"
    rejected = pilot.client.patch(model_path, headers=pilot.admin, json={"verify": True})
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["error"]["details"]["field"] == "capabilities.chat"
    repaired = pilot.client.patch(model_path, headers=pilot.admin, json={
        "capabilities": {"chat": True, "max_output_tokens": 256}, "verify": True,
    })
    assert repaired.status_code == 200, repaired.text
    revised = change_policy(pilot.client, pilot.admin, draft, name="Use verified chat model")
    assert pilot.client.post(path, headers=pilot.admin).json()["valid"]
    activate_fixture(pilot.url, revised)
    completion = send(pilot, EASY, playground=True)
    assert completion.is_success, completion.text
    metadata = completion.json()["gateway_metadata"]
    assert metadata["selected_model"] == metadata["actual_model"] == primary
    assert metadata["policy_version"] == revised["version"]
    assert pilot.llm.calls[-1]["model"] == "openai/gpt-5-nano"


@pytest.mark.parametrize(("fallback_on", "failure", "status", "attempts"), [
    (None, "rate_limit", 200, [("error", "PROVIDER_RATE_LIMITED"), ("success", None)]),
    (["timeout"], "rate_limit", 502, [("error", "PROVIDER_RATE_LIMITED")]),
    (["rate_limited"], "timeout", 504, [("timeout", "ATTEMPT_TIMEOUT")]),
    (None, "unauthorized", 502, [("error", "PROVIDER_AUTH_ERROR")]),
])
def test_stored_fallback_errors_drive_the_active_gateway(pilot, fallback_on, failure, status, attempts):
    draft = draft_for(pilot)
    if fallback_on is not None:
        draft = change_policy(pilot.client, pilot.admin, draft, fallback_on=fallback_on)
    activate_fixture(pilot.url, draft)
    saved = read_candidate_snapshot(pilot.url, draft["id"], draft["version"])
    assert list(saved.snapshot.fallback_on) == draft["fallback_on"]
    pilot.llm.failure = failure

    result = send(pilot, EASY + " Context email: mai@example.test")

    assert result.status_code == status, result.text
    trace = trace_for(pilot, result)
    assert [(item["status"], item["error_code"]) for item in trace["attempts"]] == attempts
    assert len(pilot.llm.calls) == len(attempts)
    assert all("mai@example.test" not in sent["messages"][-1]["content"] for sent in pilot.llm.calls)


def test_policy_row_without_fallback_errors_loads_the_default(pilot):
    draft = draft_for(pilot)
    with open_postgres(pilot.url) as conn:
        conn.execute(
            "UPDATE routing_policy_versions SET snapshot_config = snapshot_config - 'fallback_on' WHERE version = %s",
            (draft["version"],),
        )
    saved = read_candidate_snapshot(pilot.url, draft["id"], draft["version"])
    assert saved.snapshot.fallback_on == ("timeout", "rate_limited", "server_error", "connection")
    assert saved.snapshot.config_hash == draft["config_hash"]


def test_drift_at_startup_is_reported_without_blocking_traffic(pilot, monkeypatch, caplog):
    draft = draft_for(pilot)
    activate_fixture(pilot.url, draft)
    # Bằng chứng của policy active ghi một cấu hình khác cấu hình sắp khởi động.
    monkeypatch.setattr("src.services.runtime_drift._recorded_fingerprint", lambda _records, _run: ("0" * 64, None))
    caplog.clear()
    with monkeypatch.context() as restart:
        restart.setattr(app, "state", FastAPI().state)  # tiến trình mới: lifespan dựng lại Gateway
        with TestClient(app) as restarted:
            assert f"runtime_drift scope={pilot.app_id} policy={draft['version']}" in caplog.text
            response = restarted.post("/v1/chat/completions", headers=pilot.gateway, json={
                "model": "auto", "messages": [{"role": "user", "content": EASY}],
            })
            assert response.status_code == 200, response.text
            assert response.json()["gateway_metadata"]["policy_version"] == draft["version"]
            listed = restarted.get("/api/v1/admin/routing-policies", headers=pilot.admin).json()
    assert [(item["version"], item["status"]) for item in listed["runtime_checks"]] == [(draft["version"], "drift")]

