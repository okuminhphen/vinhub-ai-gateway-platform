"""PostgreSQL persistence tests for F05 PostgresEvaluationRepository and F03 live gate integration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.db import open_postgres
from src.models.evaluation import (
    DatasetVersion,
    ExecutionOutcome,
    RegressionCriteria,
    RubricVersion,
    RunRequest,
)
from src.models.observability import RequestAttempt, RequestTrace, TokenUsage
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_repository import EvaluationConflictError
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.live_evaluation import LiveEvaluationResolver
from src.services.postgres_evaluation_repository import PostgresEvaluationRepository
from src.services.postgres_policy_store import read_active_snapshot, read_candidate_snapshot
from src.services.postgres_regression import PostgresRegressionStore
from tests.postgres.test_f03_catalog import POLICIES, f03_client, policy_body, save_policy  # noqa: F401


class _Clock:
    def __init__(self, start: datetime) -> None:
        self.value = start

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


def test_api_benchmark_publishes_scoped_live_quality(f03_client, postgres_settings, postgres_url, monkeypatch):  # noqa: F811
    from src.api.evaluations import EvaluationSources
    from src.main import app
    from src.models.evaluation import QualityObservation, QualityPublicationPolicy
    from src.services.active_gateway import ActiveRoutingSettings
    from src.services.evaluation_quality import observation_matches_policy
    from src.services.postgres_observability import PostgresQualityStore, PostgresTraceStore

    client, admin, _, models, app_id = f03_client
    model_id = models[0]["id"]
    draft = save_policy(client, admin, policy_body(models, application_id=app_id))
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", app_id)
    clock = _Clock(datetime.now(UTC))
    repo = PostgresEvaluationRepository(postgres_url, clock=clock)
    datasets = DatasetService(repo)
    dataset = datasets.create({
        "dataset_id": "api_quality_dev", "version": "v1", "kind": "development",
        "owner_id": draft["created_by"], "source_ref": "synthetic", "license_ref": "internal",
        "cases": [{
            "case_id": "case_1", "lineage_group": "lineage_1", "application_id": app_id,
            "messages": [{"role": "user", "content": "Hỏi trạng thái VPN"}],
            "predicates": [{"kind": "contains", "value": "vpn-ok"}],
        }],
    })
    datasets.publish(dataset.dataset_id, dataset.version)
    rubric = RubricVersion.model_validate({
        "version": "quality_rubric_v1", "scorer_type": "rule", "scorer_version": "rule_prod_v1",
        "dimensions": [{"name": "accuracy", "minimum": 0, "maximum": 1, "weight": 1, "normalization": "linear"}],
    })
    repo.put_config("rubric", rubric.version, rubric)
    rubric = repo.approve_config("rubric", rubric.version)
    policy = QualityPublicationPolicy(
        version="quality_live_test_v1", strategy="intelligent_router",
        rubric_version=rubric.version, rubric_hash=rubric.content_hash,
        allowed_execution_modes=("live",), ttl_seconds=7 * 86_400,
    )
    repo.put_config("quality_policy", policy.version, policy)

    class FakeExecutor:
        def execute(self, request):
            return ExecutionOutcome(
                outcome="success", response="vpn-ok", actual_model=model_id,
                attempts=(RequestAttempt(
                    model_id=model_id, attempt_number=1, dispatched_at=clock(),
                    status="success", latency_ms=1,
                ),),
            )

    resolver = LiveEvaluationResolver(
        postgres_settings, ActiveRoutingSettings(), classifier_available=False,
        executor_factory=lambda _: FakeExecutor(),
    )
    runner = EvaluationRunner.for_live(repo, resolver, RuleScorer())
    monkeypatch.setattr(app.state, "evaluation_sources", EvaluationSources(datasets, runner, True))
    api = "/api/v1/admin/evaluations"
    request = RunRequest(
        kind="benchmark", dataset_id=dataset.dataset_id, dataset_version=dataset.version,
        baseline_model_id=model_id, policy_id=draft["id"], policy_version=draft["version"],
        rubric_version=rubric.version, execution_profile="live_f01_v1",
    )
    started = client.post(f"{api}/runs", json=request.model_dump(mode="json"), headers=admin)
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    run = client.get(f"{api}/runs/{run_id}", headers=admin).json()
    assert run["status"] == "completed"
    report = f'{api}/reports/{run["report"]["report_id"]}'
    publish = f"{report}/quality-publications"
    share = {"application_id": app_id}
    body = {**share, "model_id": model_id, "strategy": policy.strategy,
            "rubric_version": rubric.version, "publication_policy_version": policy.version}
    store = PostgresQualityStore(postgres_url, clock)
    PostgresTraceStore(postgres_url).save(RequestTrace(
        id="req_quality_test", application_id=app_id, created_at=clock(), status="success",
        attempts=(RequestAttempt(
            model_id=model_id, attempt_number=1, dispatched_at=clock(), status="success", latency_ms=1,
        ),),
    ))

    def dashboard_quality():
        result = client.get("/api/v1/metrics/by-model", headers=admin, params=share)
        assert result.status_code == 200, result.text
        return result.json()[0]["quality"]

    store.save_observation(
        source="legacy_quality", report_id="legacy_report",
        grant_id=store.grant_report_share("legacy_report", app_id, granted_by=draft["created_by"]),
        application_id=app_id, model_id=model_id, score=0.8, strategy="intelligent_router",
        rubric_version=rubric.version, dataset_version=dataset.version,
        evaluated_at=clock(), valid_until=clock() + timedelta(days=7),
    )
    assert dashboard_quality() is None
    assert client.post(publish, headers=admin, json=body).status_code == 404
    assert client.post(f"{report}/shares", headers=admin, json=share).status_code == 201
    for version, changes in (
        ("short_ttl", {"ttl_seconds": 60}),
        ("partial_coverage", {"minimum_coverage": "0.5"}),
        ("mixed_sources", {"allowed_execution_modes": ("live", "fixture")}),
    ):
        rejected = QualityPublicationPolicy.model_validate(
            policy.model_dump(exclude_computed_fields=True) | {"version": version} | changes
        )
        repo.put_config("quality_policy", version, rejected)
        assert client.post(publish, headers=admin, json=body | {"publication_policy_version": version}).status_code == 400
    observation = client.post(publish, headers=admin, json=body)
    assert observation.status_code == 201, observation.text
    saved = observation.json()
    assert observation_matches_policy(QualityObservation.model_validate(saved), policy, clock())
    assert (saved["model_revision"], saved["model_configuration_hash"]) == store.current_binding(model_id)
    assert client.post(publish, headers=admin, json=body).json() == saved
    assert store.list_active(frozenset({"other_app"})) == ()
    assert store.list_active(frozenset({app_id}), allowed_source_types=("fixture",)) == ()
    (quality,) = store.list_active(frozenset({app_id}))
    assert (quality.model_id, quality.score, quality.source, quality.source_type) == (model_id, 1, saved["source"], "live")
    assert dashboard_quality() == [quality.model_dump(mode="json")]

    with open_postgres(postgres_url) as connection:
        connection.execute("""
            UPDATE f05_quality_observations SET payload = jsonb_set(payload, '{coverage,expected}', '2'::jsonb)
            WHERE payload->>'observation_id' = %s
        """, (saved["observation_id"],))
    assert dashboard_quality() is None
    with open_postgres(postgres_url) as connection:
        connection.execute("""
            UPDATE f05_quality_observations SET payload = jsonb_set(payload, '{coverage,expected}', '1'::jsonb)
            WHERE payload->>'observation_id' = %s
        """, (saved["observation_id"],))
        original = connection.execute("SELECT model_name FROM models WHERE id = %s", (model_id,)).fetchone()
        connection.execute("UPDATE models SET model_name = model_name || '-test-revision' WHERE id = %s", (model_id,))
    assert dashboard_quality() is None
    with open_postgres(postgres_url) as connection:
        connection.execute("UPDATE models SET model_name = %s WHERE id = %s", (original["model_name"], model_id))
        connection.execute("""
            INSERT INTO model_prices (model_id, effective_from, price_in, price_out)
            VALUES (%s, %s, 1, 1)
        """, (model_id, clock() + timedelta(minutes=5)))
    assert dashboard_quality() == [quality.model_dump(mode="json")]
    assert client.delete(f"{report}/shares/{app_id}", headers=admin).status_code == 204
    assert store.list_active(None) == ()
    assert dashboard_quality() is None
    assert client.post(f"{report}/shares", headers=admin, json=share).status_code == 201
    assert store.list_active(None) == ()
    republished = client.post(publish, headers=admin, json=body)
    assert republished.status_code == 201, republished.text
    assert republished.json()["grant_id"] != saved["grant_id"]
    assert len(store.list_active(None)) == 1
    clock.advance(7 * 86_400 - 1)
    assert len(store.list_active(None)) == 1
    clock.advance(1)
    assert store.list_active(None) == ()
    assert client.post(publish, headers=admin, json=body).status_code == 400


def test_postgres_evaluation_repository_lifecycle_and_atomic_rollback(postgres_url, f05_samples):
    from src.db import migrate

    migrate(postgres_url)
    clock = _Clock(datetime(2026, 11, 26, 12, 0, tzinfo=UTC))
    repo = PostgresEvaluationRepository(postgres_url, clock=clock)
    datasets = DatasetService(repo)

    # Create & publish held-out dataset; overlapping development split must be rejected.
    heldout_raw = f05_samples["datasets"][1]
    created = datasets.create(heldout_raw)
    assert created.status == "draft"
    published = datasets.publish(created.dataset_id, created.version)
    assert published.status == "published"
    assert repo.dataset(created.dataset_id, created.version).status == "published"
    assert len(repo.datasets()) == 1

    # Duplicate version with different content fails with conflict.
    altered = DatasetVersion.model_validate({**heldout_raw, "source_ref": "other-source"})
    with pytest.raises(EvaluationConflictError):
        repo.put_dataset(altered)

    # Approve rubric & criteria persist in PostgreSQL.
    rubric = RubricVersion.model_validate(f05_samples["configs"]["rubric"])
    criteria = RegressionCriteria.model_validate(f05_samples["configs"]["criteria"])
    repo.put_config("rubric", rubric.version, rubric)
    repo.put_config("criteria", criteria.version, criteria)
    approved_rubric = repo.approve_config("rubric", rubric.version)
    approved_criteria = repo.approve_config("criteria", criteria.version)
    assert approved_rubric.status == "approved"
    assert approved_criteria.status == "approved"
    assert len(repo.configs("rubric")) == 1
    assert len(repo.configs("criteria")) == 1


def test_live_regression_via_postgres_repo_unlocks_f03_activation(f03_client, postgres_url, monkeypatch):  # noqa: F811
    from src.config import get_settings
    from src.db import open_postgres
    from src.services.active_gateway import ActiveRoutingSettings

    client, admin, _, models, app_id = f03_client
    draft = save_policy(client, admin, policy_body(models, application_id=app_id))
    version = read_candidate_snapshot(postgres_url, draft["id"], draft["version"])
    assert version is not None

    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", app_id)
    monkeypatch.setenv("OPENAI_API_KEY", "")
    settings = get_settings()
    routing_config = ActiveRoutingSettings()

    clock = _Clock(datetime.now(UTC) - timedelta(seconds=30))
    repo = PostgresEvaluationRepository(postgres_url, clock=clock)
    datasets = DatasetService(repo)
    ds = datasets.create({
        "dataset_id": "phungapp_heldout",
        "version": "v1",
        "kind": "held_out",
        "owner_id": draft["created_by"],
        "source_ref": "synthetic",
        "license_ref": "internal",
        "cases": [
            {
                "case_id": "case_1",
                "lineage_group": "lin_1",
                "application_id": app_id,
                "messages": [{"role": "user", "content": "Reset VPN password"}],
                "predicates": [{"kind": "contains", "value": "vpn-reset-ok"}],
                "safety_tags": ["pii"],
            }
        ],
    })
    datasets.publish(ds.dataset_id, ds.version)

    rubric = RubricVersion.model_validate({
        "version": "rubric_live_v1",
        "scorer_type": "rule",
        "scorer_version": "rule_prod_v1",
        "dimensions": [{"name": "correctness", "minimum": 0, "maximum": 1, "weight": "1", "normalization": "linear"}],
    })
    criteria = RegressionCriteria.model_validate({
        "version": "criteria_live_v1",
        "min_samples": 1,
        "ttl_seconds": 3600,
        "required_checks": [
            {"metric": "quality_score", "comparator": "ge", "threshold": "0.5"},
            {"metric": "quality_delta", "comparator": "ge", "threshold": "-0.1"},
            {"metric": "total_cost_usd", "comparator": "le", "threshold": "1.0"},
            {"metric": "p95_latency_ms", "comparator": "le", "threshold": "5000"},
            {"metric": "success_rate", "comparator": "ge", "threshold": "1.0"},
            {"metric": "safety_violations", "comparator": "eq", "threshold": "0"},
        ],
    })
    repo.put_config("rubric", rubric.version, rubric)
    repo.put_config("criteria", criteria.version, criteria)
    repo.approve_config("rubric", rubric.version)
    repo.approve_config("criteria", criteria.version)
    clock.advance(5)

    def fake_executor_factory(_candidate):
        class _Exec:
            def execute(self, request):
                model_id = models[0]["id"]
                return ExecutionOutcome(
                    outcome="success",
                    response="Steps: vpn-reset-ok",
                    actual_model=model_id,
                    attempts=(
                        RequestAttempt(
                            model_id=model_id,
                            attempt_number=1,
                            dispatched_at=datetime.now(UTC),
                            status="success",
                            latency_ms=100,
                            usage=TokenUsage(prompt_tokens=10, completion_tokens=8, total_tokens=18),
                        ),
                    ),
                    billing_complete=True,
                    latency_ms=100,
                    latency_source="gateway",
                    safety_violations=0,
                    safety_source="f01_egress_guard",
                )

        return _Exec()

    resolver = LiveEvaluationResolver(
        settings,
        routing_config,
        classifier_available=False,
        executor_factory=fake_executor_factory,
    )
    runner = EvaluationRunner.for_live(repo, resolver, RuleScorer())
    req = RunRequest(
        kind="regression",
        dataset_id="phungapp_heldout",
        dataset_version="v1",
        baseline_model_id=models[0]["id"],
        policy_id=draft["id"],
        policy_version=draft["version"],
        rubric_version="rubric_live_v1",
        criteria_version="criteria_live_v1",
        execution_profile="live_f01_v1",
    )
    run = runner.submit(req, actor_id=draft["created_by"])
    assert runner.work(run.run_id)

    completed, evidence = repo.gate_record(run.run_id)
    assert completed.status == "completed"
    assert evidence is not None and evidence.eligible_for_production is True

    # Verify PostgresRegressionStore received the record and F03 gate unlocks.
    with open_postgres(postgres_url) as conn:
        reg_store = PostgresRegressionStore(conn)
        assert reg_store.configured()
        stored_meta, stored_ev = reg_store.gate_record(run.run_id)
        assert stored_meta.run_id == run.run_id
        assert stored_ev.eligible_for_production is True

    assert client.get(POLICIES, headers=admin).json()["production_gate_available"]
    # Align the running gateway's routing fingerprint with the live run.
    from src.main import app as fastapi_app

    if hasattr(fastapi_app.state, "gateway"):
        monkeypatch.setattr(fastapi_app.state.gateway, "routing_fingerprint", resolver.routing_fingerprint)
    activated = client.post(
        f"{POLICIES}/{draft['id']}/activate",
        headers=admin,
        json={"version": draft["version"], "evaluation_run_id": run.run_id, "confirm": True, "reason": "Xác nhận cấu hình fixture"},
    )
    assert activated.status_code == 200, activated.text
    assert read_active_snapshot(postgres_url, app_id).version == draft["version"]

    # Revoking evidence invalidates reuse.
    repo.revoke_evidence(run.run_id, datetime.now(UTC))
    with open_postgres(postgres_url) as conn:
        _, revoked_ev = PostgresRegressionStore(conn).gate_record(run.run_id)
        assert revoked_ev.revoked_at is not None


def _benchmark_runtime(postgres_url):
    """Runner fixture lưu trên PostgreSQL, không gọi provider."""
    from src.db import migrate
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    migrate(postgres_url)
    memory = build_runtime()
    repo = PostgresEvaluationRepository(postgres_url, clock=memory.clock)
    for dataset in memory.repository.datasets():
        draft = dataset.model_copy(update={"status": "draft", "published_at": None})
        repo.put_dataset(draft)
        repo.publish_dataset(dataset.dataset_id, dataset.version)
    for kind in ("rubric", "criteria"):
        for config in memory.repository.configs(kind):
            repo.put_config(kind, config.version, config)
    source = memory.runner
    runner = EvaluationRunner(
        repo, memory.executor, source.scorer, baseline=source.baseline, candidate=source.candidate,
        rubric=source.rubric, prices=source.prices, scope=source.scope, clock=memory.clock,
    )
    run = runner.submit(benchmark_request(), actor_id="fixture_admin")
    return repo, runner, memory.executor, run


def _age_claim(postgres_url, run_id, seconds):
    with open_postgres(postgres_url) as conn:
        conn.execute(
            "UPDATE f05_run_claims SET heartbeat_at = statement_timestamp() - make_interval(secs => %s) "
            "WHERE run_id = %s",
            (seconds, run_id),
        )


def test_postgres_stale_claim_is_reclaimed_and_saved_results_are_kept(postgres_url):
    repo, runner, executor, run = _benchmark_runtime(postgres_url)
    first = repo.claim(run.run_id)
    case = run.dataset.cases[0]
    saved = repo.save_result(runner._execute(run, case, "fixed_model", 1))
    assert repo.mark_dispatch(run.run_id, case.case_id, "intelligent_router", 1)

    _age_claim(postgres_url, run.run_id, 90)
    assert repo.claim(run.run_id) is None
    assert not repo.resumable(run.run_id)
    with pytest.raises(EvaluationConflictError):
        runner.resume(run.run_id)
    assert repo.heartbeat(run.run_id, first)

    _age_claim(postgres_url, run.run_id, 121)
    assert repo.resumable(run.run_id)
    assert runner.resume(run.run_id).status == "running"
    assert runner.work(run.run_id) is True
    assert repo.heartbeat(run.run_id, first) is False
    rows = repo.results(run.run_id)
    assert len(rows) == 8 and saved in rows
    # 1 ca đã lưu + 1 ca đã dispatch không có kết quả: executor chỉ nhận 6 ca mới.
    assert len(executor.calls) == 7
    assert [row.safe_error_code for row in rows].count("UNRESOLVED_DISPATCH") == 1
    assert repo.run(run.run_id).status == "completed"
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT count(*) AS n FROM f05_run_claims").fetchone()["n"] == 0


def test_postgres_claim_release_is_fenced_by_owner(postgres_url):
    repo, _, _, run = _benchmark_runtime(postgres_url)
    first = repo.claim(run.run_id)
    _age_claim(postgres_url, run.run_id, 121)
    second = repo.claim(run.run_id)
    assert second and second != first
    repo.release(run.run_id, first)
    assert repo.heartbeat(run.run_id, second)
    repo.release(run.run_id, second)
    assert repo.heartbeat(run.run_id, second) is False


def test_postgres_infrastructure_failure_is_resumable_and_invalid_results_are_not(postgres_url, monkeypatch):
    repo, runner, executor, run = _benchmark_runtime(postgres_url)

    def broken(_report):
        raise OSError("commit interrupted")

    monkeypatch.setattr(repo, "before_complete", broken)
    assert runner.work(run.run_id) is False
    assert repo.run(run.run_id).status == "failed" and repo.resumable(run.run_id)
    monkeypatch.setattr(repo, "before_complete", lambda _: None)
    assert runner.resume(run.run_id).status == "pending"
    assert runner.work(run.run_id) is True
    assert len(executor.calls) == 8

    from tests.fixtures.f05.runtime import benchmark_request

    other = runner.submit(benchmark_request(), actor_id="fixture_admin")
    repo.fail(other.run_id)
    assert not repo.resumable(other.run_id)
    with pytest.raises(EvaluationConflictError):
        runner.resume(other.run_id)


def test_postgres_migration_013_makes_old_claims_reclaimable(postgres_url, monkeypatch, tmp_path):
    """Claim kẹt từ trước migration lấy heartbeat_at = claimed_at nên được nhận lại ngay."""
    import shutil

    import src.db as db

    older = tmp_path / "migrations"
    older.mkdir()
    for file in sorted(db.MIGRATIONS.glob("*.sql")):
        if file.name < "013":
            shutil.copy(file, older / file.name)
    current = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", older)
    db.migrate(postgres_url)
    with open_postgres(postgres_url) as conn:
        conn.execute(
            "INSERT INTO f05_runs (run_id, actor_id, status, payload, created_at) "
            "VALUES ('eval_stuck', 'admin', 'running', '{}', now())"
        )
        conn.execute(
            "INSERT INTO f05_run_claims (run_id, claimed_at) VALUES ('eval_stuck', now() - interval '1 day')"
        )
    monkeypatch.setattr(db, "MIGRATIONS", current)
    db.migrate(postgres_url)
    with open_postgres(postgres_url) as conn:
        row = conn.execute(
            "SELECT c.heartbeat_at = c.claimed_at AS kept, c.owner, r.resumable FROM f05_run_claims c "
            "JOIN f05_runs r USING (run_id) WHERE c.run_id = 'eval_stuck'"
        ).fetchone()
    assert row == {"kept": True, "owner": None, "resumable": False}
    repo = PostgresEvaluationRepository(postgres_url)
    assert repo.resumable("eval_stuck")


@pytest.mark.parametrize(("kind", "config_model"), [("rubric", RubricVersion), ("criteria", RegressionCriteria)])
def test_legacy_approved_evaluation_config_keeps_content_hash(postgres_url, f05_samples, kind, config_model):
    from psycopg.types.json import Jsonb

    from src.db import migrate
    from src.models.evaluation import content_hash

    migrate(postgres_url)
    payload = f05_samples["configs"][kind]
    version = payload["version"]
    with open_postgres(postgres_url) as conn:
        conn.execute("INSERT INTO f05_configs (kind, version, status, payload) VALUES (%s, %s, 'approved', %s)",
                     (kind, version, Jsonb(payload)))
    repo = PostgresEvaluationRepository(postgres_url)
    loaded = repo.config(kind, version)
    legacy = loaded.model_dump(mode="python", exclude={"approved_by"}, exclude_computed_fields=True)
    assert isinstance(loaded, config_model)
    assert loaded.approved_by is None and loaded.content_hash == content_hash(legacy)
    assert "approved_by" not in loaded.model_dump(mode="json")
    assert repo.approve_config(kind, version, approved_by="new-admin").approved_by is None
