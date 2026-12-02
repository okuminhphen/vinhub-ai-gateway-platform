"""Xuất phiếu rubric từ ma trận dev và hiệu chuẩn GPT-4o với hai người chấm."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import random
from decimal import Decimal
from pathlib import Path

from eval.fit_router_v2 import load_dev
from eval.guarded import open_ledger
from eval.outcomes import append_row
from eval.run_clean_benchmark import (
    GENERATORS,
    JUDGE_MODEL,
    _regression_safe_text,
    judge_config,
    load_judge_reviews,
    load_rubric_responses,
    rubric_hash,
    run_judge,
    sha256_text,
)

COUNT = 60
SEED = 20261201
SCHEMA = "p135-judge-calibration-v1"
ROOT = Path(__file__).resolve().parents[1]
MIN_AGREEMENT = .85
MIN_KAPPA = .6
SPLIT_SEED = 20261202
CALIBRATION_V2 = "p135-judge-calibration-v2"
CALIBRATION_V3 = "p135-judge-calibration-v3"
V3_VERSIONS = ("v3a", "v3b")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def judge_config_sha256(version: str = "v1") -> str:
    prompt, schema, tokens = judge_config(version)
    return sha(json.dumps({"model": JUDGE_MODEL, "prompt": prompt, "schema": schema,
                           "temperature": 0, "max_completion_tokens": tokens}, sort_keys=True).encode())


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


def ballot_split(samples: list[str]) -> dict[str, list[str]]:
    if len(samples) != COUNT or len(set(samples)) != COUNT:
        raise ValueError("Cần đúng 60 mã phiếu riêng biệt")
    tune = set(random.Random(SPLIT_SEED).sample(sorted(samples), COUNT // 2))
    return {"tune": sorted(tune), "check": sorted(set(samples) - tune)}


async def review_partition(ballot: Path, directory: Path, app_id: str, version: str, partition: str) -> int:
    if not directory.resolve().is_relative_to(Path("data").resolve()):
        raise ValueError("Kết quả hiệu chuẩn phải nằm trong data/")
    blob = ballot.read_bytes()
    rows = {row["sample"]: row for row in json.loads(blob)["items"]}
    samples = ballot_split(list(rows))[partition]
    work = directory / f"review-{version}-{partition}"
    work.mkdir(parents=True)
    cases = []
    arm = "calibration"
    for sample in samples:
        row = rows[sample]
        response = _regression_safe_text(row["response"])
        case = {"case_id": sample, "app_id": app_id, "grading": "rubric",
                "prompt": _regression_safe_text(row["prompt"]), "rubric": [_regression_safe_text(x) for x in row["rubric"]]}
        cases.append(case)
        digest = sha256_text(response)
        append_row(work / f"answers_{arm}.jsonl", {"case_id": sample, "outcome": "success", "response_sha256": digest})
        append_row(work / "rubric_responses.jsonl", {"arm": arm, "case_id": sample, "response_sha256": digest,
                                                   "redacted_response": response})
    ledger = open_ledger(directory / "judge-calibration", Decimal(".35" if version in V3_VERSIONS else ".30"))
    outcome = await run_judge(cases, work, ledger, arm_keys=(arm,), version=version)
    reviews = load_judge_reviews(work, version=version)
    ratings = {sample: item["verdict"] for (sample, _, _), item in reviews.items()}
    write_new(work / "judge-key.json", {"version": version, "ballot_sha256": sha(blob), "partition": partition,
                                      "judge_config_sha256": judge_config_sha256(version), "ratings": ratings})
    print(json.dumps({"partition": partition, "version": version, "rated": len(ratings), "outcome": outcome}))
    return 4 if outcome == "insufficient_quota" else int(outcome != "completed" or len(ratings) != len(samples))


def _passes(metric: dict) -> bool:
    value, kappa = metric["agreement"], metric["kappa"]
    return (type(value) in (int, float) and 0 <= value <= 1
            and (kappa is None or (type(kappa) in (int, float) and -1 <= kappa <= 1))
            and (value >= MIN_AGREEMENT or (kappa is not None and kappa >= MIN_KAPPA)))


def score_partitions(
    ballot: Path, legacy_key: Path, ratings_paths: list[Path], reviewed: list[Path], out: Path,
) -> dict:
    blob = ballot.read_bytes()
    ballot_hash = sha(blob)
    samples = ballot_split([row["sample"] for row in json.loads(blob)["items"]])
    human, llm = [json.loads(path.read_bytes())["ratings"] for path in ratings_paths]
    original = json.loads(legacy_key.read_bytes())
    if original["ballot_sha256"] != ballot_hash or original["judge_config_sha256"] != judge_config_sha256():
        raise ValueError("Phiếu hoặc khóa judge v1 không khớp")
    scores = {"judge_v1": original["ratings"], "rater_a_llm": llm, "rater_human": human}
    ids = set(samples["tune"] + samples["check"])
    if any(set(row) != ids or any(type(value) is not bool for value in row.values()) for row in scores.values()):
        raise ValueError("Cần đủ điểm v1, rater-human và rater-a cho đúng 60 phiếu")
    keys = {}
    version = None
    for path in reviewed:
        data = json.loads(path.read_bytes())
        part = data["partition"]
        version = version or data["version"]
        if (data["version"] != version or version not in ("v2", "v2b")
                or data["ballot_sha256"] != ballot_hash or data["judge_config_sha256"] != judge_config_sha256(version)
                or part in keys or part not in samples or set(data["ratings"]) != set(samples[part])
                or any(type(value) is not bool for value in data["ratings"].values())):
            raise ValueError("Điểm judge v2 chưa đủ hoặc sai phiên bản/partition")
        keys[part] = data["ratings"]
    result = {"schema": CALIBRATION_V2, "items": COUNT, "split_seed": SPLIT_SEED,
              "ballot_sha256": ballot_hash, "judge_version": version,
              "judge_config_sha256": judge_config_sha256(version) if version else None, "splits": {}}
    for part, cohort in samples.items():
        expected = [human[sample] for sample in cohort]
        metrics = {name: agreement([row[sample] for sample in cohort], expected)
                   for name, row in scores.items() if name != "rater_human"}
        if part in keys:
            metrics["judge_v2"] = agreement([keys[part][sample] for sample in cohort], expected)
            metrics["judge_v2_disagreements"] = [sample for sample in cohort if keys[part][sample] != human[sample]]
        result["splits"][part] = metrics
    result["passed"] = ("tune" in keys and "check" in keys
                        and _passes(result["splits"]["check"]["judge_v2"]))
    if result["passed"]:
        write_new(out, result)
    return result


def score_v3(ballot: Path, legacy_key: Path, ratings_paths: list[Path], reviewed: list[Path], out: Path) -> dict:
    blob = ballot.read_bytes()
    digest = sha(blob)
    splits = ballot_split([item["sample"] for item in json.loads(blob)["items"]])
    ids = set(splits["tune"] + splits["check"])
    human, llm = [json.loads(path.read_bytes())["ratings"] for path in ratings_paths]
    original = json.loads(legacy_key.read_bytes())
    if original["ballot_sha256"] != digest or original["judge_config_sha256"] != judge_config_sha256():
        raise ValueError("Phiếu hoặc khóa judge v1 không khớp")
    ratings = {"v1": original["ratings"], "rater_a_llm": llm, "v3a": {}, "v3b": {}}
    if any(set(row) != ids or any(type(value) is not bool for value in row.values())
           for row in (human, llm, ratings["v1"])):
        raise ValueError("Thiếu điểm cho phiếu hiệu chuẩn")
    for path in reviewed:
        item = json.loads(path.read_bytes())
        version, part, scores = item["version"], item["partition"], item["ratings"]
        if (version not in V3_VERSIONS or part not in splits or item["ballot_sha256"] != digest
                or item["judge_config_sha256"] != judge_config_sha256(version)
                or set(scores) != set(splits[part]) or scores.keys() & ratings[version].keys()
                or any(type(value) is not bool for value in scores.values())):
            raise ValueError("Điểm judge v3 sai phiên bản hoặc thiếu phiếu")
        ratings[version].update(scores)

    def metric(scores, cohort):
        return agreement([scores[i] for i in cohort], [human[i] for i in cohort]) if set(cohort) <= scores.keys() else None

    metrics = {part: {name: metric(scores, cohort) for name, scores in ratings.items()}
               for part, cohort in {**splits, "all": sorted(ids)}.items()}
    tune = metrics["tune"]
    chosen = None
    if all(tune[version] is not None for version in V3_VERSIONS):
        def rank(version):
            score = tune[version]
            return score["agreement"], score["kappa"] if score["kappa"] is not None else -1
        chosen = max(V3_VERSIONS, key=rank)
    if any(metrics["check"][version] is not None and version != chosen for version in V3_VERSIONS):
        raise ValueError("Chỉ được chấm nửa kiểm bằng phiên bản được chọn từ nửa chỉnh")
    check = metrics["check"].get(chosen)
    result = {
        "schema": CALIBRATION_V3, "items": COUNT, "split_seed": SPLIT_SEED, "ballot_sha256": digest,
        "judge_version": chosen, "judge_config_sha256": judge_config_sha256(chosen) if chosen else None,
        "splits": metrics, "passed": check is not None and _passes(check),
    }
    if result["passed"]:
        write_new(out, result)
    return result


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
    if result.get("schema") == CALIBRATION_V2:
        version = result.get("judge_version")
        check = result["splits"]["check"]["judge_v2"]
        tune = result["splits"]["tune"]["judge_v2"]
        valid = (version in ("v2", "v2b") and result.get("items") == COUNT and result.get("split_seed") == SPLIT_SEED
                 and result.get("judge_config_sha256") == judge_config_sha256(version)
                 and tune["pairs"] == check["pairs"] == COUNT // 2 and _passes(check))
    elif result.get("schema") == CALIBRATION_V3:
        version = result.get("judge_version")
        metrics = result["splits"]
        valid = (version in V3_VERSIONS and result.get("items") == COUNT and result.get("split_seed") == SPLIT_SEED
                 and result.get("judge_config_sha256") == judge_config_sha256(version)
                 and all(metrics[part][version]["pairs"] == count
                         for part, count in (("tune", 30), ("check", 30), ("all", 60)))
                 and _passes(metrics["check"][version]))
    else:
        valid = passes_calibration(result)
    if result.get("passed") is not True or not valid:
        raise ValueError("Judge chưa có calibration đạt")
    return sha(data)


def approved_v3_calibration(path: Path) -> tuple[str, str]:
    digest = approved_calibration(path)
    data = path.read_bytes()
    if sha(data) != digest:
        raise ValueError("Calibration đã thay đổi khi đọc")
    report = json.loads(data)
    if report["schema"] != CALIBRATION_V3:
        raise ValueError("Lượt này chỉ dùng calibration judge v3 đã đạt")
    return digest, report["judge_version"]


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
    compute.add_argument("--dev-split", action="store_true")
    compute.add_argument("--v3", action="store_true")
    compute.add_argument("--reviewed", type=Path, nargs="*", default=[])
    review = modes.add_parser("review")
    review.add_argument("--ballot", type=Path, required=True)
    review.add_argument("--work-dir", type=Path, required=True)
    review.add_argument("--app-id", required=True)
    review.add_argument("--judge-version", choices=("v2", "v2b", *V3_VERSIONS), required=True)
    review.add_argument("--partition", choices=("tune", "check"), required=True)
    args = parser.parse_args(argv)
    try:
        if args.cmd == "export":
            print(f"Đã xuất {export_ballots(args.dataset, args.matrix, args.out)} ca rubric dev")
            return 0
        if args.cmd == "review":
            return asyncio.run(review_partition(args.ballot, args.work_dir, args.app_id, args.judge_version, args.partition))
        if args.v3:
            result = score_v3(args.ballot, args.judge_key, args.ratings, args.reviewed, args.out)
            print(json.dumps(result))
            return int(not result["passed"])
        if args.dev_split:
            result = score_partitions(args.ballot, args.judge_key, args.ratings, args.reviewed, args.out)
            print(json.dumps(result))
            return int(not result["passed"])
        result = compute_calibration(args.ballot, args.judge_key, args.ratings, args.out)
        print(json.dumps({"passed": result["passed"], **result["pooled"]}))
        return int(not result["passed"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Calibration · {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
