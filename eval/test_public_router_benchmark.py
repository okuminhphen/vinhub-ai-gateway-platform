"""Kiểm thử offline cho bộ benchmark công khai."""

import json
import subprocess

import pytest

from eval import public_benchmark_grading as grading
from eval import run_public_router_benchmark as runner
from eval.public_benchmark_data import split_public


def test_math_split_is_deterministic_and_disjoint():
    records = [{"unique_id": str(i), "problem": f"Question {i}", "answer": str(i)} for i in range(500)]
    dev, test = split_public("math-500", records)
    assert len(dev) == 100 and len(test) == 400
    assert {r["id"] for r in dev}.isdisjoint(r["id"] for r in test)
    assert split_public("math-500", list(reversed(records))) == (dev, test)


def test_mmlu_samples_thirty_per_domain_with_exact_split():
    records = [
        {"question_id": domain * 100 + i, "category": f"domain-{domain:02}",
         "question": f"Q{domain}-{i}", "answer_index": 1, "options": ["first", "second"]}
        for domain in range(14) for i in range(36)
    ]
    dev, test = split_public("mmlu-pro", records)
    assert len(dev) == 120 and len(test) == 300
    for domain in range(14):
        assert sum(row["category"] == f"domain-{domain:02}" for row in dev + test) == 30
    assert all(row["reference"] == "B" for row in dev + test)


def test_humaneval_split_keeps_tests_out_of_prompts():
    records = [
        {"task_id": f"HumanEval/{i}", "entry_point": "solve", "prompt": "def solve():\n",
         "canonical_solution": "hidden-reference", "plus_input": ["hidden-plus-input"]}
        for i in range(164)
    ]
    dev, test = split_public("humaneval-plus", records)
    assert (len(dev), len(test)) == (44, 120)
    assert set(dev[0]) == {"id", "prompt", "category", "reference"}
    assert "hidden-" not in json.dumps(dev + test)


@pytest.mark.parametrize(("answer", "reference", "expected"), [
    (r"vậy \boxed{\frac{3}{4}}", "0.75", True),
    (r"\boxed{1/2} sau đó \boxed{\frac{2}{3}}", "0.5", False),
    ("(1,23)", "(12,3)", False),
    ("1,234.0", "1234", True),
    ("Answer: 3", "3", False),
    (r"\boxed{(-\frac{1}{2},0)}", r"(-\frac{1}{2},0)", True),
])
def test_math_grading_handles_boxed_fractions(answer, reference, expected):
    assert grading.grade_answer("math-500", answer, reference) is expected


def test_mmlu_accepts_explicit_letter_only():
    assert grading.grade_answer("mmlu-pro", "Answer: C.", "C")
    assert not grading.grade_answer("mmlu-pro", "A or C", "C")


def test_humaneval_container_limits_and_timeout(monkeypatch):
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs))
        if command[1] == "run":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(grading.subprocess, "run", run)
    assert not grading.grade_humaneval("def solve(): return 1", {
        "task_id": "HumanEval/0", "entry_point": "solve", "prompt": "def solve():\n",
    }, "sha256:fixture")
    run, options = commands[0]
    assert options["timeout"] == 10
    for flag, value in (("--network", "none"), ("--memory", "512m"), ("--cpus", "1"), ("--pull", "never")):
        assert run[run.index(flag) + 1] == value
    assert "--read-only" in run and "-v" not in run
    assert commands[1][0] == ["docker", "rm", "-f", run[run.index("--name") + 1]]


def test_humaneval_stops_without_docker(monkeypatch):
    monkeypatch.setattr(grading.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="Docker"):
        grading.resolve_sandbox(grading.HUMANEVAL_IMAGE)


def test_g_core_reports_losing_rows_and_missing_coverage():
    strong = {"scored_cases": 60, "total_cost_cases": 60, "correct": 55, "total_cost_usd": "1.00"}
    assert runner._g_core(strong | {"correct": 52, "total_cost_usd": "0.70"}, strong, 60) is True
    assert runner._g_core(strong | {"correct": 51, "total_cost_usd": "0.45"}, strong, 60) is False
    assert runner._g_core(strong | {"total_cost_usd": "0.71"}, strong, 60) is False
    assert runner._g_core(strong | {"scored_cases": 59}, strong, 60) is None


def test_report_keeps_all_strategies_with_empty_public_matrix(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    rows = [{"id": "case1", "prompt": "A new synthetic prompt."}]
    monkeypatch.setattr(runner, "_rows", lambda _dataset, _split: rows)
    monkeypatch.setattr(runner, "read_rows", lambda _path: {})
    report = runner.build_report("math-500", [], [])
    assert report["public_test_cases"] == 1
    assert set(report["strategies"]) == set(runner.TITLES)
    assert all(row["g_core"] is None for row in report["strategies"].values())


def test_gateway_never_follows_redirects_with_credentials():
    handler = runner._NoRedirect()
    assert handler.redirect_request(None, None, 302, "", {}, "https://example.test") is None
