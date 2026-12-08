"""Router IRT v1: bộ chọn model duy nhất cho request model="auto" (đã gỡ Jev).

Luồng (cùng chữ ký route() mà Gateway gọi):
  1. Trích metadata request, lấy catalog, lọc cứng (quyền, guardrail, circuit, tools, context, ngân sách).
  2. Chỉ giữ model thuộc provider của router (mặc định `llm_gateway`) VÀ có trong danh sách của
     router (GET /health lấy thứ tự giá và model tắt, GET /models lấy tên API; khớp theo tên API =
     models.model_name). Model cũ (openai/gemini/groq) không bao giờ được chọn.
  3. POST {ROUTER_URL}/route với cả hội thoại (đã che PII) lấy P(đúng) của từng model.
  4. Xếp chuỗi theo đúng quy tắc của router, lặp lại sau mỗi model bị loại:
        model rẻ nhất có P >= τ; không còn model nào đạt thì model P cao nhất (hòa chọn rẻ hơn).
     Model #1 chạy trước; lỗi thì Gateway bỏ model đó và chạy model kế tiếp trong chuỗi.
     P không đổi khi bỏ một model, nên tính chuỗi một lần là đủ (không gọi lại router).
  5. Router không trả lời: ROUTER_DEFAULT_MODEL trước, rồi các model còn lại của router theo giá/độ trễ.

Dịch vụ router: repo irt-router (github.com/devouring-blade/irt-router), chạy bằng Docker cổng 8090.
Thêm model mới: đăng ký θ ở router (`irt-router add-model`, xem docs/them_model_moi.md của repo đó) rồi thêm model cùng tên API vào catalog
provider `llm_gateway`. Danh sách của router được đọc lại sau mỗi ROUTER_CATALOG_TTL_S giây,
nên không cần khởi động lại gateway.
"""

from __future__ import annotations

import time
from collections.abc import Collection
from datetime import datetime
from typing import Any

import httpx

from src.models.f02 import ChatMessage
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

STRATEGY = "irt_router_v1"
ROUTER_PROVIDER_ID = "llm_gateway"


class NoEligibleModelError(Exception):
    def __init__(self, message: str, excluded_models: tuple[Any, ...] = ()):
        super().__init__(message)
        self.excluded_models = excluded_models


class IrtRouterError(Exception):
    """Router v1 không dùng được cho request này (lỗi mạng, mã lỗi, dữ liệu lạ)."""


class IrtRouterClient:
    """Gọi dịch vụ router v1. Danh sách model lấy từ GET /health + GET /models, đọc lại sau `catalog_ttl_s` giây."""

    def __init__(self, base_url: str, *, timeout_s: float = 2.0, tau: float | None = None,
                 catalog_ttl_s: float = 60.0, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.tau = tau
        self.catalog_ttl_s = catalog_ttl_s
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=timeout_s, transport=transport)
        self._catalog: tuple[tuple[str, ...], dict[str, str]] | None = None
        self._catalog_at = 0.0

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get_json(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            resp = await self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise IrtRouterError(type(exc).__name__) from None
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
        """(model router được phép chọn, từ rẻ đến đắt), {tên router: tên API}.

        GET /health cho thứ tự rẻ -> đắt và model đang tắt; GET /models cho tên API và cờ enabled.
        """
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

    async def score(
        self,
        messages: list[dict[str, str]],
        tau: float | None,
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> tuple[dict[str, float], float, int]:
        """P(đúng) của từng model router biết, τ đã dùng, độ trễ (ms).

        Gửi cả hội thoại kiểu OpenAI: router ghép system + lượt trước + câu hỏi cuối và đặc trưng tools
        đúng như lúc train.
        """
        payload: dict[str, Any] = {"model": "auto", "messages": messages}
        if tools:
            payload["tools"] = tools
        if response_format:
            payload["response_format"] = response_format
        tau = tau if tau is not None else self.tau
        if tau is not None:
            payload["tau"] = tau
        started = time.perf_counter()
        out = await self._get_json("POST", "/route", json=payload)
        latency_ms = int((time.perf_counter() - started) * 1000)
        probs, used_tau = out.get("P"), out.get("tau")
        if not isinstance(probs, dict) or not isinstance(used_tau, int | float):
            raise IrtRouterError("invalid_route_response")
        try:
            clean = {str(k): float(v) for k, v in probs.items()}
        except (TypeError, ValueError):
            raise IrtRouterError("invalid_route_response") from None
        return clean, float(used_tau), latency_ms


def _router_messages(messages: list[ChatMessage]) -> list[dict[str, str]]:
    """Hội thoại gửi router, đã che PII (router có thể chạy ở máy khác)."""
    from src.services.prompt_routing import redact_pii  # tránh vòng import lúc nạp gói smart_routing

    return [{"role": m.role, "content": redact_pii(m.content)} for m in messages]


def pick_by_threshold(probs: dict[str, float], tau: float, order_cheap: tuple[str, ...]) -> tuple[str, bool]:
    """Đúng quy tắc của router v1: rẻ nhất có P >= τ; không ai đạt thì P cao nhất (hòa chọn rẻ hơn)."""
    for name in order_cheap:
        if probs[name] >= tau:
            return name, False
    best = order_cheap[0]
    for name in order_cheap[1:]:
        if probs[name] > probs[best]:
            best = name
    return best, True


def chain_by_threshold(probs: dict[str, float], tau: float, order_cheap: tuple[str, ...]) -> list[str]:
    """Thứ tự thử model: áp quy tắc chọn, bỏ model vừa chọn, áp lại trên phần còn lại."""
    remaining = list(order_cheap)
    chain: list[str] = []
    while remaining:
        name, _ = pick_by_threshold(probs, tau, tuple(remaining))
        chain.append(name)
        remaining.remove(name)
    return chain


class IrtRouter:
    """Bộ chọn model của Gateway cho request model="auto"."""

    def __init__(
        self,
        registry: DynamicModelRegistry,
        client: IrtRouterClient,
        *,
        default_model: str = "",
        provider_id: str = ROUTER_PROVIDER_ID,
    ):
        self.registry = registry
        self.client = client
        self.default_model = default_model.strip()
        self.provider_id = provider_id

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
        available_model_ids: Collection[str] | None = None,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_output_tokens: int | None = None,
        stream: bool = False,
        has_images: bool = False,
        has_audio: bool = False,
        at: datetime | None = None,
    ) -> FinalRoutingDecision:
        req_meta = extract_request_metadata(
            request_id=request_id, application_id=application_id, messages=messages, tools=tools,
            response_format=response_format, max_output_tokens=max_output_tokens, stream=stream,
            has_images=has_images, has_audio=has_audio,
        )
        all_profiles = self.registry.list_profiles(include_disabled=True, at=at)
        filtered = filter_candidates(
            all_profiles, req_meta, objective,
            allow_external_egress=allow_external_egress, blocked_model_ids=blocked_model_ids,
            circuit_open_providers=circuit_open_providers, available_provider_ids=available_provider_ids,
            available_model_ids=available_model_ids,
        )
        excluded = list(filtered.excluded_models)
        eligible: list[ModelCapabilityProfile] = []
        for profile in filtered.eligible_models:
            if profile.provider_id == self.provider_id:
                eligible.append(profile)
            else:
                excluded.append(ExcludedCandidate(model_id=profile.model_id, reason="not_in_router_model_list"))
        if not eligible:
            raise NoEligibleModelError(
                "No model of the router's list satisfies the request and application policy constraints.",
                excluded_models=tuple(excluded),
            )
        eligible_ids = tuple(p.model_id for p in eligible)
        by_name: dict[str, ModelCapabilityProfile] = {}
        for profile in eligible:
            by_name.setdefault(profile.model_name, profile)

        reasons: list[str] = [f"{len(eligible)} eligible models of the router's list after hard filters"]
        try:
            order_cheap, api_map = await self.client.catalog()
            known = tuple(name for name in order_cheap if api_map.get(name) in by_name)
            for profile in eligible:
                if profile.model_name not in {api_map.get(n) for n in known}:
                    excluded.append(ExcludedCandidate(model_id=profile.model_id, reason="unknown_to_router"))
            if not known:
                raise IrtRouterError("no_eligible_model_known_to_router")
            probs, tau, latency_ms = await self.client.score(
                _router_messages(messages), objective.min_selection_probability,
                tools=tools, response_format=response_format,
            )
            if any(name not in probs for name in known):
                raise IrtRouterError("invalid_route_response")
        except IrtRouterError as exc:
            return self._router_down(req_meta, objective, tuple(eligible), eligible_ids, tuple(excluded),
                                     policy_version, reasons + [f"IRT router unavailable ({exc})"])

        chain = chain_by_threshold(probs, tau, known)
        chosen, below_tau = chain[0], probs[chain[0]] < tau
        selected = by_name[api_map[chosen]]
        fallbacks = tuple(by_name[api_map[n]].model_id for n in chain[1:])
        candidate_probs = {by_name[api_map[n]].model_id: round(probs[n], 6) for n in known}
        reasons.append(f"IRT router v1 scored {len(known)} models, tau={tau:g}")
        reasons.append(
            f"No model reached tau; picked highest P={probs[chosen]:.3f}" if below_tau
            else f"Cheapest model with P>=tau (P={probs[chosen]:.3f})"
        )
        reasons.append("On error: next model by the same rule without the failed one")
        return FinalRoutingDecision(
            request_id=request_id,
            application_id=application_id,
            strategy=f"{STRATEGY}:tau={tau:g}",
            selected_model=selected.model_id,
            selected_provider=selected.provider_id,
            fallback_models=fallbacks,
            decision=DecisionDetail(
                source="irt_router",
                selection_probability=round(probs[chosen], 6),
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
            fallback_models=tuple(p.model_id for p in ranked[1:]),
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
