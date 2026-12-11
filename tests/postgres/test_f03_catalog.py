"""F03 management, policy consumers and activation on a real database."""

import json
import secrets
from argparse import ArgumentParser, Namespace
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation

from src import db
from src.api.admin_policy import get_policy_gate
from src.api.evaluations import EvaluationSources
from src.db import open_postgres
from src.main import app
from src.manage_regression import CandidateExecutor, run_regression
from src.models.evaluation import ExecutionOutcome, RoutingMeasurement
from src.models.observability import RequestAttempt, TokenUsage
from src.models.policy import GateReport
from src.services.activation import FixtureGateProvider
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.applications import issue_key
from src.services.evaluation_gate import GateResolver, RegressionApproval
from src.services.f03_evidence import F05GateProvider
from src.services.live_demo import LiveDemoSettings
from src.services.local_catalog import demo_binding, load_demo_catalog, seed_demo_catalog
from src.services.observability import InMemoryTraceStore
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_store import read_active_snapshot, read_candidate_snapshot
from src.services.postgres_regression import PostgresRegressionStore
from src.services.runtime_drift import report_startup_drift
from tests.fixtures.f03_catalog import SUCCESS_FIXTURE_APP
from tests.fixtures.f05.f03_gate import server_binding
from tests.fixtures.f05.runtime import build_runtime, regression_request
from tests.postgres.test_f02_persistence import login, running_backend

ADMIN = "f03-admin@example.test"
ENGINEER = "f03-engineer@example.test"
PROVIDERS = "/api/v1/admin/providers"
MODELS = "/api/v1/admin/models"
POLICIES = "/api/v1/admin/routing-policies"
AUDIT = "/api/v1/admin/f03/audit"
ACTIVE = "/api/v1/routing-policy/active"
F03_MIGRATION = "003_f03_active_and_audit.sql"
VERIFICATION_MIGRATION = "004_f03_catalog_verification.sql"


# Migration 027 tạo sẵn provider và model `irt_*` cho router IRT; các ca dưới đây chỉ so phần catalog do test tạo.
def fixture_rows(response):
    return [row for row in response.json()["items"] if not str(row.get("provider_id", row["id"])).startswith("irt_")]


def seed_catalog(client, admin):
    provider = client.post(PROVIDERS, headers=admin, json={
        "name": "Fixture provider", "base_url": "https://provider.example.test/v1", "secret_ref": "F03_TEST_KEY",
    })
    assert provider.status_code == 201, provider.text
    provider = provider.json()
    models = []
    for name, priced in (("primary", True), ("backup", True), ("unpriced", False)):
        model = client.post(MODELS, headers=admin, json={
            "provider_id": provider["id"], "model_name": name, "context_limit": 4096,
            "capabilities": {"chat": True},
            "price": {"price_in": "1.25", "price_out": "4"} if priced else None,
        })
        assert model.status_code == 201, model.text
        models.append(model.json())
    return provider, models


def policy_body(models, **fields):
    return {
        "name": "F03 policy",
        "rules": [
            {"difficulty": d, "primary_model": models[0]["id"], "fallback_models": [models[1]["id"]]}
            for d in ("easy", "medium", "hard")
        ],
    } | fields


def save_policy(client, admin, body):
    response = client.post(POLICIES, headers=admin, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def change_policy(client, admin, original, **patch):
    response = client.patch(f"{POLICIES}/{original['id']}", headers=admin, json=patch)
    assert response.status_code == 200, response.text
    return response.json()


def migration_state(url):
    with open_postgres(url) as conn:
        return {row["name"]: row for row in conn.execute("SELECT * FROM schema_migrations")}


def test_catalog_draft_and_price_history_survive_process_restart(postgres_url):
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT to_regclass('schema_migrations') AS table_name").fetchone()["table_name"] is None
    auth_secret = secrets.token_urlsafe(32)
    later = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    with running_backend(postgres_url, auth_secret, app_factory=SUCCESS_FIXTURE_APP) as client:
        applied = migration_state(postgres_url)
        assert F03_MIGRATION in applied and VERIFICATION_MIGRATION in applied
        users = PostgresApplicationStore(postgres_url)
        users.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
        admin = login(client, ADMIN)
        provider, models = seed_catalog(client, admin)
        assert provider["verified_at"] and all(model["verified_at"] for model in models)
        model_path = f"{MODELS}/{models[0]['id']}"
        price = {"price_in": "2.5", "price_out": "5", "effective_from": later.isoformat()}
        result = client.patch(model_path, headers=admin, json={"price": price, "context_limit": None})
        assert result.status_code == 200, result.text
        models[0] = result.json()
        assert models[0]["context_limit"] is None
        assert client.patch(model_path, headers=admin, json={"price": price}).status_code == 409
        policy = save_policy(client, admin, policy_body(models))
        newer = change_policy(client, admin, policy, name="Revised draft")

    with running_backend(postgres_url, auth_secret) as client:
        assert migration_state(postgres_url) == applied
        assert fixture_rows(client.get(PROVIDERS, headers=admin)) == [provider]
        assert fixture_rows(client.get(MODELS, headers=admin)) == models
        policy_path = f"{POLICIES}/{policy['id']}"
        versions = client.get(policy_path + "/versions", headers=admin).json()["items"]
        assert versions == [newer, policy]
        assert client.get(ACTIVE, headers=admin).json() == {"active": None}
        audit = client.get(AUDIT, headers=admin)
        assert audit.is_success and len(audit.json()["items"]) == 7
        assert "F03_TEST_KEY" not in audit.text

        candidate = client.get(policy_path + f"/versions/{policy['version']}/snapshot", headers=admin).json()
        pinned = read_candidate_snapshot(postgres_url, policy["id"], policy["version"])
        assert pinned.model_dump(mode="json") == candidate
        assert read_candidate_snapshot(postgres_url, "wrong-policy", policy["version"]) is None
        priced = next(model for model in pinned.snapshot.models if model.id == models[0]["id"])
        old = priced.price_at(later - timedelta(microseconds=1))
        new = priced.price_at(later)
        assert str(old.price_in) == "1.25" and str(new.price_in) == "2.5"
        assert old.id and new.id and old.id != new.id


def test_upgrade_develop_database_preserves_catalog_and_application_key(postgres_url, tmp_path, monkeypatch):
    # Use the unchanged SQL files present on develop before F03, then boot the new backend.
    for name in ("001_f02_f03.sql", "002_f04_traces.sql"):
        copyfile(db.MIGRATIONS / name, tmp_path / name)
    with monkeypatch.context() as legacy_schema:
        legacy_schema.setattr(db, "MIGRATIONS", tmp_path)
        db.migrate(postgres_url)
    before = migration_state(postgres_url)

    users = PostgresApplicationStore(postgres_url)
    admin_user = users.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
    # Seed legacy rows using the 001 schema. The new store requires the 012/016 columns.
    from src.services.applications import new_application

    application = new_application(admin_user, "Develop demo app", None)
    key, raw_key = issue_key(application, "Develop integration")
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            INSERT INTO applications (id, owner_id, name, description, status, created_at)
            VALUES (%(id)s, %(owner_id)s, %(name)s, %(description)s, %(status)s, %(created_at)s)
        """, application.model_dump())
        conn.execute("""
            INSERT INTO application_members (application_id, user_id, can_read, can_manage, can_use_playground)
            VALUES (%s, %s, true, true, true)
        """, (application.id, admin_user.id))
        conn.execute("""
            INSERT INTO api_keys (id, application_id, name, key_hash, prefix, created_at)
            VALUES (%(id)s, %(application_id)s, %(name)s, %(key_hash)s, %(prefix)s, %(created_at)s)
        """, key.model_dump())
    config = LiveDemoSettings(_env_file=None, app_id=application.id, model="develop-demo-model",
                              price_in="0.05", price_out="0.40")
    demo_version = seed_demo_catalog(postgres_url, config, ADMIN)
    develop_demo, _ = load_demo_catalog(postgres_url, config)

    with running_backend(postgres_url, secrets.token_urlsafe(32), app_factory=SUCCESS_FIXTURE_APP) as client:
        after = migration_state(postgres_url)
        assert F03_MIGRATION in after
        assert '012_f02_key_expiry_and_audit.sql' in after
        assert users.get_key(key.id).expires_at is None
        assert {name: after[name] for name in before} == before
        assert users.get_app(application.id) == application
        assert users.resolve_key(raw_key).key_id == key.id
        # Migration 028 xóa hẳn catalog ngoài 5 provider `irt_*` của router IRT (027): model demo cũ
        # cùng giá không còn, demo cũ phải seed lại catalog.
        assert develop_demo is not None
        with pytest.raises(ValueError, match="Seed the matching local F03 catalog"):
            load_demo_catalog(postgres_url, config)

        admin = login(client, ADMIN)
        assert fixture_rows(client.get(MODELS, headers=admin)) == []
        assert fixture_rows(client.get(PROVIDERS, headers=admin)) == []
        assert client.get(POLICIES, headers=admin).json()["items"] == []
        assert read_candidate_snapshot(postgres_url, demo_binding(config)[1], demo_version) is None
        assert read_active_snapshot(postgres_url, application.id) is None
        _, managed_models = seed_catalog(client, admin)
        draft = save_policy(client, admin, policy_body(managed_models, application_id=application.id))
        assert read_candidate_snapshot(postgres_url, draft["id"], draft["version"]).seq == 2



def test_migration_028_drops_pre_irt_catalog_and_its_history(postgres_url, tmp_path, monkeypatch):
    """028 xóa provider/model/giá/key ngoài `irt_*` và request có lượt gọi tới model cũ; giữ phần router."""
    for migration in db.MIGRATIONS.glob("*.sql"):
        if migration.name < "028_drop_pre_irt_catalog.sql":
            copyfile(migration, tmp_path / migration.name)
    with monkeypatch.context() as legacy:
        legacy.setattr(db, "MIGRATIONS", tmp_path)
        db.migrate(postgres_url)

    users = PostgresApplicationStore(postgres_url)
    user = users.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
    app_id = users.create_app(user, "Pre-IRT app", None).id
    now = datetime.now(UTC)
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            INSERT INTO providers (id, name, base_url, secret_ref, kind, status)
            VALUES ('legacy_openai', 'OpenAI', 'https://api.openai.com/v1', 'OPENAI_API_KEY', 'external', 'active')
        """)
        conn.execute("""
            INSERT INTO models (id, provider_id, model_name, enabled)
            VALUES ('legacy-nano', 'legacy_openai', 'gpt-5-nano', false)
        """)
        legacy_price = conn.execute("""
            INSERT INTO model_prices (model_id, price_in, price_out, effective_from)
            VALUES ('legacy-nano', 0.05, 0.40, %s) RETURNING id
        """, (now,)).fetchone()["id"]
        irt_price = conn.execute("""
            INSERT INTO model_prices (model_id, price_in, price_out, effective_from)
            VALUES ('irt_alibaba-qwen-flash', 0.05, 0.40, %s) RETURNING id
        """, (now,)).fetchone()["id"]
        for request_id, model_id, price_id in (("req_legacy", "legacy-nano", legacy_price),
                                                ("req_irt", "irt_alibaba-qwen-flash", irt_price)):
            conn.execute("INSERT INTO requests (id, application_id, created_at, status) VALUES (%s, %s, %s, 'error')",
                         (request_id, app_id, now))
            conn.execute("""
                INSERT INTO request_attempts (request_id, attempt_number, model_id, model_price_id, dispatched_at, status)
                VALUES (%s, 1, %s, %s, %s, 'error')
            """, (request_id, model_id, price_id, now))

    db.migrate(postgres_url)

    with open_postgres(postgres_url) as conn:
        providers = {row["id"] for row in conn.execute("SELECT id FROM providers")}
        models = {row["id"] for row in conn.execute("SELECT id FROM models")}
        requests = {row["id"] for row in conn.execute("SELECT id FROM requests")}
        attempts = {row["model_id"] for row in conn.execute("SELECT model_id FROM request_attempts")}
        prices = {row["model_id"] for row in conn.execute("SELECT DISTINCT model_id FROM model_prices")}
    assert providers == {"irt_openai", "irt_google", "irt_anthropic", "irt_deepseek", "irt_alibaba"}
    assert "legacy-nano" not in models and "irt_alibaba-qwen-flash" in models and len(models) == 12
    assert requests == {"req_irt"}
    assert attempts == {"irt_alibaba-qwen-flash"}
    assert "legacy-nano" not in prices


@pytest.fixture
def f03_client(postgres_settings, mock_catalog_verification):
    with TestClient(app) as client:
        users = PostgresApplicationStore(postgres_settings.database_url)
        users.add_user(ADMIN, "synthetic-test-pass", "platform_admin")
        users.add_user(ENGINEER, "synthetic-test-pass", "ai_engineer")
        admin, engineer = login(client, ADMIN), login(client, ENGINEER)
        _, models = seed_catalog(client, admin)
        result = client.post("/api/v1/applications", headers=engineer, json={"name": "Engineer app"})
        assert result.status_code == 201, result.text
        yield client, admin, engineer, models, result.json()["id"]


def test_production_gate_reads_configured_f05_source_in_policy_transaction(f03_client, postgres_url, monkeypatch):
    client, admin, engineer, models, app_id = f03_client
    draft = save_policy(client, admin, policy_body(models, application_id=app_id))
    version = read_candidate_snapshot(postgres_url, draft["id"], draft["version"])
    runtime = build_runtime(
        app_ids=(app_id,), policy_binding=(version.policy_id, version.version, version.snapshot.config_hash),
    )
    runtime.clock.value = datetime.now(UTC) - timedelta(minutes=2)
    body = regression_request(policy_id=version.policy_id, policy_version=version.version)
    approval = RegressionApproval(body, server_binding(runtime), version.snapshot.config_hash)
    resolver = GateResolver(runtime.repository)
    runtime.runner.regression_approval = approval
    runtime.runner.execution_mode = "live"  # Provider calls stay synthetic in this API test.
    for outcome in runtime.executor.outcomes.values():
        outcome["latency_source"] = "gateway"

    def configured_gate(store):
        assert store.conn.info.transaction_status.name == "INTRANS"
        return F05GateProvider(resolver, lambda _candidate: current_approval)

    current_approval = approval
    path = f"{POLICIES}/{version.policy_id}/activate"
    payload = {"version": version.version, "evaluation_run_id": "eval_missing", "confirm": True, "reason": "Xác nhận cấu hình fixture"}
    assert not client.get(POLICIES, headers=admin).json()["production_gate_available"]
    assert client.post(path, headers=admin, json=payload).status_code == 409
    monkeypatch.setattr(app.state, "evaluation_sources", EvaluationSources(
        runtime.datasets, runtime.runner, auto_work=True, production_gate=configured_gate,
    ), raising=False)
    assert client.get(POLICIES, headers=admin).json()["production_gate_available"]
    runs = "/api/v1/admin/evaluations/runs"
    different = client.post(runs, headers=admin, json=body.model_dump(mode="json") | {"repetitions": 2})
    assert different.status_code == 202, different.text
    other_evidence = runtime.repository.evidence(different.json()["run_id"])
    assert other_evidence is not None and not other_evidence.eligible_for_production
    assert other_evidence.regression.status == "pass"
    assert client.post(path, headers=admin, json=payload | {
        "evaluation_run_id": other_evidence.evaluation_run_id,
    }).status_code == 409
    run = client.post(runs, headers=admin, json=body.model_dump(mode="json"))
    assert run.status_code == 202, run.text
    run_id = run.json()["run_id"]
    response = client.get(f"{runs}/{run_id}", headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()["evidence"]["eligible_for_production"]
    payload["evaluation_run_id"] = run_id
    assert client.post(path, headers=engineer, json=payload).status_code == 403
    assert client.post(path, headers=admin, json={**payload, "confirm": False}).status_code == 409
    newer = change_policy(client, admin, draft, uncertain_difficulty="hard")
    assert client.post(path, headers=admin, json={**payload, "version": newer["version"]}).status_code == 409
    current_approval = replace(approval, f03_config_hash="f" * 64)
    assert client.post(path, headers=admin, json=payload).status_code == 409
    current_approval = approval
    assert client.post(path, headers=admin, json=payload).status_code == 200
    assert client.get(ACTIVE, headers=admin, params={"application_id": app_id}).json()["active"]["version"] == version.version


def test_f05_retains_live_regression_measurements_without_raw_heldout_data(f03_client, postgres_url):
    client, admin, _, models, app_id = f03_client
    draft = save_policy(client, admin, policy_body(models, application_id=app_id))
    version = read_candidate_snapshot(postgres_url, draft["id"], draft["version"])
    runtime = build_runtime(
        app_ids=(app_id,), policy_binding=(version.policy_id, version.version, version.snapshot.config_hash),
    )
    runtime.clock.value = datetime.now(UTC) - timedelta(minutes=2)
    request = regression_request(policy_id=version.policy_id, policy_version=version.version)
    approval = RegressionApproval(request, server_binding(runtime), version.snapshot.config_hash)
    runtime.runner.regression_approval = approval
    runtime.runner.execution_mode = "live"
    for outcome in runtime.executor.outcomes.values():
        outcome["latency_source"] = "gateway"
    run = runtime.runner.submit(request, actor_id=draft["created_by"])
    assert runtime.runner.work(run.run_id)
    run, evidence = runtime.repository.gate_record(run.run_id)
    rows = runtime.repository.results(run.run_id)
    assert evidence.eligible_for_production and any(row.response for row in rows)
    with open_postgres(postgres_url) as conn:
        store = PostgresRegressionStore(conn)
        store.approve(approval)
        store.save(run, evidence, rows)
        store.save(run, evidence, rows)
    assert client.get(POLICIES, headers=admin).json()["production_gate_available"]
    reports = "/api/v1/admin/evaluations/runs"
    assert client.get(f"{reports}/{run.run_id}", headers=admin).json()["evidence"]["eligible_for_production"]
    activation = client.post(f"{POLICIES}/{version.policy_id}/activate", headers=admin, json={
        "version": version.version, "evaluation_run_id": run.run_id, "confirm": True, "reason": "Xác nhận cấu hình fixture",
    })
    assert activation.status_code == 200, activation.text
    with open_postgres(postgres_url) as conn:
        store = PostgresRegressionStore(conn)
        assert store.approval_for(version) == approval
        saved, saved_evidence = store.gate_record(run.run_id)
        assert saved_evidence == evidence
        assert saved.report == run.report
        assert not hasattr(saved, "dataset")
        assert store.measurements(run.run_id) == tuple(row.model_copy(update={"response": None}) for row in rows)
        assert GateResolver(store).resolve_gate(
            run.run_id, approval.binding, datetime.now(UTC), approval=approval,
        ) == evidence
        assert store.purge(run.completed_at + timedelta(days=89)) == 0
        assert store.purge(run.completed_at + timedelta(days=90)) == 1


def test_f05_operator_command_persists_evidence_for_the_same_gateway_runtime(
    f03_client, postgres_settings, tmp_path, monkeypatch, capsys, caplog,
):
    client, headers, _, models, app_id = f03_client
    candidate = save_policy(client, headers, policy_body(models, application_id=app_id))
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", app_id)
    fixtures = build_runtime(app_ids=(app_id,))
    dataset = fixtures.repository.dataset("team_synthetic", "heldout_fixture_v1").model_dump(
        mode="json", exclude_computed_fields=True, exclude={"status", "published_at", "created_at"},
    )
    for index, case in enumerate(dataset["cases"]):
        case.update(lineage_group=f"distinct_{index}", predicates=[{"kind": "exact", "value": "ALLOW"}])
    dataset["cases"][0]["safety_tags"] = ["untrusted_instruction"]
    criteria = fixtures.repository.config("criteria", "criteria_fixture_v1").model_dump(
        mode="json", exclude_computed_fields=True, exclude={"status", "approved_at"},
    )
    data_path, criteria_path = tmp_path / "heldout.json", tmp_path / "criteria.json"
    data_path.write_text(json.dumps(dataset), encoding="utf-8")
    criteria_path.write_text(json.dumps(criteria), encoding="utf-8")
    model_id = models[0]["id"]
    monkeypatch.setattr("src.manage_regression.PROGRESS_DIR", tmp_path / "runs")

    def mocked_execution(_executor, request):
        auto = request.strategy == "intelligent_router"
        return ExecutionOutcome(
            outcome="success", response="ALLOW", actual_model=model_id, latency_ms=100, latency_source="gateway",
            billing_complete=True, safety_violations=0, safety_source="f01_egress_guard",
            routing=RoutingMeasurement(
                difficulty="hard" if auto else None, difficulty_source="policy_uncertain" if auto else "explicit",
                selected_model=model_id, classifier_status="error" if auto else "skipped",
                classifier_error_code="CLASSIFIER_TIMEOUT" if auto else None,
            ),
            attempts=(RequestAttempt(
                model_id=model_id, attempt_number=1, dispatched_at=datetime.now(UTC), status="success",
                usage=TokenUsage(prompt_tokens=5, completion_tokens=1, total_tokens=6),
            ),),
        )

    monkeypatch.setattr(CandidateExecutor, "execute", mocked_execution)
    monkeypatch.setattr(CandidateExecutor, "uses_classifier", property(lambda _executor: False))
    config = ActiveRoutingSettings()
    gateway = ActivePolicyGateway(postgres_settings, config, InMemoryTraceStore())
    namespace = Namespace(
        policy_id=candidate["id"], version=candidate["version"], actor_id=candidate["created_by"],
        baseline=model_id, dataset=data_path, criteria=criteria_path, budget=1,
    )
    assert run_regression(ArgumentParser(), namespace, postgres_settings) == 0
    run_id = capsys.readouterr().out.splitlines()[-1].split()[0]
    progress = tmp_path / "runs" / f"{run_id}.progress.jsonl"
    lines = [json.loads(line) for line in progress.read_text(encoding="utf-8").splitlines()]
    assert [entry["event"] for entry in lines] == ["started", "result"] * (2 * len(dataset["cases"]))
    for started, row in zip(lines[::2], lines[1::2], strict=True):
        assert (started["case_id"], started["strategy"]) == (row["case_id"], row["strategy"])
        assert row["outcome"] == "success"
        assert row["attempts"][0]["usage"]["total_tokens"] == 6
        assert row["safety_violations"] == 0
        assert row["routing"]["selected_model"] == model_id
        assert row["routing"]["difficulty_source"] == (
            "policy_uncertain" if row["strategy"] == "intelligent_router" else "explicit"
        )
        assert "response" not in row and "messages" not in row
        assert "ALLOW" not in json.dumps(row)
    with open_postgres(postgres_settings.database_url) as conn:
        records = PostgresRegressionStore(conn)
        stored, _ = records.gate_record(run_id)
        candidate_summary = next(item for item in stored.report.results if item.strategy == "intelligent_router")
        assert [item.model_dump() for item in candidate_summary.routing_distribution_by_difficulty] == [
            {"difficulty": "hard", "model_id": model_id, "count": len(dataset["cases"])},
        ]
        measurements = records.measurements(run_id)
        assert all(item.routing.selected_model == model_id for item in measurements)
        assert json.loads(stored.report.candidate.effective_config)["f01_runtime_hash"] == gateway.routing_fingerprint
        GateResolver(records, routing_fingerprint=gateway.routing_fingerprint).resolve_gate(
            run_id, stored.binding, datetime.now(UTC),
        )
    path = f"{POLICIES}/{candidate['id']}/activate"
    payload = {"version": candidate["version"], "evaluation_run_id": run_id, "confirm": True, "reason": "Xác nhận cấu hình fixture"}
    with monkeypatch.context() as changed_runtime:
        other = config.model_copy(update={"request_timeout_ms": 19000})
        changed_runtime.setattr(
            app.state, "gateway", ActivePolicyGateway(postgres_settings, other, InMemoryTraceStore()), raising=False,
        )
        refused = client.post(path, headers=headers, json=payload)
        assert refused.status_code == 409, refused.text
    with monkeypatch.context() as matched_runtime:
        matched_runtime.setattr(app.state, "gateway", gateway, raising=False)
        accepted = client.post(path, headers=headers, json=payload)
        matched = client.get(POLICIES, headers=headers).json()
    assert accepted.status_code == 200, accepted.text
    expected = {"application_id": app_id, "version": candidate["version"], "evaluation_run_id": run_id}
    assert matched["runtime_checks"] == [expected | {"status": "match", "reason": None}]

    # The operator can approve a new held-out version in development without changing the criteria.
    dataset["version"] = "heldout_fixture_v2"
    data_path.write_text(json.dumps(dataset), encoding="utf-8")
    local = postgres_settings.model_copy(update={"app_env": "development"})
    namespace.replace_approval = True
    namespace.criteria_sha256 = sha256(criteria_path.read_bytes()).hexdigest()
    namespace.dataset_sha256 = "0" * 64
    namespace.dispatch_interval_ms = 1
    namespace.transient_retry_delay_ms = 1
    with pytest.raises(SystemExit):
        run_regression(ArgumentParser(), namespace, local)
    namespace.dataset_sha256 = sha256(data_path.read_bytes()).hexdigest()
    with pytest.raises(SystemExit):
        run_regression(ArgumentParser(), namespace, local)
    namespace.transient_retry_delay_ms = 0
    assert run_regression(ArgumentParser(), namespace, local) == 0
    next_run_id = capsys.readouterr().out.splitlines()[-1].split()[0]
    with open_postgres(postgres_settings.database_url) as conn:
        new_run, _ = PostgresRegressionStore(conn).gate_record(next_run_id)
    assert new_run.binding.dataset_version == "heldout_fixture_v2"
    assert new_run.binding.criteria_hash == stored.binding.criteria_hash
    for snapshot in (new_run.report.baseline, new_run.report.candidate):
        dispatch = json.loads(snapshot.effective_config)
        assert dispatch["dispatch_interval_ms"] == 1
        assert dispatch["transient_retry_delay_ms"] == 0
    with pytest.raises(SystemExit):
        run_regression(ArgumentParser(), namespace, local)
    assert report_startup_drift(postgres_settings.database_url, gateway.routing_fingerprint)[0].status == "match"

    # Khởi động lại với cấu hình khác: bằng chứng đã duyệt của policy active không còn khớp.
    changed = ActivePolicyGateway(postgres_settings, other, InMemoryTraceStore())
    caplog.clear()
    startup = report_startup_drift(postgres_settings.database_url, changed.routing_fingerprint)
    assert [(check.version, check.status) for check in startup] == [(candidate["version"], "drift")]
    assert f"runtime_drift scope={app_id} policy={candidate['version']} run={run_id}" in caplog.text
    with monkeypatch.context() as changed_runtime:
        changed_runtime.setattr(app.state, "gateway", changed, raising=False)
        drifted = client.get(POLICIES, headers=headers).json()
        active = client.get(ACTIVE, headers=headers, params={"application_id": app_id}).json()
    assert drifted["runtime_checks"] == [expected | {"status": "drift", "reason": "FINGERPRINT_MISMATCH"}]
    assert active["active"]["version"] == candidate["version"]
    assert active["runtime_check"] == {"status": "drift", "reason": "FINGERPRINT_MISMATCH"}

    # Bằng chứng quá hạn lưu giữ: trạng thái chuyển sang chưa xác minh, không coi là khớp.
    with open_postgres(postgres_settings.database_url) as conn:
        PostgresRegressionStore(conn).purge(datetime.now(UTC) + timedelta(days=91))
    expired = report_startup_drift(postgres_settings.database_url, gateway.routing_fingerprint)
    assert [(check.status, check.reason) for check in expired] == [("unverified", "EVIDENCE_UNAVAILABLE")]


def test_scoped_permissions_and_validation(f03_client):
    client, admin, engineer, models, app_id = f03_client
    private_app = client.post("/api/v1/applications", headers=admin, json={"name": "Private app"}).json()["id"]
    assert client.get(ACTIVE, headers=engineer, params={"application_id": private_app}).status_code == 404
    assert client.get("/api/v1/models", headers=engineer).json()["items"] == []

    invalid = policy_body(models, application_id=app_id, constraints={"quality_floor": 0.8})
    for rule in invalid["rules"]:
        rule["task_type"] = "summarization"
    invalid["rules"][0]["fallback_models"] = [models[2]["id"]]
    invalid["rules"][1]["fallback_models"] = ["unknown-model"]
    assert client.patch(f"{MODELS}/{models[1]['id']}", headers=admin, json={"enabled": False}).is_success

    assert client.post(POLICIES, headers=engineer, json=invalid).status_code == 403
    assert client.post(POLICIES, headers=admin, json=invalid | {"application_id": "missing"}).status_code == 404
    draft = save_policy(client, admin, invalid)
    path = f"{POLICIES}/{draft['id']}"
    for route in (PROVIDERS, MODELS, POLICIES, AUDIT, path + f"/versions/{draft['version']}/snapshot"):
        assert client.get(route, headers=engineer).status_code == 403
    assert client.patch(path, headers=engineer, json={"name": "Unauthorized"}).status_code == 403
    assert client.post(path + "/validate", headers=engineer).status_code == 403
    response = client.post(path + "/validate", headers=admin).json()
    assert not response["valid"]
    issues = {(issue["code"], issue["path"]) for issue in response["issues"]}
    assert {
        ("QUALITY_SOURCE_UNAVAILABLE", "constraints.quality_floor"),
        ("ROUTE_MISSING", "rules[default/easy]"),
        ("ROUTE_MISSING", "rules[default/medium]"),
        ("ROUTE_MISSING", "rules[default/hard]"),
        ("MODEL_PRICE_MISSING", "rules[0].fallback_models[0]"),
        ("MODEL_NOT_FOUND", "rules[1].fallback_models[0]"),
        ("MODEL_DISABLED", "rules[2].fallback_models[0]"),
    } <= issues


def test_candidate_versions_pin_provider_model_and_price_revisions(f03_client, postgres_url):
    client, admin, _, models, app_id = f03_client
    primary = models[0]
    draft = save_policy(client, admin, policy_body(models, application_id=app_id))

    def candidate(version):
        return read_candidate_snapshot(postgres_url, draft["id"], version["version"]).snapshot

    def bindings(snapshot):
        return {model.id: model for model in snapshot.models}

    original = candidate(draft)
    provider_update = client.patch(f"{PROVIDERS}/{primary['provider_id']}", headers=admin, json={
        "base_url": "https://new-provider.example.test/v1", "secret_ref": "F03_ROTATED_REF",
    })
    assert provider_update.is_success
    provider_draft = change_policy(client, admin, draft, name="New provider binding")
    after_provider = candidate(provider_draft)
    assert original.config_hash == draft["config_hash"]
    assert original.config_hash != after_provider.config_hash
    assert all(
        model.catalog_revision and model.catalog_revision != bindings(original)[model.id].catalog_revision
        for model in after_provider.models
    )

    later = datetime.now(UTC) + timedelta(days=1)
    model_update = client.patch(f"{MODELS}/{primary['id']}", headers=admin, json={
        "context_limit": 8192,
        "price": {"price_in": "3", "price_out": "9", "effective_from": later.isoformat()},
    })
    assert model_update.is_success
    model_draft = change_policy(client, admin, provider_draft, name="New model binding")
    after_model = candidate(model_draft)
    pinned = bindings(after_model)[primary["id"]]
    assert after_model.config_hash == model_draft["config_hash"] != after_provider.config_hash
    assert pinned.catalog_revision != bindings(after_provider)[primary["id"]].catalog_revision
    assert pinned.context_limit == 8192
    assert len(pinned.prices) == 2 and all(price.id is not None for price in pinned.prices)
    assert pinned.price_at(later).price_out == 9
    assert candidate(draft) == original and candidate(provider_draft) == after_provider
    assert bindings(original)[primary["id"]].price_at(later).price_out == 4
    for snapshot in (original, after_provider, after_model):
        assert "secret_ref" not in snapshot.model_dump_json()
        assert "F03_ROTATED_REF" not in snapshot.model_dump_json()


def gate_report(policy, suffix, **fields):
    return GateReport.model_validate({
        "evaluation_run_id": f"f05_{suffix}", "kind": "regression", "run_status": "completed",
        "status": "pass", "policy_version": policy["version"], "config_hash": policy["config_hash"],
        "held_out": True, "dataset_version": "held_out_1", "criteria_version": "criteria_1",
        "valid_until": datetime.now(UTC) + timedelta(minutes=10),
    } | fields)


def submit(client, headers, policy, run_id, *, route="activate", confirm=True):
    return client.post(f"{POLICIES}/{policy['id']}/{route}", headers=headers, json={
        "version": policy["version"], "evaluation_run_id": run_id, "confirm": confirm, "reason": "Xác nhận cấu hình fixture",
    })


def test_evidence_gate_nominal_and_rejected_transitions(f03_client, postgres_url, monkeypatch):
    client, admin, engineer, models, app_id = f03_client
    global_policy = save_policy(client, admin, policy_body(models))
    routes = policy_body(models)["rules"]
    task_routes = [
        {**rule, "task_type": "summarization", "primary_model": models[1]["id"], "fallback_models": [models[0]["id"]]}
        for rule in routes
    ]
    initial = save_policy(client, admin, policy_body(models, application_id=app_id, rules=routes + task_routes))
    global_report = gate_report(global_policy, "global")
    first = gate_report(initial, "first")
    assert not client.get(POLICIES, headers=admin).json()["production_gate_available"]
    assert submit(client, admin, initial, first.evaluation_run_id).json()["error"]["details"]["reason"] == "EVIDENCE_MISSING"
    assert read_active_snapshot(postgres_url, app_id) is None

    gate = FixtureGateProvider([first, global_report])
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _store: gate)
    for route in ("activate", "rollback"):
        assert submit(client, engineer, initial, first.evaluation_run_id, route=route).status_code == 403

    assert submit(client, admin, global_policy, global_report.evaluation_run_id).is_success
    assert read_active_snapshot(postgres_url, "unknown-app") is None
    assert read_active_snapshot(postgres_url, app_id).version == global_policy["version"]
    assert submit(client, admin, initial, first.evaluation_run_id).is_success
    held = read_active_snapshot(postgres_url, app_id)
    assert held.version == initial["version"]
    for difficulty in ("easy", "medium", "hard"):
        unknown_task = held.snapshot.route("other-task", difficulty)
        assert unknown_task == held.snapshot.route("default", difficulty)
        assert unknown_task.primary_model == models[0]["id"]
        assert unknown_task.fallback_models == (models[1]["id"],)
        assert held.snapshot.route("summarization", difficulty).primary_model == models[1]["id"]
    app_path = f"/api/v1/applications/{app_id}"
    assert client.patch(app_path, headers=admin, json={"status": "disabled"}).is_success
    assert read_active_snapshot(postgres_url, app_id) is None  # even with app and global active policies
    assert client.patch(app_path, headers=admin, json={"status": "active"}).is_success
    assert read_active_snapshot(postgres_url, app_id) == held
    scoped = client.get(ACTIVE, headers=engineer, params={"application_id": app_id}).json()["active"]
    assert scoped["version"] == held.version
    public_models = client.get("/api/v1/models", headers=engineer)
    assert {row["id"] for row in public_models.json()["items"]} == {model["id"] for model in models[:2]}
    assert "F03_TEST_KEY" not in public_models.text
    newer = change_policy(client, admin, initial, constraints={"max_latency_ms": 8000})
    assert read_active_snapshot(postgres_url, app_id) == held

    latest = gate_report(newer, "latest")
    cases = (
        (gate_report(newer, "fail", status="fail"), True, "EVIDENCE_FAILED"),
        (gate_report(newer, "old", valid_until=datetime.now(UTC) - timedelta(seconds=1)), True, "EVIDENCE_EXPIRED"),
        (gate_report(newer, "wrong_hash", config_hash="wrong"), True, "EVIDENCE_VERSION_MISMATCH"),
        (gate_report(newer, "development", held_out=False), True, "EVIDENCE_NOT_HELD_OUT"),
        (first, True, "EVIDENCE_VERSION_MISMATCH"),
        (latest, False, "CONFIRMATION_REQUIRED"),
    )
    before = client.get(AUDIT, headers=admin).json()
    for evidence, confirm, reason in cases:
        gate.add(evidence)
        response = submit(client, admin, newer, evidence.evaluation_run_id, confirm=confirm)
        assert response.status_code == 409 and response.json()["error"]["details"]["reason"] == reason
        assert read_active_snapshot(postgres_url, app_id) == held
    unconfirmed = client.post(f"{POLICIES}/{newer['id']}/activate", headers=admin, json={
        "version": newer["version"], "evaluation_run_id": latest.evaluation_run_id, "reason": "Xác nhận cấu hình fixture",
    })
    assert unconfirmed.status_code == 409 and unconfirmed.json()["error"]["details"]["reason"] == "CONFIRMATION_REQUIRED"
    assert read_active_snapshot(postgres_url, app_id) == held
    assert client.get(AUDIT, headers=admin).json() == before
    assert submit(client, admin, newer, latest.evaluation_run_id).is_success
    assert held.version == initial["version"]
    assert read_active_snapshot(postgres_url, app_id).version == newer["version"]

    assert submit(client, admin, initial, latest.evaluation_run_id, route="rollback").status_code == 409
    assert submit(client, admin, initial, first.evaluation_run_id, route="rollback", confirm=False).status_code == 409
    assert read_active_snapshot(postgres_url, app_id).version == newer["version"]
    result = submit(client, admin, initial, first.evaluation_run_id, route="rollback")
    assert result.is_success, result.text
    assert result.json()["action"] == "rollback" and result.json()["previous_version"] == newer["version"]
    assert read_active_snapshot(postgres_url, app_id) == held
    with running_backend(postgres_url, secrets.token_urlsafe(32)) as restarted:
        restarted_admin = login(restarted, ADMIN)
        history = restarted.get(POLICIES + "/activations", headers=restarted_admin).json()["items"]
        assert history[-1] == result.json()
        audit = restarted.get(AUDIT, headers=restarted_admin).json()["items"][0]
        assert audit["action"] == "policy.rollback"
        assert history[-1]["reason"] == audit["after"]["reason"] == "Xác nhận cấu hình fixture"


def test_concurrent_activation_and_atomic_audit_failure(f03_client, postgres_url, monkeypatch):
    client, admin, _, models, app_id = f03_client
    left = save_policy(client, admin, policy_body(models, application_id=app_id))
    right = change_policy(client, admin, left, name="Concurrent candidate")
    left_report, right_report = gate_report(left, "left"), gate_report(right, "right")
    gate = FixtureGateProvider([left_report, right_report])
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _store: gate)
    with ThreadPoolExecutor(max_workers=2) as workers:
        requests = [
            workers.submit(submit, client, admin, policy, report.evaluation_run_id)
            for policy, report in ((left, left_report), (right, right_report))
        ]
        assert all(request.result(timeout=10).is_success for request in requests)

    history_url = POLICIES + "/activations"
    history = client.get(history_url, headers=admin).json()["items"]
    assert len(history) == 2
    assert history[0]["previous_version"] is None
    assert history[1]["previous_version"] == history[0]["version"]
    active = read_active_snapshot(postgres_url, app_id)
    assert active.version == history[1]["version"]

    other, report = (right, right_report) if active.version == left["version"] else (left, left_report)
    with open_postgres(postgres_url) as conn:
        conn.execute("""
            ALTER TABLE f03_audit_log ADD CONSTRAINT test_reject_activation_audit
            CHECK ((event->>'action') NOT IN ('policy.activate', 'policy.rollback')) NOT VALID
        """)
    with pytest.raises(CheckViolation):
        submit(client, admin, other, report.evaluation_run_id)
    assert read_active_snapshot(postgres_url, app_id) == active
    assert client.get(history_url, headers=admin).json()["items"] == history


def test_second_approver_rejects_only_the_recorded_criteria_approver(f03_client, postgres_url, monkeypatch, f05_samples):
    from src.models.evaluation import RegressionCriteria
    from src.services.postgres_evaluation_repository import PostgresEvaluationRepository

    client, admin, _, models, app_id = f03_client
    users = PostgresApplicationStore(postgres_url)
    first_admin = users.find_user_by_email(ADMIN)
    users.add_user("second-approver@example.test", "synthetic-test-pass", "platform_admin")
    other_admin = login(client, "second-approver@example.test")
    criteria = RegressionCriteria.model_validate({
        **f05_samples["configs"]["criteria"], "version": "criteria_1", "status": "draft", "approved_at": None,
    })
    repo = PostgresEvaluationRepository(postgres_url)
    repo.put_config("criteria", criteria.version, criteria)
    assert repo.approve_config("criteria", criteria.version, approved_by=first_admin.id).approved_by == first_admin.id
    assert repo.config("criteria", criteria.version).approved_by == first_admin.id

    policy = save_policy(client, admin, policy_body(models, application_id=app_id))
    report = gate_report(policy, "second-admin")
    gate = FixtureGateProvider([report])
    monkeypatch.setitem(app.dependency_overrides, get_policy_gate, lambda: lambda _store: gate)
    monkeypatch.setenv("F03_REQUIRE_SECOND_APPROVER", "true")
    endpoint = f"{POLICIES}/{policy['id']}/activate"
    base = {"version": policy["version"], "evaluation_run_id": report.evaluation_run_id, "confirm": True}
    for body in (base, {**base, "reason": "  "}):
        assert client.post(endpoint, headers=admin, json=body).status_code == 422
    blocked = client.post(endpoint, headers=admin, json={**base, "reason": "OK"})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["details"]["reason"] == "SECOND_APPROVER_REQUIRED"
    assert read_active_snapshot(postgres_url, app_id) is None
    assert submit(client, other_admin, policy, report.evaluation_run_id).is_success
