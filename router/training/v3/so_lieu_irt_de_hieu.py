"""In các bảng số của docs/irt_de_hieu.md từ bộ tham số v3 (không cần dữ liệu benchmark).

Chạy từ thư mục router/:
    python training/v3/so_lieu_irt_de_hieu.py > /tmp/so_lieu.md

Đầu vào: artifacts/predictor/v3/irt_params.json (θ, a, b, prior, sai số bootstrap)
         artifacts/registry/models.json (giá trung bình mỗi request, dùng cho ví dụ chọn model)
Xác suất ở đây là xác suất IRT gốc từ (a, b) đã fit của câu train. Router khi chạy dùng (a, b, nhóm) do bộ
đoán đoán từ nội dung, trộn theo xác suất nhóm rồi hiệu chỉnh isotonic, nên con số có thể lệch đôi chút.
"""
from __future__ import annotations

import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARAMS = json.loads((ROOT / "artifacts/predictor/v3/irt_params.json").read_text(encoding="utf-8"))
REGISTRY = json.loads((ROOT / "artifacts/registry/models.json").read_text(encoding="utf-8"))

GROUPS = ["Đọc", "Biến đổi", "Kiến thức", "Suy luận", "Sáng tạo", "Hành động"]
SHORT = {
    "chat-gemini-4-carbon": "Gemini 4 Carbon", "chat-gemini-4-neon": "Gemini 4 Neon",
    "chat-claude-opus-5-5": "Claude Opus 5.5", "chat-gpt-6.2-astra": "GPT-6.2 Astra",
    "chat-gpt-6.2-sol": "GPT-6.2 Sol", "chat-gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "chat-claude-sonnet-5-5": "Claude Sonnet 5.5", "gpt-5.6-luna": "gpt-5.6-luna",
    "deepseek-v4-flash": "deepseek-v4-flash", "chat-claude-haiku-5-5": "Claude Haiku 5.5",
    "gemini-3.1-flash-lite": "gemini-3.1-flash-lite", "qwen-flash": "qwen-flash",
}
THETA = PARAMS["theta"]
ITEMS = PARAMS["items"]
SE = PARAMS["bootstrap"]["theta_se"]
MODELS = sorted(THETA, key=lambda m: -THETA[m]["chung"])
COST = {m["name"]: m["cost_per_request_usd"] for m in REGISTRY["models"]}


def num(x: float, d: int = 2, sign: bool = False) -> str:
    s = f"{x:+.{d}f}" if sign else f"{x:.{d}f}"
    return s.replace("-", "−").replace(".", ",")


def pct(x: float, d: int = 0) -> str:
    return num(100 * x, d) + "%"


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def p(model: str, item: str) -> float:
    it = ITEMS[item]
    return sigmoid(it["a"] * (THETA[model][it["group"]] - it["b"]))


def quantile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    k = (len(xs) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def table(header: list[str], rows: list[list[str]]) -> None:
    print("| " + " | ".join(header) + " |")
    print("|" + "|".join("---" for _ in header) + "|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    print()


print(f"# Số liệu cho irt_de_hieu.md\n\n{PARAMS['n_items']} câu, {len(MODELS)} model, "
      f"{PARAMS['n_cells']} ô ({PARAMS['n_real_cells']} thật, {PARAMS['n_imputed_cells']} điền), prior {PARAMS['prior']}\n")

print("## θ chung, θ nhóm (δ)\n")
table(["Model", "θ chung", *GROUPS, "TB δ", "TB 6 nhóm", "sai số nhóm"],
      [[SHORT[m], num(THETA[m]["chung"]),
        *[f"{num(THETA[m][g])} ({num(THETA[m][g] - THETA[m]['chung'], sign=True)})" for g in GROUPS],
        num(statistics.mean(THETA[m][g] - THETA[m]["chung"] for g in GROUPS), sign=True),
        num(statistics.mean(THETA[m][g] for g in GROUPS)),
        f"{num(min(SE[m].values()))}–{num(max(SE[m].values()))}"] for m in MODELS])

print("## Mặt bằng δ theo nhóm\n")
base = {g: statistics.mean(THETA[m][g] - THETA[m]["chung"] for m in MODELS) for g in GROUPS}
table(["Nhóm", *GROUPS], [["Mặt bằng δ", *[num(base[g], sign=True) for g in GROUPS]]])

print("## Phần riêng = δ − mặt bằng, hạng trong nhóm\n")
rows = []
for m in MODELS:
    for g in GROUPS:
        d = THETA[m][g] - THETA[m]["chung"]
        rank = 1 + sum(THETA[o][g] > THETA[m][g] for o in MODELS)
        rows.append((abs(d - base[g]), [SHORT[m], g, num(d, sign=True), num(base[g], sign=True),
                                        num(d - base[g], sign=True), str(rank)]))
table(["Model", "Nhóm", "δ", "Mặt bằng", "Phần riêng", "Hạng /12"], [r for _, r in sorted(rows, reverse=True)[:12]])

print("## Phân bố b và a\n")
bs = [v["b"] for v in ITEMS.values()]
as_ = [v["a"] for v in ITEMS.values()]
bmin = min(bs)
print(f"b: trung vị {num(statistics.median(bs))}, phân vị 75 {num(quantile(bs, .75))}, phân vị 90 {num(quantile(bs, .9))}, "
      f"min {num(bmin)}, max {num(max(bs))}, số câu b > 4: {sum(x > 4 for x in bs)}, "
      f"số câu b < min+0,05: {sum(x < bmin + 0.05 for x in bs)}")
print(f"a: trung vị {num(statistics.median(as_))}, phân vị 10–90 {num(quantile(as_, .1))}–{num(quantile(as_, .9))}, "
      f"min {num(min(as_))}, max {num(max(as_))}\n")
per_group = {g: sum(v["group"] == g for v in ITEMS.values()) for g in GROUPS}
print("Số câu train theo nhóm: " + ", ".join(f"{g} {n}" for g, n in per_group.items()) + "\n")

EX = ["suyluan_0020", "suyluan_0936", "suyluan_0678"]
print("## Ba câu ví dụ\n")
table(["Câu", "Nhóm", "a", "b"], [[i, ITEMS[i]["group"], num(ITEMS[i]["a"]), num(ITEMS[i]["b"])] for i in EX])

TRIO = ["qwen-flash", "chat-claude-haiku-5-5", "chat-claude-opus-5-5"]
print("## Bảng 9 ô (xác suất IRT gốc)\n")
rows = []
for i in EX:
    it = ITEMS[i]
    for m in TRIO:
        th = THETA[m][it["group"]]
        rows.append([i, SHORT[m], num(th), num(th - it["b"], sign=True), num(it["a"] * (th - it["b"]), sign=True), pct(p(m, i))])
table(["Câu", "Model", "θ nhóm", "θ − b", "z", "P"], rows)

print("## Tính tay một ô\n")
it = ITEMS["suyluan_0936"]
m = "chat-claude-opus-5-5"
th = THETA[m]["Suy luận"]
z = it["a"] * (th - it["b"])
print(f"a={it['a']:.3f} b={it['b']:.3f} θ chung={THETA[m]['chung']:.3f} δ={th - THETA[m]['chung']:+.3f} "
      f"θ={th:.3f} θ−b={th - it['b']:+.3f} z={z:.3f} e^-z={math.exp(-z):.3f} P={sigmoid(z):.3f}\n")

print("## Sigmoid và P theo θ − b với a trung vị\n")
table(["z", *[num(z, 0, sign=True) if z else "0" for z in range(-4, 5)]],
      [["P", *[pct(sigmoid(z), 1) for z in range(-4, 5)]]])
am = statistics.median(as_)
gaps = [-3, -2, -1, -0.5, 0, 0.5, 1, 2, 3]
table(["θ − b", *[num(g, 1, sign=True) if g else "0" for g in gaps]],
      [[f"P (a = {num(am)})", *[pct(sigmoid(am * g)) for g in gaps]]])

print("## Cùng một câu giả định (a = 1,2; b = 2,0), đổi nhóm\n")
A, B = "gemini-3.1-flash-lite", "chat-claude-haiku-5-5"
table(["Nhóm", f"θ {SHORT[A]}", "P", f"θ {SHORT[B]}", "P", "Cao hơn"],
      [[g, num(THETA[A][g]), pct(sigmoid(1.2 * (THETA[A][g] - 2))), num(THETA[B][g]),
        pct(sigmoid(1.2 * (THETA[B][g] - 2))), SHORT[A] if THETA[A][g] > THETA[B][g] else SHORT[B]] for g in GROUPS])

print("## Thông tin Fisher, Opus nhóm Suy luận\n")
th = THETA["chat-claude-opus-5-5"]["Suy luận"]
easy = min(ITEMS.values(), key=lambda v: v["b"])
pe = sigmoid(easy["a"] * (th - easy["b"]))
print(f"θ={th:.2f}; câu dễ a={easy['a']:.2f} b={easy['b']:.2f}: P={pe:.4f} I={easy['a'] ** 2 * pe * (1 - pe):.4f}; "
      f"câu giả định a=1,6 b=θ: I={1.6 ** 2 * 0.25:.2f}\n")

print("## Ví dụ chọn model (12 model, xác suất IRT gốc, giá trung bình mỗi request)\n")
POL = {"tiet_kiem": (0.65, 1.724), "can_bang": (0.815, 0.4029), "dam_bao": (0.922, 0.1260)}
ref = 0.00872574
order = sorted(MODELS, key=lambda m: COST[m])
rows = []
for i in EX:
    P = {m: p(m, i) for m in MODELS}
    for mode, (tau, lam) in POL.items():
        thr = next((m for m in order if P[m] >= tau), max(order, key=lambda m: P[m]))
        lm = max(order, key=lambda m: (P[m] - lam * COST[m] / ref, -order.index(m)))
        rows.append([i, mode, SHORT[thr], pct(P[thr]), SHORT[lm], pct(P[lm])])
table(["Câu", "Chế độ", "Quy tắc ngưỡng chọn", "P", "Quy tắc λ chọn", "P"], rows)
table(["Model", *EX, "Giá TB/request (USD)"],
      [[SHORT[m], *[pct(p(m, i)) for i in EX], f"{COST[m]:.5f}"] for m in order])
