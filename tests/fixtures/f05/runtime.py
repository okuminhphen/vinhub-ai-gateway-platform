"""Offline server dependencies shared by tests, CLI fixture mode, and loopback preview."""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    ExecutionOutcome,
    QualityPublicationPolicy,
    RegressionCriteria,
    RubricVersion,
    RunRequest,
)
from src.models.observability import ModelPrice
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_repository import InMemoryEvaluationRepository
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer


class FixtureClock:
    def __init__(self):
        self.value = datetime.fromisoformat("2026-11-16T08:00:00+00:00")

    def __call__(self):
        current = self.value
        self.value += timedelta(microseconds=1)
        return current

    def advance(self, milliseconds):
        self.value += timedelta(milliseconds=milliseconds)


class FixtureExecutor:
    def __init__(self, results, clock):
        self.outcomes = {(item["case_id"], item["strategy"]): item for item in results}
        self.clock = clock
        self.calls = []

    def execute(self, request):
        self.calls.append(request)
        row = {key: value for key, value in self.outcomes[request.case_id, request.strategy].items()
               if key not in {"case_id", "strategy"}}
        if "error_code" in row:
            row["safe_error_code"] = row.pop("error_code")
        outcome = ExecutionOutcome.model_validate(row)
        self.clock.advance(outcome.latency_ms or 0)
        return outcome


@dataclass
class FixtureRuntime:
    repository: InMemoryEvaluationRepository
    datasets: DatasetService
    runner: EvaluationRunner
    executor: FixtureExecutor
    clock: FixtureClock


def benchmark_request(**changes):
    return RunRequest.model_validate({
        "kind": "benchmark", "dataset_id": "team_synthetic", "dataset_version": "development_fixture_v1",
        "baseline_model_id": "model_strong", "policy_id": "policy_001", "policy_version": "policy_fixture_v1",
        "rubric_version": "rubric_fixture_v1", "execution_profile": "fixture_v1", **changes,
    })


def regression_request(**changes):
    return RunRequest.model_validate({
        **benchmark_request().model_dump(), "kind": "regression", "dataset_version": "heldout_fixture_v1",
        "criteria_version": "criteria_fixture_v1", **changes,
    })


def build_runtime(*, scenario="pass", app_ids=("app_001", "app_002"), policy_binding=None, routing_fingerprint=None):
    root = Path(__file__).parent
    def read(name):
        return json.loads((root / f"{name}.json").read_text(encoding="utf-8"))
    clock = FixtureClock()
    repository = InMemoryEvaluationRepository(clock)
    datasets = DatasetService(repository)
    fixture_apps = app_ids * 2 if len(app_ids) == 1 else app_ids
    app_map = dict(zip(("app_001", "app_002"), fixture_apps, strict=True))
    for body in read("datasets"):
        body["cases"] = [
            {**case, "application_id": app_map[case["application_id"]]} for case in body["cases"]
        ]
        dataset = datasets.create({**body, "created_at": clock()})
        datasets.publish(dataset.dataset_id, dataset.version)
    configs = read("configs")
    baseline = BaselineSnapshot.model_validate({**configs["baseline"], "scope": app_ids})
    candidate_data = {**configs["candidate"], "scope": app_ids}
    if policy_binding is not None:
        policy_id, policy_version, config_hash = policy_binding
        candidate_data.update(
            policy_id=policy_id, policy_version=policy_version,
            effective_config={**candidate_data["effective_config"], "f03_config_hash": config_hash},
        )
    if routing_fingerprint is not None:
        candidate_data["effective_config"]["f01_runtime_hash"] = routing_fingerprint
    candidate = CandidateSnapshot.model_validate(candidate_data)
    rubric = RubricVersion.model_validate(configs["rubric"])
    for kind, version, value in (
        ("baseline", baseline.baseline_model_id, baseline), ("candidate", candidate.policy_version, candidate),
        ("rubric", rubric.version, rubric),
        ("criteria", configs["criteria"]["version"], RegressionCriteria.model_validate(configs["criteria"])),
    ):
        repository.put_config(kind, version, value)
    for strategy, version in (("fixed_model", "quality_fixed_fixture_v1"), ("intelligent_router", "quality_router_fixture_v1")):
        repository.put_config("quality_policy", version, QualityPublicationPolicy(
            version=version, strategy=strategy, rubric_version=rubric.version, rubric_hash=rubric.content_hash))
    results = read("results")
    overrides = {(row["case_id"], row["strategy"]): row for row in read("gate_scenarios")[scenario]["overrides"]}
    results = [{**row, **overrides.get((row["case_id"], row["strategy"]), {})} for row in results]
    executor = FixtureExecutor(results, clock)
    runner = EvaluationRunner(repository, executor, RuleScorer(), baseline=baseline, candidate=candidate,
        rubric=rubric, prices=tuple(ModelPrice.model_validate(p) for p in read("prices")),
        scope=app_ids, clock=clock)
    return FixtureRuntime(repository, datasets, runner, executor, clock)
