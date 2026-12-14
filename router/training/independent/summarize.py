"""Python 3.12+. Aggregate paired router decisions without treating P as an answer label."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import correlation, median

from run import HERE, LENGTH_SHA, LEVELS, SHA, VERSIONS, cases, length_cases


def read(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines()]


def length_summary(root, versions):
    batch = length_cases()
    rows = {(k, kind): {"domain": k, "kind": kind, "prompt": q} for k, kind, q in batch}
    result = {"sha256": LENGTH_SHA}
    for version in versions:
        raw = read(root / "length" / f"{version}.jsonl")
        data = {(r["id"], r["kind"]): r for r in raw}
        if len(raw) != len(rows) or data.keys() != rows.keys():
            raise ValueError(f"Invalid length run for {version}")
        for key, r in data.items():
            rows[key].update({f"{version}_model": r["model"], f"{version}_b": r["b"]})
            if version in ("v5", "v6"):
                rows[key][f"{version}_complexity"] = r["signals"]["complexity"]
        pairs = [(data[k, "long_easy"], data[k, "short_hard"]) for k, kind in rows if kind == "long_easy"]
        result[version] = {
            "b_ordered": sum(h["b"] > l["b"] for l, h in pairs),
            "b_tied": sum(h["b"] == l["b"] for l, h in pairs),
        }
        if version in ("v5", "v6"):
            gaps = [
                LEVELS.index(h["signals"]["complexity"]) - LEVELS.index(l["signals"]["complexity"]) for l, h in pairs
            ]
            result[version].update(labels_ordered=sum(g > 0 for g in gaps), labels_tied=gaps.count(0))
    with (root / "length.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(next(iter(rows.values()))))
        writer.writeheader()
        writer.writerows(rows.values())
    return result


def summarize(root):
    versions = list(VERSIONS) if (root / "v6.jsonl").exists() else list(VERSIONS)[:3]
    batch = cases()
    inputs = {r["id"]: r for r in read(HERE / "holdout.jsonl")}
    ids = list(inputs)
    wanted = {(key, kind) for key, kind, _ in batch}
    results = {
        "sha256": SHA,
        "length_level_spearman": correlation(
            [inputs[k]["level"] for k in ids], [len(inputs[k]["prompt"]) for k in ids], method="ranked"
        ),
    }
    if (root / "length").is_dir():
        results["length_control"] = length_summary(root, versions)
    by_version = {}
    for version in versions:
        rows = read(root / f"{version}.jsonl")
        data = {(row["id"], row["kind"]): row for row in rows}
        if len(rows) != len(wanted) or set(data) != wanted:
            raise ValueError(f"Missing or duplicate rows for {version}")
        by_version[version] = data
        main = [data[key, "main"] for key in ids]
        levels = [inputs[key]["level"] for key in ids]
        stat = results[version] = {
            "b_spearman": correlation(levels, [r["b"] for r in main], method="ranked"),
            "models": Counter(r["model"] for r in main),
            "estimated_usd": round(sum(r["estimated_usd"] for r in main), 7),
            "fallback": sum(r["fallback"] for r in main),
        }
        for kind in ("punct", "rewrite"):
            stat[kind] = sum(r["model"] != data[r["id"], "main"]["model"] for r in rows if r["kind"] == kind)
        for field in ("domain", "level"):
            stat[field] = {}
            for group in sorted({r[field] for r in inputs.values()}):
                subset = [r for r in main if inputs[r["id"]][field] == group]
                stat[field][group] = {
                    "n": len(subset),
                    "expensive": sum(r["price_rank"] >= 7 for r in subset),
                    "median_b": round(median(r["b"] for r in subset), 4),
                    "estimated_usd": round(sum(r["estimated_usd"] for r in subset), 7),
                    "model_counts": Counter(r["model"] for r in subset),
                }
        if version in ("v5", "v6"):
            pred = [LEVELS.index(r["signals"]["complexity"]) + 1 for r in main]
            stat["confusion"] = [
                [sum(t == i and p == j for t, p in zip(levels, pred, strict=True)) for j in range(1, 6)]
                for i in range(1, 6)
            ]
            stat["complexity_spearman"] = correlation(levels, pred, method="ranked")
            stat["exact"] = sum(t == p for t, p in zip(levels, pred, strict=True))
            stat["within_one"] = sum(abs(t - p) <= 1 for t, p in zip(levels, pred, strict=True))
    results["changed_vs_v5"] = {
        v: [k for k in ids if data[k, "main"]["model"] != by_version["v5"][k, "main"]["model"]]
        for v, data in by_version.items()
        if v != "v5"
    }
    out = []
    for key, kind, prompt in sorted(batch):
        item = inputs[key]
        row = {"id": key, "domain": item["domain"], "level": item["level"], "kind": kind, "prompt": prompt}
        for v, data in by_version.items():
            choice = data[key, kind]
            for field in ("model", "b", "price_rank", "estimated_usd"):
                row[f"{v}_{field}"] = choice[field]
        for v in versions[2:]:
            signals = by_version[v][key, kind]["signals"]
            row.update({f"{v}_{k}": signals[k] for k in ("domain", "task", "complexity", "risk", "capability")})
        out.append(row)
    with (root / "details.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)
    (root / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return results


if __name__ == "__main__":
    result = summarize(Path(sys.argv[1]))
    for v in VERSIONS:
        if v not in result:
            continue
        print(v, {k: x for k, x in result[v].items() if k not in ("domain", "level")})
        print([(row["expensive"], row["median_b"], row["estimated_usd"]) for row in result[v]["level"].values()])
    print(result["changed_vs_v5"])
