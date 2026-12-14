"""Paired offline evaluation. The 40 prompts and punctuation pairs have no answer labels."""

import gzip
import json
import pickle
from collections import Counter
from pathlib import Path

import numpy as np
from evaluate import heldout_predictions, request

from irt_router.features.request import parse_request_parts
from irt_router.policy.arithmetic import decide
from irt_router.policy.context import canonical, profiles
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.predictor.runtime import PredictorRuntime

TEST = Path("/test")
ROOTS = {"v3": Path("/app/artifacts"), "v4": Path("/v4"), "v5": Path("/v5")}
TERMS = (
    "API",
    "SQL",
    "GDP",
    "BMI",
    "Hợp đồng",
    "Lãi kép",
    "NDA",
    "HTML",
    "Lạm phát",
    "Huyết áp",
    "Mã nguồn mở",
    "Sổ đỏ",
    "Học máy",
    "Docker",
    "Quang hợp",
    "Động cơ điện",
    "Bảo hiểm",
    "Thuế VAT",
    "IPv6",
    "Trí tuệ nhân tạo",
)


def archived(rt, tests):
    # Reuse frozen E5 results only when encoder input has not changed.
    if rt.semantic:
        requests = list(tests.values())
        return [p for i in range(0, len(requests), 12) for p in rt.predict_batch(requests[i:i+12])]
    preds = list(heldout_predictions(rt, tests))
    if rt.context_heads:
        work = Path("data/v3")
        ids = json.loads((work / "emb_rw.ids.json").read_text())
        embeddings = np.load(work / "emb_rw.npy")[[ids.index(k) for k in tests]]
        reqs = list(tests.values())
        info = profiles(rt.context_heads, embeddings, reqs, [parse_request_parts(q) for q in reqs])
        for i, req in enumerate(reqs):
            if canonical(req) != req:
                preds[i] = rt.predict(req)
            else:
                preds[i]["profile"] = info[i]
    return preds


def run(version, tests, labels, matrix, prompts):
    root = ROOTS[version]
    rt = PredictorRuntime() if version == "v3" else PredictorRuntime(root / "predictor", root / "models.json")
    classifier = None
    if version != "v3":
        with (root / "predictor/arithmetic.pkl").open("rb") as f:
            classifier = pickle.load(f)
    tokens = {
        m: v.get("mean_out_tokens_by_group") or v["median_out_tokens_by_group"] for m, v in rt.state["by_name"].items()
    }
    engine = PolicyEngine(load_policies(), rt.state, tokens)

    def route(req, pred):
        decision = decide(engine, {**req, "metadata": {"max_latency_ms": 24000}}, pred, classifier)
        m = decision["model"]
        return {
            "model": m,
            "P": round(pred["P"][m], 5),
            "estimated_usd": decision["est_cost_usd"][m],
            "reason": decision["reason"],
            **{
                k: decision["signals"].get(k) for k in ("domain", "task", "complexity", "risk", "context", "capability")
            },
        }

    rows = {}
    row_ids, names = list(matrix["item_ids"]), list(matrix["models"])
    for key, pred in zip(tests, archived(rt, tests), strict=True):
        d = route(tests[key], pred)
        i, j = row_ids.index(key), names.index(d["model"])
        d.update(
            ok=labels[key][d["model"]], passed=sum(labels[key].values()), cost_proxy=float(matrix["cost_usd_mat"][i, j])
        )
        rows[key] = d
    pairs = [f"{term} là gì{end}" for term in TERMS for end in ("", "?")]
    paraphrases = [f"Giải thích ngắn gọn khái niệm {term}." for term in TERMS]
    queries = list(dict.fromkeys(prompts + pairs + paraphrases))
    examples = {}
    for i in range(0, len(queries), 12):
        batch = queries[i : i + 12]
        for q, pred in zip(batch, rt.predict_batch([request(q) for q in batch]), strict=True):
            examples[q] = route(request(q), pred)
    summary = {
        "correct": sum(d["ok"] for d in rows.values()),
        "archive_cost_proxy": sum(d["cost_proxy"] for d in rows.values()),
        "archive_estimated_usd": sum(d["estimated_usd"] for d in rows.values()),
        "examples_estimated_usd": sum(examples[q]["estimated_usd"] for q in prompts),
        "examples_models": Counter(examples[q]["model"] for q in prompts),
        "punctuation_switches": sum(
            examples[a]["model"] != examples[b]["model"] for a, b in zip(pairs[::2], pairs[1::2], strict=True)
        ),
        "paraphrase_switches": sum(
            examples[a]["model"] != examples[b]["model"] for a, b in zip(pairs[1::2], paraphrases, strict=True)
        ),
    }
    return {"summary": summary, "archive": rows, "examples": examples}


def main(include_v6=False):
    if include_v6:
        ROOTS["v6"] = Path("/v6")
    with (TEST / "requests_rewritten.jsonl").open() as f:
        data = {r["id"]: r for r in map(json.loads, f) if r["id"] != "suyluan_0610"}
    tests = {k: {n: v for n, v in r["request"].items() if n != "metadata"} for k, r in data.items()}
    labels = {k: {} for k in data}
    with gzip.open(TEST / "responses.jsonl.gz", "rt") as f:
        for r in map(json.loads, f):
            if r["item_id"] in labels:
                labels[r["item_id"]][r["model"]] = int(r["pass"])
    assert len(labels) == 304 and all(len(v) == 12 for v in labels.values())
    matrix = np.load(TEST / "cell_cost_latency.npz")
    prompts = json.loads(Path(__file__).with_name("probes.json").read_text())
    results = {v: run(v, tests, labels, matrix, prompts) for v in ROOTS}
    latest = "v6" if include_v6 else "v5"
    current = results[latest]["archive"]
    for version, r in results.items():
        print(version, r["summary"])
        for k, old in r["archive"].items():
            if old["ok"] != current[k]["ok"]:
                print(k, old["model"], old["ok"], "->", current[k]["model"], current[k]["ok"])
    for key, name in (("domain", "domain"), ("task", "use_case")):
        score = sum(r[key] == data[k]["meta"][name] for k, r in current.items())
        results[latest]["summary"][key + "_correct"] = score
        print(key, score)
    for level in ("easy", "medium", "hard", "very_hard", "extreme"):
        group = [r for r in current.values() if r["complexity"] == level]
        print(level, len(group), sum(1 - r["ok"] for r in group))
    for q in prompts:
        row = results[latest]["examples"][q]
        print(q[:25], row["model"], row["complexity"], row["domain"], row["risk"])
    (ROOTS[latest] / "comparison.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--include-v6", action="store_true")
    main(parser.parse_args().include_v6)
