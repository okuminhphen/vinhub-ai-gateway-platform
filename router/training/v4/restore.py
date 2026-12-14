"""Reconstruct a local training split from archived real responses, inside the isolated job."""

import gzip
import json
from pathlib import Path

import numpy as np


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def restore(archive, root):
    bench = root / "data/benchmark"
    work = root / "data/v3"
    bench.mkdir(parents=True)
    work.mkdir()
    old = read(root / "artifacts/predictor/v3/irt_params.json")
    train = set(old["items"])
    models = old["models"]
    folds = read(archive / "train/v2/folds_base.json")
    if train - folds.keys() != {"suyluan_0610"} or folds.keys() - train:
        raise ValueError("Unexpected v2/v3 split")
    (work / "folds_base.json").write_text(json.dumps(folds))
    requests, cells = {}, {}
    for split in ("train", "test"):
        with (archive / split / "requests_rewritten.jsonl").open(encoding="utf-8") as f:
            for row in map(json.loads, f):
                key = row["id"]
                if key in requests or (key in folds) != (split == "train"):
                    raise ValueError(f"Invalid split or duplicate {key}")
                prov = row["provenance"]
                if key in train and prov["irt_operation"] != old["items"][key]["group"]:
                    raise ValueError(f"Group mismatch {key}")
                requests[key] = {
                    "id": key,
                    "split": "train" if key in train else "test",
                    "request": row["request"],
                    "provenance": {k: prov[k] for k in ("irt_operation", "group_id")},
                }
        with gzip.open(archive / split / "responses.jsonl.gz", "rt", encoding="utf-8") as f:
            for row in map(json.loads, f):
                key, model = row["item_id"], row["model"]
                if (
                    key not in requests
                    or model not in models
                    or (key, model) in cells
                    or type(row["pass"]) is not bool
                    or row["error"]
                    or (key in folds) != (split == "train")
                ):
                    raise ValueError(f"Invalid response {key} {model}")
                cells[key, model] = row["pass"]
    if len(requests) != 3865 or not train <= requests.keys() or len(cells) != 35423:
        raise ValueError("Incomplete archive")
    ids = sorted(requests)
    pos = {key: i for i, key in enumerate(ids)}
    passed = np.zeros((len(ids), len(models)))
    real = np.zeros_like(passed, dtype=bool)
    with (bench / "requests.jsonl").open("w") as f:
        for key in ids:
            print(json.dumps(requests[key], ensure_ascii=False), file=f)
    with gzip.open(bench / "matrix.jsonl.gz", "wt") as f:
        for (key, model), ok in cells.items():
            i, j = pos[key], models.index(model)
            passed[i, j], real[i, j] = ok, True
            print(json.dumps({"item_id": key, "model": model, "pass": ok}), file=f)
    if not real[[pos[k] for k in requests.keys() - train]].all():
        raise ValueError("Incomplete held-out responses")
    np.savez(bench / "cell_cost_latency.npz", item_ids=ids, models=models, pass_mat=passed, has_real_cell=real)
    print(f"Restored {len(train)} train, {len(ids) - len(train)} test, {len(cells)} responses")


if __name__ == "__main__":
    restore(Path("/archive"), Path.cwd())
