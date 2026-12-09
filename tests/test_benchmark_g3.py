import csv
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from eval import run_benchmark_g3
from eval.guarded import open_ledger
from eval.outcomes import Outcome
from eval.run_benchmark_g3 import b3_acceptance, choose_threshold, prompt_hash, replay_labels, stratified_cases
from eval.run_benchmark_g3_live import execute_case, validate_scope
from src.models.observability import TokenUsage
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.prompt_routing import ProviderTimeoutError


def test_replay_distinguishes_direct_strong_fallback_and_missing_labels():
    ids = ["cheap", "direct", "uncertain", "failed", "missing"]
    arms = {
        model: {case: Outcome("correct", model, Decimal("0.01")) for case in ids}
        for model in ("oss120", "mini54")
    }
    labels = {
        "cheap": {"status": "success", "task": "code", "difficulty": "easy", "confidence": 0.8, "cost_usd": "0.001"},
        "direct": {"status": "success", "task": "code", "difficulty": "hard", "confidence": 0.8, "cost_usd": "0.001"},
        "uncertain": {
            "status": "low_confidence", "task": "code", "difficulty": "easy", "confidence": 0.55, "cost_usd": "0.001",
        },
        "failed": {"status": "error", "cost_usd": "0"},
    }
    results, reasons = replay_labels(labels, arms, ids, 0.7)
    assert results["cheap"].model == "oss120"
    assert results["direct"].model == results["uncertain"].model == results["failed"].model == "mini54"
    assert reasons == {"low_confidence": ["uncertain"], "classifier_error": ["failed"]}
    assert results["failed"].classifier_cost is None
    assert results["missing"].status == "not_run"


@pytest.mark.parametrize(("label", "generator_ms", "model", "latency_ms"), [
    ({"status": "success", "difficulty": "easy", "confidence": 0.8, "latency_ms": 35}, 100, "oss120", 135),
    ({"status": "success", "difficulty": "easy", "confidence": 0.8}, 100, "oss120", None),
    ({"status": "success", "difficulty": "easy", "confidence": 0.8, "latency_ms": 35}, None, "oss120", None),
    ({"status": "error", "latency_ms": 35}, 200, "mini54", 235),
])
def test_replay_latency_requires_both_measurements(label, generator_ms, model, latency_ms):
    arms = {tier: {"case": Outcome("correct", tier, latency_ms=generator_ms)} for tier in ("oss120", "mini54")}

    results, _ = replay_labels({"case": label}, arms, ["case"], 0.6)

    assert results["case"].model == model
    assert results["case"].latency_ms == latency_ms


def test_b1_compares_both_fixed_cheap_arms(tmp_path, monkeypatch):
    cases = [{"case_id": "a", "prompt": "Question A"}, {"case_id": "b", "prompt": "Question B"}]
    arms = {
        "oss20": {case: Outcome("wrong", "oss20", Decimal("0.01"), latency_ms=30) for case in ("a", "b")},
        "oss120": {case: Outcome("correct", "oss120", Decimal("0.02"), latency_ms=40) for case in ("a", "b")},
        "mini54": {case: Outcome("correct", "mini54", Decimal("0.03"), latency_ms=60) for case in ("a", "b")},
    }
    labels = {case: {"status": "success", "difficulty": "easy", "confidence": 1.0} for case in ("a", "b")}
    (tmp_path / "manifest.json").write_text(
        json.dumps({"case_ids_sha256": run_benchmark_g3.sha(b"a\nb")}), encoding="utf-8",
    )
    monkeypatch.setattr(run_benchmark_g3, "HELDOUT", tmp_path)
    monkeypatch.setattr(run_benchmark_g3, "heldout_cases", lambda: cases)
    monkeypatch.setattr(run_benchmark_g3, "answer_arms", lambda _out, _ids: arms)
    monkeypatch.setattr(run_benchmark_g3, "read_rows", lambda _path: labels)
    monkeypatch.setattr(run_benchmark_g3, "label_cost", lambda _row: Decimal("0.001"))
    monkeypatch.setattr(run_benchmark_g3, "code_provenance", lambda: {})
    monkeypatch.setattr(run_benchmark_g3, "chart", lambda *_args: None)

    run_benchmark_g3.run_b1(tmp_path)

    report = json.loads((tmp_path / "b1-replay.json").read_bytes())
    assert report["plot_case_ids"] == ["a", "b"]
    fixed = report["strategies"][:3]
    assert [(r["strategy"], r["all"]["correct"], r["all"]["total_cost_usd"], r["all"]["p95_ms"]) for r in fixed] == [
        ("Fixed-cheap (oss20)", 0, "0.02", 30),
        ("Fixed-cheap (oss120)", 2, "0.04", 40),
        ("Fixed-strong (mini54)", 2, "0.06", 60),
    ]
    assert [r["generator_models"] for r in fixed] == [["oss20"], ["oss120"], ["mini54"]]
    with (tmp_path / "b1-cost-quality.csv").open(encoding="utf-8", newline="") as output:
        csv_rows = list(csv.DictReader(output))
    assert [r["strategy"] for r in csv_rows[:3]] == [r["strategy"] for r in fixed]
    assert [r["generator_models"] for r in csv_rows[:3]] == ["oss20", "oss120", "mini54"]


def test_threshold_selection_requires_both_targets_and_preserves_failure():
    metrics = [
        {"threshold": 0.4, "correct": 18, "total_cost_usd": "0.20", "total_cost_cases": 20},
        {"threshold": 0.5, "correct": 19, "total_cost_usd": "0.61", "total_cost_cases": 20},
        {"threshold": 0.6, "correct": 19, "total_cost_usd": "0.55", "total_cost_cases": 19},
        {"threshold": 0.7, "correct": 19, "total_cost_usd": "0.59", "total_cost_cases": 20},
    ]
    strong = {"correct": 20, "total_cost_usd": "1.00", "total_cost_cases": 20, "cases": 20}
    assert choose_threshold(metrics, strong) == (metrics[-1], True)
    assert choose_threshold(metrics[:-1], strong) == (metrics[1], False)


def test_stratified_selection_excludes_ids_and_duplicate_prompts():
    rows = [
        {"case_id": "a1", "prompt": "Already seen", "family": "a"},
        {"case_id": "b1", "prompt": " already   SEEN ", "family": "b"},
        {"case_id": "a2", "prompt": "alpha", "family": "a"},
        {"case_id": "b2", "prompt": "beta", "family": "b"},
        {"case_id": "a3", "prompt": "gamma", "family": "a"},
    ]
    selected = stratified_cases(rows, 3, {"a1"}, {prompt_hash("Already seen")})
    assert {row["case_id"] for row in selected} == {"a2", "b2", "a3"}
    assert len({row["family"] for row in selected[:2]}) == 2


def test_live_acceptance_marks_incomplete_measurements_unknown():
    strong = {"cases": 64, "completed_cases": 64, "correct": 55, "total_cost_cases": 64, "total_cost_usd": "1"}
    router = strong | {"correct": 53, "total_cost_usd": "0.6"}
    assert b3_acceptance(router, strong)["passed"]
    costs_missing = b3_acceptance(router | {"total_cost_cases": 63}, strong)
    assert costs_missing["quality_pass"] is True and costs_missing["cost_pass"] is None
    assert not costs_missing["passed"]
    assert b3_acceptance(router | {"completed_cases": 63}, strong)["quality_pass"] is None


def test_b3_report_scores_responses_and_keeps_fallback_and_billing(tmp_path, monkeypatch):
    cases = [
        {"case_id": f"test-{i}", "domain": "cskh", "answer": {"result": i}}
        for i in range(60)
    ]
    dataset = tmp_path / "cases.jsonl"
    lock = tmp_path / "b3-router-lock.json"
    observations = tmp_path / "observations.jsonl"
    dataset.write_text("\n".join(map(json.dumps, cases)), encoding="utf-8")
    lock.write_text("{}", encoding="utf-8")
    manifest = {
        "cases": [row["case_id"] for row in cases], "domains": {"cskh": 60},
        "dataset_sha256": run_benchmark_g3.file_sha(dataset),
        "router_lock_sha256": run_benchmark_g3.file_sha(lock),
    }
    (tmp_path / "b3-heldout-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = [
        {"case_id": f"test-{i}", "strategy": strategy, "outcome": "success", "response": json.dumps({"result": i}),
         "cost_usd": cost, "first_model": strategy,
         "fallback_reasons": ["classifier", "generator"] if i < 15 and strategy == "router_v2" else []}
        for i in range(60)
        for strategy, cost in (("router_v2", "0.006"), ("fixed_strong", "0.01"), ("fixed_cheap", "0.003"),
                               ("rules_only", "0.006"), ("router_current", "0.007"))
    ]
    observations.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    monkeypatch.setattr(run_benchmark_g3, "NEW_HELDOUT", dataset)
    run_benchmark_g3.b3_report(tmp_path, observations)
    report = json.loads((tmp_path / "b3-evaluation.json").read_text(encoding="utf-8"))
    assert report["acceptance"]["passed"]
    assert report["strategies"]["router_v2"]["fallback_rate"] == 0.25
    assert report["strategies"]["router_v2"]["fallback"]["correct"] == 15
    assert report["strategies"]["rules_only"]["completed_cases"] == 60
    observations.write_text("\n".join(json.dumps(row) for row in rows if row["strategy"] != "rules_only"), encoding="utf-8")
    run_benchmark_g3.b3_report(tmp_path, observations)
    report = json.loads((tmp_path / "b3-evaluation.json").read_text(encoding="utf-8"))
    assert not report["acceptance"]["comparison_complete"]
    assert not report["acceptance"]["passed"]


def test_b3_live_does_not_override_app_egress():
    config = SimpleNamespace(external_egress_app_ids="app_it")
    with pytest.raises(ValueError, match="cskh"):
        validate_scope(config, {"it-helpdesk": ("app_it", "v1"), "cskh": ("app_cs", "v2")})


@pytest.mark.asyncio
async def test_b3_live_routes_with_masking_fallback_and_a_shared_ledger(tmp_path):
    calls = []
    usage = TokenUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12)

    class Provider:
        async def invoke(self, model_id, payload):
            calls.append((model_id, payload))
            if model_id == "cheap":
                raise ProviderTimeoutError(usage=usage)
            return ProviderCompletion('{"result": 3}', usage=usage)

    policy = PolicySnapshot(
        "v1", "app_it", tuple(ModelCandidate(model, "external", True, 10, 0) for model in ("cheap", "strong")),
        dict.fromkeys(("easy", "medium", "hard"), ("strong",)), "hard", 1000, 100,
    )
    routing = SimpleNamespace(policy=policy, providers={"external": Provider()})
    gateway = SimpleNamespace(bind_snapshot=lambda *args: routing)
    config = SimpleNamespace(max_output_tokens=64, classifier_timeout_ms=100, confidence_threshold=0.6)
    record = SimpleNamespace(snapshot=SimpleNamespace(application_id="app_it"))
    case = {"case_id": "one", "prompt": "Contact mai@example.test with the result", "answer": {"result": 3}}
    names = {"cheap": "model_a", "strong": "model_b"}
    prices = dict.fromkeys(names.values(), (Decimal(1), Decimal(2)))
    result = await execute_case(gateway, config, record, case, "router_v2", "cheap", ("cheap", "strong"),
                                names, prices, open_ledger(tmp_path, Decimal("0.50")), None)
    assert [model for model, _ in calls] == ["cheap", "strong"]
    assert all("mai@example.test" not in payload for _, payload in calls)
    assert result["fallback_reasons"] == ["generator_error"]
    assert result["answer_pass"] is True and result["cost_usd"] == "0.000028"
    assert "response" not in result
