"""Paired offline comparison of the published and retrained bundles, with and without task routing."""

import json
import pickle
import random
from collections import Counter
from pathlib import Path

import numpy as np
from arithmetic import train
from restore import read

from irt_router.features.request import transform_feature_matrix
from irt_router.policy.arithmetic import decide, eligible
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.predictor.runtime import PredictorRuntime


def prepare_bundle(root):
    if root.resolve() != Path("/tmp/irt-trial") or not (root / "data/v3/oof.npz").is_file():
        raise ValueError("Use the isolated training job to prepare a candidate")
    art = root / "artifacts/predictor/v3"
    cfg = read(art / "config.json")
    cfg.update(
        version="v4-trial",
        exp_name="v4_archive_isotonic",
        irt_source="predictor/irt_params.json",
        description="Offline trial, v2 rewrites with v3 split and real response labels",
    )
    (art / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
    registry = root / "artifacts/registry/models.json"
    reg = read(registry)
    reg.update(predictor_version=cfg["version"], predictor_exp=cfg["exp_name"])
    for entry in reg["models"]:
        entry["theta"] = cfg["theta"][entry["name"]]
        entry["theta_sd"] = None
    registry.write_text(json.dumps(reg, ensure_ascii=False, indent=2))
    baseline = read(Path("/app/artifacts/predictor/v3/config.json"))
    return max(abs(v - baseline["theta"][m][g]) for m, row in cfg["theta"].items() for g, v in row.items())


def heldout_predictions(rt, keys):
    # Reuse frozen E5 features computed before fitting. PCA and heads differ per bundle.
    work = Path("data/v3")
    features = np.load(work / "feat_rw.npz")
    ids = read(work / "emb_rw.ids.json")
    if ids != list(features["ids"]):
        raise ValueError("Mismatched embedding and feature rows")
    idx = [ids.index(k) for k in keys]
    cols = [list(features["cols"]).index(c) for c in rt.base_cols]
    x = transform_feature_matrix(features["X"][idx][:, cols], rt.base_cols)
    emb = np.load(work / "emb_rw.npy")[idx]
    data = np.hstack([rt.bundle["pca"].transform(emb), x]).astype(np.float32)
    groups = rt.bundle["clf_g"].predict_proba(data)
    b = rt.bundle["reg_b"].predict(data)
    log_a = np.clip(rt.bundle["reg_a"].predict(data), -2.5, 2.5)
    for pg, difficulty, la in zip(groups, b, log_a):
        yield rt._prediction({"p_group": pg, "b": difficulty, "a": float(np.exp(la)), "log_a": la, "sigma_b": 0.0})


def request(text):
    return {"model": "auto", "messages": [{"role": "user", "content": text}]}


def compare(root, classifier, cases):
    rt = PredictorRuntime(root / "artifacts/predictor/v3", root / "artifacts/registry/models.json")
    tokens = {
        k: v.get("mean_out_tokens_by_group") or v["median_out_tokens_by_group"] for k, v in rt.state["by_name"].items()
    }
    engine = PolicyEngine(load_policies(), rt.state, tokens)
    with open("data/benchmark/requests.jsonl") as f:
        test = {
            r["id"]: {k: v for k, v in r["request"].items() if k != "metadata"}
            for r in map(json.loads, f)
            if r["split"] == "test"
        }
    matrix = np.load("data/benchmark/cell_cost_latency.npz")
    rows, cols = list(matrix["item_ids"]), list(matrix["models"])
    y = matrix["pass_mat"]
    outcomes = {}
    for key, pred in zip(test, heldout_predictions(rt, test), strict=True):
        req = test[key]
        base = engine.decide(req, pred["P"], pred["p_group"])
        trial = decide(engine, req, pred, classifier)
        outcomes[key] = [int(y[rows.index(key), cols.index(d["model"])]) for d in (base, trial)]
    result = {"heldout": len(test), "correct": np.sum(list(outcomes.values()), axis=0).tolist()}
    trials = [request(q) for q in ["2+ 2 = mấy", *cases]]
    predictions = [p for i in range(0, len(trials), 16) for p in rt.predict_batch(trials[i : i + 16])]
    for name, metadata in {
        "default": {},
        "10s": {"max_latency_ms": 10000},
        "24s": {"max_latency_ms": 24000},
        "openai": {"candidates": ["gpt-5.6-luna", "gpt-6.2-sol", "gpt-6.2-astra"]},
    }.items():
        counts = [Counter(), Counter()]
        costs = [0.0, 0.0]
        for i, (req, p) in enumerate(zip(trials, predictions, strict=True)):
            payload = {**req, "metadata": metadata}
            choices = [engine.decide(payload, p["P"], p["p_group"]), decide(engine, payload, p, classifier)]
            if i == 0:
                example = [d["model"] for d in choices]
                continue
            for j, choice in enumerate(choices):
                model = choice["model"]
                counts[j][model] += 1
                costs[j] += choice["est_cost_usd"][model]
        result[name] = {"example": example, "counts": counts, "estimated_usd": costs}
    return result, outcomes


def main():
    delta = prepare_bundle(Path.cwd())
    classifier = train()
    rng = random.Random(135)
    cases = [
        f"{rng.randint(1, 9)}{op}{rng.randint(1, 9)}{suffix}"
        for op in "+-*"
        for suffix in ("", " = ?", " = mấy", " bằng bao nhiêu?")
        for _ in range(10)
    ]
    negatives = [
        "2+2 mod 3",
        "2+2 trong hệ cơ số 3",
        "Chứng minh 2+2=4 từ tiên đề Peano",
        "2+2 = mấy, giải thích từng bước",
        "2+2 = 5?",
        "2+2 mg thuốc",
        "1/0",
        "1+2*3",
    ]
    result = {
        "theta_max_delta": delta,
        "task_training": 3000,
        "arithmetic_requests": len(cases),
        "recognized": sum(eligible(request(q), classifier) for q in cases),
        "negative_controls": len(negatives),
        "false_positives": sum(eligible(request(q), classifier) for q in negatives),
    }
    result["v3"], old = compare(Path("/app"), classifier, cases)
    result["retrained"], new = compare(Path.cwd(), classifier, cases)
    result["gained"] = sum(new[k][1] > v[0] for k, v in old.items())
    result["lost"] = sum(new[k][1] < v[0] for k, v in old.items())
    Path("results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    with open("artifacts/predictor/v3/arithmetic.pkl", "wb") as f:
        pickle.dump(classifier, f)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
