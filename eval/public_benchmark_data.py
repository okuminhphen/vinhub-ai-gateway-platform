"""Chuẩn bị các bộ benchmark công khai từ tệp người dùng đã tải."""

from __future__ import annotations

import argparse
import gzip
import json
import random
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

SEED = 20261201
DATA_ROOT = Path("data/public")
# Kích thước dev và test công khai của từng bộ.
SPLITS = {"math-500": (100, 400), "mmlu-pro": (120, 300), "humaneval-plus": (44, 120)}
OUTPUT_CAPS = {"math-500": 4096, "mmlu-pro": 2048, "humaneval-plus": 2048}


def read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def public_output(path: Path) -> Path:
    path = path.resolve()
    if not path.is_relative_to(DATA_ROOT.resolve()):
        raise ValueError("Đường dẫn đầu ra phải nằm trong data/public/")
    return path


def _math(row: dict) -> dict:
    prompt = row["problem"]
    return {
        "id": str(row.get("unique_id") or sha256(prompt.encode()).hexdigest()),
        "prompt": prompt,
        "reference": row["answer"],
        "category": row.get("subject", "math"),
    }


def _mmlu(row: dict) -> dict:
    options = row["options"]
    index = row["answer_index"]
    if len(options) > 26 or not 0 <= index < len(options):
        raise ValueError("Đáp án MMLU-Pro ngoài danh sách lựa chọn")
    choices = [f"{chr(65+i)}. {text}" for i, text in enumerate(options)]
    prompt = "\n".join([row["question"], *choices, "Answer with only the option letter."])
    return {
        "id": str(row["question_id"]), "prompt": prompt,
        "reference": chr(65 + index), "category": row["category"],
    }


def _humaneval(row: dict) -> dict:
    return {
        "id": row["task_id"], "prompt": row["prompt"], "category": "python",
        "reference": {"task_id": row["task_id"], "entry_point": row["entry_point"]},
    }


NORMALIZE = {"math-500": _math, "mmlu-pro": _mmlu, "humaneval-plus": _humaneval}


def split_public(name: str, records: list[dict]) -> tuple[list[dict], list[dict]]:
    rows = sorted((NORMALIZE[name](row) for row in records), key=lambda row: row["id"])
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Bộ công khai có ID trùng")
    rng = random.Random(SEED)
    dev_size, test_size = SPLITS[name]
    if name == "mmlu-pro":
        groups = defaultdict(list)
        for row in rows:
            groups[row["category"]].append(row)
        if len(groups) != 14 or min(map(len, groups.values())) < 30:
            raise ValueError("MMLU-Pro cần 14 lĩnh vực với ít nhất 30 ca mỗi lĩnh vực")
        dev, test = [], []
        for i, category in enumerate(sorted(groups)):
            sample = rng.sample(groups[category], 30)
            dev_count = 9 if i < 8 else 8
            dev.extend(sample[:dev_count])
            test.extend(sample[dev_count:])
    else:
        if len(rows) != dev_size + test_size:
            raise ValueError(f"{name} cần đúng {dev_size + test_size} ca theo bản phát hành")
        rng.shuffle(rows)
        dev, test = rows[:dev_size], rows[dev_size:]
    return dev, test


def write_json(path: Path, value: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_suffix(path.suffix + ".tmp")
    scratch.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    scratch.replace(path)


def prepare(name: str, source: Path) -> dict:
    root = public_output(DATA_ROOT / name)
    dev, test = split_public(name, read_jsonl(source))
    manifest = {
        "dataset": name, "seed": SEED, "input_sha256": sha256(source.read_bytes()).hexdigest(),
        "dev_count": len(dev), "public_test_count": len(test), "output_token_cap": OUTPUT_CAPS[name],
    }
    for split, rows in (("dev", dev), ("public-test", test)):
        target = root / f"{split}.json"
        write_json(target, rows)
        manifest[f"{split}_sha256"] = sha256(target.read_bytes()).hexdigest()
    write_json(root / "manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=SPLITS)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.dataset, args.source), ensure_ascii=True))


if __name__ == "__main__":
    main()
