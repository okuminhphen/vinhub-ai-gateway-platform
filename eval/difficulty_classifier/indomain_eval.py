"""Đánh giá kNN trên pgvector bằng nhãn thật của dự án (cặp model của gateway).

Thiết kế cần kiểm tra: confidence = tỉ lệ có trọng số (độ tương đồng) các láng giềng mà model rẻ
trả lời đúng. Nếu không đủ láng giềng đủ gần thì dùng classifier hiện tại (nano54 v1 + route_label).
Giao thức: kho = các ca dev (230); truy vấn held-out (test + heldout, 64 ca) chỉ thấy kho dev.
Các tham số (độ gần, số láng giềng tối thiểu, ngưỡng) chọn trên dev bằng leave-one-lineage-out,
held-out chỉ đo một lần.

Chạy từ gốc repo, sau indomain_label.py:
  python -m eval.difficulty_classifier.indomain_eval <thư_mục_nhãn> <file_env>
Cần container pgvector của repo đang chạy (database routerbench_difficulty).
"""
import itertools
import json
import sys
from pathlib import Path

import numpy as np

from eval.difficulty_classifier.cheap_route_eval import auc
from eval.difficulty_classifier.embed_prompts import embed, read_key
from eval.difficulty_classifier.pgvector_knn import psql
from eval.outcomes import read_rows
from eval.run_heldout_e2e import CHEAP, STRONG, answer_cost
from eval.run_route_quality import label_cost, route_label

DB_CT = "p135-infra-postgres-1"
K = 10
MAX_DROP = 0.02


def lineages(root=Path("eval/datasets")):
    out = {}
    for p in root.rglob("*.jsonl"):
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                cid = r.get("case_id") or r.get("id")
                if cid and r.get("lineage"):
                    out.setdefault(cid, r["lineage"])
                    out.setdefault(f"attached_{cid}", r["lineage"])
    return out


def boot(a, b, n=2000, seed=7):
    rng = np.random.default_rng(seed)
    d = a - b
    m = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(n)]
    return [round(float(np.percentile(m, 2.5)), 4), round(float(np.percentile(m, 97.5)), 4)]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    out, env = Path(sys.argv[1]), sys.argv[2]
    cases = json.loads((out / "cases.json").read_text(encoding="utf-8"))
    lin = lineages()
    rows = {arm: read_rows(out / f"answers_{arm}.jsonl") for arm in (CHEAP, STRONG)}
    labels = read_rows(out / "labels" / "labels_nano54.jsonl")

    ok = []
    for c in cases:
        r1, r2 = rows[CHEAP].get(c["case_id"]), rows[STRONG].get(c["case_id"])
        if r1 and r2 and r1["outcome"] == "success" and r2["outcome"] == "success":
            c["cheap_ok"], c["strong_ok"] = int(r1["answer_pass"]), int(r2["answer_pass"])
            c["cheap_cost"], c["strong_cost"] = float(answer_cost(CHEAP, r1) or 0), float(answer_cost(STRONG, r2) or 0)
            c["lineage"] = lin.get(c["case_id"], c["case_id"])
            c["is_dev"] = c["split"] == "dev"
            ok.append(c)
    print(f"{len(ok)}/{len(cases)} ca có đủ câu trả lời của cả hai model", flush=True)

    # embedding và nạp pgvector
    key = read_key(env)
    vecs = []
    for i in range(0, len(ok), 128):
        v, _ = embed([c["prompt"][:8000] for c in ok[i:i + 128]], "text-embedding-3-small", key)
        vecs += v
    x = np.asarray(vecs, dtype=np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    psql(DB_CT, "drop table if exists project_prompts; create table project_prompts (case_id text primary key, "
         "lineage text, dev boolean, cheap_ok int, embedding vector(1536));")
    body = "\n".join("\t".join([c["case_id"], c["lineage"], "t" if c["is_dev"] else "f", str(c["cheap_ok"]),
                                "[" + ",".join(f"{t:.6f}" for t in x[i]) + "]"]) for i, c in enumerate(ok))
    psql(DB_CT, "", stdin="copy project_prompts from stdin;\n" + body + "\n\\.\n")

    def neighbors(i):
        c = ok[i]
        v = "[" + ",".join(f"{t:.6f}" for t in x[i]) + "]"
        sql = (f"select 1-(embedding <=> '{v}'::vector), cheap_ok from project_prompts where dev "
               f"and lineage <> '{c['lineage']}' order by embedding <=> '{v}'::vector limit {K}")
        return [(float(a), int(b)) for a, b in (ln.split("|") for ln in psql(DB_CT, sql).strip().splitlines())]

    nb = [neighbors(i) for i in range(len(ok))]

    def policy_outcomes(idx, near, min_n, thr):
        quality, cost, fallback = [], [], []
        for i in idx:
            c = ok[i]
            close = [(s, y) for s, y in nb[i] if s >= near]
            if len(close) >= min_n:
                p = sum(s * y for s, y in close) / sum(s for s, _ in close)
                arm = CHEAP if p >= thr else STRONG
                extra, fb = 0.0, 0
            else:
                row = labels.get(c["case_id"])
                arm, _state = route_label(row, CHEAP, STRONG) if row else (STRONG, "missing")
                arm = arm or STRONG
                extra = float(label_cost(row) or 0) if row else 0.0
                fb = 1
            quality.append(c["cheap_ok"] if arm == CHEAP else c["strong_ok"])
            cost.append((c["cheap_cost"] if arm == CHEAP else c["strong_cost"]) + extra)
            fallback.append(fb)
        return np.array(quality, float), np.array(cost), np.array(fallback)

    def reference(idx):
        c = [ok[i] for i in idx]
        sq = np.array([a["strong_ok"] for a in c], float)
        sc = np.array([a["strong_cost"] for a in c])
        cq = np.array([a["cheap_ok"] for a in c], float)
        cc = np.array([a["cheap_cost"] for a in c])
        orq = np.maximum(sq, cq)
        orc = np.where(cq >= sq, cc, sc)
        clf_q, clf_c = [], []
        for i in idx:
            row = labels.get(ok[i]["case_id"])
            arm, _ = route_label(row, CHEAP, STRONG) if row else (STRONG, "")
            arm = arm or STRONG
            clf_q.append(ok[i]["cheap_ok"] if arm == CHEAP else ok[i]["strong_ok"])
            clf_c.append((ok[i]["cheap_cost"] if arm == CHEAP else ok[i]["strong_cost"]) + (float(label_cost(row) or 0) if row else 0))
        return {"always_strong": (sq, sc), "always_cheap": (cq, cc), "oracle": (orq, orc),
                "classifier_nano54": (np.array(clf_q, float), np.array(clf_c))}

    dev = [i for i, c in enumerate(ok) if c["is_dev"]]
    held = [i for i, c in enumerate(ok) if not c["is_dev"]]
    # chọn tham số trên dev (leave-one-lineage-out): chi phí thấp nhất mà chất lượng >= always_strong - MAX_DROP
    ref_dev = reference(dev)
    best = None
    for near, min_n, thr in itertools.product((0.4, 0.5, 0.6, 0.7, 0.8), (1, 3, 5), (0.5, 0.6, 0.7, 0.8, 0.9)):
        q, cst, fb = policy_outcomes(dev, near, min_n, thr)
        if q.mean() >= ref_dev["always_strong"][0].mean() - MAX_DROP and (best is None or cst.mean() < best[0]):
            best = (cst.mean(), near, min_n, thr)
    if best is None:
        best = (None, 0.99, 99, 1.0)  # luôn dùng classifier hiện tại
    _, near, min_n, thr = best

    # AUC của p (chỉ trên ca có láng giềng) cho dev (LOLO) và held-out
    def p_scores(idx):
        ps, ys = [], []
        for i in idx:
            if nb[i]:
                ps.append(sum(s * y for s, y in nb[i]) / sum(s for s, _ in nb[i]))
                ys.append(ok[i]["cheap_ok"])
        return np.array(ps), np.array(ys)

    res = {"n_cases": len(ok), "n_dev": len(dev), "n_heldout": len(held), "k": K,
           "chosen_params_from_dev": {"near_similarity": near, "min_close_neighbors": min_n, "p_threshold": thr},
           "auc_knn": {}, "heldout": {}, "dev_lolo": {}}
    for name, idx in (("dev_lolo", dev), ("heldout", held)):
        p, y = p_scores(idx)
        if 0 < y.sum() < len(y):
            res["auc_knn"][name] = round(auc(y, p), 3)
        ref = reference(idx)
        q, cst, fb = policy_outcomes(idx, near, min_n, thr)
        ref["knn_with_fallback"] = (q, cst)
        sq, sc = ref["always_strong"]
        for key, (qq, cc) in ref.items():
            res[name][key] = {"quality": round(float(qq.mean()), 4), "cost_usd_per_1k": round(float(cc.mean() * 1000), 4)}
        res[name]["knn_with_fallback"]["fallback_share"] = round(float(fb.mean()), 3)
        res[name]["knn_with_fallback"]["delta_quality_vs_strong_ci95"] = boot(q, sq)
        res[name]["knn_with_fallback"]["delta_cost_vs_strong_ci95_usd_per_1k"] = [v * 1000 for v in boot(cst, sc)]
        cq, ccst = ref["classifier_nano54"]
        res[name]["knn_with_fallback"]["delta_quality_vs_classifier_ci95"] = boot(q, cq)
        res[name]["knn_with_fallback"]["delta_cost_vs_classifier_ci95_usd_per_1k"] = [v * 1000 for v in boot(cst, ccst)]
        res[name]["cheap_ok_rate"] = round(float(np.mean([ok[i]["cheap_ok"] for i in idx])), 3)
    (out / "indomain_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
