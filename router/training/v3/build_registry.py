"""Dựng sổ model `artifacts/registry/models.json` (12 model đã train) từ gói bộ đoán và bảng chi phí / độ trễ.

θ lấy NGUYÊN VĂN từ config.json của bộ đoán (giữ parity từng bit). theta_sd = SE bootstrap trong irt_params.json
(v2 cũ fit IRT theo điểm không bootstrap nên theta_sd = null; v3 có SE bootstrap B=100).
Chi phí mỗi request = mean_cost_usd_train trong cost_latency_table.json; với v3 lấy từ bảng giá đã soát
artifacts/cost_latency/price_audit_v3.json và thêm mean_out_tokens_by_group (giá ước tính theo từng request).
Độ trễ = latency_public.json (estimated).
Ghi ra sổ đang dùng (IRT_ROUTER_REGISTRY, mặc định artifacts/registry/models.json); đổi bằng --out.
Chạy: python scripts/build_registry.py [--out PATH]
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from irt_router import paths  # noqa: E402
from irt_router.registry.models import SCHEMA_VERSION, write_registry_atomic  # noqa: E402

VENDOR_OF = {
    "chat-claude-haiku-5-5": ("anthropic", "claude-haiku-5-5"),
    "chat-claude-sonnet-5-5": ("anthropic", "claude-sonnet-5-5"),
    "chat-claude-opus-5-5": ("anthropic", "claude-opus-5-5"),
    "chat-gemini-4-hydrogen": ("google", "gemini-4-hydrogen"),
    "chat-gemini-4-neon": ("google", "gemini-4-neon"),
    "chat-gemini-4-carbon": ("google", "gemini-4-carbon"),
    "chat-gpt-6.2-sol": ("openai", "gpt-6.2-sol"),
    "chat-gpt-6.2-astra": ("openai", "gpt-6.2-astra"),
    "gpt-5.6-luna": ("openai", "gpt-5.6-luna"),
    "deepseek-v4-flash": ("deepseek", "deepseek-v4-flash"),
    "gemini-3.1-flash-lite": ("google", "gemini-3.1-flash-lite"),
    "qwen-flash": ("alibaba", "qwen-flash"),
}


NOTE_BY_VERSION = {
    "v1_retrain": "θ từ IRT 2PL đầy đủ 12 model (irt_params.json, 3.560 câu train); theta_sd = SE bootstrap",
    "v2": "θ của gói v2 (irt_grm_params.json, 3.560 câu train; đạt = bậc 2); chưa có SE bootstrap",
    "v3": "θ từ IRT 2PL đạt/trượt trên bộ viết lại (irt_params.json, 3.561 câu train); theta_sd = SE bootstrap B=100",
}


def main() -> None:
    cfg = json.loads((paths.PREDICTOR_DIR / "config.json").read_text(encoding="utf-8"))
    irt = json.loads((paths.PREDICTOR_DIR / "irt_params.json").read_text(encoding="utf-8"))
    ct = json.loads(paths.COST_LATENCY_TABLE.read_text(encoding="utf-8"))
    lat = json.loads(paths.LATENCY_PUBLIC.read_text(encoding="utf-8"))["models"]
    v3 = cfg["version"] == "v3"
    aud = json.loads((paths.ARTIFACTS / "cost_latency" / "price_audit_v3.json").read_text(encoding="utf-8"))["models"] if v3 else {}
    if v3 and not irt.get("bootstrap_se"):
        irt["bootstrap_se"] = irt.get("bootstrap", {}).get("theta_se", {})
    vendors = {m["name"]: m for m in yaml.safe_load(paths.VENDOR_MODELS_YAML.read_text(encoding="utf-8"))["models"]}

    models = []
    for name in ct["order_cheap_to_expensive_12"]:
        vendor, api_model = VENDOR_OF[name]
        row = ct["models"][name]
        vrow = vendors.get(api_model, {})
        se = (irt.get("bootstrap_se") or {}).get(name, {})
        latency = None
        if name in lat and lat[name].get("ttfat_s") is not None and lat[name].get("tok_s") is not None:
            latency = {"ttfat_s": float(lat[name]["ttfat_s"]), "tok_s": float(lat[name]["tok_s"]),
                       "source": "estimated", "note": "Artificial Analysis, API chính hãng, effort medium, đọc 2026-12-07"}
        models.append({
            "name": name,
            "api_model": api_model,
            "vendor": vendor,
            "theta": dict(cfg["theta"][name]),
            "theta_sd": {k: float(v) for k, v in se.items() if k in cfg["groups"] or k == "theta_chung_se"} or None,
            "cost_per_request_usd": float(aud[name]["cost_per_request_usd_v3_proposed"] if v3 else row["mean_cost_usd_train"]),
            "price_in_per_1m": float(row["price_in_per_1m"]),
            "price_out_per_1m": float(row["price_out_per_1m"]),
            "median_out_tokens": float(row["median_completion_tokens_train"]),
            "median_out_tokens_by_group": {g: float(v) for g, v in row["median_completion_tokens_by_group_train"].items()},
            **({"mean_out_tokens_by_group": {g: max(float(v["mean"]), 1.0) for g, v in aud[name]["out_tok_by_group"].items()}}
               if v3 else {}),
            "latency": latency,
            "capabilities": {
                "supports_tools": bool(vrow.get("tools_ok", True)),
                "supports_structured_output": True,
                "context_window": None,
            },
            "enabled": True,
            "source": "trained",
            "added_at": "2026-12-08",
            "notes": NOTE_BY_VERSION.get(cfg["version"], NOTE_BY_VERSION["v1_retrain"]),
        })
    reg = {
        "schema_version": SCHEMA_VERSION,
        "groups": list(cfg["groups"]),
        "predictor_version": cfg["version"],
        "predictor_exp": cfg.get("exp_name", cfg["version"]),
        "updated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "notes": "Sổ model của irt-router: nguồn duy nhất cho danh sách model, θ (6 nhóm + chung), chi phí "
                 "(quyết định thứ tự rẻ -> đắt), api_model, vendor, độ trễ, enabled. Model 'added' do "
                 "`irt-router add-model register` ghi.",
        "models": models,
    }
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else paths.REGISTRY_PATH
    v = write_registry_atomic(out, reg, groups=list(cfg["groups"]))
    print(f"Đã ghi {out} ({len(models)} model), registry_version={v}")


if __name__ == "__main__":
    main()
