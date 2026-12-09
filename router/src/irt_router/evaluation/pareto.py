"""Đường Pareto chi phí × chất lượng (× độ trễ) trên 305 câu test: 12 model đơn và router ở các mức τ.

Một điểm là Pareto nếu không điểm nào khác vừa rẻ hơn (hoặc bằng) vừa đúng nhiều hơn (hoặc bằng) mà khác nó.
Vẽ 2 hình: (1) tiền × % đúng, (2) trễ ước tính × % đúng. Cần matplotlib (extras `dev`).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from .. import paths
from .router_vs_single import TAUS, load_test_matrix, short, simulate_router


def pareto_points(d: dict[str, Any] | None = None, taus: list[float] | None = None) -> dict[str, Any]:
    d = d or load_test_matrix()
    taus = taus or np.round(np.arange(0.30, 0.996, 0.01), 2).tolist()
    n = len(d["ids"])
    idx = np.arange(n)
    pts = []
    for j, m in enumerate(d["order"]):
        pts.append({"kind": "single", "name": short(m), "model": m, "acc": float(d["Y"][:, j].mean()),
                    "cost_usd": float(d["C"][:, j].sum()), "latency_s": float(np.nanmean(d["L"][:, j]))})
    for t in taus:
        ch = simulate_router(d["P"], t)
        pts.append({"kind": "router", "name": f"τ={t:.2f}", "tau": float(t), "acc": float(d["Y"][idx, ch].mean()),
                    "cost_usd": float(d["C"][idx, ch].sum()), "latency_s": float(np.nanmean(d["L"][idx, ch]))})
    ok_any = d["Y"].any(1)
    och = np.where(ok_any, d["Y"].argmax(1), 0)
    pts.append({"kind": "oracle", "name": "Oracle", "acc": float(ok_any.mean()),
                "cost_usd": float(d["C"][idx, och].sum()), "latency_s": float(np.nanmean(d["L"][idx, och]))})
    for key in ("cost_usd", "latency_s"):
        for p in pts:
            if p["kind"] == "oracle":
                p[f"pareto_{key}"] = False
                continue
            p[f"pareto_{key}"] = not any(
                (q["kind"] != "oracle") and (q[key] <= p[key]) and (q["acc"] >= p["acc"]) and
                (q[key] < p[key] or q["acc"] > p["acc"]) for q in pts)
    return {"n_test": n, "ref_cost_usd": float(d["C"][:, d["order"].index("chat-gemini-4-carbon")].sum()), "points": pts}


MODE_OF_TAU = {0.50: "siêu tiết kiệm", 0.80: "tiết kiệm", 0.85: "cân bằng", 0.95: "đảm bảo", 0.98: "đảm bảo cao"}
# Lệch nhãn (điểm ảnh) cho từng model đơn, tránh chồng nhau. (dx, dy, ha)
_OFF_COST = {"Haiku": (-8, -14, "right"), "Qwen": (8, -4, "left"), "Flash-Lite": (8, -4, "left"), "Luna": (-8, -12, "right"),
             "DeepSeek": (8, -12, "left"), "Hydrogen": (-8, 8, "right"), "Sol": (8, -12, "left"), "Sonnet": (8, -4, "left"),
             "Neon": (-8, 8, "right"), "Opus": (0, -14, "center"), "Carbon": (6, 6, "left"), "Astra": (8, -4, "left")}
_OFF_LAT = {"Haiku": (-8, -12, "right"), "Qwen": (8, -4, "left"), "Flash-Lite": (8, -4, "left"), "Luna": (8, -12, "left"),
            "DeepSeek": (8, -4, "left"), "Hydrogen": (-8, -12, "right"), "Sol": (-8, 6, "right"), "Sonnet": (8, -4, "left"),
            "Neon": (8, -4, "left"), "Opus": (8, 6, "left"), "Carbon": (8, -4, "left"), "Astra": (8, 6, "left")}
_OFF_TAU_COST = {0.50: (8, -14), 0.80: (10, -12), 0.85: (10, -12), 0.95: (-10, 8), 0.98: (10, -12)}
_OFF_TAU_LAT = {0.50: (10, -4), 0.80: (10, -12), 0.85: (10, -12), 0.95: (-10, 8), 0.98: (10, -12)}

C_ROUTER, C_SINGLE, C_FRONT, C_ORACLE, C_TEXT, C_GRID = "#2563a8", "#9aa3ad", "#1f2933", "#b7791f", "#1f2933", "#e3e7eb"


def _style(ax):
    ax.set_facecolor("white")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#c5ccd3")
    ax.grid(True, color=C_GRID, lw=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors="#4b5563", labelsize=9)


def plot_pareto(out_dir: Path | None = None) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

    out_dir = Path(out_dir or (paths.ROOT / "docs" / "figures"))
    out_dir.mkdir(parents=True, exist_ok=True)
    res = pareto_points()
    pts = res["points"]
    ref = res["ref_cost_usd"]
    singles = [p for p in pts if p["kind"] == "single"]
    routers = sorted([p for p in pts if p["kind"] == "router"], key=lambda p: p["tau"])
    orc = next(p for p in pts if p["kind"] == "oracle")
    by = {p["name"]: p for p in singles}
    files = []
    plt.rcParams["font.family"] = ["DejaVu Sans"]
    for key, fname in (("cost_usd", "pareto_tien_dung.png"), ("latency_s", "pareto_tre_dung.png")):
        xf = (lambda p: 100.0 * p[key] / ref) if key == "cost_usd" else (lambda p: p[key])
        fig, ax = plt.subplots(figsize=(10, 6.2), dpi=170)
        _style(ax)
        # router: đường quét τ + 5 chế độ
        ax.plot([xf(p) for p in routers], [100 * p["acc"] for p in routers], "-", color=C_ROUTER, lw=2.2, zorder=3,
                solid_capstyle="round", label="Router, quét τ từ 0,30 đến 0,99")
        for p in routers:
            t = round(p["tau"], 2)
            if t in MODE_OF_TAU:
                ax.scatter(xf(p), 100 * p["acc"], s=70, color=C_ROUTER, edgecolor="white", lw=1.5, zorder=5)
                dx, dy = (_OFF_TAU_COST if key == "cost_usd" else _OFF_TAU_LAT)[t]
                ax.annotate(f"τ = {t:.2f}".replace(".", ",") + f"\n{MODE_OF_TAU[t]}", (xf(p), 100 * p["acc"]),
                            textcoords="offset points", xytext=(dx, dy), fontsize=8, color=C_ROUTER,
                            ha="left" if dx > 0 else "right", va="top" if dy < 0 else "bottom", linespacing=1.1)
        # model đơn
        offs = _OFF_COST if key == "cost_usd" else _OFF_LAT
        for p in singles:
            front = p[f"pareto_{key}"]
            ax.scatter(xf(p), 100 * p["acc"], s=62, marker="D", color="white" if front else C_SINGLE,
                       edgecolor=C_FRONT if front else C_SINGLE, lw=1.6 if front else 0.8, zorder=4)
            dx, dy, ha = offs.get(p["name"], (8, -4, "left"))
            ax.annotate(p["name"], (xf(p), 100 * p["acc"]), textcoords="offset points", xytext=(dx, dy), fontsize=8.5,
                        color=C_TEXT, ha=ha, va="top" if dy < 0 else "bottom",
                        fontweight="bold" if front else "normal")
        # oracle
        ax.scatter(xf(orc), 100 * orc["acc"], marker="*", s=200, color=C_ORACLE, edgecolor="white", lw=0.8, zorder=5)
        o_right = key == "cost_usd"
        ax.annotate("Oracle: biết trước model rẻ nhất làm đúng\n(trần lý thuyết)" if o_right else "Oracle",
                    (xf(orc), 100 * orc["acc"]), textcoords="offset points", xytext=(10 if o_right else -9, -2),
                    fontsize=8, color="#7a5a1a", va="center", ha="left" if o_right else "right")
        # chú thích câu chuyện chính (chỉ hình tiền)
        if key == "cost_usd":
            r95 = next(p for p in routers if round(p["tau"], 2) == 0.95)
            neon = by["Neon"]
            y = 100 * r95["acc"]
            ax.annotate("", xy=(xf(r95), y), xytext=(xf(neon), y),
                        arrowprops=dict(arrowstyle="->", color="#6b7280", lw=1.1, shrinkA=6, shrinkB=6, linestyle=(0, (4, 3))))
            xm = (xf(r95) * xf(neon)) ** 0.5
            msg = f"Cùng {y:.1f} % đúng: Neon tốn {xf(neon):.0f} % tiền,\nrouter τ = 0,95 tốn {xf(r95):.0f} %"
            ax.annotate(msg.replace(".", ","),
                        xy=(xm, y - 0.15), xytext=(xm, 87.5), textcoords="data", fontsize=9, color="#374151", ha="center",
                        va="top", bbox=dict(boxstyle="round,pad=0.4", fc="#f8fafc", ec="#d1d5db", lw=0.8),
                        arrowprops=dict(arrowstyle="-", color="#9ca3af", lw=0.9, shrinkB=4))
            ax.set_xscale("log")
            ticks = [1, 2, 5, 10, 20, 50, 100]
            ax.xaxis.set_major_locator(FixedLocator(ticks))
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g} %"))
            ax.xaxis.set_minor_formatter(NullFormatter())
            ax.set_xlim(1.2, 140)
            ax.set_xlabel("Tiền cho 305 câu, % so với chỉ dùng Carbon (thang log)", fontsize=10, color=C_TEXT)
            ax.set_title("Chi phí và độ chính xác trên 305 câu test: router so với từng model đơn", fontsize=12,
                         color=C_TEXT, loc="left", pad=12)
        else:
            ax.set_xlabel("Độ trễ ước tính trung bình mỗi câu (giây)", fontsize=10, color=C_TEXT)
            ax.set_title("Độ trễ và độ chính xác trên 305 câu test (độ trễ là ước tính, không phải đo)", fontsize=12,
                         color=C_TEXT, loc="left", pad=12)
        ax.set_ylabel("% câu đúng", fontsize=10, color=C_TEXT)
        ax.set_ylim(74, 100.8)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g} %"))
        # chú giải
        ax.scatter([], [], marker="D", s=62, color="white", edgecolor=C_FRONT, lw=1.6, label="Model đơn trên biên Pareto")
        ax.scatter([], [], marker="D", s=62, color=C_SINGLE, label="Model đơn bị trội: có mức router vừa %s hơn vừa đúng hơn" % ("rẻ" if key == "cost_usd" else "nhanh"))
        ax.scatter([], [], marker="*", s=160, color=C_ORACLE, label="Oracle")
        leg = ax.legend(loc="lower right", fontsize=8.5, frameon=True, framealpha=0.95, edgecolor="#e3e7eb")
        for t in leg.get_texts():
            t.set_color(C_TEXT)
        fig.tight_layout()
        f = out_dir / fname
        fig.savefig(f, facecolor="white")
        plt.close(fig)
        files.append(f)
    (out_dir / "pareto_points.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    files.append(out_dir / "pareto_points.json")
    return files
