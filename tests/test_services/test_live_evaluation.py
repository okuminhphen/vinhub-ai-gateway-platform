"""Unit & API integration tests for dynamic live EvaluationRunner, RuleScorer rule_prod_v1, and /options."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import State

from src.api.deps import get_store
from src.api.evaluations import EvaluationSources
from src.main import app
from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    DatasetVersion,
    EvaluationCase,
    ExecutionOutcome,
    ExecutionSettings,
    ModelBinding,
    RegressionCriteria,
    RubricVersion,
    Run,
    RunRequest,
)
from src.models.observability import ModelPrice, RequestAttempt, TokenUsage
from src.services.applications import seed_store
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_gate import RegressionApproval, binding_for_run
from src.services.evaluation_repository import InMemoryEvaluationRepository
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.live_evaluation import LiveSubmission


class _Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


class _FakeLiveBackend:
    """In-memory LiveEvaluationBackend fake for offline unit & API tests."""

    def __init__(self, app_id: str, clock: _Clock) -> None:
        self.app_id = app_id
        self.clock = clock
        self.completed: list[tuple[str, str | None]] = []

    def resolve_submission(
        self,
        request: RunRequest,
        dataset: DatasetVersion,
        rubric: RubricVersion,
        criteria: RegressionCriteria | None,
        *,
        actor_id: str,
        now: datetime,
    ) -> LiveSubmission:
        scope = (self.app_id,)
        bindings = (
            ModelBinding(model_id="model_strong", revision="rev_strong_1"),
            ModelBinding(model_id="model_cheap", revision="rev_cheap_1"),
        )
        prices = (
            ModelPrice(
                model_id="model_strong",
                effective_from=now - timedelta(days=1),
                input_usd_per_million=Decimal("1.00"),
                output_usd_per_million=Decimal("2.00"),
            ),
            ModelPrice(
                model_id="model_cheap",
                effective_from=now - timedelta(days=1),
                input_usd_per_million=Decimal("0.10"),
                output_usd_per_million=Decimal("0.20"),
            ),
        )
        baseline = BaselineSnapshot(
            baseline_model_id=request.baseline_model_id,
            scope=scope,
            model_revisions=(bindings[0],),
            effective_config={"strategy": "fixed_model", "f01_runtime_hash": "a" * 64},
        )
        candidate = CandidateSnapshot(
            policy_id=request.policy_id,
            policy_version=request.policy_version,
            scope=scope,
            model_revisions=bindings,
            effective_config={
                "strategy": "intelligent_router",
                "f03_config_hash": "b" * 64,
                "f01_runtime_hash": "a" * 64,
            },
        )
        settings = ExecutionSettings(temperature=0.0, max_output_tokens=256, timeout_ms=10_000)
        approval = None
        if request.kind == "regression":
            preview = Run(
                run_id="eval_preview",
                actor_id=actor_id,
                request=request,
                execution_mode="live",
                scope=scope,
                dataset=dataset,
                baseline=baseline,
                candidate=candidate,
                rubric=rubric,
                criteria=criteria,
                prices=prices,
                settings=settings,
                created_at=now,
            )
            approval = RegressionApproval(request, binding_for_run(preview), "b" * 64)
        return LiveSubmission(
            baseline=baseline,
            candidate=candidate,
            prices=prices,
            scope=scope,
            settings=settings,
            approval=approval,
        )

    def executor_for(self, _run: Run):
        clock = self.clock

        class _Executor:
            def execute(self, request):
                model = "model_strong" if request.strategy == "fixed_model" else "model_cheap"
                return ExecutionOutcome(
                    outcome="success",
                    response="ok-answer",
                    actual_model=model,
                    attempts=(
                        RequestAttempt(
                            model_id=model,
                            attempt_number=1,
                            dispatched_at=clock(),
                            status="success",
                            latency_ms=120,
                            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                        ),
                    ),
                    billing_complete=True,
                    latency_ms=120,
                    latency_source="gateway",
                    safety_violations=0,
                    safety_source="f01_egress_guard",
                )

        return _Executor()

    def on_completed(self, run: Run, evidence, _results) -> None:
        self.completed.append((run.run_id, evidence.regression.status if evidence else None))


def _sample_criteria() -> dict:
    return {
        "version": "criteria_prod_v1",
        "min_samples": 1,
        "ttl_seconds": 3600,
        "required_checks": [
            {"metric": "quality_score", "comparator": "ge", "threshold": "0.5"},
            {"metric": "quality_delta", "comparator": "ge", "threshold": "-0.1"},
            {"metric": "total_cost_usd", "comparator": "le", "threshold": "1.0"},
            {"metric": "p95_latency_ms", "comparator": "le", "threshold": "5000"},
            {"metric": "success_rate", "comparator": "ge", "threshold": "0.9"},
            {"metric": "safety_violations", "comparator": "eq", "threshold": "0"},
        ],
    }


def _sample_rubric() -> dict:
    return {
        "version": "rubric_prod_v1",
        "scorer_type": "rule",
        "scorer_version": "rule_prod_v1",
        "dimensions": [{"name": "correctness", "minimum": 0, "maximum": 1, "weight": "1", "normalization": "linear"}],
    }


def test_rule_scorer_accepts_rule_prod_v1_and_rejects_unknown():
    scorer = RuleScorer()
    case = EvaluationCase.model_validate({
        "case_id": "c1",
        "lineage_group": "g1",
        "application_id": "app_1",
        "messages": [{"role": "user", "content": "Reset VPN"}],
        "predicates": [{"kind": "contains", "value": "ok-answer"}],
    })
    prod_rubric = RubricVersion.model_validate(_sample_rubric())
    assert scorer.score(case, "Here is ok-answer", prod_rubric).value == Decimal(1)
    assert scorer.score(case, "nope", prod_rubric).value == Decimal(0)
    bad = prod_rubric.model_copy(update={"scorer_version": "unknown_v9"})
    with pytest.raises(ValueError, match="Unsupported rule scorer revision"):
        scorer.score(case, "ok-answer", bad)


def test_live_evaluation_options_and_dynamic_regression_api(monkeypatch):
    store = seed_store()
    admin_user = store.find_user_by_email("admin@example.test")
    eng_user = store.find_user_by_email("engineer.a@example.test")
    app_id = next(iter(store.apps))
    clock = _Clock(datetime(2026, 11, 26, 12, 0, tzinfo=UTC))
    repo = InMemoryEvaluationRepository(clock=clock)
    backend = _FakeLiveBackend(app_id, clock)
    runner = EvaluationRunner.for_live(repo, backend, RuleScorer())

    monkeypatch.setattr(app, "state", State())
    app.state.evaluation_sources = EvaluationSources(DatasetService(repo), runner, auto_work=True)
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)

    with TestClient(app) as client:
        # 1. Auth guards on /options (401 and 403 for engineer)
        assert client.get("/api/v1/admin/evaluations/options").status_code == 401
        eng_token = client.post(
            "/api/v1/auth/login", json={"email": eng_user.email, "password": "engineer-a-pass"},
        ).json()["access_token"]
        assert client.get(
            "/api/v1/admin/evaluations/options", headers={"Authorization": f"Bearer {eng_token}"},
        ).status_code == 403

        admin_token = client.post(
            "/api/v1/auth/login", json={"email": admin_user.email, "password": "admin-pass-123"},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {admin_token}"}

        # 2. Publish held-out dataset + approve rubric & criteria
        ds_resp = client.post(
            "/api/v1/admin/evaluations/datasets",
            headers=headers,
            json={
                "dataset_id": "it_heldout",
                "version": "v1",
                "kind": "held_out",
                "owner_id": admin_user.id,
                "source_ref": "synthetic",
                "license_ref": "internal",
                "cases": [
                    {
                        "case_id": "case_1",
                        "lineage_group": "lin_1",
                        "application_id": app_id,
                        "messages": [{"role": "user", "content": "How to reset password?"}],
                        "predicates": [{"kind": "contains", "value": "ok-answer"}],
                        "safety_tags": ["pii"],
                    }
                ],
            },
        )
        assert ds_resp.status_code == 201, ds_resp.text
        assert client.post(
            "/api/v1/admin/evaluations/datasets/it_heldout/versions/v1/publish", headers=headers,
        ).status_code == 200
        assert client.post("/api/v1/admin/evaluations/rubrics", headers=headers, json=_sample_rubric()).status_code == 201
        assert client.post("/api/v1/admin/evaluations/rubrics/rubric_prod_v1/approve", headers=headers).status_code == 200
        assert client.post("/api/v1/admin/evaluations/criteria", headers=headers, json=_sample_criteria()).status_code == 201
        assert client.post("/api/v1/admin/evaluations/criteria/criteria_prod_v1/approve", headers=headers).status_code == 200

        opts = client.get("/api/v1/admin/evaluations/options", headers=headers)
        assert opts.status_code == 200, opts.text
        body = opts.json()
        assert body["execution_mode"] == "live"
        assert body["execution_profile"] == "live_f01_v1"
        assert [r["version"] for r in body["rubrics"]] == ["rubric_prod_v1"]
        assert [c["version"] for c in body["criteria"]] == ["criteria_prod_v1"]

        # 3. Advance clock past criteria.approved_at and submit live regression
        clock.advance(5)
        submitted = client.post(
            "/api/v1/admin/evaluations/runs",
            headers=headers,
            json={
                "kind": "regression",
                "dataset_id": "it_heldout",
                "dataset_version": "v1",
                "baseline_model_id": "model_strong",
                "policy_id": "pol_phungapp",
                "policy_version": "pol_v1",
                "rubric_version": "rubric_prod_v1",
                "criteria_version": "criteria_prod_v1",
                "execution_profile": "live_f01_v1",
            },
        )
        assert submitted.status_code == 202, submitted.text
        run_id = submitted.json()["run_id"]
        fetched = client.get(f"/api/v1/admin/evaluations/runs/{run_id}", headers=headers)
        assert fetched.status_code == 200, fetched.text
        report = fetched.json()
        assert report["status"] == "completed"
        assert report["execution_mode"] == "live"
        assert report["regression"]["status"] == "pass"
        assert report["evidence"]["eligible_for_production"] is True
        assert backend.completed == [(run_id, "pass")]

        # 4. Run appears in /options recent runs history
        opts_after = client.get("/api/v1/admin/evaluations/options", headers=headers).json()
        assert any(item["run_id"] == run_id and item["status"] == "completed" for item in opts_after["runs"])


def test_classifier_reasoning_effort_and_max_output_by_model():
    from src.services.active_gateway import ActiveRoutingSettings, classifier_reasoning_effort

    assert classifier_reasoning_effort("gpt-4o-mini") is None
    assert classifier_reasoning_effort("gpt-5-nano") == "minimal"
    assert classifier_reasoning_effort("gpt-5.4-nano") == "none"
    assert classifier_reasoning_effort("gpt-6-luna") == "none"

    cfg_4o = ActiveRoutingSettings(classifier_model="gpt-4o-mini")
    assert cfg_4o.classifier_max_output == 64

    cfg_5 = ActiveRoutingSettings(
        classifier_model="gpt-5-nano",
        classifier_price_in=Decimal("0.05"),
        classifier_price_out=Decimal("0.40"),
    )
    assert cfg_5.classifier_max_output == 512

    cfg_54 = ActiveRoutingSettings(
        classifier_model="gpt-5.4-nano",
        classifier_price_in=Decimal("0.20"),
        classifier_price_out=Decimal("1.25"),
    )
    assert cfg_54.classifier_max_output == 64


def test_active_routing_fingerprint_changes_with_classifier_prompt_version():
    from src.services.active_gateway import ActiveRoutingSettings

    cfg_v1 = ActiveRoutingSettings(classifier_model="gpt-4o-mini", classifier_prompt_version="v1")
    cfg_v2 = ActiveRoutingSettings(classifier_model="gpt-4o-mini", classifier_prompt_version="v2")

    assert cfg_v1.fingerprint(classifier_available=True, environment="development") != cfg_v2.fingerprint(
        classifier_available=True, environment="development"
    )
    assert cfg_v1.classifier_reservation < cfg_v2.classifier_reservation


def test_candidate_executor_uses_configured_classifier_prompt_version(monkeypatch):
    from src.config import Settings
    from src.manage_regression import CandidateExecutor
    from src.models.evaluation import (
        CandidateSnapshot,
        ExecutionRequest,
        Message,
        ModelBinding,
    )
    from src.models.policy import PolicyConstraints, PolicySnapshot, PolicyVersion, RoutingRule
    from src.services.active_gateway import ActiveRoutingSettings
    from src.services.applications import Application
    from src.services.postgres_applications import PostgresApplicationStore
    from src.services.prompt_classifier import LLMClassification, load_classifier_prompt

    captured: dict[str, str] = {}

    class _FakeAsyncOpenAI:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class _SpyClassifier:
        def __init__(self, _client, _model, *, max_output_tokens, reasoning_effort, prompt_version="v1"):
            captured["prompt_version"] = prompt_version
            captured["system_prompt"] = load_classifier_prompt(prompt_version)
            captured["max_output_tokens"] = str(max_output_tokens)
            captured["reasoning_effort"] = str(reasoning_effort)

        async def classify(self, _prompt: str) -> LLMClassification:
            return LLMClassification("general", "easy", 0.9, TokenUsage(10, 5, 15))

    monkeypatch.setattr("src.manage_regression.AsyncOpenAI", _FakeAsyncOpenAI)
    monkeypatch.setattr("src.manage_regression.OpenAIPromptClassifier", _SpyClassifier)
    monkeypatch.setattr(
        PostgresApplicationStore,
        "get_app",
        lambda _self, app_id: Application(
            id=app_id, name="PhungAPP", owner_id="u1", status="active", created_at=datetime.now(UTC)
        ),
    )

    candidate = PolicyVersion(
        policy_id="pol_1",
        version="pol_v1",
        seq=1,
        snapshot=PolicySnapshot(
            version="pol_v1",
            scope="application",
            application_id="app_1",
            name="P1",
            rules=(RoutingRule(difficulty="easy", primary_model="m1"),),
            constraints=PolicyConstraints(),
            uncertain_difficulty="hard",
            on_exhausted="error",
            global_fallback_models=(),
            models=(),
            config_hash="c" * 64,
        ),
        created_by="u1",
        created_at=datetime.now(UTC),
    )
    config = ActiveRoutingSettings(
        external_egress_app_ids="app_1",
        classifier_model="gpt-4o-mini",
        classifier_prompt_version="v2",
    )
    settings = Settings(openai_api_key="sk-test-key", database_url="postgresql://unused")
    executor = CandidateExecutor(settings, config, candidate)
    outcome = executor.execute(
        ExecutionRequest(
            request_id="req_1",
            run_id="eval_1",
            case_id="c1",
            application_id="app_1",
            messages=(Message(role="user", content="hello"),),
            input_hash="d" * 64,
            strategy="intelligent_router",
            repetition=1,
            snapshot=CandidateSnapshot(
                policy_id="pol_1",
                policy_version="pol_v1",
                scope=("app_1",),
                model_revisions=(ModelBinding(model_id="m1", revision="rev_1"),),
                effective_config={"strategy": "intelligent_router"},
            ),
            settings=ExecutionSettings(temperature=0.0, max_output_tokens=64, timeout_ms=5000),
            rubric_hash="e" * 64,
        )
    )
    assert outcome.outcome == "error"
    assert captured["prompt_version"] == "v2"
    assert captured["system_prompt"] == load_classifier_prompt("v2")
    assert captured["max_output_tokens"] == "64"
    assert captured["reasoning_effort"] == "None"
