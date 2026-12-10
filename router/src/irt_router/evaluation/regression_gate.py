"""Regression gate cho model mới: thêm model vào router có làm kém đi trên tập test giữ riêng không?

Hai mức:
  offline  : chỉ dùng θ ước lượng. Kiểm SD từng nhóm, số câu mỗi nhóm, và mô phỏng router trên 304 câu test
             với P(model mới) tính từ θ (chưa biết đúng/sai thật của model mới → chỉ báo tỉ lệ router sẽ chọn nó).
  test     : model mới ĐÃ trả lời và được chấm trên 304 câu test (data/work/<tên>/graded_test.jsonl, tốn tiền).
             So router có / không có model mới ở 5 chế độ: đạt khi % đúng không giảm quá `max_acc_drop` điểm
             và tiền không tăng ở mọi chế độ. Đây là gate thật; offline chỉ là kiểm sơ bộ.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import scipy.special

from .. import paths
from ..core.calibration import apply_calibrator
from .router_vs_single import load_test_matrix, simulate_router

MODE_TAUS = {"sieu_tiet_kiem": 0.05, "tiet_kiem": 0.65, "can_bang": 0.815, "dam_bao": 0.922, "dam_bao_cao": 0.975}


def _p_new_from_theta(theta: dict[str, float], test_ids: list[str]) -> np.ndarray:
    """P đã hiệu chỉnh của model mới trên các câu test, từ (p_group, a, b) đã lưu khi thi (test_item_params.npz).
    File này do scripts/export_test_item_params.py tạo; thiếu thì ném lỗi rõ."""
    p = paths.BENCHMARK / "test_item_params.npz"
    if not p.exists():
        raise FileNotFoundError(f"thiếu {p}: chạy `python scripts/export_test_item_params.py`")
    z = np.load(p, allow_pickle=True)
    ids = [str(x) for x in z["item_ids"]]
    groups = [str(x) for x in z["groups"]]
    pos = {it: k for k, it in enumerate(ids)}
    rows = np.array([pos[i] for i in test_ids])
    pg, a, b = z["p_group"][rows], z["a"][rows], z["b"][rows]
    th = np.array([float(theta[g]) for g in groups])
    p_raw = (scipy.special.expit(a[:, None] * (th[None, :] - b[:, None])) * pg).sum(1)
    cal = json.loads((paths.PREDICTOR_DIR / "calibrator.json").read_text(encoding="utf-8"))
    return apply_calibrator(p_raw, cal)


def _insert(order: list[str], cost_rank: float, name: str, costs: dict[str, float]) -> list[str]:
    out = list(order)
    for k, m in enumerate(out):
        if cost_rank < costs[m]:
            out.insert(k, name)
            return out
    out.append(name)
    return out


def gate(name: str, mode: str = "offline", max_acc_drop_pct: float = 0.5, sd_max: float = 0.35,
         min_items_per_group: int = 15) -> dict[str, Any]:
    wd = paths.WORK / name
    ft = json.loads((wd / "fit.json").read_text(encoding="utf-8"))
    pl = json.loads((wd / "plan.json").read_text(encoding="utf-8"))
    reg = json.loads(paths.REGISTRY_PATH.read_text(encoding="utf-8"))
    costs = {m["name"]: float(m["cost_per_request_usd"]) for m in reg["models"]}
    from ..pipelines.add_model import cost_per_request  # noqa: PLC0415

    new_cost = cost_per_request(pl["price_in_per_1m"], pl["price_out_per_1m"], wd / "responses.jsonl")["cost_per_request_usd"]

    checks: dict[str, Any] = {}
    checks["sd_ok"] = {g: (v["sd"] <= sd_max) for g, v in ft["per_group"].items()}
    checks["n_ok"] = {g: (v["n"] >= min_items_per_group) for g, v in ft["per_group"].items()}
    offline_pass = all(checks["sd_ok"].values()) and all(checks["n_ok"].values())

    d = load_test_matrix()  # P của bộ đoán đang dùng; khớp với test_item_params.npz (cùng bộ đoán, 304 câu test)
    order_new = _insert(d["order"], new_cost, name, costs)
    pos_new = order_new.index(name)
    P_new_col = _p_new_from_theta(ft["theta"], d["ids"])
    P_aug = np.insert(d["P"], pos_new, P_new_col, axis=1)
    n = len(d["ids"])
    idx = np.arange(n)
    per_mode: dict[str, Any] = {}
    all_pass = offline_pass
    graded_test = wd / "graded_test.jsonl"
    y_new = c_new = None
    if mode == "test":
        if not graded_test.exists():
            raise FileNotFoundError(f"gate test cần {graded_test} (model mới trả lời + chấm trên 304 câu test)")
        g = {json.loads(l)["item_id"]: json.loads(l) for l in graded_test.open(encoding="utf-8") if l.strip()}
        resp = {}
        rp = wd / "responses_test.jsonl"
        if rp.exists():
            for l in rp.open(encoding="utf-8"):
                if l.strip():
                    r = json.loads(l)
                    resp[r["item_id"]] = r
        y_new = np.array([bool(g[i]["passed"]) if (i in g and g[i]["passed"] is not None) else False for i in d["ids"]])
        c_new = np.array([((resp[i].get("prompt_tokens") or 0) * pl["price_in_per_1m"]
                           + ((resp[i].get("completion_tokens") or 0) + (resp[i].get("reasoning_tokens") or 0)) * pl["price_out_per_1m"]) / 1e6
                          if i in resp else new_cost for i in d["ids"]])
        Y_aug = np.insert(d["Y"], pos_new, y_new, axis=1)
        C_aug = np.insert(d["C"], pos_new, c_new, axis=1)
    for mname, t in MODE_TAUS.items():
        ch0 = simulate_router(d["P"], t)
        ch1 = simulate_router(P_aug, t)
        base = {"acc": float(d["Y"][idx, ch0].mean()), "cost": float(d["C"][idx, ch0].sum())}
        share_new = float((ch1 == pos_new).mean())
        row: dict[str, Any] = {"tau": t, "baseline": base, "new_model_share": share_new}
        if mode == "test":
            new = {"acc": float(Y_aug[idx, ch1].mean()), "cost": float(C_aug[idx, ch1].sum())}
            ok = (new["acc"] >= base["acc"] - max_acc_drop_pct / 100.0) and (new["cost"] <= base["cost"] * 1.0001)
            row.update({"with_new_model": new, "pass": ok})
            all_pass = all_pass and ok
        per_mode[mname] = row
    out = {
        "model": name, "mode": mode, "checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "cost_per_request_usd": new_cost, "position_cheap_to_expensive": pos_new, "order_with_new": order_new,
        "checks": checks, "offline_pass": offline_pass,
        "per_mode": per_mode,
        "new_model_test_accuracy": (float(y_new.mean()) if y_new is not None else None),
        "new_model_test_cost_usd": (float(c_new.sum()) if c_new is not None else None),
        "passed": bool(all_pass) if mode == "test" else None,
        "verdict": ("ĐẠT" if all_pass else "KHÔNG ĐẠT") if mode == "test" else
                   (f"sơ bộ {'ổn' if offline_pass else 'chưa ổn'}: chưa có đúng/sai thật trên test, cần `gate --mode test`"),
        "rule": f"% đúng không giảm quá {max_acc_drop_pct} điểm và tiền không tăng ở cả 5 chế độ; SD θ mỗi nhóm <= {sd_max}; "
                f">= {min_items_per_group} câu mỗi nhóm",
    }
    (wd / "gate.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
