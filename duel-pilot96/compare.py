"""Lượt thử 96 câu: so router local (IRT v2) với Jev trên cùng 12 model, tra bảng ô thật.

Chạy từ thư mục router/ bằng python của venv irt-router-v2. Ghi summary.json cạnh file này.
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
RNG = np.random.default_rng(20261209)
N_BOOT = 10000

z = np.load("data/test/cell_cost_latency.npz", allow_pickle=True)
all_ids = [str(x) for x in z["item_ids"]]
models = [str(x) for x in z["models"]]
mi = {m: j for j, m in enumerate(models)}
ids = json.loads((HERE / "sample_ids.json").read_text(encoding="utf-8"))["ids"]
rows = [all_ids.index(i) for i in ids]
Y = z["pass_mat"][rows].astype(float)            # đúng/sai thật
C = z["cost_usd_mat"][rows].astype(float)        # USD thật
L = z["latency_s_mat"][rows].astype(float) * 1000  # ms
G = [str(x) for x in z["groups"][rows]]
n = len(ids)
print(f"n={n}  ô thiếu: pass {int(np.isnan(Y).sum())}, cost {int(np.isnan(C).sum())}, latency {int(np.isnan(L).sum())}")

irt = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "irt_choices.jsonl").open(encoding="utf-8")}
jev = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "jev_choices.jsonl").open(encoding="utf-8")}
jev2 = {json.loads(l)["id"]: json.loads(l) for l in (HERE / "jev_train_acc_choices.jsonl").open(encoding="utf-8")}
assert set(irt) == set(jev) == set(jev2) == set(ids)

order_cheap = list(json.loads(Path("artifacts/cost_latency/cost_latency_table.json").read_text(encoding="utf-8"))["order_cheap_to_expensive_12"])


def idx(choices):
    return np.array([mi[c] for c in choices])


def pick(mat, ch):
    return mat[np.arange(n), ch]


def pct(x, q):
    return float(np.nanpercentile(x, q))


def summarize(name, ch, router_ms=None, router_cost=None):
    y, c, l = pick(Y, ch), pick(C, ch), pick(L, ch)
    rc = np.zeros(n) if router_cost is None else np.asarray(router_cost, float)
    rl = np.zeros(n) if router_ms is None else np.asarray(router_ms, float)
    # random cùng cơ cấu model: giữ nguyên tỷ lệ dùng từng model, xáo ngẫu nhiên câu nào đi model nào
    share = np.bincount(ch, minlength=len(models)) / n
    rand_acc = float((Y.mean(0) * share).sum())
    boot = RNG.integers(0, n, (N_BOOT, n))
    lifts = []
    for b in boot:
        sh = np.bincount(ch[b], minlength=len(models)) / n
        lifts.append(Y[b, ch[b]].mean() - (Y[b].mean(0) * sh).sum())
    lo, hi = np.percentile(lifts, [2.5, 97.5])
    acc_lo, acc_hi = np.percentile(Y[boot, ch[boot]].mean(1), [2.5, 97.5])
    return {"name": name, "acc": float(y.mean()), "acc_ci": [float(acc_lo), float(acc_hi)],
            "model_cost_usd": float(c.sum()), "router_cost_usd": float(rc.sum()), "total_cost_usd": float(c.sum() + rc.sum()),
            "router_ms_p50": pct(rl, 50), "router_ms_p95": pct(rl, 95),
            "model_ms_p50": pct(l, 50), "model_ms_p95": pct(l, 95),
            "e2e_ms_p50": pct(l + rl, 50), "e2e_ms_p95": pct(l + rl, 95),
            "random_same_mix_acc": rand_acc, "lift_vs_random": float(y.mean() - rand_acc), "lift_ci": [float(lo), float(hi)],
            "mix": dict(Counter(models[j] for j in ch).most_common())}


out = []
irt_ms = [irt[i]["router_latency_ms"] for i in ids]
taus = list(irt[ids[0]]["choice"].keys())
for t in taus:
    out.append(summarize(f"IRT local τ={t}", idx([irt[i]["choice"][t] for i in ids]), router_ms=irt_ms))
jev_ch = idx([jev[i]["selected"] for i in ids])
out.append(summarize("Jev (production, balanced)", jev_ch, router_ms=[jev[i]["router_latency_ms"] for i in ids],
                     router_cost=[jev[i]["router_cost_usd"] or 0 for i in ids]))
jev2_ch = idx([jev2[i]["selected"] for i in ids])
out.append(summarize("Jev + số đo train", jev2_ch, router_ms=[jev2[i]["router_latency_ms"] for i in ids],
                     router_cost=[jev2[i]["router_cost_usd"] or 0 for i in ids]))
for m in models:
    out.append(summarize(f"Luôn {m}", np.full(n, mi[m])))
# oracle: model rẻ nhất (theo tiền thật của câu đó) làm đúng; không model nào đúng thì tính sai với model rẻ nhất
orc = []
for r in range(n):
    ok = np.where(Y[r] == 1)[0]
    orc.append(int(ok[np.argmin(C[r, ok])]) if len(ok) else int(np.argmin(C[r])))
out.append(summarize("Oracle (rẻ nhất làm đúng)", np.array(orc)))

strong_cost = max(o["model_cost_usd"] for o in out if o["name"].startswith("Luôn"))
print(f"\n{'chiến lược':<34}{'acc':>7}{'KTC 95%':>16}{'tiền model':>11}{'phí router':>11}{'tổng':>9}"
      f"{'rt p50':>8}{'rt p95':>8}{'e2e p50':>9}{'e2e p95':>9}{'lift':>8}{'KTC lift':>17}")
for o in out:
    print(f"{o['name']:<34}{o['acc'] * 100:>6.1f}%{'[%.1f; %.1f]' % (o['acc_ci'][0] * 100, o['acc_ci'][1] * 100):>16}"
          f"{o['model_cost_usd']:>11.4f}{o['router_cost_usd']:>11.4f}{o['total_cost_usd']:>9.4f}"
          f"{o['router_ms_p50']:>8.0f}{o['router_ms_p95']:>8.0f}{o['e2e_ms_p50']:>9.0f}{o['e2e_ms_p95']:>9.0f}"
          f"{o['lift_vs_random'] * 100:>+8.1f}{'[%+.1f; %+.1f]' % (o['lift_ci'][0] * 100, o['lift_ci'][1] * 100):>17}")

print("\nCơ cấu model được chọn:")
for o in out:
    if o["name"].startswith(("IRT local τ=0.85", "IRT local τ=0.80", "Jev")):
        print(" ", o["name"], "→", o["mix"])

# so trực tiếp theo cặp
irt85 = idx([irt[i]["choice"]["0.85"] for i in ids])
jev_total = pick(C, jev_ch).sum()
closest = min(taus, key=lambda t: abs(pick(C, idx([irt[i]["choice"][t] for i in ids])).sum() - jev_total))
pairs = {"IRT τ=0.85 trừ Jev": irt85, f"IRT τ={closest} (tiền model gần Jev nhất) trừ Jev": idx([irt[i]["choice"][closest] for i in ids])}
print("\nSo theo cặp trên cùng 96 câu:")
paired = {}
for name, ch in pairs.items():
    d = pick(Y, ch) - pick(Y, jev_ch)
    boot = RNG.integers(0, n, (N_BOOT, n))
    lo, hi = np.percentile(d[boot].mean(1), [2.5, 97.5])
    both = int(((pick(Y, ch) == 1) & (pick(Y, jev_ch) == 1)).sum())
    only_a = int(((pick(Y, ch) == 1) & (pick(Y, jev_ch) == 0)).sum())
    only_b = int(((pick(Y, ch) == 0) & (pick(Y, jev_ch) == 1)).sum())
    paired[name] = {"diff_pp": float(d.mean() * 100), "ci": [float(lo * 100), float(hi * 100)], "both": both, "only_irt": only_a, "only_jev": only_b,
                    "cost_ratio_model": float(pick(C, ch).sum() / jev_total)}
    print(f"  {name}: {d.mean() * 100:+.1f} điểm [{lo * 100:+.1f}; {hi * 100:+.1f}]  cả hai đúng {both}, chỉ IRT đúng {only_a}, chỉ Jev đúng {only_b}, "
          f"tiền model IRT/Jev = {pick(C, ch).sum() / jev_total:.2f}×")

irt80 = idx([irt[i]["choice"]["0.80"] for i in ids])
print("\nSo theo cặp với biến thể Jev + số đo train:")
for name, a_ch, b_ch in (("IRT τ=0.85 trừ Jev+số đo", irt85, jev2_ch), ("IRT τ=0.80 trừ Jev+số đo", irt80, jev2_ch),
                         ("Jev+số đo trừ Jev gốc", jev2_ch, jev_ch)):
    d = pick(Y, a_ch) - pick(Y, b_ch)
    boot = RNG.integers(0, n, (N_BOOT, n))
    lo, hi = np.percentile(d[boot].mean(1), [2.5, 97.5])
    oa = int(((pick(Y, a_ch) == 1) & (pick(Y, b_ch) == 0)).sum())
    ob = int(((pick(Y, a_ch) == 0) & (pick(Y, b_ch) == 1)).sum())
    paired[name] = {"diff_pp": float(d.mean() * 100), "ci": [float(lo * 100), float(hi * 100)], "only_first": oa, "only_second": ob,
                    "cost_ratio_model": float(pick(C, a_ch).sum() / pick(C, b_ch).sum())}
    print(f"  {name}: {d.mean() * 100:+.1f} điểm [{lo * 100:+.1f}; {hi * 100:+.1f}]  chỉ bên đầu đúng {oa}, chỉ bên sau đúng {ob}, "
          f"tiền model bên đầu/bên sau = {pick(C, a_ch).sum() / pick(C, b_ch).sum():.2f}×")
print(f"Jev+số đo và IRT τ=0.85 chọn trùng model: {sum(irt[i]['choice']['0.85'] == jev2[i]['selected'] for i in ids)}/{n}; "
      f"Jev+số đo và Jev gốc trùng: {sum(jev[i]['selected'] == jev2[i]['selected'] for i in ids)}/{n}")
by2 = {}
for k, i in enumerate(ids):
    m = jev2[i]["selected"]
    e = by2.setdefault(m, [0, 0, 0.0])
    e[0] += 1
    e[1] += int(Y[k, mi[m]])
    e[2] += float(C[k, mi[m]])
print("Jev+số đo theo model (số câu, số đúng, tiền):", {m: (v[0], v[1], round(v[2], 4)) for m, v in by2.items()})
print("Jev+số đo chọn model theo nhóm:", {g: dict(Counter(jev2[i]["selected"] for i, gg in zip(ids, G) if gg == g)) for g in sorted(set(G))})

print("\nAccuracy theo nhóm (IRT τ=0.85 | Jev | luôn rẻ nhất theo sổ IRT | model đơn tốt nhất):")
best_single = int(np.argmax(Y.mean(0)))
for g in sorted(set(G)):
    m = np.array([x == g for x in G])
    print(f"  {g:<10} n={m.sum():>2}  IRT {pick(Y, irt85)[m].mean() * 100:>5.1f}%  Jev {pick(Y, jev_ch)[m].mean() * 100:>5.1f}%  Jev+số đo {pick(Y, jev2_ch)[m].mean() * 100:>5.1f}%  "
          f"{order_cheap[0]} {Y[m, mi[order_cheap[0]]].mean() * 100:>5.1f}%  {models[best_single]} {Y[m, best_single].mean() * 100:>5.1f}%")

js = list(jev.values())
print("\nJev: nguồn quyết định", dict(Counter(r["source"] for r in js)), "| trạng thái", dict(Counter(r["jev_status"] for r in js)),
      "| chọn lại sau policy:", sum(r["selected"] != r["jev_top"] for r in js),
      "| bị cắt 6.000 ký tự:", sum(r["truncated_for_jev"] for r in js), "| câu có che PII:", sum(r["pii_redactions"] > 0 for r in js),
      f"| token vào trung vị {int(np.median([r['jev_input_tokens'] for r in js if r['jev_input_tokens']]))}")
agree = sum(irt[i]["choice"]["0.85"] == jev[i]["selected"] for i in ids)
print(f"IRT τ=0.85 và Jev chọn trùng model: {agree}/{n}")
(HERE / "summary.json").write_text(json.dumps({"n": n, "strategies": out, "paired": paired}, ensure_ascii=False, indent=1), encoding="utf-8")
