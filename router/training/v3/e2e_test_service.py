"""Kiểm đầu cuối: gửi 304 câu test (bản viết lại) qua chính dịch vụ router (POST /route), 5 chế độ,
lấy model được chọn rồi tra đạt/trượt và chi phí thật trong data/benchmark/cell_cost_latency.npz.

  python scripts/v3/e2e_test_service.py [--no-meta]

--no-meta: không gửi use_case/domain (giống Gateway P-135 hiện tại, chỉ gửi hội thoại).
Đầu ra: reports/v3/e2e_test_service[_nometa].json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from irt_router.service.app import create_app  # noqa: E402

MODES = ["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-meta", action="store_true")
    args = ap.parse_args()
    z = np.load(ROOT / "data" / "benchmark" / "cell_cost_latency.npz", allow_pickle=True)
    zpos = {str(x): k for k, x in enumerate(z["item_ids"])}
    zm = [str(x) for x in z["models"]]
    recs = [json.loads(x) for x in (ROOT / "data" / "benchmark" / "requests_rewritten.jsonl").open(encoding="utf-8")]
    test = [r for r in recs if r["split"] == "test"]
    assert len(test) == 304, len(test)
    carbon = float(z["cost_usd_mat"][[zpos[r["id"]] for r in test], zm.index("chat-gemini-4-carbon")].sum())

    client = TestClient(create_app())
    health = client.get("/health").json()
    out: dict = {"health": {k: health.get(k) for k in ("router_version", "predictor", "selection_rule", "uncertainty",
                                                       "registry_version")}, "modes": {}}
    for mode in MODES:
        ok, cost, picks = 0, 0.0, {}
        for r in test:
            body = {**r["request"], "mode": mode}
            if not args.no_meta:
                body["metadata"] = {k: r["meta"].get(k) for k in ("use_case", "domain") if r["meta"].get(k)}
            resp = client.post("/route", json=body)
            assert resp.status_code == 200, resp.text
            m = resp.json()["model"]
            k = zpos[r["id"]]
            ok += int(z["pass_mat"][k, zm.index(m)])
            cost += float(z["cost_usd_mat"][k, zm.index(m)])
            picks[m] = picks.get(m, 0) + 1
        out["modes"][mode] = {"acc": ok / 304, "cost_pct_carbon": cost / carbon * 100, "cost_usd": cost, "picks": picks}
        print(f"{mode:15s} {ok / 304 * 100:5.1f}% đúng  {cost / carbon * 100:5.1f}% tiền  ({cost:.3f} USD)", flush=True)
    print(json.dumps(out["health"], ensure_ascii=False))
    name = "e2e_test_service_nometa.json" if args.no_meta else "e2e_test_service.json"
    (ROOT / "reports" / "v3" / name).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
