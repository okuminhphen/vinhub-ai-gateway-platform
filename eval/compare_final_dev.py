"""Tổng hợp F6 trên Clean v2 dev, không gọi provider."""

import argparse
import json
from decimal import Decimal
from pathlib import Path

from eval.fit_router_v2 import load_dev
from eval.outcomes import SCORED, compare, read_rows, summarize
from eval.reference_scoring import json_extra_keys
from eval.run_clean_benchmark import arm_dir, build_generator_arms

CHEAP, STRONG = "gpt6_luna", "gpt54"
GRADING = ("json", "reference", "tool", "rubric")


def gate(cheap, strong, ids: list[str], *, judge_ready: bool = True) -> dict:
    paired = compare(strong, cheap, ids)
    comparable = [cid for cid in ids if cheap[cid].status in SCORED and strong[cid].status in SCORED]
    coverage = len(comparable) / len(ids) if ids else 0
    reliable = judge_ready and coverage >= .95
    lower = paired["bootstrap95"][0]
    weak = summarize(cheap, comparable)
    baseline = summarize(strong, comparable)
    g_core = None
    if reliable and len(comparable) == weak["total_cost_cases"] == baseline["total_cost_cases"]:
        g_core = ((weak["correct"] - baseline["correct"]) * 20 >= -len(comparable)
                  and Decimal(weak["total_cost_usd"]) <= Decimal(".70") * Decimal(baseline["total_cost_usd"]))
    return {**paired, "coverage": coverage, "conclusive": reliable, "fixed_luna_g_core": g_core,
            "strong_gate_passed": reliable and lower is not None and lower > 0}


def report(cases: list[dict], matrix: Path, original: Path, judge_version: str | None = None) -> dict:
    v1 = build_generator_arms(cases, matrix)
    v2 = build_generator_arms(cases, matrix, reference_v2=True, judge_version=judge_version or "v1")
    old = build_generator_arms(cases, original)
    groups = {key: [case["case_id"] for case in cases if case["grading"] == key] for key in GRADING}
    models = {}
    for key, first, second in (
        (CHEAP, v1.get(CHEAP), v2.get(CHEAP)), (STRONG, v1.get(STRONG), v2.get(STRONG)),
        *((key, old[key], None) for key in ("gpt54_mini", "gemini_flash_lite", "oss120")),
    ):
        if first is None:
            continue
        root = matrix if second is not None else original
        rows = read_rows(arm_dir(root, key) / f"answers_{key}.jsonl")
        models[key] = {}
        for grading, ids in groups.items():
            entry = {"v1": summarize(first, ids), "v2": summarize(second, ids) if second is not None else None}
            if grading == "rubric" and second is not None and judge_version is None:
                entry["v2"] = None
            entry["length"] = sum(rows.get(cid, {}).get("finish_reason") == "length" for cid in ids)
            models[key][grading] = entry
        if second is not None:
            models[key]["json"]["requested_keys_with_extras"] = sum(
                isinstance((answer := rows.get(case["case_id"], {}).get("dev_response")), str)
                and json_extra_keys(answer, case["answer"])
                for case in cases if case["grading"] == "json"
            )
    gates = {}
    if CHEAP in v2 and STRONG in v2:
        for name, arms in (("v1", v1), ("v2", v2)):
            gates[name] = {
                "automatic": gate(arms[CHEAP], arms[STRONG], sum((groups[g] for g in GRADING[:3]), [])),
                "all": gate(arms[CHEAP], arms[STRONG], sum(groups.values(), []),
                            judge_ready=name == "v2" and judge_version is not None),
            }
    return {"models": models, "gates": gates, "judge_version": judge_version, "dev_cases": len(cases)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("dataset", "matrix", "original"):
        parser.add_argument(f"--{arg}", type=Path, required=True)
    parser.add_argument("--judge-version", choices=("v2", "v2b"))
    args = parser.parse_args()
    print(json.dumps(report(load_dev(args.dataset), args.matrix, args.original, args.judge_version), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
