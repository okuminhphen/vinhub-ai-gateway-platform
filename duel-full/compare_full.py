"""Lượt đầy đủ: router local (IRT v2) so với Jev gốc và bảng tra theo nhóm, trên 305 câu test × 12 model.

Hai bộ đề: câu gốc và bản viết lại (cùng id, chấm bằng ô thật của câu gốc).
Chạy bằng python của venv irt-router-v2:  python compare_full.py --router-dir <worktree>/router
Ghi summary_full.json cạnh file này.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--router-dir", required=True, type=Path)
R = ap.parse_args().router_dir
N_BOOT = 10000
TABLE_THR = 85          # chốt trước: cùng mức với τ mặc định 0,85 của router local

z = np.load(R / "data/test/cell_cost_latency.npz", allow_pickle=True)
ids = json.loads((HERE / "all_ids.json").read_text(encoding="utf-8"))["ids"]
assert ids == [str(x) for x in z["item_ids"]]
models = [str(x) for x in z["models"]]
mi = {m: j for j, m in enumerate(models)}
Y = z["pass_mat"].astype(float)
C = z["cost_usd_mat"].astype(float)
G = [str(x) for x in z["groups"]]
n = len(ids)
ar = np.arange(n)
order = list(json.loads((R / "artifacts/cost_latency/cost_latency_table.json").read_text(encoding="utf-8"))["order_cheap_to_expensive_12"])
rates = json.loads((HERE / "jev_models_train_acc.json").read_text(encoding="utf-8"))["train_pass_rate_pct"]
has_tools = None


def load(name):
    return {json.loads(l)["id"]: json.loads(l) for l in (HERE / name).open(encoding="utf-8")}


def table_pick(g, thr=TABLE_THR):
    for m in order:
        if rates[m][g] >= thr:
            return m
    return max(order, key=lambda m: rates[m][g])


def idx(ch):
    return np.array([mi[c] for c in ch])


def stats(ch, rng, router_cost=None, router_ms=None):
    y = Y[ar, ch]
    c = C[ar, ch].sum()
    share = np.bincount(ch, minlength=len(models)) / n
    rand = float((Y.mean(0) * share).sum())
    boot = rng.integers(0, n, (N_BOOT, n))
    acc_b = Y[boot, ch[boot]].mean(1)
    lift_b = np.array([Y[b, ch[b]].mean() - (Y[b].mean(0) * (np.bincount(ch[b], minlength=len(models)) / n)).sum() for b in boot[:4000]])
    out = {"acc": float(y.mean()), "acc_ci": [float(x) for x in np.percentile(acc_b, [2.5, 97.5])],
           "model_cost": float(c), "router_cost": float(np.sum(router_cost)) if router_cost is not None else 0.0,
           "lift": float(y.mean() - rand), "lift_ci": [float(x) for x in np.percentile(lift_b, [2.5, 97.5])],
           "mix": dict(Counter(models[j] for j in ch).most_common())}
    out["total_cost"] = out["model_cost"] + out["router_cost"]
    if router_ms is not None:
        out["router_ms_p50"], out["router_ms_p95"] = float(np.percentile(router_ms, 50)), float(np.percentile(router_ms, 95))
    return out


def paired(a, b, rng):
    d = Y[ar, a] - Y[ar, b]
    boot = rng.integers(0, n, (N_BOOT, n))
    lo, hi = np.percentile(d[boot].mean(1), [2.5, 97.5])
    return {"diff_pp": float(d.mean() * 100), "ci": [float(lo * 100), float(hi * 100)],
            "only_first": int((d > 0).sum()), "only_second": int((d < 0).sum()), "cost_ratio": float(C[ar, a].sum() / C[ar, b].sum())}


summary = {"n": n, "table_threshold": TABLE_THR}
for variant, label in (("goc", "CÂU GỐC"), ("viet_lai", "BẢN VIẾT LẠI")):
    rng = np.random.default_rng(20261209)
    irt, jev = load(f"irt_{variant}.jsonl"), load(f"jev_{variant}.jsonl")
    assert set(irt) == set(jev) == set(ids), (len(irt), len(jev))
    taus = list(irt[ids[0]]["choice"].keys())
    irt_ms = [irt[i]["router_latency_ms"] for i in ids]
    S = {}
    for t in taus:
        S[f"IRT local τ={t}"] = (idx([irt[i]["choice"][t] for i in ids]), None, irt_ms)
    jev_ch = idx([jev[i]["selected"] for i in ids])
    S["Jev gốc (production)"] = (jev_ch, [jev[i]["router_cost_usd"] or 0 for i in ids], [jev[i]["router_latency_ms"] for i in ids])
    tab_ch = idx([table_pick(irt[i]["group_pred"]) for i in ids])
    S[f"Bảng tra theo nhóm (≥{TABLE_THR}%)"] = (tab_ch, None, None)
    for m in order:
        S[f"Luôn {m}"] = (np.full(n, mi[m]), None, None)
    orc = np.array([int(np.where(Y[r] == 1)[0][np.argmin(C[r, Y[r] == 1])]) if Y[r].any() else int(np.argmin(C[r])) for r in range(n)])
    S["Oracle (rẻ nhất làm đúng)"] = (orc, None, None)

    res = {k: stats(ch, rng, rc, ms) for k, (ch, rc, ms) in S.items()}
    print(f"\n================ {label} (n={n}) ================")
    print(f"{'chiến lược':<34}{'acc':>7}{'KTC 95%':>16}{'tiền model':>11}{'phí router':>11}{'tổng':>9}{'lift':>7}{'KTC lift':>16}{'rt p50/p95':>12}")
    for k, o in res.items():
        rt = f"{o['router_ms_p50']:.0f}/{o['router_ms_p95']:.0f}" if "router_ms_p50" in o else "-"
        print(f"{k:<34}{o['acc'] * 100:>6.1f}%{'[%.1f; %.1f]' % (o['acc_ci'][0] * 100, o['acc_ci'][1] * 100):>16}{o['model_cost']:>11.4f}"
              f"{o['router_cost']:>11.4f}{o['total_cost']:>9.4f}{o['lift'] * 100:>+7.1f}{'[%+.1f; %+.1f]' % (o['lift_ci'][0] * 100, o['lift_ci'][1] * 100):>16}{rt:>12}")

    jev_cost = C[ar, jev_ch].sum()
    t_match = min(taus, key=lambda t: abs(C[ar, S[f"IRT local τ={t}"][0]].sum() - jev_cost))
    irt85 = S["IRT local τ=0.85"][0]
    pairs = {"IRT τ=0.85 − Jev": (irt85, jev_ch), f"IRT τ={t_match} (tiền gần Jev nhất) − Jev": (S[f"IRT local τ={t_match}"][0], jev_ch),
             "Bảng tra − Jev": (tab_ch, jev_ch), "IRT τ=0.85 − Bảng tra": (irt85, tab_ch),
             "IRT τ=0.85 − Luôn gpt-5.6-luna": (irt85, np.full(n, mi["gpt-5.6-luna"]))}
    P = {k: paired(a, b, rng) for k, (a, b) in pairs.items()}
    print("So theo cặp (bên đầu trừ bên sau):")
    for k, p in P.items():
        print(f"  {k:<40} {p['diff_pp']:+.1f} điểm [{p['ci'][0]:+.1f}; {p['ci'][1]:+.1f}]  chỉ đầu đúng {p['only_first']}, chỉ sau đúng {p['only_second']}, tiền model đầu/sau {p['cost_ratio']:.2f}×")
    print("Cơ cấu model:")
    for k in ("IRT local τ=0.85", "Jev gốc (production)", f"Bảng tra theo nhóm (≥{TABLE_THR}%)"):
        print("  ", k, "→", res[k]["mix"])
    print("Accuracy theo nhóm (IRT τ=0.85 | Jev | Bảng tra):")
    by_group = {}
    for g in sorted(set(G)):
        m = np.array([x == g for x in G])
        by_group[g] = {"n": int(m.sum()), "irt": float(Y[ar, irt85][m].mean()), "jev": float(Y[ar, jev_ch][m].mean()), "table": float(Y[ar, tab_ch][m].mean())}
        print(f"  {g:<10} n={m.sum():>2}  IRT {by_group[g]['irt'] * 100:>5.1f}%  Jev {by_group[g]['jev'] * 100:>5.1f}%  Bảng tra {by_group[g]['table'] * 100:>5.1f}%")
    tools = np.array([jev[i]["has_tools"] for i in ids])
    print(f"Không tính {int(tools.sum())} câu có tool: IRT {Y[ar, irt85][~tools].mean() * 100:.1f}%  Jev {Y[ar, jev_ch][~tools].mean() * 100:.1f}%  Bảng tra {Y[ar, tab_ch][~tools].mean() * 100:.1f}%")
    js = list(jev.values())
    grp_ok = sum(irt[i]["group_pred"] == g for i, g in zip(ids, G))
    print(f"IRT đoán đúng nhóm {grp_ok}/{n} | Jev: trạng thái {dict(Counter(r['jev_status'] for r in js))}, nguồn {dict(Counter(r['source'] for r in js))}, "
          f"bị cắt 6.000 ký tự {sum(r['truncated_for_jev'] for r in js)}, câu có che PII {sum(r['pii_redactions'] > 0 for r in js)} | "
          f"IRT τ=0.85 trùng Jev {int((irt85 == jev_ch).sum())}/{n}")
    summary[variant] = {"strategies": res, "paired": P, "by_group": by_group, "irt_group_correct": grp_ok, "tau_matched_to_jev_cost": t_match}

(HERE / "summary_full.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
