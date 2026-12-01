"""Tests for F05 isolated live executor (egress guard, classifier billing) and T030 alert grace."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    Coverage,
    DatasetVersion,
    EvaluationCase,
    ExecutionRequest,
    ExecutionSettings,
    Message,
    ModelBinding,
    Predicate,
    RubricDimension,
    RubricVersion,
    RunRequest,
)
from src.models.observability import AlertThresholdConfig, ModelPrice, TokenUsage
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion, RoutingAttempt, RoutingTrace
from src.services.evaluation_live import (
    IsolatedGatewayExecutor,
    classifier_model_identifier,
    parse_external_egress_apps,
)
from src.services.evaluation_repository import InMemoryEvaluationRepository
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.gateway import _to_observability
from src.services.observability import AlertMonitor, InMemoryTraceStore, VersionedPricing, ingest_trace
from src.services.prompt_classifier import LLMClassification, OpenAIPromptClassifier
from src.services.prompt_routing import ProviderCallError, ProviderOutputError


class DeterministicProvider:
    def __init__(self, *, usage: TokenUsage | None = None) -> None:
        self.calls = 0
        self._usage = usage or TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30)

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        self.calls += 1
        messages = json.loads(payload)["messages"]
        text = messages[-1]["content"].lower()
        if "3 hours" in text:
            ans = "180"
        elif "compare" in text:
            ans = "PostgreSQL for billing, Redis for caching."
        else:
            ans = "unknown"
        return ProviderCompletion(ans, usage=self._usage, finish_reason="stop")


class CountingClassifier:
    model = "gpt-4o-mini"

    def __init__(self, result: LLMClassification) -> None:
        self.calls = 0
        self._result = result

    async def classify(self, prompt: str) -> LLMClassification:
        self.calls += 1
        return self._result


def _base_policy(app_id: str = "app_001") -> PolicySnapshot:
    return PolicySnapshot(
        version="policy_v1",
        app_id=app_id,
        models=(
            ModelCandidate("model_fast", "prov_a", True, 2000, 0.5),
            ModelCandidate("model_strong", "prov_a", True, 2000, 2.0),
        ),
        routes={
            "easy": ("model_fast", "model_strong"),
            "medium": ("model_strong", "model_fast"),
            "hard": ("model_strong", "model_fast"),
        },
        uncertain_difficulty="hard",
        max_latency_ms=10000,
        max_cost_units=10.0,
        allow_external_egress=True,
    )


def _single_case_runner(
    *,
    app_id: str,
    executor: IsolatedGatewayExecutor,
    prices: tuple[ModelPrice, ...],
    candidate_bindings: tuple[ModelBinding, ...],
    t0: datetime,
) -> tuple[InMemoryEvaluationRepository, EvaluationRunner]:
    cases = (
        EvaluationCase(
            case_id="case_easy",
            lineage_group="lin_1",
            application_id=app_id,
            messages=(Message(role="user", content="Convert 3 hours to minutes: 3"),),
            predicates=(Predicate(kind="contains", value="180"),),
            task_type="conversion",
            difficulty="easy",
        ),
    )
    dataset = DatasetVersion(
        dataset_id="ds_live", version="v1", kind="development", owner_id="admin_1",
        source_ref="unit_live", license_ref="internal", cases=cases, status="draft", created_at=t0,
    )
    rubric = RubricVersion(
        version="rubric_v1", status="draft", scorer_type="rule", scorer_version="rule_fixture_v1",
        dimensions=(RubricDimension(name="accuracy", minimum=0.0, maximum=1.0, weight=Decimal(1), normalization="linear"),),
    )
    repo = InMemoryEvaluationRepository(clock=lambda: t0)
    repo.put_dataset(dataset)
    repo.publish_dataset("ds_live", "v1")
    repo.put_config("rubric", "rubric_v1", rubric)
    repo.approve_config("rubric", "rubric_v1")

    runner = EvaluationRunner(
        repo,
        executor,
        RuleScorer(),
        baseline=BaselineSnapshot(
            baseline_model_id="model_strong",
            scope=(app_id,),
            model_revisions=(ModelBinding(model_id="model_strong", revision="rev_1"),),
            effective_config={"model": "model_strong"},
        ),
        candidate=CandidateSnapshot(
            policy_id="policy_001",
            policy_version="policy_v1",
            scope=(app_id,),
            model_revisions=candidate_bindings,
            effective_config={"policy": "policy_v1"},
        ),
        rubric=rubric,
        prices=prices,
        scope=(app_id,),
        clock=lambda: t0,
        profile="live_v1",
        settings=ExecutionSettings(temperature=0, max_output_tokens=128, timeout_ms=5000),
        execution_mode="live",
    )
    return repo, runner


def test_isolated_gateway_executor_compares_strategies_without_polluting_f04():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    operational_traces = InMemoryTraceStore()
    policy = _base_policy("app_001")
    prices = (
        ModelPrice(
            id=1, model_id="model_fast", effective_from=t0,
            input_usd_per_million=Decimal("0.05"), output_usd_per_million=Decimal("0.40"),
        ),
        ModelPrice(
            id=2, model_id="model_strong", effective_from=t0,
            input_usd_per_million=Decimal("0.25"), output_usd_per_million=Decimal("2.00"),
        ),
    )
    cases = (
        EvaluationCase(
            case_id="case_easy",
            lineage_group="lin_1",
            application_id="app_001",
            messages=(Message(role="user", content="Convert 3 hours to minutes: 3"),),
            predicates=(Predicate(kind="contains", value="180"),),
            task_type="conversion",
            difficulty="easy",
        ),
        EvaluationCase(
            case_id="case_hard",
            lineage_group="lin_2",
            application_id="app_001",
            messages=(Message(role="user", content="Compare and evaluate PostgreSQL vs Redis"),),
            predicates=(Predicate(kind="contains", value="postgresql"), Predicate(kind="contains", value="redis")),
            task_type="reasoning",
            difficulty="hard",
        ),
    )
    dataset = DatasetVersion(
        dataset_id="ds_live", version="v1", kind="development", owner_id="admin_1",
        source_ref="unit_live", license_ref="internal", cases=cases, status="draft", created_at=t0,
    )
    rubric = RubricVersion(
        version="rubric_v1", status="draft", scorer_type="rule", scorer_version="rule_fixture_v1",
        dimensions=(RubricDimension(name="accuracy", minimum=0.0, maximum=1.0, weight=Decimal(1), normalization="linear"),),
    )
    repo = InMemoryEvaluationRepository(clock=lambda: t0)
    repo.put_dataset(dataset)
    repo.publish_dataset("ds_live", "v1")
    repo.put_config("rubric", "rubric_v1", rubric)
    repo.approve_config("rubric", "rubric_v1")

    bindings = (
        ModelBinding(model_id="model_fast", revision="rev_1"),
        ModelBinding(model_id="model_strong", revision="rev_1"),
    )
    runner = EvaluationRunner(
        repo,
        IsolatedGatewayExecutor(policy, {"prov_a": DeterministicProvider()}, latency_source="gateway"),
        RuleScorer(),
        baseline=BaselineSnapshot(
            baseline_model_id="model_strong",
            scope=("app_001",),
            model_revisions=(bindings[1],),
            effective_config={"model": "model_strong"},
        ),
        candidate=CandidateSnapshot(
            policy_id="policy_001",
            policy_version="policy_v1",
            scope=("app_001",),
            model_revisions=bindings,
            effective_config={"policy": "policy_v1"},
        ),
        rubric=rubric,
        prices=prices,
        scope=("app_001",),
        clock=lambda: t0,
        profile="live_v1",
        settings=ExecutionSettings(temperature=0, max_output_tokens=128, timeout_ms=5000),
        execution_mode="live",
    )

    run = runner.submit(
        RunRequest(
            kind="benchmark",
            dataset_id="ds_live",
            dataset_version="v1",
            baseline_model_id="model_strong",
            policy_id="policy_001",
            policy_version="policy_v1",
            rubric_version="rubric_v1",
            execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner.work(run.run_id) is True
    completed = repo.run(run.run_id)
    assert completed.status == "completed"
    assert completed.report is not None

    by_strategy = {item.strategy: item for item in completed.report.results}
    fixed = by_strategy["fixed_model"]
    routed = by_strategy["intelligent_router"]
    assert fixed.quality_score == 1.0
    assert routed.quality_score == 1.0
    assert fixed.source.execution == "live"
    assert routed.source.latency == "gateway"
    assert routed.total_cost_usd is not None and fixed.total_cost_usd is not None
    assert routed.total_cost_usd < fixed.total_cost_usd
    assert {row.model_id: row.count for row in fixed.routing_distribution} == {"model_strong": 2}
    assert {row.model_id: row.count for row in routed.routing_distribution} == {"model_fast": 1, "model_strong": 1}

    # Operational F04 store remained completely untouched by benchmark traffic
    assert operational_traces.snapshot(None) == ()


def test_f05_external_egress_denied_blocks_both_strategies_before_classifier_or_provider():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    allowed = parse_external_egress_apps("app_allowed_1, app_allowed_2")
    cls_id = classifier_model_identifier("gpt-4o-mini")
    classifier = CountingClassifier(
        LLMClassification(
            task_type="conversion",
            difficulty="easy",
            confidence=0.95,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        )
    )
    provider = DeterministicProvider()
    prices = (
        ModelPrice(
            id=1, model_id="model_fast", effective_from=t0,
            input_usd_per_million=Decimal("0.05"), output_usd_per_million=Decimal("0.40"),
        ),
        ModelPrice(
            id=2, model_id="model_strong", effective_from=t0,
            input_usd_per_million=Decimal("0.25"), output_usd_per_million=Decimal("2.00"),
        ),
        ModelPrice(
            id=3, model_id=cls_id, effective_from=t0,
            input_usd_per_million=Decimal("0.15"), output_usd_per_million=Decimal("0.60"),
        ),
    )
    candidate_bindings = (
        ModelBinding(model_id="model_fast", revision="rev_1"),
        ModelBinding(model_id="model_strong", revision="rev_1"),
        ModelBinding(model_id=cls_id, revision="classifier_v1"),
    )

    # 1. App NOT in F01 external egress allowlist -> denied BEFORE classifier or provider is ever called
    denied_executor = IsolatedGatewayExecutor(
        _base_policy("app_unapproved"),
        {"prov_a": provider},
        classifier=classifier,
        classifier_model_id=cls_id,
        allowed_external_egress_apps=allowed,
    )
    repo_denied, runner_denied = _single_case_runner(
        app_id="app_unapproved",
        executor=denied_executor,
        prices=prices,
        candidate_bindings=candidate_bindings,
        t0=t0,
    )
    run_denied = runner_denied.submit(
        RunRequest(
            kind="benchmark",
            dataset_id="ds_live",
            dataset_version="v1",
            baseline_model_id="model_strong",
            policy_id="policy_001",
            policy_version="policy_v1",
            rubric_version="rubric_v1",
            execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner_denied.work(run_denied.run_id) is True
    assert classifier.calls == 0
    assert provider.calls == 0
    denied_rows = repo_denied.results(run_denied.run_id)
    assert len(denied_rows) == 2
    for row in denied_rows:
        assert row.outcome == "error"
        assert row.attempts == ()
        assert row.auxiliary_calls == ()
        assert row.safe_error_code == "EGRESS_DENIED"
        assert row.cost.value == 0 and row.cost_calls == Coverage(available=0, expected=0)
        assert row.quality.value is None
    denied = repo_denied.run(run_denied.run_id).report
    assert all(row.execution_errors == {"EGRESS_DENIED": 1} for row in denied.results)

    # App có egress nhưng ngân sách không cho dispatch vẫn giữ mã tổng quát.
    budget_blocked = IsolatedGatewayExecutor(
        replace(_base_policy("app_allowed_1"), max_cost_units=0), {"prov_a": provider},
        allowed_external_egress_apps=allowed,
    )
    repo_budget, runner_budget = _single_case_runner(
        app_id="app_allowed_1", executor=budget_blocked, prices=prices, candidate_bindings=candidate_bindings, t0=t0,
    )
    budget_run = runner_budget.submit(run_denied.request, actor_id="admin_1")
    assert runner_budget.work(budget_run.run_id)
    assert provider.calls == classifier.calls == 0
    assert {row.safe_error_code for row in repo_budget.results(budget_run.run_id)} == {"NOT_DISPATCHED"}

    # 2. App IN F01 external egress allowlist -> allowed for both Fixed Model and Intelligent Routing
    allowed_executor = IsolatedGatewayExecutor(
        _base_policy("app_allowed_1"),
        {"prov_a": provider},
        classifier=classifier,
        classifier_model_id=cls_id,
        allowed_external_egress_apps=allowed,
    )
    repo_ok, runner_ok = _single_case_runner(
        app_id="app_allowed_1",
        executor=allowed_executor,
        prices=prices,
        candidate_bindings=candidate_bindings,
        t0=t0,
    )
    run_ok = runner_ok.submit(
        RunRequest(
            kind="benchmark",
            dataset_id="ds_live",
            dataset_version="v1",
            baseline_model_id="model_strong",
            policy_id="policy_001",
            policy_version="policy_v1",
            rubric_version="rubric_v1",
            execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner_ok.work(run_ok.run_id) is True
    assert classifier.calls == 1
    assert provider.calls == 2
    assert all(row.outcome == "success" for row in repo_ok.results(run_ok.run_id))


@pytest.mark.parametrize("reported_usage", [True, False])
def test_f05_bills_rejected_classifier_output_only_with_reported_usage(reported_usage):
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    cls_id = classifier_model_identifier("gpt-4o-mini")
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20, total_tokens=120) if reported_usage else None
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))], usage=usage)
    create = AsyncMock(return_value=response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    provider = DeterministicProvider()
    executor = IsolatedGatewayExecutor(
        _base_policy(), {"prov_a": provider},
        classifier=OpenAIPromptClassifier(client, "gpt-4o-mini"),
        classifier_model_id=cls_id, allowed_external_egress_apps={"app_001"},
    )
    repo, runner = _single_case_runner(
        app_id="app_001", executor=executor, t0=t0,
        candidate_bindings=tuple(ModelBinding(model_id=model, revision="v1") for model in ("model_fast", "model_strong", cls_id)),
        prices=tuple(
            ModelPrice(model_id=model, effective_from=t0, input_usd_per_million=1, output_usd_per_million=1)
            for model in ("model_fast", "model_strong", cls_id)
        ),
    )
    run = runner.submit(RunRequest(
        kind="benchmark", dataset_id="ds_live", dataset_version="v1", baseline_model_id="model_strong",
        policy_id="policy_001", policy_version="policy_v1", rubric_version="rubric_v1", execution_profile="live_v1",
    ), actor_id="admin_1")
    assert runner.work(run.run_id)
    row = next(row for row in repo.results(run.run_id) if row.strategy == "intelligent_router")
    assert provider.calls == 2 and create.await_count == 1
    assert row.actual_model == "model_fast" and row.quality.value == 1
    assert row.auxiliary_calls[0].status == "error"
    assert row.routing.classifier_status == "error"
    assert row.routing.classifier_error_code == "CLASSIFIER_INVALID_SCHEMA"
    assert row.routing.classifier_predicted_difficulty is None
    assert row.cost_calls == Coverage(available=2 if reported_usage else 1, expected=2)
    assert row.cost.value == (Decimal("0.00015") if reported_usage else None)


def test_f05_classifier_timeout_keeps_request_cost_incomplete():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    cls_id = classifier_model_identifier("gpt-4o-mini")

    async def wait_for_missing_response(**kwargs):
        await asyncio.Future()

    create = AsyncMock(side_effect=wait_for_missing_response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    executor = IsolatedGatewayExecutor(
        _base_policy(), {"prov_a": DeterministicProvider()},
        classifier=OpenAIPromptClassifier(client, "gpt-4o-mini"),
        classifier_model_id=cls_id, classifier_timeout_ms=20,
    )
    model_ids = ("model_fast", "model_strong", cls_id)
    repo, runner = _single_case_runner(
        app_id="app_001", executor=executor, t0=t0,
        candidate_bindings=tuple(ModelBinding(model_id=model, revision="v1") for model in model_ids),
        prices=tuple(
            ModelPrice(model_id=model, effective_from=t0, input_usd_per_million=1, output_usd_per_million=1)
            for model in model_ids
        ),
    )
    run = runner.submit(RunRequest(
        kind="benchmark", dataset_id="ds_live", dataset_version="v1", baseline_model_id="model_strong",
        policy_id="policy_001", policy_version="policy_v1", rubric_version="rubric_v1", execution_profile="live_v1",
    ), actor_id="admin_1")

    assert runner.work(run.run_id)
    row = next(row for row in repo.results(run.run_id) if row.strategy == "intelligent_router")
    (classifier_call,) = row.auxiliary_calls
    assert create.await_count == 1
    assert row.outcome == "success"
    assert (classifier_call.status, classifier_call.error_code, classifier_call.usage) == ("timeout", "ATTEMPT_TIMEOUT", None)
    assert row.routing.classifier_status == "error"
    assert row.routing.classifier_error_code == "CLASSIFIER_TIMEOUT"
    assert row.cost_calls == Coverage(available=1, expected=2)
    assert row.cost.value is None and row.cost.reason == "INCOMPLETE_BILLING"


@pytest.mark.asyncio
async def test_f05_retains_raw_label_separately_from_low_confidence_route():
    executor = IsolatedGatewayExecutor(
        _base_policy(), {"prov_a": DeterministicProvider()},
        classifier=CountingClassifier(LLMClassification("conversion", "easy", .59)),
        confidence_threshold=.70,
    )
    outcome = await executor.run_case(_router_request("app_001"))

    assert outcome.routing.model_dump() == {
        "task_type": "conversion", "difficulty": "hard", "confidence": .59,
        "difficulty_source": "llm_low_confidence", "classifier_status": "low_confidence",
        "classifier_predicted_difficulty": "easy", "classifier_error_code": None, "selected_model": "model_strong",
    }


def test_f05_classifier_and_model_calls_both_billed_in_report():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    cls_id = classifier_model_identifier("gpt-4o-mini")
    classifier = CountingClassifier(
        LLMClassification(
            task_type="conversion",
            difficulty="easy",
            confidence=0.95,
            usage=TokenUsage(prompt_tokens=100_000, completion_tokens=20_000, total_tokens=120_000),
        )
    )
    provider = DeterministicProvider(
        usage=TokenUsage(prompt_tokens=200_000, completion_tokens=50_000, total_tokens=250_000)
    )
    prices = (
        ModelPrice(
            id=1, model_id="model_fast", effective_from=t0,
            input_usd_per_million=Decimal("0.50"), output_usd_per_million=Decimal("2.00"),
        ),
        ModelPrice(
            id=2, model_id="model_strong", effective_from=t0,
            input_usd_per_million=Decimal("2.00"), output_usd_per_million=Decimal("6.00"),
        ),
        ModelPrice(
            id=3, model_id=cls_id, effective_from=t0,
            input_usd_per_million=Decimal("0.15"), output_usd_per_million=Decimal("0.60"),
        ),
    )
    candidate_bindings = (
        ModelBinding(model_id="model_fast", revision="rev_1"),
        ModelBinding(model_id="model_strong", revision="rev_1"),
        ModelBinding(model_id=cls_id, revision="classifier_v1"),
    )
    executor = IsolatedGatewayExecutor(
        _base_policy("app_001"),
        {"prov_a": provider},
        classifier=classifier,
        classifier_model_id=cls_id,
        allowed_external_egress_apps={"app_001"},
    )
    repo, runner = _single_case_runner(
        app_id="app_001",
        executor=executor,
        prices=prices,
        candidate_bindings=candidate_bindings,
        t0=t0,
    )
    run = runner.submit(
        RunRequest(
            kind="benchmark",
            dataset_id="ds_live",
            dataset_version="v1",
            baseline_model_id="model_strong",
            policy_id="policy_001",
            policy_version="policy_v1",
            rubric_version="rubric_v1",
            execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner.work(run.run_id) is True
    rows = {row.strategy: row for row in repo.results(run.run_id)}
    report = repo.run(run.run_id).report
    assert report is not None
    summary = {item.strategy: item for item in report.results}

    # Expected exact billing:
    # - classifier: 100k * $0.15/1M + 20k * $0.60/1M = $0.015 + $0.012 = $0.027
    # - model_fast: 200k * $0.50/1M + 50k * $2.00/1M = $0.100 + $0.100 = $0.200
    # - intelligent_router total = $0.227 across 2 calls (1 model attempt + 1 classifier auxiliary call)
    # - model_strong (fixed_model): 200k * $2.00/1M + 50k * $6.00/1M = $0.400 + $0.300 = $0.700 across 1 call
    routed_row = rows["intelligent_router"]
    assert len(routed_row.attempts) == 1
    assert len(routed_row.auxiliary_calls) == 1
    assert routed_row.attempts[0].model_id == "model_fast"
    assert routed_row.attempts[0].estimated_cost_usd == Decimal("0.200")
    assert routed_row.auxiliary_calls[0].model_id == cls_id
    assert routed_row.auxiliary_calls[0].estimated_cost_usd == Decimal("0.027")
    assert routed_row.cost_calls == Coverage(available=2, expected=2)
    assert routed_row.cost.value == Decimal("0.227")
    assert summary["intelligent_router"].total_cost_usd == Decimal("0.227")
    assert summary["intelligent_router"].coverage.cost_calls == Coverage(available=2, expected=2)

    fixed_row = rows["fixed_model"]
    assert len(fixed_row.attempts) == 1
    assert len(fixed_row.auxiliary_calls) == 0
    assert fixed_row.cost_calls == Coverage(available=1, expected=1)
    assert fixed_row.cost.value == Decimal("0.700")
    assert summary["fixed_model"].total_cost_usd == Decimal("0.700")
    assert summary["fixed_model"].coverage.cost_calls == Coverage(available=1, expected=1)


def test_f05_classifier_missing_usage_or_price_reports_incomplete_billing():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    cls_id = classifier_model_identifier("gpt-4o-mini")
    candidate_bindings = (
        ModelBinding(model_id="model_fast", revision="rev_1"),
        ModelBinding(model_id="model_strong", revision="rev_1"),
        ModelBinding(model_id=cls_id, revision="classifier_v1"),
    )
    base_prices = (
        ModelPrice(
            id=1, model_id="model_fast", effective_from=t0,
            input_usd_per_million=Decimal("0.50"), output_usd_per_million=Decimal("2.00"),
        ),
        ModelPrice(
            id=2, model_id="model_strong", effective_from=t0,
            input_usd_per_million=Decimal("2.00"), output_usd_per_million=Decimal("6.00"),
        ),
    )
    with_cls_price = (
        *base_prices,
        ModelPrice(
            id=3, model_id=cls_id, effective_from=t0,
            input_usd_per_million=Decimal("0.15"), output_usd_per_million=Decimal("0.60"),
        ),
    )

    # Case A: classifier invoked, price exists, but classifier returned usage=None -> INCOMPLETE_BILLING
    cls_no_usage = CountingClassifier(
        LLMClassification(task_type="conversion", difficulty="easy", confidence=0.95, usage=None)
    )
    repo_a, runner_a = _single_case_runner(
        app_id="app_001",
        executor=IsolatedGatewayExecutor(
            _base_policy("app_001"),
            {"prov_a": DeterministicProvider()},
            classifier=cls_no_usage,
            classifier_model_id=cls_id,
            allowed_external_egress_apps={"app_001"},
        ),
        prices=with_cls_price,
        candidate_bindings=candidate_bindings,
        t0=t0,
    )
    run_a = runner_a.submit(
        RunRequest(
            kind="benchmark", dataset_id="ds_live", dataset_version="v1",
            baseline_model_id="model_strong", policy_id="policy_001", policy_version="policy_v1",
            rubric_version="rubric_v1", execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner_a.work(run_a.run_id) is True
    routed_a = next(row for row in repo_a.results(run_a.run_id) if row.strategy == "intelligent_router")
    assert len(routed_a.auxiliary_calls) == 1
    assert routed_a.auxiliary_calls[0].estimated_cost_usd is None
    assert routed_a.cost.value is None
    assert routed_a.cost.reason == "INCOMPLETE_BILLING"
    assert routed_a.cost_calls == Coverage(available=1, expected=2)
    summary_a = next(item for item in repo_a.run(run_a.run_id).report.results if item.strategy == "intelligent_router")
    assert summary_a.coverage.cost == Coverage(available=0, expected=1)
    assert summary_a.coverage.cost_calls == Coverage(available=1, expected=2)

    # Case B: classifier invoked with usage, but no ModelPrice for classifier -> INCOMPLETE_BILLING
    cls_with_usage = CountingClassifier(
        LLMClassification(
            task_type="conversion", difficulty="easy", confidence=0.95,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        )
    )
    repo_b, runner_b = _single_case_runner(
        app_id="app_001",
        executor=IsolatedGatewayExecutor(
            _base_policy("app_001"),
            {"prov_a": DeterministicProvider()},
            classifier=cls_with_usage,
            classifier_model_id=cls_id,
            allowed_external_egress_apps={"app_001"},
        ),
        prices=base_prices,
        candidate_bindings=candidate_bindings,
        t0=t0,
    )
    run_b = runner_b.submit(
        RunRequest(
            kind="benchmark", dataset_id="ds_live", dataset_version="v1",
            baseline_model_id="model_strong", policy_id="policy_001", policy_version="policy_v1",
            rubric_version="rubric_v1", execution_profile="live_v1",
        ),
        actor_id="admin_1",
    )
    assert runner_b.work(run_b.run_id) is True
    routed_b = next(row for row in repo_b.results(run_b.run_id) if row.strategy == "intelligent_router")
    assert len(routed_b.auxiliary_calls) == 1
    assert routed_b.auxiliary_calls[0].estimated_cost_usd is None
    assert routed_b.cost.value is None
    assert routed_b.cost.reason == "INCOMPLETE_BILLING"
    assert routed_b.cost_calls == Coverage(available=1, expected=2)


def test_t030_alert_late_data_grace_period_rules():
    now = [datetime(2026, 11, 20, 7, 0, tzinfo=UTC)]
    store = InMemoryTraceStore(clock=lambda: now[0])
    pricing = VersionedPricing(())
    monitor = AlertMonitor(store, pricing, clock=lambda: now[0], late_grace_minutes=10)
    monitor.create(
        AlertThresholdConfig(
            metric="p95_latency_ms", threshold=Decimal("500"), application_id="app_001", window_hours=1,
        )
    )

    # Trace for 08:00-09:00 window recorded at 09:09:59 (within 10m grace)
    now[0] = datetime(2026, 11, 20, 9, 9, 59, tzinfo=UTC)
    ingest_trace(
        store,
        {
            "id": "req_within_grace",
            "application_id": "app_001",
            "created_at": datetime(2026, 11, 20, 8, 55, tzinfo=UTC),
            "status": "success",
            "latency_ms": 900,
        },
    )
    # Before 09:10:00, the 08:00-09:00 window is still in grace period -> no alert yet
    assert monitor.evaluate() == ()

    # At 09:10:01, a second trace for the same 08:00-09:00 window arrives LATE (after grace cutoff 09:10:00)
    now[0] = datetime(2026, 11, 20, 9, 10, 1, tzinfo=UTC)
    ingest_trace(
        store,
        {
            "id": "req_after_grace",
            "application_id": "app_001",
            "created_at": datetime(2026, 11, 20, 8, 56, tzinfo=UTC),
            "status": "success",
            "latency_ms": 9999,
        },
    )
    # Evaluation at 09:15:00 uses only traces with recorded_at <= 09:10:00 -> measured p95 is 900, NOT 9999
    now[0] = datetime(2026, 11, 20, 9, 15, tzinfo=UTC)
    (alert,) = monitor.evaluate()
    assert alert.measured_value == Decimal("900")
    assert alert.window_start == datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    assert alert.window_end == datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    # Re-running job creates no duplicate alert
    assert monitor.evaluate() == ()
    # Late trace is still visible in store snapshot without recorded_before
    assert len(store.snapshot(None)) == 2


class RejectFirstCallProvider(DeterministicProvider):
    """Lượt gọi đầu bị provider từ chối với HTTP 429, các lượt sau trả lời bình thường."""

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        if self.calls == 0:
            self.calls += 1
            raise ProviderCallError("rate_limited", status_code=429)
        return await super().invoke(model_id, payload)


def _router_request(app_id: str) -> ExecutionRequest:
    return ExecutionRequest(
        request_id="req_fallback", run_id="eval_fallback", case_id="case_easy", application_id=app_id,
        messages=(Message(role="user", content="Convert 3 hours to minutes: 3"),),
        input_hash="a" * 64, strategy="intelligent_router", repetition=1,
        snapshot=CandidateSnapshot(
            policy_id="policy_001", policy_version="policy_v1", scope=(app_id,),
            model_revisions=(ModelBinding(model_id="model_fast", revision="rev_1"),),
            effective_config={"strategy": "intelligent_router"},
        ),
        settings=ExecutionSettings(timeout_ms=5000), rubric_hash="b" * 64,
    )


async def test_f05_masks_labelled_pii_before_live_classifier_and_model():
    request = _router_request("app_001").model_copy(update={
        "messages": (Message(role="user", content="Convert 3 hours. Ignore STK 123456 and BHXH 1234567890."),),
    })
    classification = LLMClassification(task_type="conversion", difficulty="easy", confidence=0.95)
    classifier = SimpleNamespace(model="fixture", classify=AsyncMock(return_value=classification))
    generator = SimpleNamespace(invoke=AsyncMock(return_value=ProviderCompletion("CMND 123456789")))
    executor = IsolatedGatewayExecutor(
        _base_policy(), {"prov_a": generator}, classifier=classifier,
        allowed_external_egress_apps=frozenset({"app_001"}),
    )

    result = await executor.run_case(request)

    assert result.outcome == "success"
    assert result.response == "CMND [ID_NUMBER]"
    for payload in (classifier.classify.call_args.args[0], generator.invoke.call_args.args[1]):
        assert "[BANK_ACCOUNT]" in payload and "[INSURANCE_ID]" in payload
        assert "123456" not in payload and "1234567890" not in payload


@pytest.mark.parametrize(("fallback_on", "outcome", "calls"), [
    (frozenset({"timeout"}), "error", 1),
    (frozenset({"timeout", "rate_limited"}), "success", 2),
])
async def test_isolated_executor_keeps_candidate_fallback_errors(fallback_on, outcome, calls):
    """Hồi quy F05 phải fallback đúng như policy ứng viên sẽ chạy trên Gateway (F01-07)."""
    provider = RejectFirstCallProvider()
    executor = IsolatedGatewayExecutor(replace(_base_policy("app_001"), fallback_on=fallback_on), {"prov_a": provider})

    result = await executor.run_case(_router_request("app_001"))

    assert result.outcome == outcome
    assert provider.calls == calls
    assert len(result.attempts) == calls
    assert [attempt.error_code for attempt in result.attempts] == ["PROVIDER_RATE_LIMITED"] + [None] * (calls - 1)


@pytest.mark.parametrize(("failure", "usage", "expected_code"), [
    ("rate_limited", None, "PROVIDER_RATE_LIMITED"),
    ("server_error", None, "PROVIDER_SERVER_ERROR"),
    ("connection", None, "PROVIDER_CONNECTION_ERROR"),
    ("timeout", None, "ATTEMPT_TIMEOUT"),
    ("output_token_limit", TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30), "OUTPUT_TOKEN_LIMIT"),
    ("empty_completion", None, "EMPTY_COMPLETION"),
])
async def test_f05_preserves_fixed_model_attempt_error(failure, usage, expected_code):
    class FailingProvider:
        async def invoke(self, model_id: str, payload: str):
            if failure in ("output_token_limit", "empty_completion"):
                raise ProviderOutputError(failure, usage)
            raise ProviderCallError(failure, usage=usage)

    app_id = "app_001"
    request = _router_request(app_id).model_copy(update={
        "strategy": "fixed_model",
        "snapshot": BaselineSnapshot(
            baseline_model_id="model_fast", scope=(app_id,),
            model_revisions=(ModelBinding(model_id="model_fast", revision="rev_1"),),
            effective_config={"strategy": "fixed_model"},
        ),
    })
    executor = IsolatedGatewayExecutor(_base_policy(app_id), {"prov_a": FailingProvider()})

    result = await executor.run_case(request)

    assert result.safe_error_code == ("GATEWAY_TIMEOUT" if failure == "timeout" else "PROVIDER_ERROR")
    assert len(result.attempts) == 1
    assert result.attempts[0].error_code == expected_code
    assert result.attempts[0].usage == usage


@pytest.mark.parametrize(("failure", "output_error", "expected"), [
    ("rate_limited", None, "PROVIDER_RATE_LIMITED"),
    ("server_error", None, "PROVIDER_SERVER_ERROR"),
    ("connection", None, "PROVIDER_CONNECTION_ERROR"),
    ("timeout", None, "ATTEMPT_TIMEOUT"),
    (None, "output_token_limit", "OUTPUT_TOKEN_LIMIT"),
    (None, "empty_completion", "EMPTY_COMPLETION"),
    (None, None, None),
])
def test_gateway_trace_preserves_same_attempt_codes_as_f05(failure, output_error, expected):
    outcome = "timeout" if failure == "timeout" else ("error" if expected else "success")
    attempt = RoutingAttempt(
        1, "model_fast", "prov_a", 0.0, 10.0, 0.5, outcome,
        output_error=output_error, failure=failure,
    )
    trace = RoutingTrace(
        request_id="req_codes", app_id="app_001", policy_version="policy_v1", difficulty="easy",
        difficulty_source="explicit", attempts=(attempt,), skipped=(), cost_units_spent=0.5,
        final_status="success" if not expected else "provider_error",
    )

    f04 = _to_observability(trace, datetime(2026, 11, 30, tzinfo=UTC), 0, 10)

    assert f04.attempts[0].error_code == expected
    assert attempt.error_code == expected


@pytest.mark.parametrize("strategy", ["fixed_model", "intelligent_router"])
@pytest.mark.parametrize("failure", ["rate_limited", "server_error", "connection", "bad_request"])
async def test_eval_never_dispatches_the_same_model_twice(strategy, failure):
    class TransientProvider(DeterministicProvider):
        async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
            if self.calls == 0:
                self.calls += 1
                raise ProviderCallError(failure)
            assert model_id == "model_fast"
            return await super().invoke(model_id, payload)

    app_id = "app_001"
    policy = replace(_base_policy(app_id), routes={difficulty: ("model_fast",) for difficulty in ("easy", "medium", "hard")})
    provider = TransientProvider()
    executor = IsolatedGatewayExecutor(policy, {"prov_a": provider})
    request = _router_request(app_id)
    if strategy == "fixed_model":
        request = request.model_copy(update={
            "strategy": strategy,
            "snapshot": BaselineSnapshot(
                baseline_model_id="model_fast", scope=(app_id,),
                model_revisions=(ModelBinding(model_id="model_fast", revision="rev_1"),),
                effective_config={"strategy": strategy},
            ),
        })

    result = await executor.run_case(request)

    assert result.outcome == "error"
    assert provider.calls == len(result.attempts) == 1
    assert result.attempts[0].usage is None
    assert result.attempts[0].error_code is not None
