"""Exercise the real F03 activation HTTP endpoint with an isolated fixture adapter."""

from fastapi.testclient import TestClient
from starlette.datastructures import State

from src.api.admin_policy import PolicyServices, get_policy_services
from src.api.deps import get_store
from src.api.evaluations import EvaluationSources
from src.main import app
from src.models.policy import Actor, ModelCreate, PolicyDraft, PolicyUpdate, PriceInput, ProviderCreate
from src.services.applications import seed_store
from src.services.evaluation_gate import GateResolver, RegressionApproval
from src.services.f03_evidence import F05GateProvider
from src.services.policy_store import PolicyStore
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier
from tests.fixtures.f05.f03_gate import FixtureF03Gate, server_binding
from tests.fixtures.f05.runtime import FixtureClock, build_runtime, regression_request


def create_candidate(services, actor):
    provider = services.catalog.create_provider(
        actor, ProviderCreate(name="Fixture", base_url="https://fixture.invalid", secret_ref="FIXTURE_KEY"),
    )
    for model_id in ("model_strong", "model_balanced"):
        model = services.catalog.create_model(actor, ModelCreate(
            provider_id=provider.id, model_name=model_id, price=PriceInput(price_in="8", price_out="12"),
        ))
        services.store.models[model_id] = services.store.models.pop(model.id).model_copy(update={"id": model_id})
    return services.policies.create_policy(actor, PolicyDraft.model_validate({
        "name": "Fixture candidate",
        "application_id": "app_001",
        "rules": [
            {"difficulty": difficulty, "primary_model": primary, "fallback_models": [fallback]}
            for difficulty, primary, fallback in (
                ("easy", "model_balanced", "model_strong"),
                ("medium", "model_strong", "model_balanced"),
                ("hard", "model_strong", "model_balanced"),
            )
        ],
    }))


def test_f02_admin_reads_f05_report_and_f03_requires_valid_evidence_and_confirmation(monkeypatch):
    store = seed_store()
    user = store.find_user_by_email("admin@example.test")
    actor = Actor(id=user.id, role="platform_admin")
    gate = FixtureF03Gate()
    services = PolicyServices(store=PolicyStore(clock=FixtureClock()), gate=gate, verifier=SuccessfulCatalogVerifier())
    candidate = create_candidate(services, actor)
    newer = services.policies.update_policy(actor, candidate.policy_id, PolicyUpdate(uncertain_difficulty="hard"))
    monkeypatch.setattr(app, "state", State())
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: services)

    with TestClient(app) as client:
        login = client.post("/api/v1/auth/login", json={"email": user.email, "password": "admin-pass-123"})
        assert login.status_code == 200, login.text
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        prefix = "/api/v1/admin/evaluations/runs"
        activate = f"/api/v1/admin/routing-policies/{candidate.policy_id}/activate"

        def activation(version, run_id, confirm):
            return client.post(activate, headers=headers, json={
                "version": version, "evaluation_run_id": run_id, "confirm": confirm, "reason": "Xác nhận cấu hình fixture",
            })

        def rejected(version, run_id, reason, *, confirm=True):
            previous = services.activation.get_active_snapshot()
            history = services.activation.history(actor)
            response = activation(version, run_id, confirm)
            assert response.status_code == 409, response.text
            assert response.json()["error"]["details"]["reason"] == reason
            assert services.activation.get_active_snapshot() == previous
            assert services.activation.history(actor) == history

        def run_eval(version, scenario="pass"):
            previous = services.activation.get_active_snapshot("app_001")
            runtime = build_runtime(
                scenario=scenario, app_ids=("app_001",),
                policy_binding=(version.policy_id, version.version, version.snapshot.config_hash),
            )
            gate.add_source(runtime, version)
            app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)
            request = regression_request(policy_id=version.policy_id, policy_version=version.version)
            created = client.post(prefix, headers=headers, json=request.model_dump(mode="json"))
            assert created.status_code == 202, created.text
            run_id = created.json()["run_id"]
            response = client.get(f"{prefix}/{run_id}", headers=headers)
            assert response.status_code == 200, response.text
            report = response.json()
            assert report["regression"]["status"] == scenario
            assert report["evidence"]["binding"]["policy_version"] == version.version
            assert report["evidence"]["eligible_for_production"] is False
            assert services.activation.get_active_snapshot("app_001") == previous
            return runtime, run_id

        rejected(candidate.version, "eval_missing", "EVIDENCE_MISSING")
        _, fail_id = run_eval(candidate, "fail")
        rejected(candidate.version, fail_id, "EVIDENCE_FAILED")
        _, insufficient_id = run_eval(candidate, "insufficient_data")
        rejected(candidate.version, insufficient_id, "EVIDENCE_INSUFFICIENT")
        expired_runtime, expired_id = run_eval(candidate)
        expired_runtime.clock.advance(3_600_000)
        rejected(candidate.version, expired_id, "EVIDENCE_MISSING")
        runtime, run_id = run_eval(candidate)
        rejected(newer.version, run_id, "EVIDENCE_VERSION_MISMATCH")
        rejected(candidate.version, run_id, "CONFIRMATION_REQUIRED", confirm=False)

        # The normal F03 service has no configured eval source, even with an F05 fixture PASS.
        unconfigured = PolicyServices(store=services.store)
        monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: unconfigured)
        rejected(candidate.version, run_id, "EVIDENCE_MISSING")

        approval = RegressionApproval(
            regression_request(policy_id=candidate.policy_id, policy_version=candidate.version),
            server_binding(runtime), candidate.snapshot.config_hash,
        )
        production_gate = F05GateProvider(GateResolver(runtime.repository), lambda _candidate: approval)
        production = PolicyServices(store=services.store, gate=production_gate)
        monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: production)
        with monkeypatch.context() as clock_patch:
            clock_patch.setattr(services.store, "clock", runtime.clock)
            rejected(candidate.version, run_id, "NON_PRODUCTION_SOURCE")

        monkeypatch.setitem(app.dependency_overrides, get_policy_services, lambda: services)
        accepted = activation(candidate.version, run_id, True)
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["actor_id"] == actor.id
        assert services.activation.get_active_snapshot("app_001").version == candidate.version

        _, newer_id = run_eval(newer)
        updated = activation(newer.version, newer_id, True)
        assert updated.status_code == 200, updated.text
        assert updated.json()["previous_version"] == candidate.version

        runtime.repository.revoke_evidence(run_id, runtime.clock())
        rejected(candidate.version, run_id, "EVIDENCE_MISSING")
        _, rollback_id = run_eval(candidate)
        rejected(candidate.version, rollback_id, "CONFIRMATION_REQUIRED", confirm=False)
        rolled_back = activation(candidate.version, rollback_id, True)
        assert rolled_back.status_code == 200, rolled_back.text
        assert rolled_back.json()["action"] == "rollback"
        assert rolled_back.json()["previous_version"] == newer.version
        assert services.activation.get_active_snapshot("app_001").version == candidate.version
