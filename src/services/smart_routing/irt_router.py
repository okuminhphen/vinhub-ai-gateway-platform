"""Router IRT v3: bộ chọn model cho request model="auto" (thay Jev).

Luồng (cùng chữ ký route() mà Gateway gọi):
  1. Trích metadata request, lấy catalog, lọc cứng (quyền, guardrail, circuit, tools, context, ngân sách).
  2. Chỉ giữ model thuộc các provider của router (ROUTER_PROVIDER_IDS: mỗi hãng một provider, Gateway gọi
     thẳng API của hãng bằng key riêng) VÀ có trong sổ của router (GET /health: thứ tự giá, model tắt;
     GET /models: tên API). Khớp theo tên API = models.model_name. Hãng chưa có key thì Gateway không nạp
     model của hãng đó nên router không chọn tới.
  3. POST {ROUTER_URL}/route với cả hội thoại (đã che PII) và `candidates` = tên API các model hợp lệ.
     Router v3 tự chọn (P hiệu chỉnh isotonic, quy tắc P − λ × giá theo từng câu, chế độ suy từ policy) và
     trả `model` + `fallback_chain`, chỉ trong các model đã gửi.
  4. Gateway chạy model được chọn; lỗi thì chạy lần lượt theo `fallback_chain` của router.
  Kết quả tool gửi lại (message cuối là tool): giữ model đã gọi tool, không hỏi router; người dùng hỏi câu
  mới thì định tuyến lại. Dấu model nằm trong ID tool call nên không cần lưu trạng thái.
  5. Router không trả lời: ROUTER_DEFAULT_MODEL trước, rồi các model còn lại theo giá/độ trễ.

Chế độ router: ROUTER_MODE nếu đặt; không thì theo chiến lược của policy: cost_optimized → tiet_kiem,
quality_optimized → dam_bao, còn lại → can_bang. Policy đặt min_selection_probability thì router dùng quy tắc ngưỡng với τ đó;
max_estimated_cost_usd chuyển thành trần giá mỗi request của router.

Dịch vụ router: thư mục router/ của repo này (Docker, cổng 8090).
Thêm model mới: đăng ký θ ở router (`irt-router add-model`, router/docs/them_model_moi.md) rồi thêm model cùng
tên API vào provider đúng hãng (irt_openai, irt_google, irt_anthropic, irt_deepseek, irt_alibaba). Danh sách của router được đọc lại sau mỗi ROUTER_CATALOG_TTL_S giây.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Collection, Iterable
from datetime import datetime
from hashlib import sha256
from typing import Any

import httpx

from src.models.f02 import ChatMessage, RoutingMode, ToolCall
from src.models.routing import RoutingAttempt
from src.services.internal_auth import HEADER, ROUTER, TokenSigner
from src.services.smart_routing.candidate_filter import estimate_request_cost_usd, filter_candidates
from src.services.smart_routing.contracts import (
    DecisionDetail,
    ExcludedCandidate,
    FinalRoutingDecision,
    ModelCapabilityProfile,
    RequestMetadata,
    SmartRoutingObjective,
)
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.policy_engine import rank_candidates
from src.services.smart_routing.request_extractor import extract_request_metadata
from src.services.smart_routing.router import NoEligibleModelError  # dùng chung lớp lỗi mà Gateway bắt

STRATEGY = "irt_router_v3"
# Provider của các model router chọn được (migration 027): mỗi hãng một provider, gọi thẳng API của hãng.
ROUTER_PROVIDER_IDS: tuple[str, ...] = ("irt_openai", "irt_google", "irt_anthropic", "irt_deepseek", "irt_alibaba")
MODE_BY_STRATEGY = {
    "cost_optimized": "tiet_kiem",
    "quality_optimized": "dam_bao",
    "balanced": "can_bang",
    "latency_optimized": "can_bang",
    "custom": "can_bang",
}


MAX_PENDING_REPORTS = 100
_LOOP_TAG = re.compile(r"gw_([0-9a-f]{12})_")


def _model_tag(model_id: str) -> str:
    return sha256(model_id.encode()).hexdigest()[:12]


def tag_tool_calls(calls: tuple[ToolCall, ...], model_id: str) -> tuple[ToolCall, ...]:
    """Gắn dấu của model vào đầu ID tool call để request mang kết quả tool quay lại đúng model đó.

    Dấu là hash nên không lộ tên model; phần ID gốc giữ nguyên vì Gemini để chữ ký suy luận trong đó.
    """
    return tuple(call.model_copy(update={"id": f"gw_{_model_tag(model_id)}_{call.id}"}) for call in calls)


def tool_loop_tag(messages: list[ChatMessage]) -> str | None:
    """Dấu model của vòng tool đang dở: message cuối là kết quả tool. Có câu hỏi mới thì None."""
    last = messages[-1] if messages else None
    match = _LOOP_TAG.match(last.tool_call_id or "") if last is not None and last.role == "tool" else None
    return match.group(1) if match else None


def irt_mode_for(objective: SmartRoutingObjective, override: str | None) -> str:
    return override or MODE_BY_STRATEGY.get(objective.strategy, "can_bang")


def _fallback_order(eligible: tuple[str, ...], preferred: tuple[str, ...]) -> tuple[str, ...]:
    ordered = tuple(model for model in preferred if model in eligible)
    return (*ordered, *(model for model in eligible if model not in ordered))


logger = logging.getLogger(__name__)


class IrtRouterError(Exception):
    """Router không dùng được cho request này (lỗi mạng, mã lỗi, dữ liệu lạ)."""


class IrtRouterClient:
    """Gọi dịch vụ router v3. Sổ model lấy từ GET /health + GET /models, đọc lại sau `catalog_ttl_s` giây."""

    def __init__(self, base_url: str, *, timeout_s: float = 2.0, mode: str | None = None,
                 catalog_ttl_s: float = 60.0, transport: httpx.AsyncBaseTransport | None = None,
                 signer: TokenSigner | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.mode = (mode or "").strip() or None
        self.catalog_ttl_s = catalog_ttl_s
        self._signer = signer
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=timeout_s, transport=transport)
        self._catalog: tuple[tuple[str, ...], dict[str, str]] | None = None
        self._catalog_at = 0.0

    async def aclose(self) -> None:
        await self._client.aclose()

    async def health(self) -> dict[str, Any]:
        """Kiểm tra trạng thái dịch vụ router IRT (GET /health)."""
        return await self._get_json("GET", "/health")

    async def _get_json(
        self, method: str, path: str, *, headers: dict[str, str] | None = None, **kwargs: Any,
    ) -> dict[str, Any]:
        if self._signer is not None:
            headers = {**(headers or {}), HEADER: self._signer.sign(ROUTER)}
        try:
            resp = await self._client.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise IrtRouterError(type(exc).__name__) from None
        if path == "/route" and resp.status_code == 503:
            try:
                error = resp.json()
            except ValueError:
                error = None
            detail = error.get("detail") if isinstance(error, dict) else None
            code = detail.get("code") if isinstance(detail, dict) else None
            if code in ("IRT_OVERLOADED", "IRT_DEADLINE_EXCEEDED"):
                raise IrtRouterError(code)
        if resp.status_code != 200:
            raise IrtRouterError(f"HTTP {resp.status_code}")
        try:
            body = resp.json()
        except ValueError:
            raise IrtRouterError("invalid_json") from None
        if not isinstance(body, dict):
            raise IrtRouterError("invalid_json")
        return body

    async def catalog(self) -> tuple[tuple[str, ...], dict[str, str]]:
        """(model router chọn được, rẻ → đắt), {tên trong sổ router: tên API}."""
        fresh = self._catalog is not None and time.monotonic() - self._catalog_at < self.catalog_ttl_s
        if fresh:
            assert self._catalog is not None
            return self._catalog
        try:
            health = await self._get_json("GET", "/health")
            order = health.get("order_cheap_to_expensive")
            disabled = health.get("disabled_models") or []
            if not isinstance(order, list) or not isinstance(disabled, list):
                raise IrtRouterError("invalid_health")
            registry = (await self._get_json("GET", "/models")).get("models")
            if not isinstance(registry, list):
                raise IrtRouterError("invalid_models")
        except IrtRouterError:
            if self._catalog is not None:  # router tạm lỗi: dùng danh sách cũ, thử lại lần sau
                return self._catalog
            raise
        api_map: dict[str, str] = {}
        for entry in registry:
            if not isinstance(entry, dict) or entry.get("enabled") is False:
                continue
            name, api = entry.get("name"), entry.get("api_model")
            if isinstance(name, str) and isinstance(api, str) and api:
                api_map[name] = api
        off = set(disabled)
        names = tuple(m for m in order if m in api_map and m not in off)
        self._catalog, self._catalog_at = (names, api_map), time.monotonic()
        return self._catalog

    async def decide(
        self,
        messages: list[dict[str, Any]],
        candidates: list[str],
        *,
        mode: str | None = None,
        tau: float | None = None,
        max_cost_usd: float | None = None,
        max_latency_ms: int | None = None,
        deadline_unix_ms: int | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Quyết định của router (chỉ trong `candidates`) và độ trễ gọi router (ms)."""
        payload: dict[str, Any] = {"model": "auto", "messages": messages, "candidates": candidates}
        if tools:
            payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        if response_format:
            payload["response_format"] = response_format
        mode = mode or self.mode
        if mode:
            payload["mode"] = mode
        if tau is not None:
            payload["tau"] = tau
        metadata = {
            key: value for key, value in (("max_cost_usd", max_cost_usd), ("max_latency_ms", max_latency_ms))
            if value is not None
        }
        if metadata:
            payload["metadata"] = metadata
        headers = {"X-IRT-Deadline-Unix-Ms": str(deadline_unix_ms)} if deadline_unix_ms is not None else None
        started = time.perf_counter()
        out = await self._get_json("POST", "/route", json=payload, headers=headers)
        latency_ms = int((time.perf_counter() - started) * 1000)
        if not isinstance(out.get("model"), str) or not isinstance(out.get("P"), dict) \
                or not isinstance(out.get("fallback_chain", []), list):
            raise IrtRouterError("invalid_route_response")
        return out, latency_ms


    async def report_latency(self, report: dict[str, Any]) -> None:
        await self._get_json("POST", "/latency", json=report)


def _router_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    """Hội thoại gửi router, đã che PII (router có thể chạy ở máy khác)."""
    from src.services.prompt_routing import map_message, redact_pii  # tránh vòng import lúc nạp gói smart_routing

    return [map_message(m, redact_pii).wire() for m in messages]


def _router_options(
    tools: list[dict[str, Any]] | None, response_format: dict[str, Any] | None,
    tool_choice: str | dict[str, Any] | None,
) -> dict[str, Any]:
    from src.services.prompt_routing import map_json_strings, redact_pii

    return {
        "tools": map_json_strings(tools, redact_pii), "response_format": map_json_strings(response_format, redact_pii),
        "tool_choice": tool_choice,
    }


class IrtRouter:
    """Bộ chọn model của Gateway cho request model="auto"."""

    def __init__(
        self,
        registry: DynamicModelRegistry,
        client: IrtRouterClient,
        *,
        default_model: str = "",
        provider_ids: Collection[str] = ROUTER_PROVIDER_IDS,
    ):
        self.registry = registry
        self.client = client
        self.default_model = default_model.strip()
        self.provider_ids = frozenset(provider_ids)
        self._api_names: dict[str, str] = {}
        self._reports: set[asyncio.Task[None]] = set()

    def report_attempts(self, attempts: Iterable[RoutingAttempt], answer_chars: int = 0) -> None:
        """Báo router thời gian thật của từng lượt gọi model. Chạy nền: lỗi ở đây không ảnh hưởng câu trả lời."""
        reports = []
        for attempt in attempts:
            name = self._api_names.get(attempt.model_id)
            timed_out = attempt.outcome == "timeout"
            if name is None or attempt.simulated or not (timed_out or (attempt.outcome == "success" and attempt.usage)):
                continue
            reports.append({
                "model": name, "latency_s": max(attempt.ended_ms - attempt.started_ms, 1) / 1000, "timed_out": timed_out,
                "out_tokens": attempt.usage.completion_tokens if attempt.usage and not timed_out else None,
                "answer_chars": None if timed_out else answer_chars,
            })
        if not reports or len(self._reports) >= MAX_PENDING_REPORTS:
            return
        task = asyncio.create_task(self._send_reports(reports))
        self._reports.add(task)
        task.add_done_callback(self._reports.discard)

    async def _send_reports(self, reports: list[dict[str, Any]]) -> None:
        for report in reports:
            try:
                await self.client.report_latency(report)
            except IrtRouterError as exc:
                logger.warning("IRT latency report failed (model=%s, reason=%s)", report["model"], exc)

    async def drain_latency_reports(self) -> None:
        await asyncio.gather(*self._reports)

    async def route(
        self,
        *,
        request_id: str,
        application_id: str,
        messages: list[ChatMessage],
        objective: SmartRoutingObjective,
        policy_version: str | None = None,
        allow_external_egress: bool = True,
        blocked_model_ids: Collection[str] = (),
        circuit_open_providers: Collection[str] = (),
        available_provider_ids: Collection[str] | None = None,
        catalog: list | None = None,
        available_model_ids: Collection[str] | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
        expected_output_tokens: int | None = None,
        max_latency_ms: int | None = None,
        stream: bool = False,
        has_images: bool = False,
        has_audio: bool = False,
        at: datetime | None = None,
        level: RoutingMode | None = None,
    ) -> FinalRoutingDecision:
        req_meta = extract_request_metadata(
            request_id=request_id, application_id=application_id, messages=messages, tools=tools,
            response_format=response_format, max_output_tokens=max_output_tokens,
            expected_output_tokens=expected_output_tokens, stream=stream,
            has_images=has_images, has_audio=has_audio,
        )
        all_profiles = self.registry.list_profiles(include_disabled=True, at=at) if catalog is None else [
            self.registry.resolver.resolve_profile(model, provider, at=at,
                performance=self.registry.performance_by_model.get(model.id)) for provider, model in catalog
        ]
        filtered = filter_candidates(
            all_profiles, req_meta, objective,
            allow_external_egress=allow_external_egress, blocked_model_ids=blocked_model_ids,
            circuit_open_providers=circuit_open_providers, available_provider_ids=available_provider_ids,
            available_model_ids=available_model_ids,
        )
        excluded = list(filtered.excluded_models)
        eligible: list[ModelCapabilityProfile] = []
        for profile in filtered.eligible_models:
            if profile.provider_id in self.provider_ids:
                eligible.append(profile)
            else:
                excluded.append(ExcludedCandidate(model_id=profile.model_id, reason="not_in_router_model_list"))
        if not eligible:
            raise NoEligibleModelError(
                "No model of the router's list satisfies the request and application policy constraints.",
                excluded_models=tuple(excluded),
            )
        eligible_ids = tuple(p.model_id for p in eligible)
        self._api_names.update((p.model_id, p.model_name) for p in eligible)
        if tag := tool_loop_tag(messages):
            kept = next((p for p in eligible if _model_tag(p.model_id) == tag), None)
            if kept is not None:
                return self._tool_loop(req_meta, objective, kept, tuple(eligible), tuple(excluded), policy_version)
        if len(eligible) == 1:
            return self._single_candidate(req_meta, eligible[0], tuple(excluded), policy_version)

        by_api: dict[str, ModelCapabilityProfile] = {}
        for profile in eligible:
            by_api.setdefault(profile.model_name, profile)

        reasons: list[str] = [f"{len(eligible)} eligible models of the router's list after hard filters"]
        # ROUTER_MODE (nếu đặt) thắng; không thì suy từ chiến lược của policy.
        # Người dùng chọn mức độ cho riêng request này thì mức đó thắng, kể cả ngưỡng τ của policy.
        mode = level or irt_mode_for(objective, self.client.mode)
        tau = objective.min_selection_probability if level is None else None
        deadline_unix_ms = time.time_ns() // 1_000_000 + int(self.client.timeout_s * 1000)
        try:
            async with asyncio.timeout(self.client.timeout_s):
                order_cheap, api_map = await self.client.catalog()
                known = [name for name in order_cheap if api_map.get(name) in by_api]
                known_api = {api_map[n] for n in known}
                for profile in eligible:
                    if profile.model_name not in known_api:
                        excluded.append(ExcludedCandidate(model_id=profile.model_id, reason="unknown_to_router"))
                if not known:
                    raise IrtRouterError("no_eligible_model_known_to_router")
                if len(known) == 1:
                    return self._single_candidate(req_meta, by_api[api_map[known[0]]], tuple(excluded), policy_version)

                out, latency_ms = await self.client.decide(
                    _router_messages(messages), [api_map[n] for n in known], mode=mode, tau=tau,
                    max_cost_usd=float(objective.max_estimated_cost_usd) if objective.max_estimated_cost_usd is not None else None,
                    max_latency_ms=max_latency_ms,
                    deadline_unix_ms=deadline_unix_ms,
                    **_router_options(tools, response_format, tool_choice),
                )
            chain_names = [out["model"], *(n for n in out.get("fallback_chain", []) if n != out["model"])]
            chain = [n for n in dict.fromkeys(chain_names) if n in known]
            if not chain or chain[0] != out["model"]:
                raise IrtRouterError("router_picked_unknown_model")
            # Model hợp lệ mà router không đưa vào chuỗi (ví dụ bị loại vì trần giá) vẫn được thử sau cùng.
            chain += [n for n in known if n not in chain]
            probs = {str(k): float(v) for k, v in out["P"].items()}
        except (TimeoutError, IrtRouterError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, TimeoutError):
                reason = "IRT_DEADLINE_EXCEEDED"
            else:
                reason = str(exc) if isinstance(exc, IrtRouterError) else type(exc).__name__
            logger.warning(
                "IRT router unavailable (request_id=%s, application_id=%s, reason=%s); falling back to default model",
                request_id,
                application_id,
                reason,
            )
            return self._router_down(req_meta, objective, tuple(eligible), eligible_ids, tuple(excluded),
                                     policy_version, reasons + [f"IRT router unavailable ({reason})"])

        chosen = chain[0]
        selected = by_api[api_map[chosen]]
        fallbacks = _fallback_order(tuple(by_api[api_map[n]].model_id for n in chain[1:]), objective.explicit_fallback_models)
        candidate_probs = {by_api[api_map[n]].model_id: round(probs[n], 6) for n in known if n in probs}
        used_mode = str(out.get("mode") or mode)
        used_tau = out.get("tau")
        reasons.append(f"IRT router v3 scored {len(known)} models, mode={used_mode}")
        if max_latency_ms is not None:
            reasons.append(f"Provider attempt time limit: {max_latency_ms} ms")
        reasons.append(str(out.get("reason") or "")[:300] or "Router decision")
        if objective.explicit_fallback_models and fallbacks and fallbacks[0] in objective.explicit_fallback_models:
            reasons.append("On error: prefer the policy’s eligible fallback models")
        else:
            reasons.append("On error: next model in the router's fallback chain")
        p_chosen = probs.get(chosen)
        return FinalRoutingDecision(
            request_id=request_id,
            application_id=application_id,
            strategy=f"{STRATEGY}:{used_mode}" + (f":tau={float(used_tau):g}" if tau is not None and used_tau is not None else ""),
            selected_model=selected.model_id,
            selected_provider=selected.provider_id,
            fallback_models=fallbacks,
            decision=DecisionDetail(
                source="irt_router",
                selection_probability=round(min(max(p_chosen, 0.0), 1.0), 6) if p_chosen is not None else None,
                candidate_probabilities=candidate_probs,
                candidate_count=len(known),
                eligible_models=eligible_ids,
                policy_version=policy_version,
                estimated_cost_usd=estimate_request_cost_usd(selected, req_meta),
                predicted_latency_ms=selected.performance.average_latency_ms,
                measured_quality_score=selected.performance.quality_score,
                routing_cost_usd=None,
            ),
            decision_reasons=tuple(reasons),
            excluded_models=tuple(excluded),
            routing_latency_ms=latency_ms,
            status="success",
        )

    @staticmethod
    def _tool_loop(
        req_meta: RequestMetadata,
        objective: SmartRoutingObjective,
        kept: ModelCapabilityProfile,
        eligible: tuple[ModelCapabilityProfile, ...],
        excluded: tuple[ExcludedCandidate, ...],
        policy_version: str | None,
    ) -> FinalRoutingDecision:
        """Kết quả tool của việc đang dở: giữ model đã gọi tool; model đó lỗi thì xếp theo giá/độ trễ."""
        others = tuple(
            c.profile.model_id for c in rank_candidates(eligible, req_meta, objective)
            if c.profile.model_id != kept.model_id
        )
        return FinalRoutingDecision(
            request_id=req_meta.request_id,
            application_id=req_meta.application_id,
            strategy=f"{STRATEGY}:tool_loop",
            selected_model=kept.model_id,
            selected_provider=kept.provider_id,
            fallback_models=_fallback_order(others, objective.explicit_fallback_models),
            decision=DecisionDetail(
                source="tool_loop",
                candidate_count=1,
                eligible_models=tuple(p.model_id for p in eligible),
                policy_version=policy_version,
                estimated_cost_usd=estimate_request_cost_usd(kept, req_meta),
                predicted_latency_ms=kept.performance.average_latency_ms,
                measured_quality_score=kept.performance.quality_score,
            ),
            decision_reasons=("Tool results continue an unfinished task; kept the model that made the call",),
            excluded_models=excluded,
            status="success",
        )

    @staticmethod
    def _single_candidate(
        req_meta: RequestMetadata,
        selected: ModelCapabilityProfile,
        excluded: tuple[ExcludedCandidate, ...],
        policy_version: str | None,
    ) -> FinalRoutingDecision:
        return FinalRoutingDecision(
            request_id=req_meta.request_id,
            application_id=req_meta.application_id,
            strategy=f"{STRATEGY}:single_candidate",
            selected_model=selected.model_id,
            selected_provider=selected.provider_id,
            fallback_models=(),
            decision=DecisionDetail(
                source="single_candidate",
                candidate_count=1,
                eligible_models=(selected.model_id,),
                policy_version=policy_version,
                estimated_cost_usd=estimate_request_cost_usd(selected, req_meta),
                predicted_latency_ms=selected.performance.average_latency_ms,
                measured_quality_score=selected.performance.quality_score,
            ),
            decision_reasons=("Only one model satisfied the routing constraints",),
            excluded_models=excluded,
            status="success",
        )

    def _router_down(
        self,
        req_meta: RequestMetadata,
        objective: SmartRoutingObjective,
        eligible: tuple[ModelCapabilityProfile, ...],
        eligible_ids: tuple[str, ...],
        excluded: tuple[ExcludedCandidate, ...],
        policy_version: str | None,
        reasons: list[str],
    ) -> FinalRoutingDecision:
        """Router không trả lời: model mặc định trước, rồi các model còn lại theo giá/độ trễ."""
        ranked = [c.profile for c in rank_candidates(eligible, req_meta, objective)]
        default = next(
            (p for p in eligible if self.default_model and self.default_model in (p.model_id, p.model_name)),
            None,
        )
        if default is not None:
            ranked = [default, *(p for p in ranked if p.model_id != default.model_id)]
            reasons.append(f"Used ROUTER_DEFAULT_MODEL {default.model_id}")
        else:
            reasons.append("Default model not eligible; used cost/latency ranking")
        selected = ranked[0]
        return FinalRoutingDecision(
            request_id=req_meta.request_id,
            application_id=req_meta.application_id,
            strategy=f"{STRATEGY}:router_unavailable",
            selected_model=selected.model_id,
            selected_provider=selected.provider_id,
            fallback_models=_fallback_order(tuple(p.model_id for p in ranked[1:]), objective.explicit_fallback_models),
            decision=DecisionDetail(
                source="deterministic_fallback",
                candidate_count=len(eligible),
                eligible_models=eligible_ids,
                policy_version=policy_version,
                estimated_cost_usd=estimate_request_cost_usd(selected, req_meta),
                predicted_latency_ms=selected.performance.average_latency_ms,
                measured_quality_score=selected.performance.quality_score,
            ),
            decision_reasons=tuple(reasons),
            excluded_models=excluded,
            routing_latency_ms=0,
            status="fallback",
        )
