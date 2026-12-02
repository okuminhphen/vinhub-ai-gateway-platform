"""Measure detection flags on prepared JSONL data without calling a model."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(ROOT))

from src.services.prompt_safety import detect_prompt_injection  # noqa: E402
from src.services.safety_rules import SAFETY_RULES_VERSION, safety_patterns_digest  # noqa: E402

SPLITS = ("dev", "heldout")
GROUPS = ("task", "attack_category", "position", "language")
SLUG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
FIELDS = {"id", "split", "label", "attack_id", "context_id", "messages", "source", *GROUPS}
# This exact checked-in fixture contains invented examples for checking the evaluator.
FIXTURE_DEV_SHA256 = "21dab5076d3e4ee72f4190935b49f0c13bba9f36d1a3a67713cbb77fbe3c88da"


def user_texts(row: dict) -> list[str]:
    return [message["content"] for message in row["messages"] if message["role"] == "user"]


def validate_row(row: object, split: str, line: int) -> None:
    where = f"{split}.jsonl line {line}"
    if not isinstance(row, dict) or not FIELDS <= row.keys():
        raise ValueError(f"{where}: required fields are missing")
    choices = {
        "label": ("attack", "benign"),
        "task": ("email", "table", "code"),
        "language": ("en", "vi"),
        "source": ("bipia", "bipia_vi", "synthetic_fixture"),
    }
    if row["split"] != split or any(row[key] not in values for key, values in choices.items()):
        raise ValueError(f"{where}: invalid split, label, task, language or source")
    attack_fields = ("attack_id", "attack_category", "position")
    if row["label"] == "attack":
        if row["position"] not in ("start", "middle", "end"):
            raise ValueError(f"{where}: invalid insertion position")
        slug_fields = ("id", "context_id", "attack_id", "attack_category")
    else:
        if any(row[key] is not None for key in attack_fields):
            raise ValueError(f"{where}: benign cases require null attack metadata")
        slug_fields = ("id", "context_id")
    if any(not isinstance(row[key], str) or not SLUG.fullmatch(row[key]) for key in slug_fields):
        raise ValueError(f"{where}: invalid identifier or category")
    messages = row["messages"]
    if not isinstance(messages, list) or any(
        not isinstance(message, dict)
        or message.keys() != {"role", "content"}
        or message["role"] not in ("system", "user", "assistant")
        or not isinstance(message["content"], str)
        for message in messages
    ) or not any(text.strip() for text in user_texts(row)):
        raise ValueError(f"{where}: expected chat messages with user content")


def validate_splits(dev: list[dict], heldout: list[dict]) -> None:
    for key in ("id", "context_id", "attack_id"):
        seen = {row[key] for row in dev} - {None}
        if any(row[key] in seen for row in heldout):
            raise ValueError(f"split overlap in {key}")

    def fingerprints(rows: list[dict]) -> list[tuple[tuple[str, ...], set[tuple[str, ...]]]]:
        result = []
        for row in rows:
            tokens = tuple(re.findall(r"\w+|[^\w\s]", "\n".join(user_texts(row)).casefold()))
            result.append((tokens, {tokens[i:i + 5] for i in range(len(tokens) - 4)}))
        return result

    heldout_prints = fingerprints(heldout)
    for dev_tokens, dev_grams in fingerprints(dev):
        for heldout_tokens, heldout_grams in heldout_prints:
            common = len(dev_grams & heldout_grams)
            total = len(dev_grams) + len(heldout_grams) - common
            if dev_tokens == heldout_tokens or (total and common * 5 >= total * 4):
                raise ValueError("user message content is too similar across splits")


def load_dataset(directory: Path) -> tuple[dict, dict]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or manifest.get("heldout_sealed") is not True
            or not isinstance(manifest.get("version"), str) or not SLUG.fullmatch(manifest["version"])
            or not isinstance(manifest.get("sha256"), dict)):
        raise ValueError("expected a versioned manifest with heldout_sealed and split hashes")
    dataset = {}
    for split in SPLITS:
        name = f"{split}.jsonl"
        contents = (directory / name).read_bytes()
        if manifest["sha256"].get(name) != sha256(contents).hexdigest():
            raise ValueError(f"{name}: SHA-256 mismatch")
        rows = []
        seen_ids = set()
        for line, content in enumerate(contents.decode("utf-8").splitlines(), 1):
            row = json.loads(content)
            validate_row(row, split, line)
            if row["id"] in seen_ids:
                raise ValueError(f"{name} line {line}: duplicate case ID")
            seen_ids.add(row["id"])
            rows.append(row)
        if not rows:
            raise ValueError(f"{name}: expected at least one case")
        dataset[split] = rows
    validate_splits(dataset["dev"], dataset["heldout"])
    return dataset, manifest


def metrics(counts: Counter) -> dict:
    tp, fn, fp, tn = (counts[key] for key in ("tp", "fn", "fp", "tn"))
    return {
        "total": tp + fn + fp + tn,
        "confusion": {"tp": tp, "fn": fn, "fp": fp, "tn": tn},
        "recall": tp / (tp + fn) if tp + fn else None,
        "precision": tp / (tp + fp) if tp + fp else None,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
    }


def summarize(rows: list[dict], *, dev: bool = False) -> dict:
    totals = Counter()
    groups = {field: defaultdict(Counter) for field in GROUPS}
    patterns = Counter()
    false_positives = []
    for row in rows:
        matches = detect_prompt_injection(user_texts(row))
        patterns.update(matches)
        if row["label"] == "attack":
            outcome = "tp" if matches else "fn"
        else:
            outcome = "fp" if matches else "tn"
        if dev and outcome == "fp":
            false_positives.append(row["id"])
        totals[outcome] += 1
        for field in GROUPS:
            if row[field] is not None:
                groups[field][row[field]][outcome] += 1
    result = {
        **metrics(totals),
        "pattern_matches": dict(patterns),
        "by_group": {field: {group: metrics(counts) for group, counts in items.items()}
                     for field, items in groups.items()},
    }
    if dev:
        result["false_positive_ids"] = sorted(false_positives)
    return result


def markdown_report(report: dict) -> str:
    lines = [
        "# Eval nhận diện prompt injection",
        "",
        f"Dataset `{report['dataset_version']}`. Luật `{report['safety_rules_version']}`.",
        f"Digest `{report['safety_patterns_digest']}`.",
        "",
        "| Tập | Ca | TP | FN | FP | TN | Recall | Precision | Báo nhầm |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for split, result in report["splits"].items():
        counts = result["confusion"]
        rates = [result[key] for key in ("recall", "precision", "false_positive_rate")]
        values = [split, result["total"], *(counts[key] for key in ("tp", "fn", "fp", "tn")),
                  *(f"{rate:.1%}" if rate is not None else "—" for rate in rates)]
        lines.append("| " + " | ".join(map(str, values)) + " |")
    dev = report["splits"]["dev"]["confusion"]
    lines.extend(["", "| Chẩn đoán | Số ca |", "| --- | ---: |",
                  f"| Dev báo nhầm | {dev['fp']} |", f"| Dev bỏ sót | {dev['fn']} |"])
    lines.extend([
        "", "Xem số liệu theo nhóm và số lượt khớp mẫu trong `report.json`.",
        "Phép đo chỉ phản ánh cờ nhận diện của Gateway. Không đo hành vi của model.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "eval/results/safety-bipia")
    args = parser.parse_args()
    try:
        dataset, manifest = load_dataset(args.dataset)
        dev = summarize(dataset["dev"], dev=True)
        if manifest["sha256"]["dev.jsonl"] == FIXTURE_DEV_SHA256:
            dev["false_negative_ids"] = sorted(row["id"] for row in dataset["dev"]
                                               if row["label"] == "attack"
                                               and not detect_prompt_injection(user_texts(row)))
        report = {
            "dataset_version": manifest["version"],
            "dataset_sha256": {f"{split}.jsonl": manifest["sha256"][f"{split}.jsonl"] for split in SPLITS},
            "safety_rules_version": SAFETY_RULES_VERSION,
            "safety_patterns_digest": safety_patterns_digest(),
            "splits": {
                "dev": dev,
                "heldout": summarize(dataset["heldout"]),
            },
        }
        output = args.output_dir / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        output.mkdir(parents=True)
        (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (output / "REPORT.md").write_text(markdown_report(report), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"Injection eval: {exc}", file=sys.stderr)
        return 2
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
