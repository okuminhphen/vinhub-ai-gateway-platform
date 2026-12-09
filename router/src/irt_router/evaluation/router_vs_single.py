"""Bảng so sánh router với việc dùng một model duy nhất, trên ô THẬT (không điền).

Router với τ: chọn model rẻ nhất có P ≥ τ; không model nào đạt thì chọn P lớn nhất.
Oracle: model rẻ nhất làm đúng thật (câu không model nào đúng: tính sai, tiền của model rẻ nhất).
Dữ liệu test: data/benchmark/cell_cost_latency.npz (đúng/sai, tiền, token của 3.865 câu × 12 model)
P: mặc định tính lại bằng bộ đoán đang dùng; --saved dùng data/benchmark/test_P_12.npz (P của v1 trên 305 câu, lưu khi thi).
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from .. import paths

TAUS = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98, 0.99]
REF = "chat-gemini-4-carbon"
SHORT_NAMES = {"chat-claude-haiku-5-5": "Haiku", "qwen-flash": "Qwen", "gemini-3.1-flash-lite": "Flash-Lite",
               "gpt-5.6-luna": "Luna", "deepseek-v4-flash": "DeepSeek", "chat-gemini-4-hydrogen": "Hydrogen",
               "chat-gpt-6.2-sol": "Sol", "chat-claude-sonnet-5-5": "Sonnet", "chat-gemini-4-neon": "Neon",
               "chat-claude-opus-5-5": "Opus", "chat-gemini-4-carbon": "Carbon", "chat-gpt-6.2-astra": "Astra"}


def short(m: str) -> str:
    return SHORT_NAMES.get(m, m)


def compute_test_P(test_ids: list[str], order: list[str], predictor_dir: Path | None = None,
                   registry_path: Path | None = None, text: str = "rewritten") -> np.ndarray:
    """Chạy bộ đoán ĐANG DÙNG (gói predictor_dir + sổ registry_path) trên câu test, trả P [n, len(order)]."""
    from ..predictor.runtime import PredictorRuntime

    rt = PredictorRuntime(predictor_dir=predictor_dir, registry_path=registry_path)
    src = paths.BENCHMARK / ("requests_rewritten.jsonl" if text == "rewritten" else "requests.jsonl")
    recs = {}
    for line in src.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            recs[r["id"]] = r
    P = np.empty((len(test_ids), len(order)))
    for i, it in enumerate(test_ids):
        out = rt.predict(recs[it])["P"]
        P[i] = [out[m] for m in order]
    return P


def load_test_matrix(order: list[str] | None = None, saved: bool = False, predictor_dir: Path | None = None,
                     registry_path: Path | None = None, text: str = "rewritten") -> dict[str, Any]:
    """P, Y (đúng/sai), C (USD), L (trễ ước tính) của các câu test theo thứ tự `order` (mặc định rẻ → đắt).

    Mặc định P được TÍNH LẠI bằng bộ đoán đang dùng (gói + sổ model) trên các câu split=test hiện tại.
    saved=True: dùng P đã lưu trong data/benchmark/test_P_12.npz (bộ đoán v1, 305 câu, cách cũ).
    """
    ct = json.loads(paths.COST_LATENCY_TABLE.read_text(encoding="utf-8"))
    order = order or list(ct["order_cheap_to_expensive_12"])
    z = np.load(paths.BENCHMARK / "cell_cost_latency.npz", allow_pickle=True)
    all_ids = [str(x) for x in z["item_ids"]]
    if saved:
        sv = np.load(paths.BENCHMARK / "test_P_12.npz")
        test_ids = [str(x) for x in sv["item_ids"]]
        p_models = [str(x) for x in sv["models"]]
        P = sv["P"][:, [p_models.index(m) for m in order]].astype(np.float64)
    else:
        test_ids = [it for it, sp in zip(all_ids, z["splits"]) if str(sp) == "test"]
        P = compute_test_P(test_ids, order, predictor_dir, registry_path, text)
    pos = {it: i for i, it in enumerate(all_ids)}
    rows = np.array([pos[i] for i in test_ids])
    cm = [str(x) for x in z["models"]]
    cols = [cm.index(m) for m in order]
    real = z["has_real_cell"][rows][:, cols].astype(bool)
    assert real.all(), "test thiếu ô thật"
    return {
        "ids": test_ids, "order": order, "P": P,
        "Y": z["pass_mat"][rows][:, cols].astype(bool),
        "C": z["cost_usd_mat"][rows][:, cols].astype(np.float64),
        "L": z["latency_s_mat"][rows][:, cols].astype(np.float64),
        "groups": [str(x) for x in z["groups"][rows]],
    }


def simulate_router(P: np.ndarray, tau: float) -> np.ndarray:
    """Chỉ số model được chọn cho từng câu (cột theo thứ tự rẻ → đắt)."""
    ge = P >= tau
    return np.where(ge.any(1), ge.argmax(1), P.argmax(1))


def router_vs_single_table(P: np.ndarray, Y: np.ndarray, C: np.ndarray, order: list[str], title: str,
                           note: str, taus: list[float] = TAUS, L: np.ndarray | None = None) -> str:
    n = len(P)
    ref = order.index(REF) if REF in order else int(np.argmax(C.sum(0)))
    ref_cost = C[:, ref].sum()
    rows = []
    has_l = L is not None

    def row(name: str, ok: float, cost: float, lat: float | None = None, use: str = "") -> None:
        lat_s = f" {lat:.2f} |" if (has_l and lat is not None) else (" |" if has_l else "")
        rows.append(f"| {name} | {int(ok)} | {100 * ok / n:.1f}% | {cost:.4f} | {100 * cost / ref_cost:.1f}% |{lat_s} {use} |")

    for j, m in enumerate(order):
        row(short(m), Y[:, j].sum(), C[:, j].sum(), float(np.nanmean(L[:, j])) if has_l else None)
    idx = np.arange(n)
    for t in taus:
        ch = simulate_router(P, t)
        cnt = Counter(ch.tolist())
        use = ", ".join(f"{short(order[j])} {100 * c / n:.0f}%" for j, c in cnt.most_common(3))
        row(f"**Router τ={t:.2f}**", Y[idx, ch].sum(), C[idx, ch].sum(),
            float(np.nanmean(L[idx, ch])) if has_l else None, use)
    ok_any = Y.any(1)
    och = np.where(ok_any, Y.argmax(1), 0)
    row("Oracle", ok_any.sum(), C[idx, och].sum(), float(np.nanmean(L[idx, och])) if has_l else None)
    hdr = "| Cách | Đúng | % đúng | Tiền (USD) | % tiền so với Carbon |" + (" Trễ ước tính TB (s) |" if has_l else "") + " Model dùng nhiều nhất |"
    sep = "|---|---|---|---|---|" + ("---|" if has_l else "") + "---|"
    return "\n".join([f"## {title}", "", note, "", hdr, sep] + rows) + "\n"


def write_test_report(out_md: Path | None = None, saved: bool = False, predictor_dir: Path | None = None,
                      registry_path: Path | None = None, text: str = "rewritten") -> Path:
    d = load_test_matrix(saved=saved, predictor_dir=predictor_dir, registry_path=registry_path, text=text)
    n = len(d["ids"])
    yv = d["Y"].astype(np.float64).ravel()
    q = np.clip(d["P"].ravel(), 1e-6, 1 - 1e-6)
    ll = float(-np.mean(yv * np.log(q) + (1 - yv) * np.log(1 - q)))
    src = "P đã lưu (test_P_12.npz, bộ đoán v1)" if saved else f"P tính lại bằng bộ đoán {predictor_dir or paths.PREDICTOR_DIR} trên bản {text}"
    note = (f"Test {n} câu, cả 12 model đều trả lời thật ({n * 12} ô). {src}; bộ đoán chưa thấy câu test. "
            f"Log-loss của bộ đoán trên các ô test: {ll:.4f}. Tiền = chi phí thật của các ô đã chọn. "
            f"Trễ = ước tính từ số công bố (Artificial Analysis), không phải đo trực tiếp.")
    md = router_vs_single_table(d["P"], d["Y"], d["C"], d["order"], "Test: router so với dùng một model", note, L=d["L"])
    out = Path(out_md or (paths.ROOT / "reports" / f"bang_test_{n}.md"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    return out
