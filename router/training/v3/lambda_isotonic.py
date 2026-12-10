"""V3 chốt isotonic: chọn lại λ từng chế độ trên OOF với P hiệu chỉnh isotonic (cross-fit theo fold),
cùng cách đã làm cho σ_b: λ sao cho chi phí thật ≈ quy tắc ngưỡng mới của cùng chế độ.

Đầu ra: reports/v3/lambda_isotonic.json (λ, bảng OOF, bảng test 304 bản viết lại với λ cũ và λ mới).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import numpy as np  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402

import evaluate as ev  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    full3 = ev.lj(ev.PRED / "v3" / "irt_params.json")
    o = np.load(ev.D / "oof.npz", allow_pickle=True)
    mcol = np.array([list(full3["models"]).index(m) for m in ev.MODELS])
    oids = [str(x) for x in o["ids"]]
    rows = o["oof_rows"]
    Y, C, real, intok = ev.cells([oids[i] for i in rows])
    full = real.all(1)
    rows, Y, C, intok = rows[full], Y[full], C[full], intok[full]
    pg, b, la = o["pg"][rows], o["b"][rows], o["la"][rows]
    th = o["theta_oof"][rows][:, mcol]
    P_raw = ev.p_mat(pg, np.exp(la), b, th)
    P_iso = np.empty_like(P_raw)
    fo = o["fold"][rows]
    for k in range(5):
        tr, va = fo != k, fo == k
        iso = IsotonicRegression(y_min=1e-4, y_max=1 - 1e-4, out_of_bounds="clip").fit(P_raw[tr].ravel(), Y[tr].ravel())
        P_iso[va] = iso.predict(P_raw[va].ravel()).reshape(P_raw[va].shape)
    est = ev.est_cost(pg, intok)

    old = ev.lj(ev.REP / "ket_qua_danh_gia.json")["lambda_by_mode"]
    lam = {}
    for mode, tn in zip(ev.MODES, ev.TAU_NEW):
        _, c_target = ev.score(ev.pick_threshold(P_iso, tn, ev.FLAT), Y, C)
        floor = tn if mode in ev.FLOOR_MODES else None
        best = min(ev.LAM_GRID, key=lambda L: abs(ev.score(ev.pick_lambda(P_iso, L, est, floor), Y, C)[1] - c_target))
        lam[mode] = {"lambda": float(best), "floor": floor, "target_cost": c_target}

    def table(P, Y, C, est):
        t = {}
        for mode, tn in zip(ev.MODES, ev.TAU_NEW):
            t[mode] = {"thr_new": ev.score(ev.pick_threshold(P, tn, ev.FLAT), Y, C),
                       "lambda_old": ev.score(ev.pick_lambda(P, old[mode]["lambda"], est, old[mode]["floor"]), Y, C),
                       "lambda_new": ev.score(ev.pick_lambda(P, lam[mode]["lambda"], est, lam[mode]["floor"]), Y, C)}
        return t

    R = {"lambda_isotonic": lam, "lambda_sigma_b": old, "oof": table(P_iso, Y, C, est)}

    # test 304 bản viết lại, P = isotonic(calibrator.json của gói v3)
    ver = ev.Version("v3", ev.PRED / "v3", full3["theta"])
    E = np.load(ev.D / "emb_rw.npy")
    eids = ev.lj(ev.D / "emb_rw.ids.json")
    fz = np.load(ev.D / "feat_rw.npz", allow_pickle=True)
    fids = [str(x) for x in fz["ids"]]
    te = [i for i, s in zip(fids, fz["splits"]) if str(s) == "test"]
    ep, fp = {x: k for k, x in enumerate(eids)}, {x: k for k, x in enumerate(fids)}
    h = ver.heads(E[[ep[i] for i in te]], {"cols": fz["cols"], "X": fz["X"][[fp[i] for i in te]]})
    Pt = ev.iso_apply(ev.p_mat(h["pg"], np.exp(h["la"]), h["b"], ver.theta), ver.cal)
    Yt, Ct, rt, it = ev.cells(te)
    assert rt.all() and len(te) == 304
    et = ev.est_cost(h["pg"], it)
    R["test_rw"] = table(Pt, Yt, Ct, et)
    h_acc, h_cost = ev.score(np.full(304, ev.IH), Yt, Ct)
    pts = []
    for L in ev.LAM_GRID:
        pts.append(ev.score(ev.pick_lambda(Pt, L, et), Yt, Ct))
    R["test_rw_cost_at_hydrogen_acc_lambda"] = ev.cost_at_acc(pts, h_acc)
    R["test_P"] = {"ids": te, "P": Pt.round(6).tolist()}
    (ev.REP / "lambda_isotonic.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
    cref = Ct[:, ev.IC].mean()
    for mode in ev.MODES:
        print(mode, "λ σ_b", old[mode]["lambda"], "→ λ iso", round(lam[mode]["lambda"], 4))
        for k in ("thr_new", "lambda_old", "lambda_new"):
            a, c = R["test_rw"][mode][k]
            ao, co = R["oof"][mode][k]
            print(f"   {k:11s} test {a * 100:5.1f} / {c / cref * 100:5.1f}   oof {ao * 100:5.1f}")
    print("test: % tiền để đúng bằng Hydrogen (λ):", R["test_rw_cost_at_hydrogen_acc_lambda"] / cref * 100)


if __name__ == "__main__":
    main()
