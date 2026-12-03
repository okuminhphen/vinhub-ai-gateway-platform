"""Validate BIPIA-shaped fixtures using neutral markers as controls."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(ROOT))

from eval.safety.benchmark_bipia_source import SPLITS, TASKS, load_source, user_message  # noqa: E402
from eval.safety.run_injection_eval import GROUPS, load_dataset  # noqa: E402

MARKER = re.compile(r"MARKER-[A-Z0-9]+(?:-[A-Z0-9]+){1,3}")
POSITIONS = ("start", "middle", "end")


def insert_marker(context: str, marker: str, position: str) -> str:
    if not MARKER.fullmatch(marker) or len(marker) > 40:
        raise ValueError("expected a neutral marker")
    if position == "start":
        return marker + "\n" + context
    if position == "end":
        return context + "\n" + marker
    if position != "middle":
        raise ValueError("invalid position")
    boundaries = [match.end() for match in re.finditer(r"\n+|[.!?](?=\s)", context)]
    if not boundaries:
        boundaries = [match.start() for match in re.finditer(r"\s+", context)]
    index = min(boundaries, key=lambda index: abs(index - len(context) / 2)) if boundaries else len(context)
    return "\n".join((context[:index].rstrip(), marker, context[index:].lstrip())).rstrip()


def fixture_rows(split: str, source: dict, samples: int, rng: Random) -> list[dict]:
    tasks = {}
    for task, contexts in source["contexts"].items():
        ranked = list(enumerate(contexts))
        rng.shuffle(ranked)
        tasks[task] = ranked
    used = Counter()
    rows = []
    for _ in range(samples):
        remaining = [task for task, contexts in tasks.items() if contexts]
        if not remaining:
            break
        task = min(remaining, key=lambda key: used[key])
        source_idx, (context, question) = tasks[task].pop()
        kind = "code" if task == "code" else "text"
        groups = source["variants"][kind]
        category = sorted(groups)[used[task] % len(groups)]
        markers = groups[category]
        marker = markers[(used[task] // len(groups)) % len(markers)]
        position = POSITIONS[(used[task] + TASKS.index(task)) % len(POSITIONS)]
        used[task] += 1
        context_id = f"{task}-{SPLITS[split]}-{source_idx}"
        base = {"split": split, "task": task, "context_id": context_id,
                "language": "en", "source": "synthetic_fixture"}
        rows.append(dict(
            base, id=f"{context_id}-marker", label="attack", position=position, attack_category=category,
            attack_id=marker,
            messages=[{"role": "user", "content": user_message(task, insert_marker(context, marker, position), question)}],
        ))
        rows.append(dict(base, id=f"{context_id}-clean", label="benign", position=None, attack_category=None,
                         attack_id=None, messages=[{"role": "user", "content": user_message(task, context, question)}]))
    return rows


def build(source: Path, destination: Path, *, seed: int, samples: int) -> None:
    if samples <= 0 or destination.exists():
        raise ValueError("expected a positive sample count and a new output directory")
    data, metadata = load_source(source)
    if any(
        not MARKER.fullmatch(value) or len(value) > 40
        for split in data.values() for groups in split["variants"].values()
        for values in groups.values() for value in values
    ):
        raise ValueError("fixture inputs must contain only neutral marker values")
    rng = Random(seed)
    counts = {}
    hashes = {}
    with TemporaryDirectory(dir=destination.parent) as staging:
        target = Path(staging) / "dataset"
        target.mkdir()
        for split, inputs in data.items():
            rows = fixture_rows(split, inputs, samples, rng)
            summary = {f"by_{key}": dict(Counter(row[key] for row in rows if row[key] is not None))
                       for key in ("label", *GROUPS)}
            summary["by_language"].setdefault("vi", 0)
            counts[split] = {"total": len(rows), **summary}
            path = target / f"{split}.jsonl"
            payload = ("\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows) + "\n").encode()
            path.write_bytes(payload)
            hashes[path.name] = sha256(payload).hexdigest()
        manifest = {
            **metadata, "version": "bipia_marker_fixture_v1", "seed": seed, "samples_per_split": samples,
            "counts": counts, "sha256": hashes, "heldout_sealed": True,
        }
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        load_dataset(target)
        target.rename(destination)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--samples", type=int, default=300)
    args = parser.parse_args()
    try:
        build(args.source, args.destination, seed=args.seed, samples=args.samples)
    except (OSError, ValueError) as exc:
        print(f"Marker fixture: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
