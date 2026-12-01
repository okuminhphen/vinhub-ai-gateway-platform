"""Tải RouterBench khi có duyệt và phát lại bảng điểm 0-shot đã xuất CSV."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shutil
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.request import urlopen

from eval.build_clean_suite import normalize_prompt
from eval.fit_router_v2 import Sample, fit, measure, train
from eval.outcomes import Outcome
from src.services.learned_router import Logistic, features
from src.services.prompt_routing import classify_prompt, redact_pii

DATA = Path("data/routerbench")
SOURCE = "https://huggingface.co/datasets/withmartian/routerbench"
REVISION = "784021482c3f320c6619ed4b3bb3b41a21424fcb"
CHEAP = "gpt-3.5-turbo-1106"
STRONG = "gpt-4-1106-preview"
SEED = 20261201
SMOKE = Path("eval/handoff/evidence/public-benchmark-smoke.json")


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(revision: str) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "routerbench_0shot.pkl"
    if path.exists():
        raise ValueError("Tệp tải đã tồn tại")
    url = f"{SOURCE}/resolve/{revision}/routerbench_0shot.pkl"
    with urlopen(url, timeout=60) as response, path.open("xb") as output:
        shutil.copyfileobj(response, output)
    print(f"Đã tải tệp 0-shot. SHA-256 {digest(path)}")


def flatten(raw: str) -> str:
    if not raw.strip().startswith("["):
        return redact_pii(raw).strip()
    try:
        values = json.loads(raw)
    except ValueError as error:
        raise ValueError("Cột prompt dạng danh sách cần được xuất dưới dạng JSON") from error
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        raise ValueError("Cột prompt cần chuỗi hoặc danh sách chuỗi JSON")
    return redact_pii("\n".join(values)).strip()


def score(row: dict, model: str) -> Outcome | None:
    try:
        grade, cost = Decimal(row[model]), Decimal(row[f"{model}|total_cost"])
    except (InvalidOperation, TypeError):
        return None
    if not cost.is_finite() or cost < 0 or grade not in (0, 1):
        return None
    return Outcome("correct" if grade else "wrong", model, cost)


def source_rows(csv_path: Path, excluded: set[str]) -> dict[str, Sample]:
    with csv_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = {"sample_id", "prompt", CHEAP, STRONG, f"{CHEAP}|total_cost", f"{STRONG}|total_cost"}
        if not columns <= set(reader.fieldnames or []):
            raise ValueError("CSV RouterBench thiếu cột")
        samples, seen_prompts = {}, set()
        csv.field_size_limit(10_000_000)
        for row in reader:
            case_id = row["sample_id"]
            if not case_id or case_id in excluded or case_id in samples:
                continue
            cheap, strong = score(row, CHEAP), score(row, STRONG)
            if cheap is None or strong is None:
                continue
            prompt = flatten(row["prompt"])
            group = hashlib.sha256(normalize_prompt(prompt).encode("utf-8")).hexdigest()
            if not prompt or group in seen_prompts:
                continue
            seen_prompts.add(group)
            samples[case_id] = Sample(case_id, group, prompt, cheap, strong)
        return samples


def manifest_for(samples: dict[str, Sample], count: int, *, csv_sha256: str, source_sha256: str, revision: str) -> dict:
    if count < 600 or len(samples) < count:
        raise ValueError("Cần ít nhất 600 ca đủ hai điểm cho dev/test, trong đó ít nhất 300 ca test")
    order = sorted(samples, key=lambda case: hashlib.sha256(f"{SEED}:{case}".encode()).digest())
    n_test = math.ceil(count / 2)
    return {"source": SOURCE, "revision": revision, "source_sha256": source_sha256, "csv_sha256": csv_sha256,
            "seed": SEED, "cheap": CHEAP, "strong": STRONG, "dev": order[n_test:count], "test": order[:n_test]}


def replay(samples: dict[str, Sample], manifest: dict) -> dict:
    dev, test = ([samples[i] for i in manifest[split]] for split in ("dev", "test"))
    if {row.lineage for row in dev} & {row.lineage for row in test}:
        raise ValueError("RouterBench trùng prompt giữa dev và test")
    tuned, artifact = fit(dev, compare_embeddings=False)
    results = {}
    for name, probability in (
        ("fixed_cheap", lambda _row: 1.),
        ("fixed_strong", lambda _row: 0.),
        ("rules_only", lambda row: float(classify_prompt(row.text).difficulty in ("easy", "medium"))),
        ("oracle", lambda row: float(
            row.cheap.generator_cost <= row.strong.generator_cost
            if row.cheap.status == row.strong.status else row.cheap.status == "correct")),
    ):
        results[name] = measure([(row, probability(row)) for row in test], .5, knn=False)
    selected = tuned["selected"]
    if artifact is None:
        # B2 cần báo một kết quả test ngay cả khi G-Core trượt trên dev.
        # Chọn chất lượng ngoài fold cao nhất rồi phí thấp nhất, trước khi chấm test.
        selected = min(tuned["rows"], key=lambda row: (-row["correct"], Decimal(row["cost_usd"]), row["threshold"]))
        model = train(dev, None)
    else:
        model = Logistic(**artifact["parameters"])
    results["router_v2"] = measure(
        [(row, model.probability(features(row.text))) for row in test], selected["threshold"], knn=False,
    )
    return {"kind": "historical_routerbench_method_replay", "dev": len(dev), "test": len(test),
            "selected_dev": selected, "test_results": results,
            "router_v2_status": "scored" if artifact else "exploratory_no_dev_g_core"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("download")
    fetch.add_argument("--approved", action="store_true", required=True)
    fetch.add_argument("--revision", default=REVISION)
    for name in ("lock", "replay"):
        command = commands.add_parser(name)
        command.add_argument("--csv", type=Path, required=True)
        command.add_argument("--manifest", type=Path, default=DATA / "manifest.json")
        if name == "lock":
            command.add_argument("--source", type=Path, default=DATA / "routerbench_0shot.pkl")
            command.add_argument("--revision", default=REVISION)
            command.add_argument("--count", type=int, default=600)
    args = parser.parse_args()
    try:
        if args.command != "replay" and not re.fullmatch(r"[a-f0-9]{40}", args.revision):
            raise ValueError("Revision phải là commit SHA đầy đủ")
        if args.command == "download":
            download(args.revision)
            return 0
        checksum = digest(args.csv)
        if args.command == "replay":
            manifest = json.loads(args.manifest.read_bytes())
            if manifest["csv_sha256"] != checksum:
                raise ValueError("SHA-256 CSV không khớp manifest")
        known = json.loads(SMOKE.read_bytes())["routerbench_manifest_without_prompt"]["cases"]
        samples = source_rows(args.csv, {row.get("sample_id", row.get("case_id")) for row in known})
        if args.command == "lock":
            manifest = manifest_for(samples, args.count, csv_sha256=checksum, source_sha256=digest(args.source),
                                    revision=args.revision)
            with args.manifest.open("x", encoding="utf-8") as file:
                json.dump(manifest, file, indent=2, ensure_ascii=False)
            print(f"Đã khóa {len(manifest['dev'])} ca dev và {len(manifest['test'])} ca test")
            return 0
        report = replay(samples, manifest)
        with (args.manifest.parent / "report.json").open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, ensure_ascii=False)
        print("Đã ghi report.json của RouterBench")
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(f"RouterBench · {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
