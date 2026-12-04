"""Kiểm thử offline cho bộ benchmark sạch 2 miền và logic tính ma trận / ablation."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from decimal import Decimal
from shutil import copyfile
from types import SimpleNamespace

import pytest

from eval import run_clean_benchmark as benchmark
from eval.build_clean_suite import (
    DOMAINS,
    OUT_DIR,
    PROMPT_EXAMPLES,
    _load_exclusions,
    build_clean_suite,
    normalize_prompt,
)
from eval.guarded import BudgetLedger
from eval.outcomes import append_row, read_rows
from eval.routing_suite import read_jsonl
from eval.run_clean_benchmark import _sync_dotenv_provider_keys, compute_report, load_dataset, rubric_hash
from src.config import get_settings
from src.models.observability import TokenUsage
from src.models.routing import DIFFICULTIES, ProviderCompletion
from src.services.prompt_classifier import TASK_TYPES
from src.services.prompt_routing import ProviderTimeoutError


def test_step_two_displays_end_to_end_and_classifier_latency():
    strategy = {
        "correct": 1, "scored_cases": 1, "accuracy_on_scored": 1.0, "strong_only": {"missed": 0, "total": 0},
        "oracle_match": 1, "oracle_eligible": 1, "oracle_match_rate": 1.0,
        "total_cost_usd": "0.01", "cost_saved_vs_strong_pct": 0,
    }
    report = {
        "dataset_cases": 1, "determinable_3arm_cases": 1, "strong_only": {"count": 0, "case_ids": []},
        "strategies": {
            "rules_only": strategy | {"p50_ms": 782, "p95_ms": 8750},
            "gpt54_nano_v1": strategy | {"p50_ms": 1751, "p95_ms": 9781},
        },
        "groups": {},
        "labels": {"gpt54_nano_v1": {
            "valid_labels": 1, "cases": 1, "confident_labels": 1, "difficulty_match": 1,
            "difficulty_match_on_valid": 1.0, "p50_ms": 969, "p95_ms": 1094,
        }},
        "threshold_sensitivity": {},
        "policy_comparison": {"configurations": []},
    }

    markdown = benchmark.render_markdown_report(report)
    rows = {line.split("|")[1].strip(): line for line in markdown.splitlines() if line.startswith("|")}

    assert rows["Chiến lược / Classifier"].endswith("| p50 / p95 end-to-end (ms) | p50 / p95 classifier (ms) |")
    assert rows["`gpt54_nano_v1`"].endswith("| 1751 / 9781 | 969 / 1094 |")
    assert rows["`rules_only`"].endswith("| 782 / 8750 | — |")


@pytest.fixture
def sensitivity_report():
    cell = {"correct": 1, "scored_cases": 1, "accuracy": 1.0, "strong_only_missed": 0, "total_cost_usd": "0.01"}
    return {
        "dataset_cases": 1, "determinable_3arm_cases": 1, "strong_only": {"count": 0, "case_ids": []},
        "strategies": {}, "groups": {}, "labels": {}, "policy_comparison": {"configurations": []},
        "threshold_sensitivity": {"nano_v1": {"0.80": cell, "0.60": cell, "0.70": cell}},
    }


def test_sensitivity_renders_only_the_three_saved_thresholds(sensitivity_report):
    markdown = benchmark.render_markdown_report(sensitivity_report)

    header = next(line for line in markdown.splitlines() if line.startswith("| Classifier |"))
    assert [cell.split("`")[1] for cell in header.split("|")[2:-1]] == ["T=0.60", "T=0.70", "T=0.80"]


def test_sensitivity_displays_missing_classifier_threshold(sensitivity_report):
    thresholds = sensitivity_report["threshold_sensitivity"]
    thresholds["nano_v2"] = {"0.60": thresholds["nano_v1"]["0.60"], "0.90": thresholds["nano_v1"]["0.80"]}

    markdown = benchmark.render_markdown_report(sensitivity_report)

    rows = {line.split("|")[1].strip(): line.split("|")[2:-1] for line in markdown.splitlines() if line.startswith("|")}
    assert rows["`nano_v1`"][-1].strip() == "—"
    assert [cell.strip() for cell in rows["`nano_v2`"][1:3]] == ["—", "—"]
    assert "1/1" in rows["`nano_v2`"][-1]


@pytest.mark.parametrize("empty_diagnostics", [False, True], ids=["missing", "empty"])
def test_render_omits_generator_diagnostics_without_data(sensitivity_report, empty_diagnostics):
    if empty_diagnostics:
        sensitivity_report["dev_generator_diagnostics"] = {}

    assert "Cắt đầu ra và độ ổn định" not in benchmark.render_markdown_report(sensitivity_report)


def test_render_displays_saved_generator_diagnostics(sensitivity_report):
    sensitivity_report["dev_generator_diagnostics"] = {
        "gpt54_mini": {
            "length": 2, "rows": 10, "repeat_runs": 4,
            "changed": 1, "repeat_comparable": 4, "change_rate": 0.25,
        },
    }

    markdown = benchmark.render_markdown_report(sensitivity_report)

    assert "## Cắt đầu ra và độ ổn định" in markdown
    assert "| gpt54_mini | 2/10 | 4 | 1/4 | 25.0% |" in markdown.splitlines()


def test_render_writes_only_markdown_from_saved_report(tmp_path, monkeypatch, sensitivity_report):
    report_path = tmp_path / "report.json"
    report_path.write_bytes(json.dumps(sensitivity_report, indent=4).encode("utf-8"))
    original_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()

    def unexpected_call(*_args, **_kwargs):
        pytest.fail("render must only read saved metrics")

    monkeypatch.setattr(benchmark, "compute_report", unexpected_call)
    monkeypatch.setattr(benchmark, "load_dataset", unexpected_call)
    monkeypatch.setattr(benchmark, "_sync_dotenv_provider_keys", unexpected_call)

    assert benchmark.main(["render", "--output-dir", str(tmp_path)]) == 0

    assert hashlib.sha256(report_path.read_bytes()).hexdigest() == original_sha
    assert {path.name for path in tmp_path.iterdir()} == {"REPORT.md", "report.json"}
    assert (tmp_path / "REPORT.md").read_text(encoding="utf-8") == benchmark.render_markdown_report(sensitivity_report)


def test_clean_suite_invariants(tmp_path):
    manifest = build_clean_suite(tmp_path)
    assert manifest["heldout_sealed"] is True

    dev = read_jsonl(tmp_path / "dev.jsonl")
    held = read_jsonl(tmp_path / "heldout.jsonl")
    assert len(dev) == 60
    assert len(held) == 36

    for domain in DOMAINS:
        for diff in DIFFICULTIES:
            assert sum(1 for r in dev if r["domain"] == domain and r["difficulty"] == diff) == 10
            assert sum(1 for r in held if r["domain"] == domain and r["difficulty"] == diff) == 6

    used_48, used_64, excluded_prompts = _load_exclusions()
    for row in dev + held:
        assert row["domain"] in DOMAINS
        assert row["task_type"] in TASK_TYPES
        assert row["difficulty"] in DIFFICULTIES
        assert row["case_id"] not in used_48 and row["case_id"] not in used_64
        norm = normalize_prompt(row["prompt"])
        assert norm not in excluded_prompts
        for ex in PROMPT_EXAMPLES:
            assert ex not in norm

    assert not ({r["case_id"] for r in dev} & {r["case_id"] for r in held})
    assert not ({(r["domain"], r["lineage"]) for r in dev} & {(r["domain"], r["lineage"]) for r in held})
    assert not ({normalize_prompt(r["prompt"]) for r in dev} & {normalize_prompt(r["prompt"]) for r in held})

    # Verify committed clean_v1 matches builder output deterministically
    committed_manifest = json.loads((OUT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert committed_manifest["sha256"] == manifest["sha256"]


def test_heldout_sealed_guard(tmp_path):
    held = tmp_path / "heldout.jsonl"
    held.write_text(
        json.dumps({"case_id": "c1", "split": "heldout", "prompt": "hi"}) + "\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit, match="held-out"):
        load_dataset(held, unseal_heldout=False)
    loaded = load_dataset(held, unseal_heldout=True)
    assert len(loaded) == 1


def test_matrix_compute_and_rubric_cache(tmp_path):
    cases = [
        {
            "case_id": "c_easy",
            "lineage": "l1",
            "domain": "it-helpdesk",
            "app_id": "pilot_it_helpdesk",
            "split": "dev",
            "task_type": "conversion",
            "difficulty": "easy",
            "prompt": "Đổi 2 giờ sang phút",
            "grading": "reference",
            "answer": "120",
            "rubric": None,
        },
        {
            "case_id": "c_med",
            "lineage": "l2",
            "domain": "cskh",
            "app_id": "pilot_cskh",
            "split": "dev",
            "task_type": "reasoning",
            "difficulty": "medium",
            "prompt": "Tính SLA xử lý hoàn tiền",
            "grading": "reference",
            "answer": "48h",
            "rubric": None,
        },
        {
            "case_id": "c_hard",
            "lineage": "l3",
            "domain": "it-helpdesk",
            "app_id": "pilot_it_helpdesk",
            "split": "dev",
            "task_type": "reasoning",
            "difficulty": "hard",
            "prompt": "Chẩn đoán sự cố chứng chỉ SSO và nêu phương án rollback",
            "grading": "rubric",
            "answer": None,
            "rubric": ["Nêu nguyên nhân gốc", "Nêu bước rollback"],
        },
    ]

    # c_easy: all pass; c_med: gemini wrong, qwen & gpt54 pass; c_hard (rubric): only gpt54 passes -> strong_only!
    answers = {
        "gemini_flash_lite": [
            ("c_easy", True, None, 100, 50, 200),
            ("c_med", False, None, 100, 50, 220),
            ("c_hard", None, "sha_g_hard", 200, 100, 300),
        ],
        "qwen3_27b": [
            ("c_easy", True, None, 100, 50, 180),
            ("c_med", True, None, 100, 50, 210),
            ("c_hard", None, "sha_q_hard", 200, 100, 290),
        ],
        "gpt54_mini": [
            ("c_easy", True, None, 100, 50, 350),
            ("c_med", True, None, 100, 50, 380),
            ("c_hard", None, "sha_s_hard", 200, 100, 600),
        ],
    }
    for arm, rows in answers.items():
        for cid, passed, resp_sha, pt, ct, lat in rows:
            append_row(
                tmp_path / f"answers_{arm}.jsonl",
                {
                    "case_id": cid,
                    "app_id": "pilot_it_helpdesk",
                    "arm": arm,
                    "outcome": "success",
                    "error": None,
                    "response_sha256": resp_sha,
                    "answer_pass": passed,
                    "latency_ms": lat,
                    "prompt_tokens": pt,
                    "completion_tokens": ct,
                },
            )

    rhash = rubric_hash(cases[2]["rubric"])
    for resp_sha, passed_list in [
        ("sha_g_hard", [True, False]),
        ("sha_q_hard", [False, True]),
        ("sha_s_hard", [True, True]),
    ]:
        append_row(
            tmp_path / "judge_reviews.jsonl",
            {
                "case_id": "c_hard",
                "response_sha256": resp_sha,
                "rubric_sha256": rhash,
                "judge_model": "gpt-4o",
                "criteria_passed": passed_list,
                "verdict": all(passed_list),
            },
        )

    # Classifier gpt4o_mini_v2: c_easy -> easy (0.9), c_med -> medium (0.75), c_hard -> easy (0.65 -> misses strong_only at 0.60, rescued at 0.80!)
    for cid, diff, conf in [
        ("c_easy", "easy", 0.90),
        ("c_med", "medium", 0.75),
        ("c_hard", "easy", 0.65),
    ]:
        append_row(
            tmp_path / "labels_gpt4o_mini_v2.jsonl",
            {
                "case_id": cid,
                "app_id": "pilot_it_helpdesk",
                "arm": "gpt4o_mini_v2",
                "task": "reasoning",
                "difficulty": diff,
                "confidence": conf,
                "status": "success",
                "error": None,
                "latency_ms": 120,
                "cost_usd": "0.000050",
                "calls": 1,
            },
        )

    report = compute_report(cases, tmp_path, classifier_key="gpt4o_mini", prompt_version="v2")
    assert report["strong_only"]["count"] == 1
    assert report["strong_only"]["case_ids"] == ["c_hard"]
    assert report["strategies"]["oracle_cheapest_correct"]["correct"] == 3
    assert report["strategies"]["gpt4o_mini_v2"]["correct"] == 2
    assert report["strategies"]["gpt4o_mini_v2"]["strong_only"]["missed"] == 1

    sens = report["threshold_sensitivity"]["gpt4o_mini_v2"]
    assert sens["0.60"]["strong_only_missed"] == 1
    assert sens["0.80"]["strong_only_missed"] == 0
    assert sens["0.80"]["correct"] == 3
    comparison = report["policy_comparison"]
    assert comparison["classifier_key"] == "gpt4o_mini" and comparison["prompt_version"] == "v2"
    assert comparison["selected"]["confidence_threshold"] == .70
    manifest = {"heldout_sealed": True, "counts": {"dev": {"total": 3}}, "version": "fixture",
                "sha256": {"dev.jsonl": "dev-sha", "heldout.jsonl": "heldout-sha"}}
    with pytest.raises(SystemExit, match="khác với bằng chứng dev"):
        benchmark.lock_candidate(report, manifest, tmp_path)
    locked = benchmark.lock_candidate(report, manifest, tmp_path, classifier_key="gpt4o_mini", prompt_version="v2")
    assert locked["classifier"]["model"] == "gpt-4o-mini" and locked["classifier"]["prompt_version"] == "v2"


@pytest.mark.parametrize("budget", ["0", "1.21", "NaN"])
def test_clean_benchmark_rejects_unapproved_budget(budget, capsys):
    with pytest.raises(SystemExit) as error:
        benchmark.main(["label", "--budget-usd", budget, "--classifiers", "gpt54_nano_v4"])
    assert error.value.code == 2
    assert "1,20 USD" in capsys.readouterr().err


def test_sync_dotenv_provider_keys_overrides_stale_os_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-stale-os-key")
    get_settings.cache_clear()
    dotenv_file = tmp_path / ".env"
    dotenv_file.write_text("OPENAI_API_KEY=sk-fresh-dotenv-key\n", encoding="utf-8")

    _sync_dotenv_provider_keys(dotenv_file)
    try:
        assert get_settings().openai_api_key == "sk-fresh-dotenv-key"
    finally:
        get_settings.cache_clear()


@pytest.mark.parametrize(("label", "threshold", "model"), [
    ({"status": "success", "difficulty": "easy", "confidence": .60}, .60, "gemini_flash_lite"),
    ({"status": "success", "difficulty": "medium", "confidence": .60}, .60, "gemini_flash_lite"),
    ({"status": "success", "difficulty": "medium", "confidence": .60}, .70, "gpt54_mini"),
    ({"status": "success", "difficulty": "hard", "confidence": 1}, .60, "gpt54_mini"),
    ({"status": "timeout"}, .60, "gpt54_mini"),
    ({"status": "egress_denied"}, .60, None),
    (None, .60, None),
])
def test_two_tier_policy(label, threshold, model):
    assert benchmark._route_tier_at_threshold(label, threshold, "2_tiers")[0] == model


@pytest.fixture
def locked_policy():
    return {
        "locked_at": "before-test", "heldout_sha256": "fixture", "policy": "2_tiers",
        "classifier": {"model": benchmark.CLASSIFIER_MODELS["gpt54_nano"].model, "prompt_version": "v1",
                       "max_output_tokens": 256, "reasoning_effort": "none"},
        "confidence_threshold": .60, "use_rubric_on_classifier_failure": False, "uncertain_difficulty": "hard",
        "routes": {"easy": {"primary": "gemini_flash_lite", "fallback": ["gpt54_mini"]},
                   "medium": {"primary": "gemini_flash_lite", "fallback": ["gpt54_mini"]},
                   "hard": {"primary": "gpt54_mini", "fallback": []}},
    }


async def test_regression_report_uses_real_router_paths_and_cached_judge(tmp_path, monkeypatch, locked_policy):
    for key, generator in benchmark.GENERATORS.items():
        monkeypatch.setitem(benchmark.GENERATORS, key, replace(generator, pause_s=0))
    monkeypatch.setenv(benchmark.EGRESS_ENV, ",".join(sorted(benchmark.HELDOUT_APPS)))
    seen = []
    usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)

    class MockProvider:
        async def invoke(self, model_id, payload):
            seen.append(model_id)
            prompt = json.loads(payload)["messages"][0]["content"]
            assert "example.com" not in prompt and "0901234567" not in prompt
            if model_id == "gemini_flash_lite":
                raise ProviderTimeoutError(usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0))
            return ProviderCompletion("Có phương án rollback.", usage)

    judge_calls = []

    async def mock_completion(**kwargs):
        content = kwargs["messages"][1]["content"]
        assert "example.com" not in content and "0901234567" not in content
        assert kwargs["response_format"]["json_schema"]["strict"]
        if kwargs["model"] == benchmark.JUDGE_MODEL:
            assert kwargs["temperature"] == 0
            judge_calls.append(kwargs)
            answer = {"criteria_passed": [True]}
        else:
            answer = {"task_type": "reasoning", "difficulty": "medium", "confidence": .60}
        return SimpleNamespace(
            usage=usage,
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))],
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=mock_completion)))
    locked = locked_policy
    classifier_spec = benchmark.CLASSIFIER_MODELS["gpt4o_mini"]
    locked["classifier"].update(
        model=classifier_spec.model, max_output_tokens=classifier_spec.profile.max_output_tokens, reasoning_effort=None,
    )
    case = {"case_id": "r1", "app_id": "pilot_it_helpdesk", "grading": "rubric",
            "prompt": "Liên hệ demo@example.com hoặc 0901234567.", "rubric": ["Có rollback"]}
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("1.00"))
    run = {"heldout_sealed": False, "unsealed_at": "now", "regression_run_dir": "fixture"}
    for arm in benchmark.REGRESSION_ARMS:
        await benchmark.run_regression_case(case, arm, locked, tmp_path, ledger, MockProvider(), client, {})
    assert seen == ["gpt54_mini", "gemini_flash_lite", "gpt54_mini"]
    assert benchmark.regression_report([case], tmp_path, ledger, run, locked)["gate"] == "FAIL"
    for _ in range(2):
        assert await benchmark.run_judge(
            [case], tmp_path, ledger, client=client, pause_s=0, arm_keys=benchmark.REGRESSION_ARMS,
        ) == "completed"
    assert len(judge_calls) == 1
    report = benchmark.regression_report([case], tmp_path, ledger, run, locked)
    assert report["gate"] == "PASS"
    assert report["quality_delta"] == 0 and report["quality_delta_bootstrap_95"] == [0, 0]
    assert report["ledger"]["calls"] == 5 and report["ledger"]["pending_calls"] == 0
    candidate = report["metrics"]["candidate_router"]
    assert candidate["fallback_count"] == 1 and candidate["quality_score"] == 1
    assert candidate["cost_coverage_cases"] == 1 and candidate["safety_violations"] == 0
    assert Decimal(candidate["total_cost_usd"]) > Decimal(report["metrics"]["fixed_gpt54_mini"]["total_cost_usd"])
    price = (classifier_spec.profile.input_price, classifier_spec.profile.output_price)
    assert Decimal(candidate["classifier_cost_usd"]) == benchmark.usage_cost(usage, price)
    router_rows = read_rows(tmp_path / "answers_candidate_router.jsonl")
    assert router_rows["r1"]["selected_route"] == ["gemini_flash_lite", "gpt54_mini"]
    router_entries = [entry for entry in ledger.call_entries() if entry.get("arm") == "candidate_router"]
    assert {entry["request_id"] for entry in router_entries} == {router_rows["r1"]["request_id"]}
    review, = benchmark.load_judge_reviews(tmp_path).values()
    assert review["judge_prompt_sha256"] == benchmark.sha256_text(benchmark.JUDGE_SYSTEM_PROMPT)
    assert "heldout_sealed: false" in benchmark.render_regression_report(report)


def test_heldout_cli_requires_lock_and_rejects_a_second_run(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "HELDOUT_OUT", tmp_path)
    monkeypatch.setattr(benchmark, "HELDOUT_DATASET", tmp_path / "absent-dataset.jsonl")
    initial = SimpleNamespace(unseal_heldout=True, retry_errors=False)
    resume = SimpleNamespace(unseal_heldout=False, retry_errors=True)
    with pytest.raises(SystemExit, match="locked_candidate.json"):
        benchmark._heldout_regression(initial)
    (tmp_path / "locked_candidate.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="--unseal-heldout"):
        benchmark._heldout_regression(resume)
    (tmp_path / "run.json").write_text('{"heldout_sealed": false}', encoding="utf-8")
    with pytest.raises(SystemExit, match="Heldout đã mở"):
        benchmark._heldout_regression(initial)
    (tmp_path / "report.json").write_text('{"finalized": true}', encoding="utf-8")
    with pytest.raises(SystemExit, match="Đã chốt báo cáo"):
        benchmark._heldout_regression(resume)


@pytest.fixture
def regression_evidence(tmp_path):
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("1.00"))
    cases = [
        {"case_id": f"c{i}", "grading": "reference", "app_id": "pilot_it_helpdesk",
         "prompt": "Kết quả của 2 + 2?", "answer": "4"}
        for i in range(36)
    ]

    def record(arm, case_id, request_id, *, success=True, cost="0.001", fallbacks=0, violations=0):
        kinds = ["generation"] * (fallbacks + 1)
        if arm == "candidate_router":
            kinds.append("classifier")
        for kind in kinds:
            call = ledger.reserve(
                Decimal("0.002"), kind=kind, model="gpt54_mini", arm=arm, case_id=case_id, request_id=request_id,
            )
            ledger.settle(call, Decimal(cost))
        append_row(tmp_path / f"answers_{arm}.jsonl", {
            "case_id": case_id, "request_id": request_id, "outcome": "success" if success else "error",
            "error": None if success else "ProviderTimeoutError", "answer_pass": success,
            "model": "gpt54_mini" if success else None, "latency_ms": 15, "fallback_count": fallbacks,
            "difficulty_source": None, "safety_violations": violations, "retryable": not success,
        })

    def report():
        return benchmark.regression_report(cases, tmp_path, ledger, {}, {})

    return SimpleNamespace(ledger=ledger, cases=cases, record=record, report=report)


async def test_final_zero_usage_rejection_does_not_satisfy_cost_coverage(
    regression_evidence, tmp_path, monkeypatch, locked_policy,
):
    evidence = regression_evidence
    monkeypatch.setenv(benchmark.EGRESS_ENV, "pilot_it_helpdesk")

    class RateLimitedProvider:
        async def invoke(self, model_id, payload):
            raise ProviderTimeoutError(usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0))

    for case in evidence.cases:
        cid = case["case_id"]
        if cid == "c0":
            row = await benchmark.run_regression_case(
                case, "fixed_gpt54_mini", locked_policy, tmp_path, evidence.ledger, RateLimitedProvider(), None, {},
            )
            assert row["outcome"] == "error" and row["attempts"][0]["temporary_rejection"]
        else:
            evidence.record("fixed_gpt54_mini", cid, f"fixed-{cid}")
        evidence.record("candidate_router", cid, f"router-{cid}")

    report = evidence.report()
    assert report["ledger"]["pending_calls"] == 0
    assert report["checks"]["quality_delta"] and report["checks"]["success_rate"]
    assert report["metrics"]["fixed_gpt54_mini"]["cost_coverage_cases"] == 35
    assert not report["checks"]["cost_coverage"] and report["gate"] == "FAIL"


async def test_retry_report_uses_winning_request_and_keeps_safety_history(
    regression_evidence, tmp_path, monkeypatch, locked_policy,
):
    evidence = regression_evidence
    monkeypatch.setenv(benchmark.EGRESS_ENV, "pilot_it_helpdesk")
    usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
    sent = []

    class Provider:
        async def invoke(self, model_id, payload):
            sent.append(model_id)
            return ProviderCompletion("4", usage)

    async def classify(**kwargs):
        answer = {"task_type": "reasoning", "difficulty": "hard", "confidence": 0.9}
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])

    @asynccontextmanager
    async def mock_client(needed):
        assert needed
        yield SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=classify)))

    monkeypatch.setattr(benchmark, "_regression_client", mock_client)
    for case in evidence.cases:
        cid = case["case_id"]
        evidence.record("fixed_gpt54_mini", cid, f"fixed-{cid}")
        if cid == "c0":
            evidence.record("candidate_router", cid, f"failed-{cid}", success=False, fallbacks=1, violations=1)
        else:
            evidence.record("candidate_router", cid, f"router-{cid}")

    run = {"unsealed_at": "fixture", "regression_run_dir": "fixture"}
    report = await benchmark.execute_regression(
        evidence.cases, tmp_path, evidence.ledger, run, locked_policy, Provider(), retry_errors=True,
    )
    assert sent == ["gpt54_mini"] and report["finalized"]
    router = report["metrics"]["candidate_router"]
    classifier_cost = benchmark.usage_cost(usage, (Decimal("0.20"), Decimal("1.25")))
    generation_cost = benchmark.usage_cost(usage, (Decimal("0.75"), Decimal("4.50")))
    assert Decimal(router["classifier_cost_usd"]) == Decimal("0.035") + classifier_cost
    assert Decimal(router["generator_cost_usd"]) == Decimal("0.035") + generation_cost
    assert Decimal(router["total_cost_usd"]) == Decimal("0.070") + classifier_cost + generation_cost
    assert router["fallback_count"] == 0
    assert router["safety_violations"] == 1
    assert Decimal(report["ledger"]["settled_usd"]) == Decimal("0.109") + classifier_cost + generation_cost
    assert report["gate"] == "FAIL"


def test_pending_judge_charge_prevents_pass(regression_evidence):
    evidence = regression_evidence
    for case in evidence.cases:
        for arm in benchmark.REGRESSION_ARMS:
            evidence.record(arm, case["case_id"], f"{arm}-{case['case_id']}")
    assert evidence.report()["gate"] == "PASS"
    evidence.ledger.reserve(Decimal("0.01"), kind="judge", case_id="c0")

    report = evidence.report()
    assert report["ledger"]["pending_calls"] == 1
    assert not report["checks"]["cost_coverage"] and report["gate"] == "FAIL"


@pytest.mark.parametrize("revoked_after_policy", [False, True])
async def test_blocked_egress_never_reserves_or_calls_provider(tmp_path, monkeypatch, locked_policy, revoked_after_policy):
    case = {"case_id": "denied", "app_id": "pilot_it_helpdesk", "grading": "rubric",
            "prompt": "Liên hệ demo@example.com.", "rubric": ["Nêu liên hệ"]}
    if revoked_after_policy:
        allow_at_snapshot = iter(({"pilot_it_helpdesk"},))
        monkeypatch.setattr(benchmark, "egress_apps", lambda: next(allow_at_snapshot, frozenset()))
    else:
        monkeypatch.setenv(benchmark.EGRESS_ENV, "pilot_cskh")

    async def unexpected_call(*args, **kwargs):
        pytest.fail("A blocked request reached an external call")

    provider = SimpleNamespace(invoke=unexpected_call)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=unexpected_call)))
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("1.00"))
    for arm in reversed(benchmark.REGRESSION_ARMS):
        row = await benchmark.run_regression_case(
            case, arm, locked_policy, tmp_path, ledger, provider, client, {},
        )
        assert row["outcome"] == "error"

    # Judge độc lập vẫn phải chặn phản hồi lưu từ trước khi app mất quyền egress.
    append_row(tmp_path / "answers_gpt54_mini.jsonl", {
        "case_id": "denied", "outcome": "success", "response_sha256": "saved-answer",
    })
    append_row(tmp_path / "rubric_responses.jsonl", {
        "case_id": "denied", "arm": "gpt54_mini", "response_sha256": "saved-answer",
        "redacted_response": "Đã liên hệ [EMAIL].",
    })
    assert await benchmark.run_judge([case], tmp_path, ledger, client=client) == "egress_denied"
    report = benchmark.regression_report([case], tmp_path, ledger, {}, locked_policy)
    assert report["ledger"]["calls"] == report["ledger"]["pending_calls"] == 0
    assert report["ledger"]["pending_usd"] == "0"
    assert report["metrics"]["candidate_router"]["safety_violations"] > 0
    assert not report["checks"]["safety"] and report["gate"] == "FAIL"


@pytest.mark.parametrize("quota_exhausted", [False, True])
async def test_judge_stops_after_consecutive_invalid_verdicts(tmp_path, monkeypatch, quota_exhausted):
    monkeypatch.setenv(benchmark.EGRESS_ENV, "pilot_it_helpdesk")
    cases = []
    for index in range(4):
        cid = f"rubric-{index}"
        cases.append({"case_id": cid, "app_id": "pilot_it_helpdesk", "grading": "rubric",
                      "prompt": "Giải bài toán", "rubric": ["Nêu kết quả"]})
        append_row(tmp_path / "answers_gpt54_mini.jsonl", {
            "case_id": cid, "outcome": "success", "response_sha256": "saved-answer",
        })
        append_row(tmp_path / "rubric_responses.jsonl", {
            "case_id": cid, "arm": "gpt54_mini", "response_sha256": "saved-answer", "redacted_response": "Kết quả: 4",
        })
    calls = 0

    async def bad_judge(**kwargs):
        nonlocal calls
        calls += 1
        if quota_exhausted:
            error = RuntimeError("Chi tiết riêng của provider")
            error.code = "insufficient_quota"
            error.status_code = 429
            raise error
        if calls == 1:
            raise TimeoutError
        usage = TokenUsage(prompt_tokens=100, completion_tokens=10, total_tokens=110)
        return SimpleNamespace(usage=usage, choices=[SimpleNamespace(message=SimpleNamespace(content="[]"))])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=bad_judge)))
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal("1.00"))
    expected = "insufficient_quota" if quota_exhausted else "provider_stopped"
    assert await benchmark.run_judge(cases, tmp_path, ledger, client=client, pause_s=0) == expected
    assert calls == (1 if quota_exhausted else 3) and not benchmark.load_judge_reviews(tmp_path)
    assert {entry["arm"] for entry in ledger.call_entries()} == {"gpt54_mini"}


def test_judge_cache_ignores_wrong_model_or_prompt_but_accepts_legacy(tmp_path):
    path = tmp_path / "judge_reviews.jsonl"
    row = {"case_id": "c1", "response_sha256": "response", "rubric_sha256": "rubric",
           "judge_model": benchmark.JUDGE_MODEL, "criteria_passed": [True], "verdict": True}
    append_row(path, row)
    append_row(path, {**row, "judge_model": "other-model", "verdict": False})
    append_row(path, {**row, "judge_prompt_sha256": "stale-template", "verdict": False})
    assert list(benchmark.load_judge_reviews(tmp_path).values()) == [row]


def test_lock_candidate_refuses_unsealed_manifest(tmp_path):
    report = {"policy_comparison": {"selected": {"scored_pairs": 60}}}
    manifest = {"heldout_sealed": False, "counts": {"dev": {"total": 60}}}
    with pytest.raises(SystemExit, match="Manifest"):
        benchmark.lock_candidate(report, manifest, tmp_path)
    assert not (tmp_path / "locked_candidate.json").exists()


def test_regression_lock_reclaims_dead_pid_and_preserves_live_owner(tmp_path):
    lock = tmp_path / ".regression.lock"
    with subprocess.Popen([sys.executable, "-c", "pass"]) as child:
        assert child.wait(timeout=10) == 0
    lock.write_text(str(child.pid), encoding="utf-8")
    with benchmark._regression_lock(tmp_path):
        owner = lock.read_text(encoding="utf-8")
        assert owner == str(os.getpid())
        with pytest.raises(SystemExit, match=owner):
            with benchmark._regression_lock(tmp_path):
                pytest.fail("Entered locked regression")
        assert lock.read_text(encoding="utf-8") == owner
    with benchmark._regression_lock(tmp_path):
        assert lock.read_text(encoding="utf-8") == owner
    lock.write_text(str(os.getpid()), encoding="utf-8")
    with pytest.raises(SystemExit, match=str(os.getpid())):
        with benchmark._regression_lock(tmp_path):
            pytest.fail("Overrode the legacy lock of a live process")
    assert lock.read_text(encoding="utf-8") == owner


def test_manifest_seal_update_preserves_dataset_metadata(tmp_path):
    path = tmp_path / "manifest.json"
    original = {"version": "clean_v1", "sha256": {"heldout.jsonl": "expected"}, "heldout_sealed": True}
    path.write_text(json.dumps(original), encoding="utf-8")
    benchmark._unseal_manifest(path, original)
    assert benchmark._read_json(path) == {**original, "heldout_sealed": False}
    assert list(tmp_path.iterdir()) == [path]


def test_regression_cli_unseals_only_fixture_and_rejects_unfinalized_pass(tmp_path, monkeypatch, locked_policy):
    dataset = tmp_path / "dataset" / "heldout.jsonl"
    dataset.parent.mkdir()
    cases = [
        {"case_id": str(index), "grading": "reference", "split": "heldout", "app_id": "pilot_it_helpdesk"}
        for index in range(36)
    ]
    for case in cases:
        append_row(dataset, case)
    heldout_sha = hashlib.sha256(dataset.read_bytes()).hexdigest()
    manifest = dataset.with_name("manifest.json")
    benchmark._create_json(manifest, {"heldout_sealed": True, "sha256": {"heldout.jsonl": heldout_sha},
                                      "counts": {"heldout": {"by_grading": {"reference": 36}}}})
    locked_policy.update(heldout_sha256=heldout_sha, generator_models={}, max_output_tokens=benchmark.MAX_OUTPUT_TOKENS)
    locked_policy["classifier"]["prompt_sha256"] = benchmark.sha256_text(benchmark.load_classifier_prompt("v1"))
    benchmark._create_json(tmp_path / "locked_candidate.json", locked_policy)
    monkeypatch.setattr(benchmark, "HELDOUT_OUT", tmp_path)
    monkeypatch.setattr(benchmark, "HELDOUT_DATASET", dataset)
    monkeypatch.setattr(benchmark, "egress_apps", lambda: benchmark.HELDOUT_APPS)

    async def fake_execution(received_cases, out, ledger, run, locked, provider, *, retry_errors):
        assert received_cases == cases and not retry_errors
        assert benchmark._read_json(manifest)["heldout_sealed"] is False
        assert benchmark._read_json(out / "run.json") == run
        return {"gate": "PASS", "finalized": False, "ledger": {}, "checks": {}}

    monkeypatch.setattr(benchmark, "execute_regression", fake_execution)
    assert benchmark._heldout_regression(SimpleNamespace(unseal_heldout=True, retry_errors=False)) == 1


def test_frozen_heldout_report_recomputes_without_writing_evidence(tmp_path):
    out = benchmark.HELDOUT_OUT
    saved = benchmark._read_json(out / "report.json")
    locked = benchmark._read_json(out / "locked_candidate.json")
    run = benchmark._read_json(out / "run.json")
    ledger_copy = tmp_path / "budget_ledger.jsonl"
    copyfile(out / ledger_copy.name, ledger_copy)
    ledger = BudgetLedger(ledger_copy, benchmark.HELDOUT_BUDGET_USD)
    cases = read_jsonl(benchmark.HELDOUT_DATASET)

    report = benchmark.regression_report(cases, out, ledger, run, locked)
    for key in ("candidate", "cases", "baseline", "criteria", "metrics", "paired", "quality_delta",
                "quality_delta_bootstrap_95", "cost_saved_pct", "checks", "gate", "ledger"):
        assert report[key] == saved[key], key
    assert report["judge"] == {key: value for key, value in saved["judge"].items() if key != "status"}
    assert report["paired"]["scored_pairs"] == 36
    assert report["quality_delta"] == 0.1111 and report["quality_delta_bootstrap_95"] == [0.0278, 0.2222]
    assert report["cost_saved_pct"] == 12.3339 and report["ledger"]["settled_usd"] == "0.31325475"
    assert report["metrics"]["candidate_router"]["fallback_count"] == 1 and report["gate"] == "PASS"
