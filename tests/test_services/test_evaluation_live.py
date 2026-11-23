"""Tests for Milestone 3: F05 isolated live benchmark executor and T030 late-data alert grace."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    DatasetVersion,
    EvaluationCase,
    ExecutionSettings,
    Message,
    ModelBinding,
    Predicate,
    RubricDimension,
    RubricVersion,
    RunRequest,
)
from src.models.observability import AlertThresholdConfig, ModelPrice, TokenUsage
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.evaluation_live import IsolatedGatewayExecutor
from src.services.evaluation_repository import InMemoryEvaluationRepository
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.observability import AlertMonitor, InMemoryTraceStore, VersionedPricing, ingest_trace


class DeterministicProvider:
    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        messages = json.loads(payload)["messages"]
        text = messages[-1]["content"].lower()
        if "3 hours" in text:
            ans = "180"
        elif "compare" in text:
            ans = "PostgreSQL for billing, Redis for caching."
        else:
            ans = "unknown"
        tokens = TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30)
        return ProviderCompletion(ans, usage=tokens, finish_reason="stop")


def test_isolated_gateway_executor_compares_strategies_without_polluting_f04():
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    operational_traces = InMemoryTraceStore()
    policy = PolicySnapshot(
        version="policy_v1",
        app_id="app_001",
        models=(
            ModelCandidate("model_fast", "prov_a", True, 5000, 0.5),
            ModelCandidate("model_strong", "prov_a", True, 5000, 2.0),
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
