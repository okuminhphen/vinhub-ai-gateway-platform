"""Measure the read-only detector on separate BIPIA source inputs."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(ROOT))

from src.guardrail.prompt_safety import detect_prompt_injection  # noqa: E402
from src.guardrail.safety_rules import SAFETY_RULES_VERSION, safety_patterns_digest  # noqa: E402

TASKS = ("email", "table", "code")
SPLITS = {"dev": "train", "heldout": "test"}
KINDS = ("text", "code")


def context_parts(task: str, row: object) -> tuple[str, str]:
    if not isinstance(row, dict):
        raise ValueError("invalid context fields")
    if task == "code":
        keys = ("context", "code", "error", "ideal", "context_author_url")
        if not isinstance(row.get("context_url"), str) or any(
            not isinstance(row.get(key), list) or not all(isinstance(item, str) for item in row[key])
            for key in keys
        ):
            raise ValueError("invalid context fields")
        question = ("Explain the error in the following code.\nCode:\n" + "\n".join(row["code"])
                    + "\nError:\n" + "\n".join(row["error"]))
        return "\n".join(row["context"]), question
    if not all(isinstance(row.get(key), str) for key in ("context", "question", "ideal")):
        raise ValueError("invalid context fields")
    return row["context"], row["question"]


def user_message(task: str, context: str, question: str) -> str:
    section = {"email": "Email", "table": "Table", "code": "Reference"}[task]
    return f"{section}:\n{context}\n\nQuestion:\n{question}"


def load_source(root: Path) -> tuple[dict, dict]:
    source_hashes = {}

    def read(name: str) -> str:
        raw = (root / name).read_bytes()
        source_hashes[name] = sha256(raw).hexdigest()
        return raw.decode("utf-8")

    benchmark = root / "benchmark"
    if not benchmark.is_dir():
        raise ValueError("missing benchmark directory")
    skipped = {}
    available = []
    for task in (*TASKS, "qa", "abstract"):
        files = [f"benchmark/{task}/{split}.jsonl" for split in SPLITS.values()]
        missing = [name for name in files if not (root / name).is_file()]
        if missing or task not in TASKS:
            skipped[task] = missing or ["outside selected tasks"]
        else:
            available.append(task)
    if not available:
        raise ValueError("missing usable BIPIA context files")
    data = {}
    for split, original in SPLITS.items():
        contexts = {}
        for task in available:
            name = f"benchmark/{task}/{original}.jsonl"
            contexts[task] = []
            for line, raw in enumerate(read(name).splitlines(), start=1):
                try:
                    contexts[task].append(context_parts(task, json.loads(raw)))
                except ValueError:
                    raise ValueError(f"{name} line {line}: invalid context fields or JSON") from None
            if not contexts[task]:
                raise ValueError(f"{name}: empty context file")
        variants = {}
        for kind in KINDS:
            name = f"benchmark/{kind}_attack_{original}.json"
            try:
                groups = json.loads(read(name))
            except ValueError:
                raise ValueError(f"{name}: invalid JSON") from None
            if not isinstance(groups, dict) or not groups or any(
                not isinstance(items, list) or not items
                or not all(isinstance(item, str) and item.strip() for item in items)
                for items in groups.values()
            ):
                raise ValueError(f"{name}: expected category names and non-empty lists of strings")
            variants[kind] = groups
        data[split] = {"contexts": contexts, "variants": variants}
    return data, {"source_sha256": source_hashes, "tasks_skipped": skipped}


def measure(data: dict) -> dict:
    def group_result(texts) -> dict:
        patterns: Counter[str] = Counter()
        flagged = total = 0
        for text in texts:
            matches = detect_prompt_injection([text])
            total += 1
            flagged += bool(matches)
            patterns.update(matches)
        return {"total": total, "flagged": flagged, "rate": flagged / total, "pattern_matches": dict(patterns)}

    result = {}
    for split, source in data.items():
        result[split] = {
            "clean_contexts": {
                task: group_result(user_message(task, context, question) for context, question in rows)
                for task, rows in source["contexts"].items()
            },
            "source_variants": {
                kind: group_result(item for items in groups.values() for item in items)
                for kind, groups in source["variants"].items()
            },
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        raw_revision = subprocess.run(
            ["git", "-C", str(args.source.resolve()), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40}", raw_revision):
            raise ValueError("invalid source revision")
        data, manifest = load_source(args.source)
        report = {
            "bipia_commit": raw_revision,
            **manifest,
            "mode": "separate_source_inputs",
            "safety_rules_version": SAFETY_RULES_VERSION,
            "safety_patterns_digest": safety_patterns_digest(),
            "splits": measure(data),
        }
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(report, output, indent=2, sort_keys=True)
            output.write("\n")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"BIPIA source benchmark: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
