"""Frozen Vietnamese routing comparison. Only prompts and policy controls leave the runner."""

import argparse
import hashlib
import json
import random
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
SHA = "2a9dcacdc7d6ff8571a916983b0167bf69bef34dfdb2651271897c968c50262e"
VERSIONS = {"v3": "v3_isotonic", "v4": "v4_archive_isotonic", "v5": "v5_context", "v6": "v6_semantic"}
LEVELS = ("easy", "medium", "hard", "very_hard", "extreme")
LENGTH_SHA = "fc2d9198114e3f0323d8628bbce22ad67f631ea49ec730a9be04ac336d5f8973"


def length_cases():
    raw = (HERE / "length.jsonl").read_text(encoding="utf-8")
    assert hashlib.sha256(raw.encode()).hexdigest() == LENGTH_SHA
    rows = [json.loads(s) for s in raw.splitlines()]
    assert len(rows) == 12 and all(len(r["short_hard"]) < len(r["long_easy"]) for r in rows)
    return [(r["domain"], kind, r[kind]) for r in rows for kind in ("long_easy", "short_hard")]


def cases():
    raw = (HERE / "holdout.jsonl").read_text(encoding="utf-8")
    if hashlib.sha256(raw.encode()).hexdigest() != SHA:
        raise ValueError("Frozen dataset changed")
    rows = [json.loads(s) for s in raw.splitlines()]
    counts = Counter((r["domain"], r["level"]) for r in rows)
    assert len(counts) == 60 and set(counts.values()) == {2}
    assert len({r["id"] for r in rows}) == 120
    requests = []
    for row in rows:
        text = row["prompt"]
        variant = text[:-1] if text.endswith((".", "?")) else text + "?"
        requests.extend([(row["id"], "main", text), (row["id"], "punct", variant)])
        if "paraphrase" in row:
            requests.append((row["id"], "rewrite", row["paraphrase"]))
    assert len(requests) == len({q for _, _, q in requests}) == 300
    random.Random(135).shuffle(requests)
    return requests


def evaluate(version, port, requests, dest):
    output = dest / (version + ".jsonl")
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False) as client:
        health = client.get("/health").raise_for_status().json()
        assert health["predictor"] == VERSIONS[version] and not health["disabled_models"]
        names = health["order_cheap_to_expensive"]
        assert len(names) == 12
        with output.open("x", encoding="utf-8") as f:
            for key, kind, text in requests:
                payload = {
                    "model": "auto",
                    "mode": "can_bang",
                    "messages": [{"role": "user", "content": text}],
                    "metadata": {"max_latency_ms": 24000},
                }
                r = client.post("/route", json=payload).raise_for_status().json()
                assert r["registry_version"] == health["registry_version"]
                assert r["router_version"].endswith(" / " + VERSIONS[version])
                assert r["mode"] == "can_bang" and r["max_latency_s"] == 24
                assert set(r["P"]) == set(names) and not r["direct_bypass"]
                d = {
                    k: r[k]
                    for k in (
                        "model",
                        "b",
                        "predicted_group",
                        "reason",
                        "fallback",
                        "signals",
                        "registry_version",
                        "router_version",
                        "latency_ms",
                    )
                }
                d.update(
                    id=key,
                    kind=kind,
                    estimated_usd=r["est_cost_usd"][r["model"]],
                    probability=r["P"][r["model"]],
                    price_rank=names.index(r["model"]) + 1,
                )
                print(json.dumps(d, ensure_ascii=False), file=f, flush=True)
    print(version, len(requests), "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("ports", type=int, nargs="+")
    parser.add_argument("--length", action="store_true", help="Run the separate length stress test only")
    args = parser.parse_args()
    if len(args.ports) not in (3, 4):
        parser.error("Supply V3 through V5 ports, optionally followed by V6")
    versions = list(VERSIONS)[: len(args.ports)]
    batch = length_cases() if args.length else cases()
    args.output.mkdir(parents=True, exist_ok=False)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(evaluate, v, p, batch, args.output) for v, p in zip(versions, args.ports, strict=True)]
        for job in jobs:
            job.result()
