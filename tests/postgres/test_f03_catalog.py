"""F03 management, policy consumers and activation on a real database."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation

from src import db
from src.api.admin_policy import get_policy_gate
from src.db import open_postgres
from src.main import app
from src.models.policy import GateReport
from src.services.activation import FixtureGateProvider
from src.services.live_demo import LiveDemoSettings
from src.services.local_catalog import demo_binding, load_demo_catalog, seed_demo_catalog
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_store import read_active_snapshot, read_candidate_snapshot
from tests.fixtures.f03_catalog import SUCCESS_FIXTURE_APP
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
        assert client.get(PROVIDERS, headers=admin).json()["items"] == [provider]
        assert client.get(MODELS, headers=admin).json()["items"] == models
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
    application = users.create_app(admin_user, "Develop demo app", None)
    key, raw_key = users.create_key(application, "Develop integration")
    config = LiveDemoSettings(_env_file=None, app_id=application.id, model="develop-demo-model",
                              price_in="0.05", price_out="0.40")
    demo_version = seed_demo_catalog(postgres_url, config, ADMIN)
    develop_demo, _ = load_demo_catalog(postgres_url, config)

    with running_backend(postgres_url, secrets.token_urlsafe(32), app_factory=SUCCESS_FIXTURE_APP) as client:
        after = migration_state(postgres_url)
        assert F03_MIGRATION in after
        assert {name: after[name] for name in before} == before
        assert users.get_app(application.id) == application
        assert users.resolve_key(raw_key).key_id == key.id
        assert load_demo_catalog(postgres_url, config)[0] == develop_demo

        admin = login(client, ADMIN)
        models = client.get(MODELS, headers=admin).json()["items"]
        assert [model["model_name"] for model in models] == ["develop-demo-model"]
        assert models[0]["prices"][0]["price_in"] == "0.05"
        assert client.get(POLICIES, headers=admin).json()["items"] == []
        assert read_candidate_snapshot(postgres_url, demo_binding(config)[1], demo_version) is None
        assert read_active_snapshot(postgres_url, application.id) is None
        _, managed_models = seed_catalog(client, admin)
        draft = save_policy(client, admin, policy_body(managed_models, application_id=application.id))
        assert read_candidate_snapshot(postgres_url, draft["id"], draft["version"]).seq == 2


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
        "version": policy["version"], "evaluation_run_id": run_id, "confirm": confirm,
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
        "version": newer["version"], "evaluation_run_id": latest.evaluation_run_id,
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
        assert restarted.get(AUDIT, headers=restarted_admin).json()["items"][0]["action"] == "policy.rollback"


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
