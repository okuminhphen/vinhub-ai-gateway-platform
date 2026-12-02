"""Huấn luyện thử logistic regression (softmax, L2) bằng numpy trên embedding.

Chạy: python -I train_logreg.py <labeled.csv> <embeddings.npy> <embedding_ids.json> <thư_mục_ra>
Chọn hệ số L2 trên tập val; báo cáo test đo một lần với hệ số đã chọn.
Dùng numpy thuần (full-batch Adam) để không phụ thuộc scikit-learn/scipy.
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

LABELS = ["easy", "medium", "hard"]


def softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def fit(x, y, l2, epochs=300, lr=0.005, seed=0):
    rng = np.random.default_rng(seed)
    n, d = x.shape
    k = len(LABELS)
    w = rng.normal(0, 0.01, (d, k))
    b = np.zeros(k)
    cw = n / (k * np.bincount(y, minlength=k))  # class_weight="balanced"
    sw = cw[y] / cw[y].mean()
    onehot = np.eye(k)[y]
    mw, vw, mb, vb = np.zeros_like(w), np.zeros_like(w), np.zeros_like(b), np.zeros_like(b)
    for t in range(1, epochs + 1):
        p = softmax(x @ w + b)
        g = (p - onehot) * sw[:, None] / n
        gw = x.T @ g + l2 * w
        gb = g.sum(axis=0)
        for param, grad, m, v in ((w, gw, mw, vw), (b, gb, mb, vb)):
            m[:] = 0.9 * m + 0.1 * grad
            v[:] = 0.999 * v + 0.001 * grad**2
            param -= lr * (m / (1 - 0.9**t)) / (np.sqrt(v / (1 - 0.999**t)) + 1e-8)
    return w, b


def macro_f1(y, pred):
    f = []
    for c in range(len(LABELS)):
        tp = ((pred == c) & (y == c)).sum()
        fp = ((pred == c) & (y != c)).sum()
        fn = ((pred != c) & (y == c)).sum()
        f.append(2 * tp / max(1, 2 * tp + fp + fn))
    return float(np.mean(f)), f


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    csv_path, emb_path, ids_path, out = sys.argv[1:5]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert json.loads(Path(ids_path).read_text(encoding="utf-8")) == [r["sample_id"] for r in rows]
    x = np.load(emb_path).astype(np.float64)
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    is_train = np.array([r["split"] == "train" for r in rows])
    mu, sd = x[is_train].mean(0), x[is_train].std(0) + 1e-6
    x = (x - mu) / sd
    y = np.array([LABELS.index(r["difficulty"]) for r in rows])
    split = np.array([r["split"] for r in rows])
    tr, va, te = (split == s for s in ("train", "val", "test"))

    majority = np.bincount(y[tr]).argmax()
    res = {"baseline_majority_test_acc": round(float((y[te] == majority).mean()), 4)}

    best = None
    for l2 in (1e-2, 1e-1, 1, 10):
        w, b = fit(x[tr], y[tr], l2)
        pv = (x[va] @ w + b).argmax(1)
        f1 = macro_f1(y[va], pv)[0]
        print(f"l2={l2}: val macro-F1={f1:.4f} acc={(pv == y[va]).mean():.4f}", flush=True)
        if best is None or f1 > best[0]:
            best = (f1, l2, w, b)
    f1v, l2, w, b = best
    pred = (x[te] @ w + b).argmax(1)
    f1t, per = macro_f1(y[te], pred)
    cm = np.zeros((3, 3), int)
    for t, p in zip(y[te], pred):
        cm[t, p] += 1
    res.update({
        "best_l2": l2, "val_macro_f1": round(f1v, 4),
        "test_acc": round(float((pred == y[te]).mean()), 4),
        "test_macro_f1": round(f1t, 4),
        "test_f1_per_class": dict(zip(LABELS, (round(v, 4) for v in per))),
        "test_confusion_rows_true_cols_pred": cm.tolist(), "labels": LABELS,
        "test_severe_error_rate_easy_vs_hard": round(float((np.abs(pred - y[te]) == 2).mean()), 4),
    })
    ev = np.array([r["eval_name"] for r in rows])[te]
    by = {n: (int((ev == n).sum()), round(float((pred[ev == n] == y[te][ev == n]).mean()), 3))
          for n in set(ev) if (ev == n).sum() >= 15}
    res["test_acc_by_eval_n>=15"] = dict(sorted(by.items(), key=lambda kv: kv[1][1]))
    print(json.dumps({k: v for k, v in res.items() if not k.startswith("test_acc_by")}, ensure_ascii=False))
    (out / "logreg_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    np.savez(out / "logreg_weights.npz", w=w, b=b, mu=mu, sd=sd)


if __name__ == "__main__":
    main()
