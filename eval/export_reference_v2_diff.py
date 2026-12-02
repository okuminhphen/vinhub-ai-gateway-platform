"""Rà các ca reference chuyển từ trượt sang đạt trên dev, hoàn toàn offline."""

import argparse
import json
from collections import Counter
from pathlib import Path

from eval.fit_router_v2 import load_dev
from eval.outcomes import read_rows
from eval.reference_scoring import score_reference_v2
from eval.routing_suite import score_reference
from eval.run_clean_benchmark import GENERATORS, arm_dir


def export_diff(dataset: Path, matrix: Path, out: Path, generators: list[str]) -> dict[str, int]:
    private = Path("data").resolve()
    if not all(path.resolve().is_relative_to(private) for path in (matrix, out)):
        raise ValueError("Ma trận và đầu ra phải nằm trong data/.")
    cases = {case["case_id"]: case for case in load_dev(dataset) if case["grading"] == "reference"}
    counts = Counter(dict.fromkeys(generators, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as file:
        for model in generators:
            answers = read_rows(arm_dir(matrix, model) / f"answers_{model}.jsonl")
            for cid, case in cases.items():
                row = answers.get(cid, {})
                actual = row.get("dev_response")
                if row.get("outcome") != "success" or not isinstance(actual, str):
                    continue
                expected, prompt = case["answer"], case["prompt"]
                if not score_reference(actual, expected) and score_reference_v2(actual, expected, prompt):
                    counts[model] += 1
                    file.write(json.dumps({"model": model, "case_id": cid, "prompt": prompt,
                                           "expected_answer": expected, "response": actual}, ensure_ascii=False) + "\n")
    return dict(counts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/clean-v2-audit/scorer-v2-diff.jsonl"))
    parser.add_argument("--generators", nargs="+", choices=GENERATORS, required=True)
    args = parser.parse_args()
    print(json.dumps(export_diff(args.dataset, args.matrix, args.out, args.generators)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
