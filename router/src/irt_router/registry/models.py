"""Sổ model `models.json`: nguồn duy nhất cho danh sách model của router. Chỉ thư viện chuẩn.

Định dạng:
    {
      "schema_version": 2,
      "groups": ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"],
      "updated_at": "...", "notes": "...",
      "models": [
        {"name": "gpt-5.6-luna", "api_model": "gpt-5.6-luna", "vendor": "openai",
         "theta": {"chung": f, "<6 nhóm>": f}, "theta_sd": {...} | null,
         "cost_per_request_usd": f >= 0, "price_in_per_1m": f | null, "price_out_per_1m": f | null,
         "latency": {"ttfat_s": f, "tok_s": f, "source": "estimated" | "measured"} | null,
         "capabilities": {"supports_tools": bool, "supports_structured_output": bool, "context_window": int | null},
         "enabled": true, "source": "trained" | "added", "added_at": "YYYY-MM-DD", "notes": "..."},
        ...
      ]
    }

Thứ tự rẻ → đắt: theo `cost_per_request_usd`; hòa thì theo `tie_order` (thứ tự gốc của config bộ đoán),
rồi theo thứ tự xuất hiện trong file.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
SOURCES = ("trained", "added")


class RegistryError(ValueError):
    """Sổ model không hợp lệ."""


def canonical_hash(reg: dict[str, Any]) -> str:
    blob = json.dumps(reg, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def read_registry(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise RegistryError(f"không thấy sổ model: {p}") from e
    except json.JSONDecodeError as e:
        raise RegistryError(f"JSON hỏng trong {p}: {e}") from e


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def validate_registry(reg: dict[str, Any], groups: list[str] | None = None) -> list[dict[str, Any]]:
    """Kiểm toàn bộ sổ; trả danh sách model (kể cả enabled=false). Lỗi → RegistryError liệt kê mọi vấn đề."""
    errs: list[str] = []
    if not isinstance(reg, dict):
        raise RegistryError("sổ model phải là JSON object")
    if reg.get("schema_version") != SCHEMA_VERSION:
        errs.append(f"schema_version phải là {SCHEMA_VERSION}")
    reg_groups = reg.get("groups")
    if not isinstance(reg_groups, list) or not reg_groups or not all(isinstance(g, str) for g in reg_groups):
        errs.append("groups phải là danh sách tên nhóm")
        reg_groups = []
    if groups is not None and sorted(reg_groups) != sorted(groups):
        errs.append(f"groups của sổ {reg_groups} khác groups của bộ đoán {groups}")
    need = list(groups or reg_groups)
    models = reg.get("models")
    if not isinstance(models, list) or not models:
        raise RegistryError("; ".join(errs + ["models phải là danh sách không rỗng"]))

    names: set[str] = set()
    api_seen: dict[str, str] = {}
    for k, m in enumerate(models):
        tag = f"models[{k}]"
        if not isinstance(m, dict):
            errs.append(f"{tag} phải là object")
            continue
        name = m.get("name")
        if not isinstance(name, str) or not name.strip():
            errs.append(f"{tag}.name thiếu")
            continue
        tag = f"model '{name}'"
        if name in names:
            errs.append(f"{tag} bị trùng tên")
        names.add(name)
        api = m.get("api_model")
        if api is not None:
            if not isinstance(api, str) or not api.strip():
                errs.append(f"{tag}.api_model phải là chuỗi khác rỗng hoặc null")
            elif api in api_seen:
                errs.append(f"{tag}.api_model '{api}' trùng với model '{api_seen[api]}'")
            else:
                api_seen[api] = name
        th = m.get("theta")
        if not isinstance(th, dict):
            errs.append(f"{tag}.theta thiếu")
        else:
            for g in need + ["chung"]:
                if g not in th:
                    errs.append(f"{tag}.theta thiếu nhóm '{g}'")
                elif not _finite(th[g]):
                    errs.append(f"{tag}.theta['{g}'] không phải số hữu hạn")
            extra = set(th) - set(need) - {"chung"}
            if extra:
                errs.append(f"{tag}.theta có nhóm lạ {sorted(extra)}")
        sd = m.get("theta_sd")
        if sd is not None:
            if not isinstance(sd, dict):
                errs.append(f"{tag}.theta_sd phải là object hoặc null")
            else:
                for g, v in sd.items():
                    if not _finite(v) or float(v) < 0:
                        errs.append(f"{tag}.theta_sd['{g}'] phải là số >= 0")
        cost = m.get("cost_per_request_usd")
        if not _finite(cost) or float(cost) < 0:
            errs.append(f"{tag}.cost_per_request_usd phải là số hữu hạn >= 0")
        for pk in ("price_in_per_1m", "price_out_per_1m"):
            pv = m.get(pk)
            if pv is not None and (not _finite(pv) or float(pv) < 0):
                errs.append(f"{tag}.{pk} phải là số >= 0 hoặc null")
        lat = m.get("latency")
        if lat is not None:
            if not isinstance(lat, dict):
                errs.append(f"{tag}.latency phải là object hoặc null")
            else:
                for lk in ("ttfat_s", "tok_s"):
                    if lk in lat and lat[lk] is not None and (not _finite(lat[lk]) or float(lat[lk]) <= 0):
                        errs.append(f"{tag}.latency.{lk} phải là số > 0")
                if lat.get("source") not in (None, "estimated", "measured"):
                    errs.append(f"{tag}.latency.source phải là estimated/measured")
        if not isinstance(m.get("enabled"), bool):
            errs.append(f"{tag}.enabled phải là true/false")
        if m.get("source") not in SOURCES:
            errs.append(f"{tag}.source phải thuộc {SOURCES}")
    if not any(isinstance(m, dict) and m.get("enabled") is True for m in models):
        errs.append("không còn model nào enabled")
    if errs:
        raise RegistryError("; ".join(errs))
    return models


def build_state(reg: dict[str, Any], groups: list[str], tie_order: list[str] | None = None) -> dict[str, Any]:
    """Từ sổ đã kiểm → thứ tự rẻ→đắt của model enabled, bảng θ (list các list theo `groups`), và bảng tra."""
    models = validate_registry(reg, groups)
    tie = {n: i for i, n in enumerate(tie_order or [])}
    enabled = [(i, m) for i, m in enumerate(models) if m["enabled"]]
    enabled.sort(key=lambda im: (float(im[1]["cost_per_request_usd"]), tie.get(im[1]["name"], len(tie)), im[0]))
    return {
        "order_cheap": [m["name"] for _, m in enabled],
        "theta_rows": [[float(m["theta"][g]) for g in groups] for _, m in enabled],
        "by_name": {m["name"]: m for _, m in enabled},
        "api_model": {m["name"]: m.get("api_model") for _, m in enabled},
        "vendor": {m["name"]: m.get("vendor") for _, m in enabled},
        "source": {m["name"]: m["source"] for _, m in enabled},
        "cost": {m["name"]: float(m["cost_per_request_usd"]) for _, m in enabled},
        "disabled": [m["name"] for m in models if not m["enabled"]],
        "all_names": [m["name"] for m in models],
        "registry_version": canonical_hash(reg),
    }


def write_registry_atomic(path: str | Path, reg: dict[str, Any], groups: list[str] | None = None) -> str:
    """Kiểm rồi ghi (file tạm + os.replace). Trả registry_version."""
    validate_registry(reg, groups)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return canonical_hash(reg)


def upsert_model(reg: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Thêm hoặc thay một model theo `name`. Trả về sổ mới (không ghi file)."""
    out = json.loads(json.dumps(reg, ensure_ascii=False))
    for k, m in enumerate(out["models"]):
        if m.get("name") == entry["name"]:
            out["models"][k] = entry
            break
    else:
        out["models"].append(entry)
    return out


def set_enabled(reg: dict[str, Any], name: str, enabled: bool) -> dict[str, Any]:
    out = json.loads(json.dumps(reg, ensure_ascii=False))
    for m in out["models"]:
        if m.get("name") == name:
            m["enabled"] = bool(enabled)
            return out
    raise RegistryError(f"không có model '{name}' trong sổ")
