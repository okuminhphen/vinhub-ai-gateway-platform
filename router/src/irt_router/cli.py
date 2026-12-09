"""Dòng lệnh `irt-router`.

  irt-router serve                              chạy dịch vụ HTTP
  irt-router route "câu hỏi" [--tau 0.9]        định tuyến một câu (nạp model, ~10 s)
  irt-router models                             in sổ model (thứ tự rẻ → đắt, θ chung, chi phí)
  irt-router report test [--predictor D --registry R --text rewritten|original | --saved]
                                                bảng router so với model đơn trên câu test (P tính lại bằng bộ đoán đang dùng)
  irt-router report pareto                      hình Pareto (docs/figures)
  irt-router add-model plan|run|grade|fit|gate|register|enable|disable ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import paths


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def cmd_serve(a) -> None:
    from .service.app import create_app, load_service_config
    import uvicorn

    cfg = load_service_config()
    if a.host:
        cfg["host"] = a.host
    if a.port:
        cfg["port"] = a.port
    if a.backend:
        cfg["backend"] = a.backend
    uvicorn.run(create_app(cfg), host=cfg.get("host", "127.0.0.1"), port=int(cfg.get("port", 8090)))


def cmd_route(a) -> None:
    from .service.app import RouterService, load_service_config

    svc = RouterService(load_service_config())
    body = {"question": a.question}
    if a.tau:
        body["tau"] = a.tau
    if a.mode:
        body["mode"] = a.mode
    out = svc.route(body, {})
    _print({k: out[k] for k in ("model", "mode", "tau", "predicted_group", "P", "a", "b", "reason", "fallback_chain", "latency_ms")})


def cmd_models(a) -> None:
    from .registry.models import build_state, read_registry

    reg = read_registry(paths.REGISTRY_PATH)
    st = build_state(reg, reg["groups"])
    print(f"sổ {st['registry_version']} ({len(st['order_cheap'])} enabled, {len(st['disabled'])} disabled)")
    print(f"{'#':>2} {'model':28} {'vendor':10} {'θ chung':>8} {'USD/req':>10} {'trễ':>10} nguồn")
    for k, m in enumerate(st["order_cheap"]):
        s = st["by_name"][m]
        lat = s.get("latency") or {}
        lat_s = f"{lat.get('ttfat_s', 0):.1f}s/{lat.get('tok_s', 0):.0f}t/s" if lat else "-"
        print(f"{k:>2} {m:28} {str(s.get('vendor')):10} {s['theta']['chung']:8.2f} {s['cost_per_request_usd']:10.6f} {lat_s:>10} {s['source']}")
    for m in st["disabled"]:
        print(f" - {m:28} (disabled)")


def cmd_report(a) -> None:
    if a.what == "test":
        from .evaluation.router_vs_single import write_test_report

        p = write_test_report(saved=getattr(a, "saved", False),
                              predictor_dir=Path(a.predictor) if getattr(a, "predictor", None) else None,
                              registry_path=Path(a.registry) if getattr(a, "registry", None) else None,
                              text=getattr(a, "text", "rewritten"))
        print(p.read_text(encoding="utf-8"))
        print(f"→ {p}")
    elif a.what == "pareto":
        from .evaluation.pareto import plot_pareto

        for f in plot_pareto():
            print(f"→ {f}")


def cmd_add_model(a) -> None:
    from .pipelines import add_model as AM

    if a.step == "plan":
        p = AM.plan(a.name, a.api_model, a.vendor, a.price_in, a.price_out, mode=a.mode, per_group=a.per_group)
        _print({k: v for k, v in p.items() if k != "per_group"})
        c = p["cost_estimate"]
        print(f"\nCẢNH BÁO: bước `run` GỌI MODEL THẬT, TỐN TIỀN. Ước tính model ~{c['model_usd']} USD "
              f"(khoảng {c['model_usd_range'][0]}–{c['model_usd_range'][1]}); giám khảo thêm ~{p['extra_grading'].get('judge_calls', 0)} lượt. "
              f"Chạy `irt-router add-model run --name {a.name}` để xem lại, thêm --i-have-approval để chạy thật.")
    elif a.step == "run":
        _print(AM.run(a.name, approved=a.i_have_approval, limit=a.limit, concurrency=a.concurrency,
                      split_file=a.split_file, out_file=a.out_file))
    elif a.step == "run-test":
        # chạy model mới trên 305 câu TEST (cho regression gate), ghi responses_test.jsonl
        wd = AM.work_dir(a.name)
        reqs = AM.load_requests(split="test")
        with (wd / "test_requests.jsonl").open("w", encoding="utf-8") as f:
            for i in sorted(reqs):
                f.write(json.dumps(reqs[i], ensure_ascii=False) + "\n")
        _print(AM.run(a.name, approved=a.i_have_approval, limit=a.limit, concurrency=a.concurrency,
                      split_file="test_requests.jsonl", out_file="responses_test.jsonl"))
    elif a.step == "grade":
        _print(AM.grade(a.name, judge=a.judge, approved_judge=a.i_have_approval,
                        responses_file=a.responses_file, out_file=a.out_file))
    elif a.step == "fit":
        r = AM.fit(a.name)
        _print(r)
    elif a.step == "gate":
        from .evaluation.regression_gate import gate

        _print(gate(a.name, mode=a.gate_mode))
    elif a.step == "register":
        _print(AM.register(a.name, enable=a.enable))
    elif a.step in ("enable", "disable"):
        _print(AM.set_model_enabled(a.name, a.step == "enable"))


def main(argv=None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="irt-router", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.add_argument("--backend", choices=["torch", "onnx"])
    s.set_defaults(fn=cmd_serve)

    r = sub.add_parser("route")
    r.add_argument("question")
    r.add_argument("--tau", type=float)
    r.add_argument("--mode")
    r.set_defaults(fn=cmd_route)

    m = sub.add_parser("models")
    m.set_defaults(fn=cmd_models)

    rp = sub.add_parser("report")
    rp.add_argument("what", choices=["test", "pareto"])
    rp.add_argument("--saved", action="store_true", help="dùng P đã lưu test_P_12.npz (v1, cách cũ) thay vì chạy bộ đoán")
    rp.add_argument("--predictor", help="thư mục gói bộ đoán (mặc định IRT_ROUTER_PREDICTOR)")
    rp.add_argument("--registry", help="sổ model (θ phải khớp với gói bộ đoán)")
    rp.add_argument("--text", choices=["rewritten", "original"], default="rewritten", help="chạy trên bản viết lại hay bản gốc")
    rp.set_defaults(fn=cmd_report)

    am = sub.add_parser("add-model", help="thêm model mới: plan → run → grade → fit → gate → register → enable")
    am.add_argument("step", choices=["plan", "run", "run-test", "grade", "fit", "gate", "register", "enable", "disable"])
    am.add_argument("--name", required=True, help="tên trong sổ, ví dụ gpt-6.3-nova")
    am.add_argument("--api-model", help="tên gọi API")
    am.add_argument("--vendor", choices=["openai", "anthropic", "google", "deepseek", "alibaba"], help="hãng (chọn khóa + giám khảo chéo)")
    am.add_argument("--price-in", type=float, help="USD / 1M token vào")
    am.add_argument("--price-out", type=float, help="USD / 1M token ra")
    am.add_argument("--mode", default="full", choices=["quick", "full", "precise"], help="số câu mốc: 120 / 330 / 600")
    am.add_argument("--per-group", type=int, help="ghi đè số câu mỗi nhóm")
    am.add_argument("--i-have-approval", action="store_true", help="xác nhận đã duyệt chi phí; không có thì chỉ in ước tính")
    am.add_argument("--limit", type=int)
    am.add_argument("--concurrency", type=int, default=4)
    am.add_argument("--split-file", default="anchor_requests.jsonl")
    am.add_argument("--out-file", default="responses.jsonl")
    am.add_argument("--responses-file", default="responses.jsonl")
    am.add_argument("--judge", action="store_true", help="gọi giám khảo LLM cho llm_judge / ifeval (tốn tiền)")
    am.add_argument("--gate-mode", default="offline", choices=["offline", "test"])
    am.add_argument("--enable", action="store_true", help="register: bật ngay (mặc định enabled=false)")
    am.set_defaults(fn=cmd_add_model)

    a = ap.parse_args(argv)
    if a.cmd == "add-model" and a.step == "plan":
        for k in ("api_model", "vendor", "price_in", "price_out"):
            if getattr(a, k) is None:
                ap.error(f"plan cần --{k.replace('_', '-')}")
    a.fn(a)


if __name__ == "__main__":
    main()
