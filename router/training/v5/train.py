"""Fit V5 context heads from the archived training split and the frozen E5 checkpoint."""

import gzip
import json
import pickle
import shutil
from collections import defaultdict
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fit(archive, trial, output):
    work = trial / "checkpoint/v3"
    with (archive / "requests_rewritten.jsonl").open() as f:
        rows = {r["id"]: r["meta"] for r in map(json.loads, f)}
    keys = sorted(rows)
    if set(keys) != set(read(archive / "v2/folds_base.json")):
        raise ValueError("Expected the original training partition")
    pos = {key: i for i, key in enumerate(read(work / "emb_rw.ids.json"))}
    x = np.load(work / "emb_rw.npy")[[pos[key] for key in keys]].astype(float)
    scores = defaultdict(dict)
    with gzip.open(archive / "responses.jsonl.gz", "rt") as f:
        for r in map(json.loads, f):
            if r["item_id"] not in rows or r["error"] or type(r["pass"]) is not bool:
                raise ValueError("Unexpected training response")
            scores[r["item_id"]][r["model"]] = int(r["pass"])

    # Consistently observed models prevent selective sampling of expensive models
    # on difficult questions from biasing the difficulty target.
    common = {"chat-claude-haiku-5-5", "gpt-5.6-luna", "deepseek-v4-flash", "qwen-flash", "gemini-3.1-flash-lite"}
    difficulty = []
    evidence = defaultdict(lambda: defaultdict(list))
    for key in keys:
        observed = scores[key]
        mean = np.mean([observed[m] for m in common & observed.keys()])
        difficulty.append(1 - mean)
        for model, ok in observed.items():
            # Compare each model against the common panel on the same questions.
            pair = (rows[key]["domain"], rows[key]["use_case"])
            evidence[pair][model].append(ok - mean)
    heads = {"difficulty": make_pipeline(StandardScaler(), Ridge(alpha=1500)).fit(x, difficulty)}
    for label in ("domain", "use_case"):
        heads[label] = make_pipeline(StandardScaler(), LogisticRegression(C=0.05, max_iter=500))
        heads[label].fit(x, [rows[k][label] for k in keys])
    heads["advantage"] = {
        pair: {m: float(sum(values) / (len(values) + 60)) for m, values in obs.items() if len(values) >= 25}
        for pair, obs in evidence.items()
    }
    predictor = output / "predictor"
    shutil.copytree(trial / "predictor", predictor)
    with (predictor / "context.pkl").open("wb") as f:
        pickle.dump(heads, f)
    cfg = read(predictor / "config.json")
    cfg.update(
        version="v5-trial",
        exp_name="v5_context",
        context_train_items=len(keys),
        description="V4 IRT with E5 domain, task, difficulty heads and paired model statistics",
    )
    reg = read(trial / "models.json")
    reg.update(predictor_version=cfg["version"], predictor_exp=cfg["exp_name"])
    for path, data in [(predictor / "config.json", cfg), (output / "models.json", reg)]:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    print(len(keys), "training items,", sum(map(len, scores.values())), "actual responses")


if __name__ == "__main__":
    fit(Path("/train"), Path("/v4"), Path("/v5"))
