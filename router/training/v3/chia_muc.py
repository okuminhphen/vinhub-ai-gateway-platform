"""Chia lại 5 chế độ trên OOF (không train lại).

- sieu_tiet_kiem: tốn bằng model đơn rẻ nhất (Haiku) trên OOF.
- dam_bao_cao: đúng nhiều nhất trên OOF (từ ngang model đơn đúng nhất trở lên), hòa thì rẻ hơn.
- 3 mức giữa: tiền chia đều theo thang log giữa hai đầu.
- τ của quy tắc ngưỡng: tốn bằng λ của cùng chế độ trên OOF.
Đầu ra: reports/v3/chia_muc.json, in bảng OOF và test 304 câu.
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

LAM = np.concatenate([[0.0], np.logspace(-4, 3, 500)])
FLOORS = [None, 0.85, 0.90, 0.92, 0.94, 0.95, 0.96, 0.97, 0.975, 0.98, 0.985, 0.99, 0.995]


def oof_data():
    full3 = ev.lj(ev.PRED / "v3" / "irt_params.json")
    o = np.load(ev.D / "oof.npz", allow_pickle=True)
    mcol = np.array([list(full3["models"]).index(m) for m in ev.MODELS])
    oids = [str(x) for x in o["ids"]]
    rows = o["oof_rows"]
    Y, C, real, intok = ev.cells([oids[i] for i in rows])
    f = real.all(1)
    rows, Y, C, intok = rows[f], Y[f], C[f], intok[f]
    pg = o["pg"][rows]
    Pr = ev.p_mat(pg, np.exp(o["la"][rows]), o["b"][rows], o["theta_oof"][rows][:, mcol])
    P = np.empty_like(Pr)
    fo = o["fold"][rows]
    for k in range(5):
        tr, va = fo != k, fo == k
        iso = IsotonicRegression(y_min=1e-4, y_max=1 - 1e-4, out_of_bounds="clip").fit(Pr[tr].ravel(), Y[tr].ravel())
        P[va] = iso.predict(Pr[va].ravel()).reshape(Pr[va].shape)
    return P, Y, C, ev.est_cost(pg, intok), full3


def test_data(full3):
    ver = ev.Version("v3", ev.PRED / "v3", full3["theta"])
    E = np.load(ev.D / "emb_rw.npy")
    eids = ev.lj(ev.D / "emb_rw.ids.json")
    fz = np.load(ev.D / "feat_rw.npz", allow_pickle=True)
    fids = [str(x) for x in fz["ids"]]
    te = [i for i, s in zip(fids, fz["splits"]) if str(s) == "test"]
    ep, fp = {x: k for k, x in enumerate(eids)}, {x: k for k, x in enumerate(fids)}
    h = ver.heads(E[[ep[i] for i in te]], {"cols": fz["cols"], "X": fz["X"][[fp[i] for i in te]]})
    P = ev.iso_apply(ev.p_mat(h["pg"], np.exp(h["la"]), h["b"], ver.theta), ver.cal)
    Y, C, _, it = ev.cells(te)
    return P, Y, C, ev.est_cost(h["pg"], it)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    P, Y, C, est, full3 = oof_data()
    n = len(Y)
    single = {m: ev.score(np.full(n, j), Y, C) for j, m in enumerate(ev.MODELS)}
    c_low = min(c for _, c in single.values())
    a_top = max(a for a, _ in single.values())

    pts = {(L, fl): ev.score(ev.pick_lambda(P, L, est, fl), Y, C) for fl in FLOORS for L in LAM}
    # mức thấp: không sàn, tốn ≤ Haiku, đúng cao nhất
    low = max(((k, v) for k, v in pts.items() if k[1] is None and v[1] <= c_low), key=lambda kv: kv[1][0])
    # mức cao: điểm đúng nhiều nhất trên OOF (ngang hoặc hơn model đơn đúng nhất), hòa thì lấy điểm rẻ hơn
    top = max(pts.items(), key=lambda kv: (round(kv[1][0], 6), -kv[1][1]))
    targets = np.exp(np.linspace(np.log(low[1][1]), np.log(top[1][1]), 5))
    chosen = [low]
    for i, c in enumerate(targets[1:4], start=1):
        floor_ok = [None] if i < 3 else [None, 0.90, 0.92, 0.94, 0.95]
        # gần mức tiền mục tiêu, trong các điểm gần đó lấy điểm đúng cao nhất
        cand = [(k, v) for k, v in pts.items() if k[1] in floor_ok and abs(np.log(v[1] / c)) < 0.05]
        chosen.append(max(cand, key=lambda kv: kv[1][0]))
    chosen.append(top)

    taus = []
    for (_, (_, c)) in chosen:
        taus.append(float(min(ev.TAU_GRID, key=lambda t: abs(ev.score(ev.pick_threshold(P, t, ev.FLAT), Y, C)[1] - c))))

    Pt, Yt, Ct, et = test_data(full3)
    co, ct = C[:, ev.IC].mean(), Ct[:, ev.IC].mean()
    R = {"oof_single": {m: [a, c / co] for m, (a, c) in single.items()}, "modes": {}}
    print(f"OOF: Haiku tiền {c_low / co * 100:.2f}%, đúng nhất {a_top * 100:.1f}%")
    for mode, ((L, fl), (a, c)), tau in zip(ev.MODES, chosen, taus):
        at, ctt = ev.score(ev.pick_lambda(Pt, L, et, fl), Yt, Ct)
        a2, c2 = ev.score(ev.pick_threshold(Pt, tau, ev.FLAT), Yt, Ct)
        R["modes"][mode] = {"lambda": round(float(L), 4), "floor": fl, "tau": round(tau, 3),
                            "oof": [a, c / co], "test_lambda": [at, ctt / ct], "test_tau": [a2, c2 / ct]}
        print(f"{mode:15s} λ={L:8.4f} sàn={fl} τ={tau:.3f} | OOF {a * 100:5.1f}/{c / co * 100:5.2f} | "
              f"test λ {at * 100:5.1f}/{ctt / ct * 100:5.2f} | test τ {a2 * 100:5.1f}/{c2 / ct * 100:5.2f}")
    for j, m in enumerate(ev.MODELS):
        a, c = ev.score(np.full(len(Yt), j), Yt, Ct)
        print(f"   {m:24s} test {a * 100:5.1f}/{c / ct * 100:6.2f}   OOF {single[m][0] * 100:5.1f}/{single[m][1] / co * 100:6.2f}")
    (ev.REP / "chia_muc.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
