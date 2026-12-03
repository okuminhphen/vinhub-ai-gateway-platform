"""Nhãn "model rẻ có trả lời đúng không" + đánh giá định tuyến trên validation và test.

Nhãn: cheap_ok = 1 nếu gpt-3.5-turbo-1106 có điểm >= 0.5 trên prompt đó.
Chính sách: dùng model rẻ nếu P(cheap_ok) >= ngưỡng, ngược lại dùng gpt-4-1106-preview.
Ngưỡng chọn trên VALIDATION (chi phí thấp nhất mà chất lượng không tụt quá MAX_DROP so với
luôn dùng gpt-4); báo cáo cuối cùng trên TEST chỉ đo một lần với ngưỡng đã chốt.

Chạy: python -I cheap_route_eval.py <pkl> <labeled.csv> <embeddings.npy> <embedding_ids.json> <thư_mục_ra> [container]
Hai bộ ước lượng P(cheap_ok): logistic regression (numpy) và kNN trên pgvector.
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from label_difficulty_demo import SafeUnpickler  # noqa: E402
from pgvector_knn import psql  # noqa: E402

CHEAP, STRONG = "gpt-3.5-turbo-1106", "gpt-4-1106-preview"
MAX_DROP = 0.02  # chất lượng cho phép tụt so với luôn dùng model mạnh (tuyệt đối)


def auc(y, s):
    order = np.argsort(s, kind="mergesort")
    ranks = np.empty(len(s))
    ranks[order] = np.arange(1, len(s) + 1)
    for v in np.unique(s):  # xử lý hoà
        m = s == v
        if m.sum() > 1:
            ranks[m] = ranks[m].mean()
    pos = y == 1
    return float((ranks[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * (~pos).sum()))


def fit_logreg(x, y, l2, epochs=300, lr=0.005, seed=0):
    rng = np.random.default_rng(seed)
    w, b = rng.normal(0, 0.01, x.shape[1]), 0.0
    sw = np.where(y == 1, 0.5 / y.mean(), 0.5 / (1 - y.mean()))  # cân bằng lớp
    m, v, mb, vb = np.zeros_like(w), np.zeros_like(w), 0.0, 0.0
    for t in range(1, epochs + 1):
        p = 1 / (1 + np.exp(-(x @ w + b)))
        g = (p - y) * sw / len(y)
        gw, gb = x.T @ g + l2 * w, g.sum()
        m, v = 0.9 * m + 0.1 * gw, 0.999 * v + 0.001 * gw**2
        mb, vb = 0.9 * mb + 0.1 * gb, 0.999 * vb + 0.001 * gb**2
        w = w - lr * (m / (1 - 0.9**t)) / (np.sqrt(v / (1 - 0.999**t)) + 1e-8)
        b = b - lr * (mb / (1 - 0.9**t)) / (np.sqrt(vb / (1 - 0.999**t)) + 1e-8)
    return w, b


def route_metrics(p, thr, cs, ss, cc, sc):
    use_cheap = p >= thr
    return {
        "quality": float(np.where(use_cheap, cs, ss).mean()),
        "cost_usd_per_1k": float(np.where(use_cheap, cc, sc).mean() * 1000),
        "cheap_share": float(use_cheap.mean()),
    }


def pick_threshold(p, cs, ss, cc, sc):
    base_q = ss.mean()
    best = None
    for thr in np.unique(np.round(np.quantile(p, np.linspace(0, 1, 201)), 6)):
        m = route_metrics(p, thr, cs, ss, cc, sc)
        if m["quality"] >= base_q - MAX_DROP and (best is None or m["cost_usd_per_1k"] < best[1]["cost_usd_per_1k"]):
            best = (float(thr), m)
    return best or (float("inf"), route_metrics(p, float("inf"), cs, ss, cc, sc))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    pkl, csv_path, emb_path, ids_path, out = sys.argv[1:6]
    ct = sys.argv[6] if len(sys.argv) > 6 else "p135-infra-postgres-1"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    ids = [r["sample_id"] for r in rows]
    assert json.loads(Path(ids_path).read_text(encoding="utf-8")) == ids
    with open(pkl, "rb") as fh:
        df = SafeUnpickler(fh).load().set_index("sample_id")
    df = df[~df.index.duplicated()].loc[ids]
    cs, ss = df[CHEAP].astype(float).to_numpy(), df[STRONG].astype(float).to_numpy()
    cc, sc = df[f"{CHEAP}|total_cost"].astype(float).to_numpy(), df[f"{STRONG}|total_cost"].astype(float).to_numpy()
    y = (cs >= 0.5).astype(int)
    split = np.array([r["split"] for r in rows])
    tr, va, te = (split == s for s in ("train", "val", "test"))

    x = np.load(emb_path).astype(np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    mu, sd = x[tr].mean(0), x[tr].std(0) + 1e-6
    xs = (x - mu) / sd

    # ---- bộ ước lượng 1: logistic regression
    best = None
    for l2 in (1e-2, 1e-1, 1, 10):
        w, b = fit_logreg(xs[tr], y[tr], l2)
        pv = 1 / (1 + np.exp(-(xs[va] @ w + b)))
        a = auc(y[va], pv)
        print(f"logreg l2={l2}: val AUC={a:.4f}", flush=True)
        if best is None or a > best[0]:
            best = (a, l2, w, b)
    _, l2, w, b = best
    p_lr = 1 / (1 + np.exp(-(xs @ w + b)))

    # ---- bộ ước lượng 2: kNN trên pgvector (thêm cột cheap_ok vào bảng đã nạp)
    psql(ct, "alter table prompt_embeddings add column if not exists cheap_ok int")
    body = "\n".join(f"{i}\t{int(v)}" for i, v in zip(ids, y))
    psql(ct, "", stdin="create temp table lab(sample_id text, cheap_ok int);\ncopy lab from stdin;\n"
         + body + "\n\\.\nupdate prompt_embeddings p set cheap_ok = lab.cheap_ok from lab "
         "where lab.sample_id = p.sample_id;\n")
    k = 61
    p_knn = np.zeros(len(rows))
    idx = {s: i for i, s in enumerate(ids)}
    for sp in ("val", "test"):
        sql = (f"select q.sample_id, sum(n.sim * n.cheap_ok) / sum(n.sim) from prompt_embeddings q "
               f"cross join lateral (select t.cheap_ok, 1 - (t.embedding <=> q.embedding) as sim "
               f"from prompt_embeddings t where t.split='train' order by t.embedding <=> q.embedding "
               f"limit {k}) n where q.split='{sp}' group by q.sample_id")
        for line in psql(ct, sql).strip().splitlines():
            sid, val = line.split("|")
            p_knn[idx[sid]] = float(val)

    result = {
        "label": f"cheap_ok = {CHEAP} đúng (điểm >= 0.5)", "strong": STRONG, "max_quality_drop": MAX_DROP,
        "cheap_ok_rate": {s: round(float(y[m].mean()), 4) for s, m in (("train", tr), ("val", va), ("test", te))},
        "logreg_best_l2": l2, "knn_k": k, "methods": {},
    }
    ref = {}
    for name, mask in (("val", va), ("test", te)):
        ref[name] = {
            "always_strong": route_metrics(np.zeros(mask.sum()), 2, cs[mask], ss[mask], cc[mask], sc[mask]),
            "always_cheap": route_metrics(np.ones(mask.sum()), 0, cs[mask], ss[mask], cc[mask], sc[mask]),
            # oracle: biết trước model rẻ có đúng không
            "oracle": route_metrics(y[mask].astype(float), 0.5, cs[mask], ss[mask], cc[mask], sc[mask]),
        }
    result["reference"] = ref
    for name, p in (("logreg", p_lr), ("knn_pgvector", p_knn)):
        thr, mv = pick_threshold(p[va], cs[va], ss[va], cc[va], sc[va])
        mt = route_metrics(p[te], thr, cs[te], ss[te], cc[te], sc[te])
        result["methods"][name] = {
            "val_auc": round(auc(y[va], p[va]), 4), "test_auc": round(auc(y[te], p[te]), 4),
            "threshold_from_val": round(thr, 4),
            "val": {k2: round(v, 4) for k2, v in mv.items()},
            "test": {k2: round(v, 4) for k2, v in mt.items()},
        }
    for sp in ("val", "test"):
        for kname, m in ref[sp].items():
            ref[sp][kname] = {k2: round(v, 4) for k2, v in m.items()}
    (out / "cheap_route_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
