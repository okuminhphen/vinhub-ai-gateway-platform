"""Xuất phiếu rubric từ ma trận dev và hiệu chuẩn GPT-4o với hai người chấm."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from eval.fit_router_v2 import load_dev
from eval.run_clean_benchmark import (
    GENERATORS,
    JUDGE_MAX_TOKENS,
    JUDGE_MODEL,
    JUDGE_SCHEMA,
    JUDGE_SYSTEM_PROMPT,
    _regression_safe_text,
    load_judge_reviews,
    load_rubric_responses,
    rubric_hash,
)

COUNT = 60
SEED = 20261201
SCHEMA = "p135-judge-calibration-v1"
ROOT = Path(__file__).resolve().parents[1]
MIN_AGREEMENT = .85
MIN_KAPPA = .6


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def judge_config_sha256() -> str:
    return sha(json.dumps({"model": JUDGE_MODEL, "prompt": JUDGE_SYSTEM_PROMPT, "schema": JUDGE_SCHEMA,
                           "temperature": 0, "max_completion_tokens": JUDGE_MAX_TOKENS}, sort_keys=True).encode())


def write_new(path: Path, value: dict) -> bytes:
    body = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    with path.open("xb") as file:
        file.write(body)
    return body


def export_ballots(dataset: Path, matrix: Path, out: Path) -> int:
    if dataset.name != "dev.jsonl" or not dataset.resolve().is_relative_to(ROOT):
        raise ValueError("Chỉ xuất phiếu từ dev.jsonl công khai trong repo")
    cases = {row["case_id"]: row for row in load_dev(dataset) if row["grading"] == "rubric"}
    reviews, responses = {}, {}
    for directory in (matrix, *(matrix / key for key in GENERATORS if (matrix / key).is_dir())):
        reviews.update(load_judge_reviews(directory))
        responses.update(load_rubric_responses(directory))
    eligible = {}
    for (_arm, case_id, response_sha), answer in sorted(responses.items()):
        case = cases.get(case_id)
        if case is None:
            continue
        key = (case_id, response_sha, rubric_hash(case["rubric"]))
        verdict = reviews.get(key, {}).get("verdict")
        if type(verdict) is bool and answer.strip():
            eligible[key] = (case, answer, verdict)
    if len(eligible) < COUNT:
        raise ValueError(f"Cần {COUNT} kết quả rubric dev có câu trả lời và điểm judge, hiện có {len(eligible)}")
    chosen = random.Random(SEED).sample(sorted(eligible), COUNT)
    packet, scores = [], {}
    for index, key in enumerate(chosen, start=1):
        row, answer, verdict = eligible[key]
        sample = f"R{index:03d}"
        packet.append({"sample": sample, "prompt": _regression_safe_text(row["prompt"]),
                       "response": _regression_safe_text(answer),
                       "rubric": [_regression_safe_text(item) for item in row["rubric"]]})
        scores[sample] = verdict
    out.mkdir(parents=True)
    payload = write_new(out / "ballot.json", {"items": packet})
    write_new(out / "rating-template.json", {"rater": "", "ratings": dict.fromkeys(scores)})
    write_new(out / "judge-key.json", {"schema": SCHEMA, "ballot_sha256": sha(payload),
                                      "judge_config_sha256": judge_config_sha256(), "ratings": scores})
    return len(packet)


def agreement(left: list[bool], right: list[bool]) -> dict:
    n = len(left)
    matches = sum(a == b for a, b in zip(left, right, strict=True))
    observed = matches / n
    left_yes, right_yes = sum(left), sum(right)
    expected_numerator = left_yes * right_yes + (n - left_yes) * (n - right_yes)
    denominator = n * n - expected_numerator
    kappa = (matches * n - expected_numerator) / denominator if denominator else None
    return {"pairs": n, "agreement": observed, "kappa": kappa}


def compute_calibration(ballot: Path, key: Path, ratings_paths: list[Path], out: Path) -> dict:
    key_raw = key.read_bytes()
    machine = json.loads(key_raw)
    ballot_hash = sha(ballot.read_bytes())
    if (len(ratings_paths) != 2 or machine["schema"] != SCHEMA or machine["ballot_sha256"] != ballot_hash
            or machine["judge_config_sha256"] != judge_config_sha256()):
        raise ValueError("Phiếu hoặc cấu hình judge không khớp")
    ratings = []
    seen_raters = set()
    judge = machine["ratings"]
    if len(judge) != COUNT or any(type(value) is not bool for value in judge.values()):
        raise ValueError("Cần đủ 60 điểm judge")
    for path in ratings_paths:
        human = json.loads(path.read_bytes())
        rater = human["rater"].strip().casefold()
        scores = human["ratings"]
        if not rater or rater in seen_raters or scores.keys() != judge.keys() or any(
            type(value) is not bool for value in scores.values()
        ):
            raise ValueError("Cần hai người chấm khác nhau, mỗi người chấm đủ 60 phiếu bằng true/false")
        seen_raters.add(rater)
        ratings.append([scores[sample] for sample in judge])
    by_rater = [agreement(list(judge.values()), human) for human in ratings]
    pooled = agreement(list(judge.values()) * 2, ratings[0] + ratings[1])
    result = {"schema": SCHEMA, "items": COUNT, "raters": 2, "ballot_sha256": ballot_hash,
              "judge_key_sha256": sha(key_raw), "judge_config_sha256": judge_config_sha256(),
              "pooled": pooled, "by_rater": by_rater, "human_inter_rater": agreement(*ratings)}
    result["passed"] = passes_calibration(result)
    write_new(out, result)
    return result


def passes_calibration(row: dict) -> bool:
    pooled = row["pooled"]
    observed, kappa = pooled["agreement"], pooled["kappa"]
    return (
        row["schema"] == SCHEMA and row["items"] == COUNT and row["raters"] == 2 and pooled["pairs"] == 2 * COUNT
        and row["judge_config_sha256"] == judge_config_sha256()
        and type(observed) in (int, float) and 0 <= observed <= 1
        and (kappa is None or (type(kappa) in (int, float) and -1 <= kappa <= 1))
        and (observed >= MIN_AGREEMENT or (kappa is not None and kappa >= MIN_KAPPA))
    )


def approved_calibration(path: Path) -> str:
    data = path.read_bytes()
    result = json.loads(data)
    if result.get("passed") is not True or not passes_calibration(result):
        raise ValueError("Judge chưa có calibration đạt")
    return sha(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="cmd", required=True)
    export = modes.add_parser("export")
    for name in ("dataset", "matrix", "out"):
        export.add_argument(f"--{name}", type=Path, required=True)
    compute = modes.add_parser("score")
    for name in ("ballot", "judge-key", "out"):
        compute.add_argument(f"--{name}", type=Path, required=True)
    compute.add_argument("--ratings", type=Path, nargs=2, required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "export":
            print(f"Đã xuất {export_ballots(args.dataset, args.matrix, args.out)} ca rubric dev")
            return 0
        result = compute_calibration(args.ballot, args.judge_key, args.ratings, args.out)
        print(json.dumps({"passed": result["passed"], **result["pooled"]}))
        return int(not result["passed"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Calibration · {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
