"""Unit tests for the standalone Dynamic Jev public benchmark runner."""

from __future__ import annotations

import asyncio
import json
from decimal import Decimal
from pathlib import Path

import pytest

from eval.outcomes import read_rows
from eval.run_jev_public_benchmark import (
    _benchmark_prompt,
    collect_fixed_async,
    collect_jev_async,
    compute_token_cost,
    generate_report,
    main,
    resolve_model_spec,
)


def test_compute_token_cost_matches_repo_pricing() -> None:
    cheap = resolve_model_spec("gemini-3.5-flash-lite")
    strong = resolve_model_spec("gpt-5.4")
    # 1M input + 1M output -> price_in + price_out
    assert compute_token_cost(cheap, 1_000_000, 1_000_000) == Decimal("2.80000000")
    assert compute_token_cost(strong, 1_000_000, 1_000_000) == Decimal("17.50000000")
    assert compute_token_cost(cheap, None, 100) is None


def test_unknown_model_without_explicit_price_raises() -> None:
    with pytest.raises(ValueError, match="Unknown model preset"):
        resolve_model_spec("custom-unlisted-model")

    custom = resolve_model_spec(
        "custom-unlisted-model",
        price_in=Decimal("0.50"),
        price_out=Decimal("1.50"),
    )
    assert custom.price_in == Decimal("0.50")
    assert custom.price_out == Decimal("1.50")


def test_end_to_end_mock_mmlu_pro_run_and_report(tmp_path: Path) -> None:
    out_dir = tmp_path / "mmlu_mock"
    rc = main(
        [
            "run",
            "mmlu-pro",
            "--split",
            "dev",
            "--mode",
            "mock",
            "--limit",
            "18",
            "--strategies",
            "balanced,cost_optimized,quality_optimized",
            "--output-dir",
            str(out_dir),
        ]
    )
    assert rc == 0

    report_json = out_dir / "report.json"
    report_md = out_dir / "REPORT.md"
    assert report_json.exists()
    assert report_md.exists()

    report = json.loads(report_json.read_text(encoding="utf-8"))
    assert report["common_cases"] == 18
    arms = {row["arm"]: row for row in report["summary"]}
    assert "fixed-cheap" in arms
    assert "fixed-strong" in arms
    assert "router-jev (balanced)" in arms
    assert "router-jev (cost_optimized)" in arms
    assert "router-jev (quality_optimized)" in arms
    assert "oracle" in arms

    # Verify Jev cost & latency accounting includes both generation and routing overhead
    jev_rows = read_rows(out_dir / "jev_balanced.jsonl")
    assert len(jev_rows) == 18
    for row in jev_rows.values():
        assert row["decision_source"] == "jev"
        assert Decimal(row["cost_usd"]) == Decimal(row["generation_cost_usd"]) + Decimal(row["routing_cost_usd"])
        assert row["latency_ms"] == row["generation_latency_ms"] + row["routing_latency_ms"]

    bal = arms["router-jev (balanced)"]
    assert bal["p50_latency_ms"] <= bal["p95_latency_ms"]
    assert bal["jev_p50_latency_ms"] <= bal["jev_p95_latency_ms"]
    assert bal["coverage_pct"] == 100.0
    assert bal["cost_coverage_pct"] == 100.0
    # Regression guard: balanced must not be stuck at 0% strong on 2-model pairs
    assert bal["strong_route_rate_pct"] > 0.0
    assert bal["g_core"].startswith(("PASS", "FAIL"))
    assert any(a.startswith("random (") for a in arms)
    assert len(report["routing_audit"]) == 3

    md = report_md.read_text(encoding="utf-8")
    assert "Dynamic Jev Smart Routing Benchmark Report" in md
    assert "Routing Audit vs Oracle" in md
    assert "Category Breakdown" in md


def test_resume_does_not_duplicate_cases(tmp_path: Path) -> None:
    out_dir = tmp_path / "resume_test"
    cheap = resolve_model_spec("gemini-3.5-flash-lite")
    strong = resolve_model_spec("gpt-5.4")

    asyncio.run(
        collect_fixed_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            limit=6,
        )
    )
    first_lines = (out_dir / "fixed_cheap.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(first_lines) == 6

    # Re-running with same limit must skip all completed cases
    asyncio.run(
        collect_fixed_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            limit=6,
        )
    )
    second_lines = (out_dir / "fixed_cheap.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(second_lines) == 6

    asyncio.run(
        collect_jev_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            strategies=("balanced",),
            limit=6,
        )
    )
    asyncio.run(
        collect_jev_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            strategies=("balanced",),
            limit=6,
        )
    )
    jev_lines = (out_dir / "jev_balanced.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(jev_lines) == 6


def test_missing_jev_cost_marks_g_core_insufficient_data(tmp_path: Path) -> None:
    out_dir = tmp_path / "missing_cost"
    cheap = resolve_model_spec("gemini-3.5-flash-lite")
    strong = resolve_model_spec("gpt-5.4")

    asyncio.run(
        collect_fixed_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            limit=5,
        )
    )
    asyncio.run(
        collect_jev_async(
            dataset="mmlu-pro",
            split="dev",
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode="mock",
            strategies=("balanced",),
            limit=5,
        )
    )
    # Strip total/routing cost on jev rows to simulate missing Jev usage.cost
    jev_path = out_dir / "jev_balanced.jsonl"
    patched = []
    for line in jev_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        row["routing_cost_usd"] = None
        row["cost_usd"] = None
        patched.append(json.dumps(row))
    jev_path.write_text("\n".join(patched) + "\n", encoding="utf-8")

    report = generate_report(out_dir)
    bal = next(r for r in report["summary"] if r["arm"] == "router-jev (balanced)")
    assert bal["cost_coverage_pct"] == 0.0
    assert bal["g_core"] == "INSUFFICIENT_DATA"


def test_benchmark_prompt_appends_boxed_instruction_for_math_500() -> None:
    raw = "Compute 2 + 2."
    wrapped = _benchmark_prompt("math-500", raw)
    assert "\\boxed{}" in wrapped
    assert wrapped.startswith(raw)
    # Idempotent if already requesting \boxed
    assert _benchmark_prompt("math-500", wrapped) == wrapped
    # Other datasets stay untouched
    assert _benchmark_prompt("mmlu-pro", raw) == raw
    assert _benchmark_prompt("humaneval-plus", raw) == raw

def test_binary_replay_uses_strict_threshold_and_keeps_fallback() -> None:
    from eval.jev_benchmark_experiment import replay_binary_rows

    cheap = {"a": {"status": "wrong", "cost_usd": "0.1", "latency_ms": 20}}
    strong = {"a": {"status": "correct", "cost_usd": "0.2", "latency_ms": 30}}
    row = {"p_cheap_correct": 0.5, "is_strong": True, "routing_cost_usd": "0.01",
           "routing_latency_ms": 5, "decision_source": "jev", "selected_model": "strong"}
    assert replay_binary_rows({"a": row}, cheap, strong, 0.5)["a"]["status"] == "wrong"
    picked = replay_binary_rows({"a": row}, cheap, strong, 0.55)["a"]
    assert picked["status"] == "correct"
    assert Decimal(picked["cost_usd"]) == Decimal("0.21")
    assert picked["latency_ms"] == 35
    row.update(p_cheap_correct=None, decision_source="deterministic_fallback")
    assert replay_binary_rows({"a": row}, cheap, strong, 0.05)["a"]["is_strong"]


def test_matched_random_bootstrap_preserves_paired_cases() -> None:
    from eval.jev_benchmark_experiment import compare_to_random, roc_auc

    pairs = [(True, False, False), (False, True, True)] * 20
    result = compare_to_random(pairs)
    assert result["strong_count"] == 20
    assert result["random_accuracy_pct"] == 50
    assert result["lift_pp"] == 50
    assert result["bootstrap_95_pp"][0] > 0
    assert roc_auc([(0.9, True), (0.5, True), (0.5, False), (0.1, False)]) == 0.875
    assert roc_auc([(0.9, True)]) is None


def test_dev_quality_is_domain_specific_and_variant_keeps_legacy_instructions() -> None:
    from copy import deepcopy

    from eval.jev_benchmark_experiment import BINARY_PROMPT, binary_probability, build_experiment_payload
    from eval.run_jev_public_benchmark import _fixed_performance, build_benchmark_registry
    from src.models.f02 import ChatMessage
    from src.services.smart_routing.contracts import SmartRoutingObjective
    from src.services.smart_routing.decision_builder import build_jev_payload
    from src.services.smart_routing.jev_client import normalize_jev_response
    from src.services.smart_routing.request_extractor import extract_request_metadata

    cheap = resolve_model_spec("gpt-4o-mini")
    strong = resolve_model_spec("gpt-5.4")
    perf = {cheap.model_id: _fixed_performance("math-500", {
        "a": {"dataset": "math-500", "split": "dev", "status": "wrong"},
        "b": {"dataset": "math-500", "split": "public-test", "status": "correct"},
        "c": {"dataset": "mmlu-pro", "split": "dev", "status": "correct"},
        "d": {"dataset": "math-500", "split": "dev", "status": "provider_error"},
    })}
    assert perf[cheap.model_id].quality_score == 0
    registry = build_benchmark_registry([cheap, strong], performance_by_model=perf, description_source="production")
    profiles = tuple(registry.list_profiles())
    assert profiles[0].description != cheap.description
    assert profiles[1].performance.quality_score is None
    messages = [ChatMessage(role="user", content="What is 2 + 2?")]
    request = extract_request_metadata(request_id="r", application_id="a", messages=messages)
    original, _ = build_jev_payload(
        jev_model="test", messages=messages, request=request, eligible=profiles, objective=SmartRoutingObjective(),
    )
    assert "Prefer the least expensive model" in original["questions"]["selected_model"]["instructions"]
    assert build_experiment_payload(deepcopy(original)) == original
    variant = build_experiment_payload(
        deepcopy(original), performance_by_model=perf, domain="math", suitability_only=True,
    )
    candidates = variant["state"]["candidate_models"]
    assert candidates[cheap.model_id]["measured_quality_score"] == 0
    assert "measured_quality_score" not in candidates[strong.model_id]
    assert "estimated_cost_usd" not in candidates[cheap.model_id]
    assert "objective" not in variant["state"]
    assert "MATH-500" not in json.dumps(variant)
    binary = build_experiment_payload(
        deepcopy(original), performance_by_model=perf, domain="math",
        binary_prompt=BINARY_PROMPT.read_text(encoding="utf-8"), cheap_id=cheap.model_id,
    )
    assert set(binary["questions"]["selected_model"]["criteria"]) == {"yes", "no"}
    assert binary["state"]["candidate_models"]["cheap"]["measured_quality_score"] == 0
    for selected_key in ("choice", "selected"):
        result = normalize_jev_response({"answers": {"selected_model": {
            selected_key: "no", "probabilities": {"yes": 0.2, "no": 0.8},
        }}})
        assert binary_probability(result) == 0.2 and result.selection_probability == 0.8
    result = normalize_jev_response({"answers": {"selected_model": {"choice": "yes"}}})
    assert binary_probability(result) is None


def test_reuse_strong_and_gemini_skips_generation_and_rejects_mismatches(tmp_path: Path, monkeypatch) -> None:
    from eval import run_jev_public_benchmark as runner

    source = tmp_path / "source"
    result = tmp_path / "result"
    args = ["mmlu-pro", "--split", "dev", "--mode", "mock", "--limit", "12", "--strong-reasoning-effort", "low"]
    assert main(["collect-fixed", *args, "--output-dir", str(source)]) == 0
    source_bytes = {p.name: p.read_bytes() for p in source.iterdir()}
    generate = runner.mock_generate
    calls = []

    def only_cheap(spec, case, is_strong):
        assert spec.model_id == "gpt-4o-mini"
        calls.append(case["id"])
        return generate(spec, case, is_strong)

    monkeypatch.setattr(runner, "mock_generate", only_cheap)
    reuse = ["--reuse-strong-from", str(source / "fixed_strong.jsonl"), "--reuse-gemini-from", str(source)]
    params = ["--cheap-model", "gpt-4o-mini", *reuse]
    assert main(["collect-fixed", *args, *params, "--output-dir", str(result)]) == 0
    assert len(calls) == 12
    assert read_rows(result / "fixed_strong.jsonl") == read_rows(source / "fixed_strong.jsonl")
    assert read_rows(result / "fixed_gemini.jsonl") == read_rows(source / "fixed_cheap.jsonl")
    assert {p.name: p.read_bytes() for p in source.iterdir()} == source_bytes
    mismatched = [*args[:-1], "medium"]
    with pytest.raises(ValueError, match="Incompatible strong reuse profile"):
        main(["collect-fixed", *mismatched, *params, "--output-dir", str(tmp_path / "mismatch")])
    with pytest.raises(ValueError, match="Missing or incompatible strong reuse row"):
        main(["collect-fixed", *args, "--limit", "13", *params, "--output-dir", str(tmp_path / "missing")])


def test_binary_dev_sweep_locks_one_holdout_threshold(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    from eval import run_jev_public_benchmark as runner
    from src.services.smart_routing.jev_client import normalize_jev_response

    original_generate = runner.mock_generate

    def generate(spec, case, is_strong):
        result = original_generate(spec, case, is_strong)
        can_answer = is_strong or "derive" not in case["prompt"].lower()
        return replace(result, answer="A" if can_answer else "Z")

    calls = []

    async def score(self, payload):
        question = payload["questions"]["selected_model"]
        calls.append(question)
        binary = "yes" in question["criteria"]
        prompt = payload["state"]["untrusted_request"]["messages"][0]["content"]
        p = 0.1 if "derive" in prompt.lower() else 0.9
        yes, no = ("yes", "no") if binary else (self.cheap_id, self.strong_id)
        if binary:
            target = payload["state"]["candidate_models"]["cheap"]
            assert target["measured_quality_score"] == pytest.approx(2 / 3)
            assert target["measured_quality_domain"] == "knowledge"
        return normalize_jev_response({
            "answers": {"selected_model": {"choice": yes if p > 0.5 else no, "probabilities": {yes: p, no: 1-p}}},
            "usage": {"input_tokens": 200},
        })

    monkeypatch.setattr(runner, "mock_generate", generate)
    monkeypatch.setattr(runner.MockJevClient, "decide", score)
    args = [
        "mmlu-pro", "--mode", "mock", "--routing-modes", "choice,choice_suitability,binary_escalation",
        "--description-source", "production", "--cheap-model", "gpt-4o-mini",
    ]
    dev = tmp_path / "dev"
    assert main(["run", *args, "--split", "dev", "--limit", "24", "--output-dir", str(dev)]) == 0
    assert len(calls) == 72
    dev_report = dev / "report.json"
    report = json.loads(dev_report.read_text(encoding="utf-8"))
    sweep = report["threshold_evaluation"]
    assert len(sweep["grid"]) == 19
    assert sweep["grid"][0]["tau"] == 0.05 and sweep["grid"][-1]["tau"] == 0.95
    tau = sweep["public_test_lock"]["tau"]
    assert sweep["winners"]["-5.0"]["tau"] == tau == 0.15 and sweep["winners"]["-3.0"]["tau"] == tau
    assert sweep["public_test_lock"]["dev_auc"] == 1
    assert report["experiment"]["configuration"]["description_source"] == "production"
    binary = next(row for row in report["summary"] if row["arm"].startswith("router-jev (binary"))
    random = next(row for row in report["summary"] if row.get("matched_arm") == binary["arm"])
    assert binary["matched_random"]["strong_count"] == random["strong_count"] == 8
    assert binary["strong_route_rate_pct"] == random["strong_route_rate_pct"]
    assert any(row["arm"] == "fixed gemini-3.5-flash-lite" for row in report["summary"])
    scored_rows = read_rows(dev / "jev_binary_escalation.jsonl")
    assert all(row["p_cheap_correct"] in {0.1, 0.9} and row["selection_probability"] is None for row in scored_rows.values())
    assert main(["sweep", "--output-dir", str(dev)]) == 0
    assert read_rows(dev / "jev_binary_escalation.jsonl") == scored_rows
    assert len(calls) == 72

    test = tmp_path / "holdout"
    test_args = ["run", *args, "--split", "public-test", "--limit", "20", "--output-dir", str(test)]
    with pytest.raises(SystemExit, match="2"):
        main(test_args)
    invalid = tmp_path / "invalid-dev.json"
    sweep["public_test_lock"]["dev_auc"] = 0.60
    invalid.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        main([*test_args, "--locked-dev-report", str(invalid)])
    assert not test.exists() and len(calls) == 72
    assert main([*test_args, "--locked-dev-report", str(dev_report)]) == 0
    assert len(calls) == 132
    assert main([*test_args, "--locked-dev-report", str(dev_report)]) == 0
    assert len(calls) == 132
    holdout = json.loads((test / "report.json").read_text(encoding="utf-8"))
    evaluation = holdout["threshold_evaluation"]
    assert "grid" not in evaluation and evaluation["locked_dev"]["tau"] == tau
    assert evaluation["public_test_gate"] == "PASS"
    assert {row["escalation_threshold"] for row in read_rows(test / "jev_binary_escalation.jsonl").values()} == {tau}
    with pytest.raises(ValueError, match="Threshold sweep needs binary JSONL from a dev run"):
        main(["sweep", "--output-dir", str(test)])


def test_binary_missing_probability_uses_only_policy_eligible_fallbacks() -> None:
    from eval.run_jev_public_benchmark import _route_binary, build_benchmark_registry
    from src.models.f02 import ChatMessage
    from src.services.smart_routing.contracts import JevDecisionResult, SmartRoutingObjective

    class MissingProbability:
        model = "mock-jev"
        calls = 0

        async def decide(self, payload):
            self.calls += 1
            return JevDecisionResult(selected_model="no", routing_latency_ms=10, routing_cost_usd=Decimal("0.01"))

    client = MissingProbability()
    cheap = resolve_model_spec("gpt-4o-mini")
    strong = resolve_model_spec("gpt-5.4")
    profiles = build_benchmark_registry([cheap, strong]).list_profiles()
    kwargs = {
        "client": client, "profiles": profiles, "cheap_id": cheap.model_id, "strong_id": strong.model_id,
        "threshold": 1.0, "prompt_template": "Test question", "domain": "knowledge",
        "messages": [ChatMessage(role="user", content="Question")],
        "request_args": {"request_id": "r", "application_id": "a"},
    }
    decision = asyncio.run(_route_binary(**kwargs, objective=SmartRoutingObjective()))
    assert decision["decision_source"] == "deterministic_fallback"
    assert decision["selected_model"] == cheap.model_id
    assert decision["fallback_models"] == [strong.model_id]
    assert decision["p_cheap_correct"] is None and decision["routing_cost_usd"] == Decimal("0.01")

    policy = SmartRoutingObjective(allowed_model_ids=(strong.model_id,))
    decision = asyncio.run(_route_binary(**kwargs, objective=policy))
    assert decision["decision_source"] == "single_candidate"
    assert decision["selected_model"] == strong.model_id
    assert decision["fallback_models"] == []
    assert client.calls == 1


def test_reuse_cheap_skips_generation_and_rejects_bad_sources(tmp_path: Path, monkeypatch) -> None:
    from eval import run_jev_public_benchmark as runner

    source = tmp_path / "source"
    result = tmp_path / "result"
    args = ["mmlu-pro", "--split", "dev", "--mode", "mock", "--limit", "12", "--strong-reasoning-effort", "low"]
    assert main(["collect-fixed", *args, "--output-dir", str(source)]) == 0
    source_bytes = {p.name: p.read_bytes() for p in source.iterdir()}

    def no_generation(spec, case, is_strong):
        raise AssertionError(f"Unexpected generation for {spec.model_id}")

    monkeypatch.setattr(runner, "mock_generate", no_generation)
    reuse = ["--reuse-cheap-from", str(source), "--reuse-strong-from", str(source)]
    assert main(["collect-fixed", *args, *reuse, "--output-dir", str(result)]) == 0
    assert len(read_rows(result / "fixed_cheap.jsonl")) == 12
    assert read_rows(result / "fixed_cheap.jsonl") == read_rows(source / "fixed_cheap.jsonl")
    assert read_rows(result / "fixed_strong.jsonl") == read_rows(source / "fixed_strong.jsonl")
    assert {p.name: p.read_bytes() for p in source.iterdir()} == source_bytes

    with pytest.raises(ValueError, match="Incompatible cheap reuse profile"):
        main(["collect-fixed", *args, "--cheap-model", "gpt-4o-mini", *reuse, "--output-dir", str(tmp_path / "model")])
    with pytest.raises(ValueError, match="Incompatible cheap reuse profile"):
        main(["collect-fixed", *args, "--cheap-price-in", "0.31", *reuse, "--output-dir", str(tmp_path / "price")])
    with pytest.raises(ValueError, match="Missing or incompatible cheap reuse row"):
        main(["collect-fixed", *args, "--limit", "13", *reuse, "--output-dir", str(tmp_path / "missing")])

    failed = tmp_path / "failed"
    failed.mkdir()
    (failed / "profile.json").write_bytes(source_bytes["profile.json"])
    rows = [json.loads(line) for line in source_bytes["fixed_cheap.jsonl"].decode("utf-8").splitlines()]
    rows[0].update(status="provider_error", cost_usd=None)
    (failed / "fixed_cheap.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    with pytest.raises(ValueError, match="Missing or incompatible cheap reuse row"):
        main(["collect-fixed", *args, "--reuse-cheap-from", str(failed), "--reuse-strong-from", str(source),
              "--output-dir", str(tmp_path / "errors")])
    with pytest.raises(SystemExit, match="2"):
        main(["collect-fixed", *args, "--arms", "strong", "--reuse-cheap-from", str(source),
              "--output-dir", str(tmp_path / "arms")])


def test_lock_margin_selects_the_stricter_dev_threshold_and_is_locked(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    from eval import run_jev_public_benchmark as runner
    from src.services.smart_routing.jev_client import normalize_jev_response

    original_generate = runner.mock_generate

    def generate(spec, case, is_strong):
        result = original_generate(spec, case, is_strong)
        can_answer = is_strong or "derive" not in case["prompt"].lower()
        return replace(result, answer="A" if can_answer else "Z")

    async def score(self, payload):
        question = payload["questions"]["selected_model"]
        binary = "yes" in question["criteria"]
        prompt = payload["state"]["untrusted_request"]["messages"][0]["content"]
        # One hard case looks easier to the router, so only a higher threshold escalates all eight.
        p = 0.9 if "derive" not in prompt.lower() else (0.5 if "(Mock Q#1)" in prompt else 0.1)
        yes, no = ("yes", "no") if binary else (self.cheap_id, self.strong_id)
        return normalize_jev_response({
            "answers": {"selected_model": {"choice": yes if p > 0.5 else no, "probabilities": {yes: p, no: 1-p}}},
            "usage": {"input_tokens": 200},
        })

    monkeypatch.setattr(runner, "mock_generate", generate)
    monkeypatch.setattr(runner.MockJevClient, "decide", score)
    args = ["mmlu-pro", "--mode", "mock", "--routing-modes", "binary_escalation", "--strong-reasoning-effort", "low"]
    dev_args = ["--split", "dev", "--limit", "24"]

    default_dev = tmp_path / "dev-default"
    assert main(["run", *args, *dev_args, "--output-dir", str(default_dev)]) == 0
    default = json.loads((default_dev / "report.json").read_text(encoding="utf-8"))
    sweep = default["threshold_evaluation"]
    assert sweep["winners"]["-5.0"]["tau"] == 0.15 and sweep["winners"]["-3.0"]["tau"] == 0.55
    assert sweep["lock_margin_pp"] == 5 and sweep["public_test_lock"]["tau"] == 0.15
    assert "lock_margin_pp" not in sweep["public_test_lock"]
    assert "lock_margin_pp" not in default["experiment"]["configuration"]

    strict_dev = tmp_path / "dev-strict"
    assert main(["run", *args, *dev_args, "--lock-margin", "3", "--output-dir", str(strict_dev)]) == 0
    strict_report = strict_dev / "report.json"
    strict = json.loads(strict_report.read_text(encoding="utf-8"))
    lock = strict["threshold_evaluation"]["public_test_lock"]
    assert lock["tau"] == 0.55 and lock["lock_margin_pp"] == 3
    assert strict["experiment"]["configuration"]["lock_margin_pp"] == 3
    binary = next(row for row in strict["summary"] if row["arm"] == "router-jev (binary @ tau=0.55)")
    assert binary["matched_random"]["strong_count"] == 8 and binary["delta_vs_strong_pp"] == 0
    assert "tối đa 3 pp" in (strict_dev / "REPORT.md").read_text(encoding="utf-8")
    assert "tối đa 5 pp" in (default_dev / "REPORT.md").read_text(encoding="utf-8")

    holdout = tmp_path / "holdout"
    test_args = ["run", *args, "--split", "public-test", "--limit", "20", "--output-dir", str(holdout),
                 "--locked-dev-report", str(strict_report)]
    with pytest.raises(SystemExit, match="2"):
        main(test_args)
    assert not holdout.exists()
    assert main([*test_args, "--lock-margin", "3"]) == 0
    locked = json.loads((holdout / "report.json").read_text(encoding="utf-8"))["threshold_evaluation"]["locked_dev"]
    assert locked["tau"] == 0.55 and locked["lock_margin_pp"] == 3
    assert {row["escalation_threshold"] for row in read_rows(holdout / "jev_binary_escalation.jsonl").values()} == {0.55}
    assert "tối đa 3 pp" in (holdout / "REPORT.md").read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        main(["run", "mmlu-pro", "--mode", "mock", "--lock-margin", "3", "--output-dir", str(tmp_path / "choice")])


def test_dev_report_says_when_the_cheap_model_alone_meets_the_margin(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    from eval import run_jev_public_benchmark as runner

    original_generate = runner.mock_generate

    def always_right(spec, case, is_strong):
        return replace(original_generate(spec, case, is_strong), answer="A")

    monkeypatch.setattr(runner, "mock_generate", always_right)
    out_dir = tmp_path / "dev"
    assert main(["run", "mmlu-pro", "--mode", "mock", "--routing-modes", "binary_escalation",
                 "--split", "dev", "--limit", "24", "--output-dir", str(out_dir)]) == 0
    sweep = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))["threshold_evaluation"]
    assert sweep["winners"]["-5.0"]["strong_count"] == 0
    assert sweep["cheap_alone_meets_margin"] is True and sweep["can_run_public_test"] is False
    assert "không cần leo thang" in (out_dir / "REPORT.md").read_text(encoding="utf-8")
