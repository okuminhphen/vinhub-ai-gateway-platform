"""Chính sách định tuyến: chế độ τ, lọc cứng, ràng buộc trễ / tiền, HITL, chuỗi dự phòng.

Thứ tự áp dụng cho một request:
  (1) request.model != "auto"  → đi thẳng model đó, không định tuyến
  (2) Lọc cứng: model enabled, nhà cung cấp được phép, hỗ trợ tools / structured output, cửa sổ ngữ cảnh, PII,
      danh sách candidates của client (nếu có)
  (3) Chọn chế độ: metadata.mode (hoặc preset) > app_id > mặc định
  (4) Ghi đè từ metadata / header: tau, max_latency_ms, max_cost_usd
  (5) Chọn (selection_rule, đặt trong policies.yaml, theo chế độ, hoặc metadata/header x-router-selection-rule):
        threshold: rẻ nhất có P ≥ τ và trễ ước tính ≤ L; không đạt thì P cao nhất thỏa L; không thỏa L thì nhanh nhất
        lambda:    max P − λ × giá_ước_tính / lambda_cost_ref_usd trong các model thỏa L (và P ≥ lambda_floor nếu có)
        ngoai_pham_vi (tùy chọn, chỉ quy tắc lambda): request không giống câu train nào (độ giống < ngưỡng) thì P không
                   đáng tin (trừ câu tiếng Anh) → đi thẳng model cố định, nếu model đó qua được mọi bước lọc
  (6) Chuỗi dự phòng khi gọi model lỗi / quá thời gian
  (7) Trả đủ thông tin để ghi log quyết định

Độ trễ ước tính mỗi model = ttfat_s + token_trả_lời_dự_kiến / tok_s, trong đó token trả lời dự kiến là trung vị
theo (model, nhóm dự đoán) trên tập train (v3: trung bình). Giá ước tính theo từng request =
token vào ước tính × giá vào + token ra dự kiến × giá ra. Số ttfat / tok_s đọc từ sổ model (nhãn estimated hoặc measured).
"""
from __future__ import annotations

import collections
import json
import statistics
import threading
from pathlib import Path
from typing import Any

import yaml

from .. import paths
from ..features.request import parse_request_parts
from ..features.text import detect_vi
from .pii import detect_pii

_VI_CHARS = set("ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ")


def load_policies(path: Path | None = None) -> dict[str, Any]:
    """Mặc định configs/policies.yaml; IRT_ROUTER_POLICIES ghi đè (ví dụ configs/policies_v3.yaml)."""
    import os

    p = Path(path or os.environ.get("IRT_ROUTER_POLICIES") or (paths.CONFIGS / "policies.yaml"))
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def estimate_prompt_tokens_fast(text: str, tools: list | None, cpt: dict[str, float] | None = None) -> int:
    cpt = cpt or {"in_vi": 2.851, "in_en": 4.087}
    full = text or ""
    if tools:
        full += "\n" + json.dumps(tools, ensure_ascii=False)
    if not full:
        return 1
    low = full.lower()
    is_vi = (sum(c in _VI_CHARS for c in low) / max(len(low), 1)) > 0.01
    return max(1, int(round(len(full) / (cpt["in_vi"] if is_vi else cpt["in_en"]))))


def extract_client_metadata(req: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Gộp metadata từ request (request.metadata, meta, mức đỉnh) và header HTTP x-router-*."""
    inner = req.get("request") if isinstance(req.get("request"), dict) else req
    meta_raw: dict[str, Any] = {}
    for src in (req.get("meta"), req.get("metadata"), inner.get("metadata") if isinstance(inner, dict) else None):
        if isinstance(src, dict):
            meta_raw.update(src)
    hdr = {k.lower(): v for k, v in (headers or {}).items()}

    def pick(key: str, hkey: str, default: Any = None) -> Any:
        if hdr.get(hkey, "") != "":
            return hdr[hkey]
        for src in (meta_raw, inner if isinstance(inner, dict) else {}, req):
            if key in src and src[key] is not None:
                return src[key]
        return default

    prov = pick("allowed_providers", "x-router-allowed-providers")
    if isinstance(prov, str):
        prov = [p.strip().lower() for p in prov.split(",") if p.strip()]
    elif isinstance(prov, list):
        prov = [str(p).strip().lower() for p in prov if str(p).strip()]
    else:
        prov = None

    def fnum(v: Any) -> float | None:
        return float(v) if v is not None and str(v) != "" else None

    mode = pick("mode", "x-router-mode") or pick("preset", "x-router-preset")
    return {
        "app_id": (str(pick("app_id", "x-router-app-id")).strip() or None) if pick("app_id", "x-router-app-id") else None,
        "mode": str(mode).strip() if mode else None,
        "tau": fnum(pick("tau", "x-router-tau")) if pick("tau", "x-router-tau") is not None else fnum(pick("quality_floor", "x-router-quality-floor")),
        "max_latency_ms": fnum(pick("max_latency_ms", "x-router-max-latency-ms")),
        "max_cost_usd": fnum(pick("max_cost_usd", "x-router-max-cost-usd")),
        "allowed_providers": prov,
        "stream": str(pick("stream", "x-router-stream", False)).strip().lower() in ("1", "true", "yes"),
        "selection_rule": (str(pick("selection_rule", "x-router-selection-rule")).strip().lower() or None)
        if pick("selection_rule", "x-router-selection-rule") else None,
        "candidates": _str_list(pick("candidates", "x-router-candidates")),
    }


def _str_list(v: Any) -> list[str] | None:
    """Danh sách tên model (list hoặc chuỗi cách nhau dấu phẩy); None = không giới hạn."""
    if v is None:
        return None
    items = v.split(",") if isinstance(v, str) else (v if isinstance(v, list) else [])
    return [str(x).strip() for x in items if str(x).strip()]


MIN_LATENCY_SAMPLES = 5  # đủ từng này lượt đo mới thay số trong sổ model


class SlidingLatencyTracker:
    """Trung vị trượt độ trễ đo thật từ gateway, ghi đè số ước tính."""

    def __init__(self, window_size: int = 50) -> None:
        self.window_size = int(window_size)
        self._lock = threading.Lock()
        self._total: dict[str, collections.deque[float]] = collections.defaultdict(
            lambda: collections.deque(maxlen=self.window_size))
        self._ttfat: dict[str, collections.deque[float]] = collections.defaultdict(
            lambda: collections.deque(maxlen=self.window_size))

    def record(self, model: str, latency_s: float | None = None, ttfat_s: float | None = None) -> dict[str, Any]:
        with self._lock:
            if latency_s is not None and float(latency_s) > 0:
                self._total[model].append(float(latency_s))
            if ttfat_s is not None and float(ttfat_s) > 0:
                self._ttfat[model].append(float(ttfat_s))
        return self.get(model)

    def get(self, model: str) -> dict[str, Any]:
        with self._lock:
            tot, ttf = list(self._total.get(model, ())), list(self._ttfat.get(model, ()))
        return {"n_total": len(tot), "median_total_s": statistics.median(tot) if tot else None,
                "n_ttfat": len(ttf), "median_ttfat_s": statistics.median(ttf) if ttf else None}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            keys = sorted(set(self._total) | set(self._ttfat))
        return {k: self.get(k) for k in keys}


def infer_signals(req: dict[str, Any], cpt: dict[str, float] | None = None) -> dict[str, Any]:
    parsed = parse_request_parts(req)
    inner = req.get("request") if isinstance(req.get("request"), dict) else req
    rf = parsed["response_format"]
    has_schema = (isinstance(rf, dict) and str(rf.get("type", "")).lower() in ("json_object", "json_schema")) or (
        isinstance(inner, dict) and inner.get("json_schema") is not None)
    pii_types = detect_pii([parsed["full_question"], parsed["tools"], parsed["choices"]])
    meta_pii = parsed["meta"].get("pii") if isinstance(parsed["meta"], dict) else None
    if isinstance(meta_pii, list) and meta_pii:
        pii_types = sorted(set(pii_types) | {str(x) for x in meta_pii})
    is_vi, _ = detect_vi(parsed["full_question"])
    return {
        "req_model": parsed["model"],
        "has_tools": bool(parsed["tools"]),
        "has_structured_output": bool(has_schema),
        "est_prompt_tokens": estimate_prompt_tokens_fast(parsed["full_question"], parsed["tools"], cpt),
        "has_pii": bool(pii_types), "pii_types": pii_types,
        "language": "vi" if is_vi == 1 else "en",
        "stream": parsed["stream"],
    }


class PolicyEngine:
    """Áp chính sách lên P đã dự đoán. Không chứa mô hình; chỉ đọc sổ model và policies.yaml."""

    def __init__(self, policies: dict[str, Any], registry_state: dict[str, Any],
                 out_tokens_by_model_group: dict[str, dict[str, float]] | None = None,
                 latency_tracker: SlidingLatencyTracker | None = None) -> None:
        self.policies = policies
        self.registry = registry_state
        self.order_cheap: list[str] = list(registry_state["order_cheap"])
        self.out_tokens = out_tokens_by_model_group or {}
        self.tracker = latency_tracker

    # ------------------------------------------------------------ chế độ
    def resolve_mode(self, cm: dict[str, Any]) -> tuple[str, str]:
        modes = self.policies["modes"]
        default = self.policies.get("default_mode", "can_bang")
        if cm.get("mode"):
            if cm["mode"] not in modes:
                raise ValueError(f"Chế độ không tồn tại: {cm['mode']!r}. Hỗ trợ: {sorted(modes)}")
            return cm["mode"], f"metadata.mode={cm['mode']}"
        maps = self.policies.get("mappings", {})
        for key in ("app_id",):
            v = cm.get(key)
            if v and v in maps.get(key, {}):
                return maps[key][v], f"{key}={v} -> {maps[key][v]}"
        return default, f"default -> {default}"

    # ------------------------------------------------------------ ước tính trễ / tiền
    def estimates(self, g_hat: str, est_prompt_tokens: int, stream_ttfat_only: bool) -> tuple[dict, dict]:
        est_lat, est_cost = {}, {}
        for m in self.order_cheap:
            spec = self.registry["by_name"][m]
            out_tok = float(self.out_tokens.get(m, {}).get(g_hat, spec.get("median_out_tokens", 250.0)))
            pi, po = spec.get("price_in_per_1m"), spec.get("price_out_per_1m")
            est_cost[m] = ((est_prompt_tokens * float(pi) + out_tok * float(po)) / 1e6) if (pi is not None and po is not None) \
                else float(spec["cost_per_request_usd"])
            lat = spec.get("latency") or {}
            ttfat, tok_s = lat.get("ttfat_s"), lat.get("tok_s")
            if ttfat is None or tok_s is None:
                pub = None
            else:
                pub = float(ttfat) if stream_ttfat_only else float(ttfat) + out_tok / float(tok_s)
            if self.tracker is not None:
                ov = self.tracker.get(m)
                if stream_ttfat_only and ov["median_ttfat_s"] is not None:
                    pub = float(ov["median_ttfat_s"])
                elif not stream_ttfat_only and ov["median_total_s"] is not None:
                    pub = float(ov["median_total_s"])
                elif not stream_ttfat_only and tok_s is not None and ov["n_ttfat"] >= MIN_LATENCY_SAMPLES:
                    pub = float(ov["median_ttfat_s"]) + out_tok / float(tok_s)
            est_lat[m] = round(pub, 4) if pub is not None else None
        return est_lat, est_cost

    def record_latency(self, model: str, latency_s: float, *, out_tokens: int | None = None,
                       answer_chars: int | None = None, timed_out: bool = False) -> dict[str, Any] | None:
        """Ghi một lượt Gateway đo thật, đổi ra thời gian chờ trước khi viết câu trả lời. None = model lạ.

        Token ra gồm cả phần suy nghĩ ngầm, nên chỉ trừ phần ứng với câu trả lời người dùng thấy:
        thời gian suy nghĩ phải nằm trong thời gian chờ. Lượt quá giờ chỉ cho biết model chậm ít nhất
        bằng thời gian đã chờ, nên không được kéo ước tính xuống.
        """
        spec = self.registry["by_name"].get(model) or next(
            (s for s in self.registry["by_name"].values() if s.get("api_model") == model), None)
        if spec is None or self.tracker is None:
            return None
        lat = spec.get("latency") or {}
        wait = float(latency_s)
        if timed_out:
            current = self.tracker.get(spec["name"])
            known = current["median_ttfat_s"] if current["n_ttfat"] >= MIN_LATENCY_SAMPLES else lat.get("ttfat_s")
            wait = max(wait, float(known or 0.0))
        elif out_tokens and lat.get("tok_s"):
            seen = float(out_tokens)
            if answer_chars is not None:
                cpt = float((self.policies.get("chars_per_token") or {}).get("in_vi", 2.851))
                seen = min(seen, answer_chars / cpt)
            wait -= seen / float(lat["tok_s"])
        return self.tracker.record(spec["name"], ttfat_s=max(wait, 0.05))

    # ------------------------------------------------------------ chọn
    def decide(self, req: dict[str, Any], P: dict[str, float] | None, p_group: dict[str, float] | None,
               headers: dict[str, str] | None = None, do_giong: float | None = None) -> dict[str, Any]:
        cm = extract_client_metadata(req, headers)
        sig = infer_signals(req, self.policies.get("chars_per_token"))
        if cm["stream"]:
            sig["stream"] = True
        rm = sig["req_model"]
        if rm is not None and str(rm).strip() not in ("", "auto"):
            m = str(rm).strip()
            return {"direct_bypass": True, "model": m, "mode": "direct_model", "mode_source": f"request.model={m}",
                    "tau": None, "max_latency_s": None, "max_cost_usd": cm["max_cost_usd"], "hitl_required": False,
                    "fallback": False, "fallback_chain": [], "reason": "request.model chỉ định model, bỏ qua định tuyến",
                    "rejected_models": {}, "est_latency_s": {}, "est_cost_usd": {}, "ngoai_pham_vi": False, "signals": sig, "client_metadata": cm}
        assert P is not None and p_group is not None

        rejected: dict[str, list[str]] = collections.defaultdict(list)
        pii_ok = {str(x).lower() for x in self.policies.get("pii_allowed_providers", [])}
        cand = set(cm["candidates"] or ())  # client giới hạn model được chọn (tên trong sổ hoặc api_model)
        for m in self.order_cheap:
            spec = self.registry["by_name"][m]
            vendor = str(spec.get("vendor") or "").lower()
            caps = spec.get("capabilities") or {}
            if cm["allowed_providers"] is not None and vendor not in set(cm["allowed_providers"]):
                rejected[m].append(f"provider_not_allowed({vendor})")
            if sig["has_tools"] and not caps.get("supports_tools", True):
                rejected[m].append("no_tools")
            if sig["has_structured_output"] and not caps.get("supports_structured_output", True):
                rejected[m].append("no_structured_output")
            cw = caps.get("context_window")
            if cw is not None and sig["est_prompt_tokens"] > int(cw):
                rejected[m].append(f"exceeds_context_window({sig['est_prompt_tokens']}>{cw})")
            if sig["has_pii"] and pii_ok and vendor not in pii_ok:
                rejected[m].append(f"provider_not_allowed_for_pii({vendor})")
            if cm["candidates"] is not None and m not in cand and str(spec.get("api_model") or "") not in cand:
                rejected[m].append("not_in_candidates")
        hard_valid = [m for m in self.order_cheap if m not in rejected]
        if not hard_valid:
            raise ValueError(f"Không còn model nào sau bước lọc cứng: {dict(rejected)}")

        mode_name, mode_src = self.resolve_mode(cm)
        mode = self.policies["modes"][mode_name]
        candidates = list(hard_valid)
        if mode.get("allowed_models"):
            keep = [m for m in candidates if m in set(mode["allowed_models"])]
            if keep:
                for m in candidates:
                    if m not in set(keep):
                        rejected[m].append(f"excluded_by_mode_{mode_name}")
                candidates = keep

        tau = float(cm["tau"]) if cm["tau"] is not None else float(mode["tau"])
        if not 0.0 < tau <= 1.0:
            raise ValueError("tau phải trong (0, 1]")
        max_lat_s = float(cm["max_latency_ms"]) / 1000.0 if cm["max_latency_ms"] is not None else (
            float(mode["max_latency_s"]) if mode.get("max_latency_s") is not None else None)
        max_cost = float(cm["max_cost_usd"]) if cm["max_cost_usd"] is not None else (
            float(mode["max_cost_usd"]) if mode.get("max_cost_usd") is not None else None)

        # Quy tắc chọn: "threshold" (rẻ nhất đạt P ≥ τ, như v1/v2) hoặc "lambda" (max P − λ × giá); cả hai cùng được giữ.
        # Client tự đặt tau (không nói rõ quy tắc) → hiểu là muốn quy tắc ngưỡng.
        rule = str(cm.get("selection_rule") or ("threshold" if cm.get("tau") is not None else None)
                   or mode.get("selection_rule") or self.policies.get("selection_rule", "threshold"))
        if rule not in ("threshold", "lambda"):
            raise ValueError(f"selection_rule phải là 'threshold' hoặc 'lambda', gặp {rule!r}")
        lam = float(mode.get("lambda", 0.0))
        cost_ref = float(self.policies.get("lambda_cost_ref_usd") or 1.0)

        g_hat = max(p_group.items(), key=lambda kv: kv[1])[0]
        stream_ttfat_only = bool(mode.get("stream_uses_ttfat_only", False) and sig["stream"])
        est_lat, est_cost = self.estimates(g_hat, sig["est_prompt_tokens"], stream_ttfat_only)

        budget_fallback = False
        if max_cost is not None:
            under = [m for m in candidates if est_cost[m] <= max_cost]
            for m in candidates:
                if est_cost[m] > max_cost:
                    rejected[m].append(f"exceeds_max_cost_usd({est_cost[m]:.6f}>{max_cost:.6f})")
            if under:
                candidates = under
            else:
                candidates = [min(candidates, key=lambda m: (est_cost[m], self.order_cheap.index(m)))]
                budget_fallback = True

        hitl_thresh = mode.get("hitl_if_max_p_below")
        max_p = max(P[m] for m in candidates)
        hitl = hitl_thresh is not None and max_p < float(hitl_thresh)

        if max_lat_s is not None:
            lat_ok = [m for m in candidates if est_lat[m] is None or est_lat[m] <= max_lat_s]
            for m in candidates:
                if est_lat[m] is not None and est_lat[m] > max_lat_s:
                    rejected[m].append(f"exceeds_max_latency_s({est_lat[m]:.2f}>{max_lat_s:.2f})")
        else:
            lat_ok = list(candidates)
        lat_ok = [m for m in self.order_cheap if m in set(lat_ok)]

        npv = self.policies.get("ngoai_pham_vi") or {}
        # train không có request thuần tiếng Anh nên độ giống của câu tiếng Anh luôn thấp: không kết luận được, chọn như thường
        tieng_anh = sig["language"] == "en" and any(c.isalpha() for c in parse_request_parts(req)["full_question"])
        ngoai = (bool(npv) and not tieng_anh and do_giong is not None and do_giong < float(npv["nguong"]) and rule == "lambda"
                 and mode_name in npv["modes"] and npv["model"] in lat_ok)

        if ngoai:
            chosen, fallback = npv["model"], budget_fallback
            reason = f"ngoài phạm vi đã học (độ giống {do_giong:.3f} < {float(npv['nguong']):g}); đi model cố định"
        elif hitl and mode.get("hitl_pick_highest_p", True):
            pool = lat_ok or candidates
            chosen = max(pool, key=lambda m: (P[m], -self.order_cheap.index(m)))
            fallback, reason = True, f"HITL: max P={max_p:.4f} < {hitl_thresh}; chọn P cao nhất ({chosen})"
        elif lat_ok and rule == "lambda":
            # P − λ × giá_ước_tính / giá_tham_chiếu; chế độ có lambda_floor chỉ xét model P ≥ sàn
            floor = mode.get("lambda_floor")
            pool = [m for m in lat_ok if floor is None or P[m] >= float(floor)]
            if pool:
                chosen = max(pool, key=lambda m: (P[m] - lam * est_cost[m] / cost_ref, -self.order_cheap.index(m)))
                fallback = budget_fallback
                reason = (f"max P − λ×giá (λ={lam:g}, P={P[chosen]:.4f}, giá≈{est_cost[chosen]:.6f}$"
                          + (f", sàn P ≥ {float(floor):.2f}" if floor is not None else "") + ")")
            else:
                chosen, fallback = max(lat_ok, key=lambda m: (P[m], -self.order_cheap.index(m))), True
                reason = f"không model nào đạt sàn P ≥ {float(floor):.2f}; dự phòng P cao nhất ({chosen}, P={P[chosen]:.4f})"
        elif lat_ok:
            qual = [m for m in lat_ok if P[m] >= tau]
            if qual:
                chosen, fallback = qual[0], budget_fallback
                reason = f"rẻ nhất đạt P={P[chosen]:.4f} >= τ={tau:.3f}"
            else:
                chosen, fallback = max(lat_ok, key=lambda m: (P[m], -self.order_cheap.index(m))), True
                reason = f"không model nào đạt τ={tau:.3f}; dự phòng P cao nhất ({chosen}, P={P[chosen]:.4f})"
        else:
            chosen, fallback = min(candidates, key=lambda m: ((est_lat[m] if est_lat[m] is not None else 1e9), -P[m])), True
            reason = f"không model nào có trễ ước tính <= {max_lat_s:.1f}s; dự phòng model nhanh nhất ({chosen})"
        if budget_fallback:
            reason = f"[vượt trần max_cost_usd={max_cost:.6f}, hạ về model rẻ nhất] " + reason

        rem_q = [m for m in lat_ok if m != chosen and P[m] >= tau]
        used = {chosen, *rem_q}
        rem_o = sorted([m for m in lat_ok if m not in used], key=lambda m: (-P[m], self.order_cheap.index(m)))
        used |= set(rem_o)
        rem_r = sorted([m for m in hard_valid if m not in used], key=lambda m: (-P[m], self.order_cheap.index(m)))

        return {
            "direct_bypass": False, "model": chosen, "mode": mode_name, "mode_source": mode_src,
            "predicted_group": g_hat, "tau": round(tau, 4), "max_latency_s": max_lat_s, "max_cost_usd": max_cost,
            "stream_ttfat_only": stream_ttfat_only, "hitl_required": hitl, "fallback": fallback,
            "budget_fallback": budget_fallback, "ngoai_pham_vi": ngoai, "fallback_chain": rem_q + rem_o + rem_r, "reason": reason,
            "rejected_models": {m: r for m, r in rejected.items() if r},
            "est_latency_s": est_lat, "est_cost_usd": {m: round(v, 7) for m, v in est_cost.items()},
            "signals": sig, "client_metadata": cm,
        }
