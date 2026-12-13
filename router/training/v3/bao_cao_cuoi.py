"""Báo cáo cuối (reports/v3/bang_ket_qua.html): mọi số lấy từ chính dịch vụ router, request chuẩn OpenAI, không metadata.

1. Model đơn: đạt/trượt và tiền thật của 304 câu test.
2. 5 chế độ: POST /route với mode, tra đạt/trượt và tiền thật của model được chọn.
3. Cùng mức tiền: lấy P và giá ước tính mà /route trả về cho từng câu, quét λ (cùng công thức với dịch vụ),
   với mỗi model đơn lấy điểm router đúng nhiều nhất mà không tốn hơn model đó. λ quét trên chính test nên lạc quan.
4. Độ trễ: trung bình `latency_s_mat` của model được chọn. Đây là độ trễ ƯỚC TÍNH (thời gian tới token đầu tiên công bố
   + token ra / tốc độ công bố, artifacts/cost_latency/latency_public.json), không phải đo trên hạ tầng của mình.
   Thời gian router quyết định: đo quanh mỗi lần POST /route trong tiến trình (TestClient), p50 / p95 theo chế độ.

--tu-json: vẽ lại HTML từ reports/v3/bang_ket_qua.json; JSON cũ chưa có độ trễ thì các ô độ trễ để trống.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np  # noqa: E402
import yaml  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from irt_router.service.app import create_app  # noqa: E402

MODES = ["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"]
SHOW = {"chat-claude-haiku-5-5": "claude-haiku-5-5", "chat-gemini-4-hydrogen": "gemini-4-hydrogen",
        "chat-gpt-6.2-sol": "gpt-6.2-sol", "chat-claude-sonnet-5-5": "claude-sonnet-5-5", "chat-gemini-4-neon": "gemini-4-neon",
        "chat-claude-opus-5-5": "claude-opus-5-5", "chat-gemini-4-carbon": "gemini-4-carbon", "chat-gpt-6.2-astra": "gpt-6.2-astra"}


def f1(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def f2(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def f3(x: float) -> str:
    return f"{x:.3f}".replace(".", ",")


def f_s(x: float | None) -> str:
    return "–" if x is None else f1(x)


def pad(rows: list, k: int) -> list[tuple]:
    """Bổ sung None cho bộ số lưu từ bản script cũ (chưa có độ trễ)."""
    return [tuple(r) + (None,) * (k - len(r)) for r in rows]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    z = np.load(ROOT / "data" / "benchmark" / "cell_cost_latency.npz", allow_pickle=True)
    zpos = {str(x): k for k, x in enumerate(z["item_ids"])}
    zm = [str(x) for x in z["models"]]
    recs = [json.loads(x) for x in (ROOT / "data" / "benchmark" / "requests.jsonl").open(encoding="utf-8")]
    test = [r for r in recs if r["split"] == "test"]
    assert len(test) == 304
    rows = np.array([zpos[r["id"]] for r in test])
    Y, C = z["pass_mat"][rows].astype(float), z["cost_usd_mat"][rows].astype(float)
    Lat = z["latency_s_mat"][rows].astype(float)  # độ trễ ước tính, xem docstring
    n = len(test)
    carbon = C[:, zm.index("chat-gemini-4-carbon")].sum()
    pol = yaml.safe_load((ROOT / "configs" / "policies.yaml").read_text(encoding="utf-8"))
    ref = float(pol["lambda_cost_ref_usd"])

    out_json = ROOT / "reports" / "v3" / "bang_ket_qua.json"
    if "--tu-json" in sys.argv:  # chỉ vẽ lại HTML từ số đã đo, không gọi lại dịch vụ
        saved = json.loads(out_json.read_text(encoding="utf-8"))
        singles, modes, modes_tau, same_cost = saved["singles"], saved["modes"], saved["modes_tau"], saved["same_cost"]
        singles, modes, modes_tau = pad(singles, 4), pad(modes, 6), pad(modes_tau, 4)
    else:
        client = TestClient(create_app())
        order = client.get("/models").json()
        order = [m["name"] if isinstance(m, dict) else m for m in (order.get("models", order) if isinstance(order, dict) else order)]
        singles = []
        for m in order:
            j = zm.index(m)
            singles.append((SHOW.get(m, m), int(Y[:, j].sum()), C[:, j].sum(), float(np.nanmean(Lat[:, j]))))

        singles.sort(key=lambda t: t[2])
        modes = []
        modes_tau = []
        P = np.zeros((n, len(zm)))
        E = np.zeros((n, len(zm)))
        for mode in MODES:
            ok, cost, lat, ms = 0, 0.0, [], []
            for i, r in enumerate(test):
                t0 = time.perf_counter()
                d = client.post("/route", json={**r["request"], "mode": mode}).json()
                ms.append((time.perf_counter() - t0) * 1000)
                j = zm.index(d["model"])
                ok += int(Y[i, j])
                cost += C[i, j]
                lat.append(Lat[i, j])
                if mode == MODES[0]:
                    for m, p in d["P"].items():
                        P[i, zm.index(m)] = p
                    for m, c in d["est_cost_usd"].items():
                        E[i, zm.index(m)] = c
            okt, costt, latt = 0, 0.0, []  # cùng chế độ, quy tắc ngưỡng: model rẻ nhất có P ≥ τ
            for i, r in enumerate(test):
                d = client.post("/route", json={**r["request"], "mode": mode, "selection_rule": "threshold"}).json()
                j = zm.index(d["model"])
                okt += int(Y[i, j])
                costt += C[i, j]
                latt.append(Lat[i, j])
            modes.append((mode, ok, cost, float(np.nanmean(lat)), float(np.percentile(ms, 50)), float(np.percentile(ms, 95))))
            modes_tau.append((mode, okt, costt, float(np.nanmean(latt))))
            print(mode, ok, f"{cost / carbon * 100:.1f}%", f"{np.nanmean(lat):.1f}s", "| τ:", okt, f"{costt / carbon * 100:.1f}%",
                  f"{np.nanmean(latt):.1f}s | /route p50 {np.percentile(ms, 50):.0f} ms", flush=True)

        # quét λ trên P / giá do dịch vụ trả về
        lams = np.concatenate([[0.0], np.logspace(-4, 3, 600)])
        pts = []
        for L in lams:
            for floor in (None, 0.9, 0.95, 0.975, 0.98):
                s = P - L * E / ref
                if floor is not None:
                    ok_ = P >= floor
                    s = np.where(ok_, s, -np.inf)
                    ch = np.where(ok_.any(1), s.argmax(1), P.argmax(1))
                else:
                    ch = s.argmax(1)
                pts.append((int(Y[np.arange(n), ch].sum()), C[np.arange(n), ch].sum()))
        same_cost = []
        for name, ok, cost, _lat in singles:
            best = max((p for p in pts if p[1] <= cost + 1e-12), key=lambda p: (p[0], -p[1]), default=None)
            same_cost.append((name, ok, cost, best))

    ctab = json.loads((ROOT / "artifacts" / "cost_latency" / "cost_latency_table.json").read_text(encoding="utf-8"))["models"]
    price = {SHOW.get(k, k): (v["price_in_per_1m"], v["price_out_per_1m"], v["is_converted_cost"]) for k, v in ctab.items()}

    def pr(nm):
        pi, po, conv = price[nm]
        return f"<td>{f2(pi)}</td><td>{f2(po)}</td>"

    E3 = "<td></td><td></td>"

    def dec(p50, p95):
        return "–" if p50 is None else f"{p50:.0f} / {p95:.0f}"

    def cell(a, b):
        return f'{a}<span class="t"> / {b}</span>'

    t1 = "".join(f"<tr><td>{nm}</td><td>{f1(ok / n * 100)}</td><td>{ok}</td><td>{n - ok}</td><td>{f1(c / carbon * 100)}</td><td>{f3(c)}</td>"
                 f"<td>{f_s(lt)}</td><td>–</td>{pr(nm)}</tr>"
                 for nm, ok, c, lt in singles)
    t1 += "".join(f'<tr class="r"><td>Router · {md}</td><td>{cell(f1(ok / n * 100), f1(okt / n * 100))}</td><td>{cell(ok, okt)}</td>'
                  f'<td>{cell(n - ok, n - okt)}</td><td>{cell(f1(c / carbon * 100), f1(ct / carbon * 100))}</td><td>{cell(f3(c), f3(ct))}</td>'
                  f'<td>{cell(f_s(lt), f_s(ltt))}</td><td>{dec(p50, p95)}</td>{E3}</tr>'
                  for (md, ok, c, lt, p50, p95), (_, okt, ct, ltt) in zip(modes, modes_tau))
    # oracle: biết trước đáp án, chọn model rẻ nhất làm đúng cho từng câu (mọi câu test đều có ít nhất một model đúng)
    oc = np.where(Y > 0, C, np.inf).min(1)
    assert np.isfinite(oc).all()
    olat = float(np.nanmean(Lat[np.arange(n), np.where(Y > 0, C, np.inf).argmin(1)]))
    t1 += (f'<tr class="o"><td>Oracle (chọn đúng model rẻ nhất cho từng câu)</td><td>{f1(100.0)}</td><td>{n}</td><td>0</td>'
           f'<td>{f1(oc.sum() / carbon * 100)}</td><td>{f3(oc.sum())}</td><td>{f_s(olat)}</td><td>–</td>{E3}</tr>')
    t2 = ""
    for nm, ok, c, best in same_cost:
        if best is None:
            t2 += f"<tr><td>{nm}</td><td>{f1(c / carbon * 100)}</td><td>{f3(c)}</td><td>{f1(ok / n * 100)}</td><td>–</td><td>–</td><td>–</td></tr>"
            continue
        dk = best[0] - ok
        sign = "+" if dk > 0 else ""
        cls = ' class="up"' if dk > 0 else ""
        t2 += (f"<tr><td>{nm}</td><td>{f1(c / carbon * 100)}</td><td>{f3(c)}</td><td>{f1(ok / n * 100)}</td>"
               f"<td>{f1(best[0] / n * 100)}</td><td{cls}>{sign}{f1(dk / n * 100)}</td><td{cls}>{sign}{dk}</td></tr>")
    html = f"""<!DOCTYPE html><html lang="vi"><head><meta charset="utf-8"><title>Kết quả router v3</title><style>
body{{font-family:system-ui,Segoe UI,sans-serif;margin:16px;color:#222;background:#fff}}
h1{{font-size:18px;margin:0 0 4px}} h2{{font-size:15px;margin:0 0 6px}} p{{margin:4px 0;color:#555;font-size:13px}}
.wrap{{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap;margin-top:10px}}
table{{border-collapse:collapse;font-size:13px}}
th,td{{border:1px solid #ddd;padding:4px 9px;text-align:right;white-space:nowrap}}
th:first-child,td:first-child{{text-align:left}} th{{background:#f3f3f3}}
tr.r td{{background:#e8f1ff;font-weight:700}} tr.o td{{background:#fff4e0;font-style:italic}} td.up{{color:#0a7d32;font-weight:700}} .t{{color:#b25e00}}
</style></head><body>
<h1>Kết quả router v3 trên 304 câu test</h1>
<p>Dòng router ghi <b>λ</b> <span class="t">/ τ</span>: số đen là quy tắc λ (đang dùng, chọn model có P − λ × giá cao nhất), số cam là quy tắc ngưỡng τ (model rẻ nhất có P ≥ τ), cùng chế độ.</p>\n<p>Tiền: mỗi câu lấy câu trả lời của model được chọn, tính <b>token vào × giá vào + token ra × giá ra</b> theo giá hãng, cộng 304 câu. % tiền = tổng đó / tổng của gemini-4-carbon. Không tính tiền chạy router.</p>\n<p>Request chuẩn OpenAI, không metadata. Mọi số đo qua chính dịch vụ router. 100% tiền = dùng gemini-4-carbon cho mọi câu ({f3(carbon)} USD).</p>\n<p>Độ trễ: <b>ước tính</b> cho từng câu = thời gian tới token trả lời đầu tiên + token ra / tốc độ sinh token, theo số công bố của Artificial Analysis (<code>artifacts/cost_latency/latency_public.json</code>), không phải đo trên hạ tầng của mình; lấy trung bình 304 câu của model được chọn. Router quyết định: thời gian một lần <code>POST /route</code>, đo trong tiến trình trên máy chạy script (p50 / p95, ms), cộng thêm vào độ trễ của model.</p>
<div class="wrap"><div><h2>Bảng 1: model đơn và 5 mức của router</h2>
<table><tr><th>Model / chế độ</th><th>% đúng</th><th>Câu đúng (/304)</th><th>Câu sai</th><th>% tiền</th><th>USD / 304 câu</th><th>Trễ TB (s, ước tính)</th><th>Router quyết định (ms, p50 / p95)</th><th>Giá vào ($/1M token)</th><th>Giá ra ($/1M token)</th></tr>{t1}</table></div>
<div><h2>Bảng 2: cùng mức tiền với từng model, router đúng bao nhiêu</h2>
<table><tr><th>Mức tiền của</th><th>% tiền</th><th>USD / 304 câu</th><th>Model đúng (%)</th><th>Router đúng (%)</th><th>Chênh (điểm)</th><th>Chênh (câu)</th></tr>{t2}</table>
<p>Oracle là mức trần lý thuyết (biết trước đáp án), không phải router thật. Router không tốn hơn model đó. Bảng 2 quét λ trên chính bộ test nên hơi lạc quan; bảng 1 dùng 5 mức đã chốt.</p></div></div>
</body></html>"""
    out_json.parent.mkdir(parents=True, exist_ok=True)  # checkout mới chưa có reports/v3
    (ROOT / "reports" / "v3" / "bang_ket_qua.html").write_text(html, encoding="utf-8")
    (ROOT / "reports" / "v3" / "bang_ket_qua.json").write_text(json.dumps(
        {"singles": singles, "modes": modes, "modes_tau": modes_tau, "same_cost": same_cost, "carbon_usd": carbon}, ensure_ascii=False, indent=1, default=float),
        encoding="utf-8")
    print("đã ghi reports/v3/bang_ket_qua.html")


if __name__ == "__main__":
    main()
