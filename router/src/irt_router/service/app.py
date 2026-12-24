"""Dịch vụ HTTP (FastAPI).

    POST /route            định tuyến một request → model nên gọi, P từng model, lý do, chuỗi dự phòng
    POST /latency          gateway báo độ trễ đo thật của một model (trung vị trượt ghi đè số ước tính)
    GET  /health           trạng thái, sổ model, chế độ
    GET  /models           sổ model (θ, chi phí, độ trễ, enabled)
    GET  /modes            5 chế độ và τ
    POST /admin/reload     đọc lại sổ model + policies (Bearer IRT_ROUTER_ADMIN_TOKEN)
    POST /admin/registry   bật/tắt một model (Bearer IRT_ROUTER_ADMIN_TOKEN)

Mọi đường dẫn trừ /health cần token nội bộ trong header X-Internal-Token (xem auth.py).

Suy luận bộ đoán chạy trên MỘT luồng riêng (torch 1 luồng, RAM < 1 GB). FastAPI xếp hàng các request.
Log mỗi quyết định ra logs/YYYY-MM-DD.jsonl: băm câu hỏi (không lưu nội dung trừ khi log_text=true, khi đó che PII).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response

from .. import __version__, paths
from ..policy.engine import PolicyEngine, SlidingLatencyTracker, load_policies
from ..policy.pii import mask_pii
from ..predictor.runtime import PredictorRuntime
from ..registry.models import RegistryError, read_registry, set_enabled, write_registry_atomic
from . import auth
from .inference_queue import InferenceQueue, InferenceUnavailable
from .schemas import LatencyReport, RegistryPatch, RouteRequest, RouteResponse


def load_service_config(path: Path | None = None) -> dict[str, Any]:
    cfg = yaml.safe_load(Path(path or (paths.CONFIGS / "service.yaml")).read_text(encoding="utf-8")) or {}
    integers = ("port", "inference_capacity", "inference_timeout_ms", "inference_batch_size", "inference_batch_wait_ms")
    for k in ("host", "backend", "log_dir", "log_text", *integers):
        env = os.environ.get(f"IRT_ROUTER_{k.upper()}")
        if env is not None:
            if k in integers:
                cfg[k] = int(env)
            elif k == "log_text":
                cfg[k] = env.lower() in ("1", "true")
            else:
                cfg[k] = env
    return cfg


class RouterService:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        t0 = time.perf_counter()
        self.runtime = PredictorRuntime(backend=cfg.get("backend", "torch"))
        self.policies = load_policies()
        self.tracker = SlidingLatencyTracker(int(cfg.get("sliding_latency_window", 50)))
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="irt-router-infer")
        self.inference = InferenceQueue(
            self.worker, int(cfg.get("inference_capacity", 32)), int(cfg.get("inference_timeout_ms", 1800)),
            predict_batch=self.runtime.predict_batch, batch_size=int(cfg.get("inference_batch_size", 1)),
            batch_wait_ms=int(cfg.get("inference_batch_wait_ms", 5)),
        )
        self._build_policy()
        self.load_s = time.perf_counter() - t0
        self.log_dir = paths.ROOT / cfg.get("log_dir", "logs")
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._log_lock = threading.Lock()
        self.n_requests = 0
        self.started_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")

    def _build_policy(self) -> None:
        st = self.runtime.state
        # v3: ưu tiên token ra TRUNG BÌNH theo (model, nhóm) (trung vị làm giá ước tính thấp đi 23-51%, xem reports/v3/soat_gia.md)
        out_tok = {m: (st["by_name"][m].get("mean_out_tokens_by_group") or st["by_name"][m].get("median_out_tokens_by_group") or {})
                   for m in st["order_cheap"]}
        self.policy = PolicyEngine(self.policies, st, out_tok, self.tracker)

    def reload(self) -> dict[str, Any]:
        """Chạy trên luồng suy luận để không request nào thấy trạng thái nửa cũ nửa mới."""
        def _do():
            self.runtime.reload_registry()
            self.policies = load_policies()
            self._build_policy()
            return {"registry_version": self.runtime.registry_version, "models": self.runtime.order_cheap}
        return self.worker.submit(_do).result()

    async def route(
        self, body: dict[str, Any], headers: dict[str, str], *, deadline: float | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = {k: v for k, v in body.items() if v is not None}
        meta = dict(req.get("metadata") or {})
        for k in ("tau", "mode", "selection_rule", "candidates"):
            if k in req:
                meta.setdefault(k, req.pop(k))
        if meta:
            req["metadata"] = meta
        is_direct = req.get("model") not in (None, "", "auto")
        if not is_direct:
            txt = " ".join(str(m.get("content") or "") for m in (req.get("messages") or [])) + str(req.get("question") or "")
            if not txt.strip():
                raise ValueError("thiếu nội dung: cần 'messages' hoặc 'question' không rỗng")
            if len(txt) > int(self.cfg.get("max_question_chars", 2_000_000)):
                raise ValueError("nội dung request quá dài")
            pred = await self.inference.predict(self.runtime.predict, req, deadline=deadline)
            pol = self.policy.decide(req, pred["P"], pred["p_group"], headers, pred["do_giong"])
        else:
            pred = {"P": {}, "p_group": {}, "a": None, "b": None, "predicted_group": None, "do_giong": None}
            pol = self.policy.decide(req, None, None, headers)
        st = self.runtime.state
        out = {
            "model": pol["model"],
            "api_model": st["api_model"].get(pol["model"], pol["model"] if is_direct else None),
            "vendor": st["vendor"].get(pol["model"]),
            "direct_bypass": pol["direct_bypass"], "mode": pol["mode"], "mode_source": pol["mode_source"],
            "tau": pol["tau"], "predicted_group": pred.get("predicted_group"),
            "P": pred["P"], "p_group": pred["p_group"], "a": pred["a"], "b": pred["b"],
            "do_giong": pred["do_giong"], "ngoai_pham_vi": pol["ngoai_pham_vi"],
            "reason": pol["reason"], "fallback": pol["fallback"], "hitl_required": pol["hitl_required"],
            "fallback_chain": pol["fallback_chain"], "rejected_models": pol["rejected_models"],
            "est_latency_s": pol["est_latency_s"], "est_cost_usd": pol["est_cost_usd"],
            "max_latency_s": pol["max_latency_s"], "max_cost_usd": pol["max_cost_usd"],
            "signals": pol["signals"],
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "router_version": f"irt-router {__version__} / {self.runtime.cfg.get('exp_name')}",
            "registry_version": self.runtime.registry_version,
        }
        self._log(req, out)
        self.n_requests += 1
        return out

    def _log(self, req: dict[str, Any], out: dict[str, Any]) -> None:
        txt = " ".join(str(m.get("content") or "") for m in (req.get("messages") or [])) + str(req.get("question") or "")
        now = dt.datetime.now().astimezone()
        rec = {"ts": now.isoformat(timespec="milliseconds"), "q_sha256": hashlib.sha256(txt.encode("utf-8")).hexdigest(),
               "q_chars": len(txt), "model": out["model"], "mode": out["mode"], "tau": out["tau"],
               "fallback": out["fallback"], "hitl_required": out["hitl_required"],
               "P": {k: round(v, 6) for k, v in out["P"].items()}, "p_group": {k: round(v, 6) for k, v in out["p_group"].items()},
               "a": out["a"], "b": out["b"], "reason": out["reason"],
               "do_giong": out["do_giong"], "ngoai_pham_vi": out["ngoai_pham_vi"], "latency_ms": out["latency_ms"],
               "registry_version": out["registry_version"]}
        if self.cfg.get("log_text"):
            rec["question_masked"] = mask_pii(txt)
        with self._log_lock, (self.log_dir / f"{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def health(self) -> dict[str, Any]:
        st = self.runtime.state
        return {"status": "ok", "version": __version__, "predictor": self.runtime.cfg.get("exp_name"),
                "backend": self.cfg.get("backend", "torch"), "load_s": round(self.load_s, 2), "started_at": self.started_at,
                "n_requests": self.n_requests, "registry_version": self.runtime.registry_version,
                "order_cheap_to_expensive": self.runtime.order_cheap, "disabled_models": st["disabled"],
                "default_mode": self.policies.get("default_mode"),
                "modes_tau": {k: v["tau"] for k, v in self.policies["modes"].items()},
                "selection_rule": self.policies.get("selection_rule", "threshold"),
                "uncertainty": self.runtime.uncertainty,
                "sliding_latency": self.tracker.snapshot(), "num_threads": paths.NUM_THREADS,
                "inference": {"batch_size": self.inference.batch_size,
                              "batch_wait_ms": round(self.inference.batch_wait * 1000),
                              "batches_by_size": self.inference.batches_by_size.copy()}}


async def _wait_for_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


def create_app(cfg: dict[str, Any] | None = None) -> FastAPI:
    cfg = cfg or load_service_config()
    svc = RouterService(cfg)
    app = FastAPI(title="irt-router", version=__version__,
                  description="Chọn model LLM cho từng request bằng IRT 2PL: model rẻ nhất có P(đúng) ≥ τ.")
    app.state.service = svc
    auth.install(app, os.environ)
    admin_token = os.environ.get("IRT_ROUTER_ADMIN_TOKEN", "")

    def require_admin(authorization: str | None = Header(default=None)) -> None:
        if not admin_token:
            raise HTTPException(404, "điểm cuối admin tắt (chưa đặt IRT_ROUTER_ADMIN_TOKEN)")
        if authorization != f"Bearer {admin_token}":
            raise HTTPException(401, "token admin sai")

    @app.post("/route", response_model=RouteResponse)
    async def route(body: RouteRequest, request: Request, x_router_mode: str | None = Header(default=None),
              x_router_tau: str | None = Header(default=None),
              x_router_app_id: str | None = Header(default=None),
              x_router_max_latency_ms: str | None = Header(default=None), x_router_max_cost_usd: str | None = Header(default=None),
              x_router_allowed_providers: str | None = Header(default=None),
              x_router_selection_rule: str | None = Header(default=None),
              x_irt_deadline_unix_ms: int | None = Header(default=None, ge=0)):
        hdrs = {k: v for k, v in {"x-router-mode": x_router_mode, "x-router-tau": x_router_tau,
                                  "x-router-app-id": x_router_app_id, "x-router-max-latency-ms": x_router_max_latency_ms,
                                  "x-router-max-cost-usd": x_router_max_cost_usd,
                                  "x-router-allowed-providers": x_router_allowed_providers,
                                  "x-router-selection-rule": x_router_selection_rule}.items() if v}
        deadline = None
        if x_irt_deadline_unix_ms is not None:
            remaining_s = (x_irt_deadline_unix_ms - time.time_ns() // 1_000_000) / 1000
            if remaining_s <= 0:
                raise HTTPException(503, {"code": "IRT_DEADLINE_EXCEEDED"})
            deadline = asyncio.get_running_loop().time() + remaining_s

        routing = asyncio.create_task(svc.route(body.model_dump(exclude_none=True), hdrs, deadline=deadline))
        disconnected = asyncio.create_task(_wait_for_disconnect(request))
        try:
            await asyncio.wait((routing, disconnected), return_when=asyncio.FIRST_COMPLETED)
            if routing.done():
                return routing.result()
            disconnected.result()
            return Response(status_code=499)
        except InferenceUnavailable as exc:
            raise HTTPException(503, {"code": exc.code}) from exc
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        finally:
            routing.cancel()
            disconnected.cancel()
            await asyncio.gather(routing, disconnected, return_exceptions=True)

    @app.post("/latency")
    def latency(body: LatencyReport):
        if body.latency_s is None and body.ttfat_s is None:
            raise HTTPException(400, "cần latency_s hoặc ttfat_s")
        if body.latency_s is not None and (body.out_tokens is not None or body.timed_out):
            sliding = svc.policy.record_latency(
                body.model, body.latency_s, out_tokens=body.out_tokens, answer_chars=body.answer_chars,
                timed_out=body.timed_out)
            if sliding is None:
                raise HTTPException(404, "model không có trong sổ")
            return {"status": "ok", "model": body.model, "sliding": sliding}
        return {"status": "ok", "model": body.model, "sliding": svc.tracker.record(body.model, body.latency_s, body.ttfat_s)}

    @app.get("/health")
    def health():
        return svc.health()

    @app.get("/models")
    def models():
        reg = read_registry(svc.runtime.registry_path)
        return {"registry_version": svc.runtime.registry_version, "groups": reg["groups"],
                "models": [{k: m.get(k) for k in ("name", "api_model", "vendor", "theta", "theta_sd", "cost_per_request_usd",
                                                  "latency", "capabilities", "enabled", "source", "added_at", "gate")}
                           for m in reg["models"]]}

    @app.get("/modes")
    def modes():
        return {"default_mode": svc.policies.get("default_mode"), "modes": svc.policies["modes"]}

    @app.post("/admin/reload", dependencies=[Depends(require_admin)])
    def admin_reload():
        try:
            return {"status": "reloaded", **svc.reload()}
        except RegistryError as e:
            raise HTTPException(400, f"sổ model lỗi, giữ sổ cũ: {e}") from e

    @app.post("/admin/registry", dependencies=[Depends(require_admin)])
    def admin_registry(body: RegistryPatch):
        try:
            reg = set_enabled(read_registry(svc.runtime.registry_path), body.name, body.enabled)
            reg["updated_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
            write_registry_atomic(svc.runtime.registry_path, reg, groups=reg["groups"])
            return {"status": "ok", **svc.reload()}
        except RegistryError as e:
            raise HTTPException(400, str(e)) from e

    return app


def main() -> None:
    import uvicorn

    cfg = load_service_config()
    uvicorn.run(create_app(cfg), host=cfg.get("host", "127.0.0.1"), port=int(cfg.get("port", 8090)), log_level="info")


if __name__ == "__main__":
    main()
