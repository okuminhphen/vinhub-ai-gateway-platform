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
