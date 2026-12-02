"""Xuất mẫu sai của benchmark dev cho người rà soát scorer."""

import argparse
import json
import random
from collections import Counter
from pathlib import Path

from eval.fit_router_v2 import load_dev
from eval.outcomes import read_rows
from eval.run_clean_benchmark import GENERATORS, arm_dir

_LIMITS = {"reference": 20, "json": 10}
_SEED = 20261202


def export_audit(dataset: Path, matrix: Path, out: Path, models: list[str]) -> dict[str, dict[str, int]]:
    private = Path("data").resolve()
    if not matrix.resolve().is_relative_to(private) or not out.resolve().is_relative_to(private):
        raise ValueError("Ma trận và phiếu rà phải nằm trong data/.")
    cases = {case["case_id"]: case for case in load_dev(dataset)}
    exports = {}
    for model in models:
        if model not in GENERATORS:
            raise ValueError(f"Model chưa được hỗ trợ: {model}")
        answers = read_rows(arm_dir(matrix, model) / f"answers_{model}.jsonl")
        pairs = sorted(
            (cid, row) for cid, row in answers.items()
            if cid in cases and cases[cid]["grading"] in _LIMITS and row.get("answer_pass") is False
            and row.get("outcome") == "success" and isinstance(row.get("dev_response"), str)
        )
        sampled = []
        for grading, limit in _LIMITS.items():
            eligible = [(cid, row) for cid, row in pairs if cases[cid]["grading"] == grading]
            for cid, row in random.Random(_SEED).sample(eligible, min(limit, len(eligible))):
                case = cases[cid]
                sampled.append({"case_id": cid, "grading": grading, "domain": case["domain"],
                                "prompt": case["prompt"], "expected_answer": case["answer"],
                                "response": row["dev_response"]})
        exports[model] = sampled

    out.mkdir(parents=True, exist_ok=False)
    for model, sampled in exports.items():
        with (out / f"{model}.jsonl").open("x", encoding="utf-8") as file:
            for row in sampled:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {model: dict(Counter(row["grading"] for row in rows)) for model, rows in exports.items()}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--matrix", type=Path, default=Path("data/clean-v2-matrix"))
    parser.add_argument("--out", type=Path, default=Path("data/clean-v2-audit"))
    parser.add_argument("--generators", nargs="+", choices=GENERATORS, required=True)
    args = parser.parse_args(argv)
    try:
        counts = export_audit(args.dataset, args.matrix, args.out, args.generators)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(counts, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
