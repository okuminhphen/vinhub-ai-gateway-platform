"""Convert the exact RouterBench 0-shot snapshot used by P-135 to JSONL in an isolated container."""

import hashlib
import math
import sys
from pathlib import Path

import pandas as pd

SOURCE_SHA = "ba4f77f19517610a707c374e99322d7750c30fc4ae7ff5527888595a1e65d36d"
CHEAP = "gpt-3.5-turbo-1106"
STRONG = "gpt-4-1106-preview"


def main(path: Path) -> None:
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != SOURCE_SHA:
            raise ValueError("RouterBench snapshot SHA does not match the approved replay source")
        source.seek(0)
        raw = pd.read_pickle(source)
    columns = ["sample_id", "prompt", "eval_name", CHEAP, STRONG, f"{CHEAP}|total_cost", f"{STRONG}|total_cost"]
    rows = raw.loc[:, columns].copy()
    rows.columns = ["case_id", "prompt", "family", "cheap_score", "strong_score", "cheap_cost", "strong_cost"]
    for field in ("cheap_score", "strong_score", "cheap_cost", "strong_cost"):
        rows[field] = pd.to_numeric(rows[field], errors="coerce")
    valid = rows["cheap_score"].isin((0, 1)) & rows["strong_score"].isin((0, 1))
    for field in ("cheap_cost", "strong_cost"):
        valid &= rows[field].map(math.isfinite) & rows[field].ge(0)
    rows.loc[valid].dropna().to_json(sys.stdout, orient="records", lines=True, force_ascii=True, double_precision=15)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
