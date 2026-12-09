"""V3 bước 4: đánh giá v1 / v2 / v3 và hai quy tắc chọn model (ngưỡng cũ, P − λ×giá).

Nguồn:
  data/v3/emb_*.npy, feat_*.npz      (scripts/v3/prepare_features.py)
  data/v3/oof.npz                    OOF của v3 (scripts/v3/train_predictor.py)
  artifacts/predictor/{v1_retrain,v2,v3}
  artifacts/cost_latency/price_audit_v3.json   giá đã soát (reports/v3/soat_gia.md)
  data/benchmark/cell_cost_latency.npz         đạt/trượt và chi phí thật từng ô

Đo:
  - OOF v3 (câu train có đủ 12 ô thật, ngoài fold -1): chọn λ cho từng chế độ, so quy tắc.
  - Test 304 (đủ 12 ô thật): v1, v2, v3 trên bản viết lại (có / không metadata) và bản gốc.
  - Khả năng phân nhóm trên 480 câu tự nhiên.
  - Độ lệch b của v3 trên OOF (theo nhóm, theo độ khó) và bản sửa b (hồi quy đơn điệu, cross-fit trên OOF).
Đầu ra: reports/v3/ket_qua_danh_gia.json, reports/v3/ket_qua_danh_gia.md
"""
from __future__ import annotations

import json
import math
import pickle
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np  # noqa: E402
import scipy.special  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402

from irt_router.core.calibration import apply_calibrator  # noqa: E402
from irt_router.features.request import transform_feature_matrix  # noqa: E402

D = ROOT / "data" / "v3"
PRED = ROOT / "artifacts" / "predictor"
REP = ROOT / "reports" / "v3"
GROUPS = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]
MODES = ["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"]
TAU_OLD = [0.50, 0.80, 0.85, 0.95, 0.98]
TAU_NEW = [0.60, 0.70, 0.80, 0.90, 0.98]
FLOOR_MODES = {"dam_bao", "dam_bao_cao"}  # quy tắc λ có sàn chất lượng ở 2 chế độ đảm bảo
HYDRO, CARBON = "chat-gemini-4-hydrogen", "chat-gemini-4-carbon"
Z90 = 2.5631


def lj(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


# ----------------------------------------------------------------- dữ liệu chung
AUD = lj(ROOT / "artifacts" / "cost_latency" / "price_audit_v3.json")
MODELS = list(AUD["order_cheap_real"])
PIN = np.array([AUD["models"][m]["price_in_per_1m"] for m in MODELS]) / 1e6
POUT = np.array([AUD["models"][m]["price_out_per_1m"] for m in MODELS]) / 1e6
FLAT = np.array([AUD["models"][m]["cost_per_request_usd_v3_proposed"] for m in MODELS])
OUT_MEAN = np.array([[max(float(AUD["models"][m]["out_tok_by_group"].get(g, {}).get("mean", 1.0)), 1.0)
                      for g in GROUPS] for m in MODELS])  # token ra trung bình theo (model, nhóm), sàn 1
IC, IH = MODELS.index(CARBON), MODELS.index(HYDRO)

Z = np.load(ROOT / "data" / "benchmark" / "cell_cost_latency.npz", allow_pickle=True)
ZPOS = {str(x): k for k, x in enumerate(Z["item_ids"])}
ZC = np.array([[str(x) for x in Z["models"]].index(m) for m in MODELS])


def cells(ids):
    r = np.array([ZPOS[i] for i in ids])
    return (Z["pass_mat"][r][:, ZC].astype(float), Z["cost_usd_mat"][r][:, ZC].astype(float),
            Z["has_real_cell"][r][:, ZC].astype(bool), Z["req_est_in_tok"][r].astype(float))


def est_cost(pg, in_tok):
    """Giá ước tính theo câu [n, M]: token vào × giá vào + token ra kỳ vọng theo nhóm đoán × giá ra."""
    out_tok = pg @ OUT_MEAN.T
    return in_tok[:, None] * PIN[None, :] + out_tok * POUT[None, :]


# ----------------------------------------------------------------- bộ đoán
class Version:
    def __init__(self, name: str, d: Path, theta_src: dict):
        self.name = name
        self.cfg = lj(d / "config.json")
        self.cols = list(lj(d / "feature_scaler.json")["base_feature_cols"])
        self.cal = lj(d / "calibrator.json")
        with (d / "lgbm_bundle.pkl").open("rb") as fp:
            self.b = pickle.load(fp)
        self.theta = np.array([[theta_src[m][g] for g in GROUPS] for m in MODELS])

    def heads(self, E, feat):
        cols = [str(c) for c in feat["cols"]]
        F = transform_feature_matrix(feat["X"][:, [cols.index(c) for c in self.cols]], self.cols)
        X = np.hstack([self.b["pca"].transform(E), F]).astype(np.float32)
        out = {"pg": self.b["clf_g"].predict_proba(X), "b": self.b["reg_b"].predict(X),
               "la": np.clip(self.b["reg_a"].predict(X), -2.5, 2.5)}
        if "reg_b_q10" in self.b:
            q1, q9 = self.b["reg_b_q10"].predict(X), self.b["reg_b_q90"].predict(X)
            out["sig"] = np.abs(q9 - q1) / Z90
        return out


def p_mat(pg, a, b, theta, sig=None):
    z = a[:, None, None] * (theta[None] - b[:, None, None]) if theta.ndim == 2 else a[:, None, None] * (theta - b[:, None, None])
    if sig is not None:
        z = z / np.sqrt(1.0 + math.pi * (a * sig)[:, None, None] ** 2 / 8.0)
    return np.einsum("ig,img->im", pg, scipy.special.expit(z))


def iso_apply(P, cal):
    return apply_calibrator(P.ravel(), cal).reshape(P.shape)


# ----------------------------------------------------------------- quy tắc chọn
def pick_threshold(P, tau, cost_rank):
    """Rẻ nhất (theo cost_rank [n,M] hoặc [M]) đạt P ≥ τ, không có thì P cao nhất."""
    cr = np.broadcast_to(cost_rank, P.shape)
    ok = P >= tau
    key = np.where(ok, cr, np.inf)
    ch = key.argmin(1)
    return np.where(ok.any(1), ch, P.argmax(1))


def pick_lambda(P, lam, cost, floor=None):
    """max P − λ × giá/giá_Carbon; có sàn: chỉ xét model P ≥ sàn (không có thì P cao nhất)."""
    s = P - lam * cost / FLAT[IC]
    if floor is not None:
        ok = P >= floor
        s = np.where(ok, s, -np.inf)
        return np.where(ok.any(1), s.argmax(1), P.argmax(1))
    return s.argmax(1)


def score(ch, Y, C):
    n = np.arange(len(ch))
    return float(Y[n, ch].mean()), float(C[n, ch].mean())


LAM_GRID = np.concatenate([[0.0], np.logspace(-4, 1.5, 300)])
TAU_GRID = np.linspace(0.05, 0.995, 400)


def frontier(P, Y, C, est, kind):
    pts = []
    if kind == "thr_flat":
        for t in TAU_GRID:
            pts.append(score(pick_threshold(P, t, FLAT), Y, C))
    elif kind == "thr_req":
        for t in TAU_GRID:
            pts.append(score(pick_threshold(P, t, est), Y, C))
    else:
        for lam in LAM_GRID:
            pts.append(score(pick_lambda(P, lam, est), Y, C))
    return pts


def acc_at_cost(pts, c0):
    ok = [a for a, c in pts if c <= c0 * 1.0001]
    return max(ok) if ok else float("nan")


def cost_at_acc(pts, a0):
    ok = [c for a, c in pts if a >= a0 - 1e-12]
    return min(ok) if ok else float("nan")


# ----------------------------------------------------------------- chạy
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    full3 = lj(PRED / "v3" / "irt_params.json")
    V = {
        "v1": Version("v1", PRED / "v1_retrain", lj(PRED / "v1_retrain" / "config.json")["theta"]),
        "v2": Version("v2", PRED / "v2", lj(PRED / "v2" / "config.json")["theta"]),
        "v3": Version("v3", PRED / "v3", full3["theta"]),
    }
    s_scale = float(V["v3"].cfg["sigma_b"]["scale"])
    R: dict = {"models_order": MODELS, "sigma_b_scale": s_scale, "price_source": "artifacts/cost_latency/price_audit_v3.json"}

    # ---------- OOF v3
    o = np.load(D / "oof.npz", allow_pickle=True)
    assert [str(x) for x in o["models"]] == list(full3["models"])
    mcol = np.array([list(full3["models"]).index(m) for m in MODELS])
    oids = [str(x) for x in o["ids"]]
    rows = o["oof_rows"]
    Y, C, real, intok = cells([oids[i] for i in rows])
    full = real.all(1)
    rows, Y, C, intok = rows[full], Y[full], C[full], intok[full]
    pg, b, la = o["pg"][rows], o["b"][rows], o["la"][rows]
    sig = s_scale * np.abs(o["q90"][rows] - o["q10"][rows]) / Z90
    th = o["theta_oof"][rows][:, mcol]
    a = np.exp(la)
    P_raw = p_mat(pg, a, b, th)
    P_sig = p_mat(pg, a, b, th, sig)
    # isotonic cross-fit theo fold (không dùng nhãn của chính fold)
    P_iso = np.empty_like(P_raw)
    fo = o["fold"][rows]
    for k in range(5):
        tr, va = fo != k, fo == k
        iso = IsotonicRegression(y_min=1e-4, y_max=1 - 1e-4, out_of_bounds="clip").fit(P_raw[tr].ravel(), Y[tr].ravel())
        P_iso[va] = iso.predict(P_raw[va].ravel()).reshape(P_raw[va].shape)

    # độ lệch b (5.3)
    bt = o["b_true"][rows]
    gt = np.array([GROUPS.index(full3["items"][oids[i]]["group"]) for i in rows])
    err = b - bt
    q = np.quantile(bt, [0.2, 0.4, 0.6, 0.8])
    qb = np.digitize(bt, q)
    R["b_bias_oof"] = {
        "n": int(len(rows)), "mean": float(err.mean()), "mae": float(np.abs(err).mean()),
        "corr": float(np.corrcoef(b, bt)[0, 1]),
        "by_group": {g: float(err[gt == j].mean()) for j, g in enumerate(GROUPS)},
        "by_true_b_quintile": {f"Q{j + 1}": {"b_true_mean": float(bt[qb == j].mean()), "bias": float(err[qb == j].mean())}
                               for j in range(5)},
        "sigma_b_vs_abs_err_corr": float(np.corrcoef(sig, np.abs(err))[0, 1]),
        "sigma_b_mean": float(sig.mean()),
    }
    # bản sửa b: hồi quy đơn điệu b_đoán → b_thật, cross-fit theo fold
    b_fix = np.empty_like(b)
    for k in range(5):
        tr, va = fo != k, fo == k
        f = IsotonicRegression(out_of_bounds="clip").fit(b[tr], bt[tr])
        b_fix[va] = f.predict(b[va])
    P_sigfix = p_mat(pg, a, b_fix, th, sig)
    bfix_all = IsotonicRegression(out_of_bounds="clip").fit(b, bt)
    R["b_fix_oof"] = {"mae_before": float(np.abs(err).mean()), "mae_after": float(np.abs(b_fix - bt).mean()),
                      "bias_after_by_quintile": {f"Q{j + 1}": float((b_fix - bt)[qb == j].mean()) for j in range(5)}}

    def ll(P):
        p = np.clip(P, 1e-6, 1 - 1e-6)
        return float(-(Y * np.log(p) + (1 - Y) * np.log(1 - p)).mean())

    def ece(P, nb=10):
        p, y = P.ravel(), Y.ravel()
        e = 0.0
        for j in range(nb):
            m = (p >= j / nb) & (p < (j + 1) / nb + (j == nb - 1))
            if m.any():
                e += m.mean() * abs(p[m].mean() - y[m].mean())
        return float(e)

    est = est_cost(pg, intok)
    Ps = {"v3_sigma_b": P_sig, "v3_isotonic": P_iso, "v3_raw": P_raw, "v3_sigma_b_bfix": P_sigfix}
    R["oof"] = {"n_items": int(len(rows)),
                "calibration": {k: {"logloss": ll(P), "ece": ece(P)} for k, P in Ps.items()},
                "baselines": {"hydrogen": score(np.full(len(rows), IH), Y, C), "carbon": score(np.full(len(rows), IC), Y, C),
                              "oracle_cheapest_pass": score(pick_threshold(Y, 0.5, FLAT), Y, C)}}

    # λ cho từng chế độ: chọn trên OOF (v3 σ_b) sao cho chi phí thật ≈ quy tắc ngưỡng mới cùng chế độ
    lam_choice = {}
    for mode, tn in zip(MODES, TAU_NEW):
        _, c_target = score(pick_threshold(P_sig, tn, FLAT), Y, C)
        floor = tn if mode in FLOOR_MODES else None
        best = min(LAM_GRID, key=lambda L: abs(score(pick_lambda(P_sig, L, est, floor), Y, C)[1] - c_target))
        lam_choice[mode] = {"lambda": float(best), "floor": floor, "target_cost": c_target}
    R["lambda_by_mode"] = lam_choice

    def mode_table(P, Y, C, est):
        t = {}
        for mode, to, tn in zip(MODES, TAU_OLD, TAU_NEW):
            L = lam_choice[mode]
            t[mode] = {
                "thr_old": score(pick_threshold(P, to, FLAT), Y, C),
                "thr_new": score(pick_threshold(P, tn, FLAT), Y, C),
                "thr_new_req_price": score(pick_threshold(P, tn, est), Y, C),
                "lambda": score(pick_lambda(P, L["lambda"], est, L["floor"]), Y, C),
            }
        return t

    def curves(P, Y, C, est):
        h_acc, h_cost = score(np.full(len(Y), IH), Y, C)
        out = {}
        for kind in ("thr_flat", "thr_req", "lambda"):
            pts = frontier(P, Y, C, est, kind)
            out[kind] = {"acc_at_hydrogen_cost": acc_at_cost(pts, h_cost), "cost_at_hydrogen_acc": cost_at_acc(pts, h_acc),
                         "acc_at_50pct_carbon_cost": acc_at_cost(pts, 0.5 * C[:, IC].mean())}
        return out

    R["oof"]["modes"] = {k: mode_table(P, Y, C, est) for k, P in Ps.items()}
    R["oof"]["curves"] = {k: curves(P, Y, C, est) for k, P in Ps.items()}

    # ---------- test 304
    def load_set(emb, feat):
        E = np.load(D / f"emb_{emb}.npy")
        eids = lj(D / f"emb_{emb}.ids.json")
        fz = np.load(D / f"feat_{feat}.npz", allow_pickle=True)
        fids = [str(x) for x in fz["ids"]]
        te = [i for i, s in zip(fids, fz["splits"]) if str(s) == "test"]
        ep = {x: k for k, x in enumerate(eids)}
        fp = {x: k for k, x in enumerate(fids)}
        fe = {"cols": fz["cols"], "X": fz["X"][[fp[i] for i in te]]}
        return te, E[[ep[i] for i in te]], fe

    R["test"] = {}
    for tag, emb, feat in (("rw", "rw", "rw"), ("rw_nometa", "rw", "rw_nometa"), ("orig", "orig_test", "orig_test")):
        te, E, fe = load_set(emb, feat)
        Yt, Ct, rt, it = cells(te)
        assert rt.all() and len(te) == 304
        Pt = {}
        for vn, ver in V.items():
            h = ver.heads(E, fe)
            a_ = np.exp(h["la"])
            raw = p_mat(h["pg"], a_, h["b"], ver.theta)
            if vn == "v3":
                Pt["v3_sigma_b"] = p_mat(h["pg"], a_, h["b"], ver.theta, s_scale * h["sig"])
                Pt["v3_isotonic"] = iso_apply(raw, ver.cal)
                Pt["v3_raw"] = raw
                Pt["v3_sigma_b_bfix"] = p_mat(h["pg"], a_, bfix_all.predict(h["b"]), ver.theta, s_scale * h["sig"])
                pg3 = h["pg"]
            else:
                Pt[vn] = iso_apply(raw, ver.cal)
        e_t = est_cost(pg3, it)
        gtrue = np.array([GROUPS.index(str(g)) for g in Z["groups"][[ZPOS[i] for i in te]]])

        def ll_t(P):
            p = np.clip(P, 1e-6, 1 - 1e-6)
            return float(-(Yt * np.log(p) + (1 - Yt) * np.log(1 - p)).mean())

        R["test"][tag] = {
            "baselines": {"hydrogen": score(np.full(304, IH), Yt, Ct), "carbon": score(np.full(304, IC), Yt, Ct),
                          "oracle_cheapest_pass": score(pick_threshold(Yt, 0.5, FLAT), Yt, Ct)},
            "logloss": {k: ll_t(P) for k, P in Pt.items()},
            "modes": {k: mode_table(P, Yt, Ct, e_t) for k, P in Pt.items()},
            "curves": {k: curves(P, Yt, Ct, e_t) for k, P in Pt.items()},
            "group_acc_v3": float((pg3.argmax(1) == gtrue).mean()),
            "price_estimate_mae_rel": {
                "flat": float(np.mean(np.abs(FLAT[None] - Ct) / Ct)),
                "per_request": float(np.mean(np.abs(e_t - Ct) / Ct))},
        }
        print("test", tag, "xong", flush=True)

    # ---------- 480 câu tự nhiên: độ đúng phân nhóm
    if (D / "emb_nat.npy").exists():
        recs = [json.loads(x) for x in (ROOT / "data" / "bo_phu" / "requests_natural_v2.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        lab = {r["id"]: GROUPS.index(r["provenance"]["irt_operation"]) for r in recs}
        E = np.load(D / "emb_nat.npy")
        fz = np.load(D / "feat_nat.npz", allow_pickle=True)
        y = np.array([lab[str(i)] for i in fz["ids"]])
        R["natural_480_group_acc"] = {}
        for vn, ver in V.items():
            for tag, fe in (("meta", fz), ):
                pgn = ver.heads(E, {"cols": fe["cols"], "X": fe["X"]})["pg"]
                R["natural_480_group_acc"][vn] = {"acc": float((pgn.argmax(1) == y).mean()),
                                                  "by_group": {g: float((pgn.argmax(1)[y == j] == j).mean()) for j, g in enumerate(GROUPS)}}

    (REP / "ket_qua_danh_gia.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    print("đã ghi", REP / "ket_qua_danh_gia.json")


if __name__ == "__main__":
    main()
