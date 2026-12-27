"""Shared Gateway and Playground entry point for the F01 router and F04 trace store."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import chain
from uuid import uuid4

from src.models.f02 import ROUTING_LEVELS, CallerContext, ChatMessage, CompletionOptions, RoutingMode, ToolCall
from src.models.guardrail import GuardrailPolicySnapshot
from src.models.observability import (
    CacheBypassReason,
    Classification,
    ExperimentAttribution,
    RequestAttempt,
    RequestTrace,
    RoutingMetadata,
    SafetyFlag,
)
from src.models.policy import PolicySnapshot as F03PolicySnapshot
from src.models.routing import CallerContext as RouterCaller
from src.models.routing import PolicySnapshot, RoutingTrace
from src.services.guardrail_engine import (
    UNTRUSTED_ROLES,
    apply_egress_to_routing_policy,
    evaluate_app_input,
    evaluate_app_output,
    evaluate_app_tool_calls,
)
from src.services.langfuse_telemetry import TelemetryExporter
from src.services.live_demo import FAULT_TAG
from src.services.observability import (
    TraceConflictError,
    TraceStore,
    TraceWriteError,
    VersionedPricing,
    classifier_call,
)
from src.services.playground import RoutingError
from src.services.prompt_classifier import PromptClassifier
from src.services.prompt_routing import (
    DEFAULT_CLASSIFIER_TIMEOUT_MS,
    DEFAULT_CONFIDENCE_THRESHOLD,
    ModelProvider,
    MonotonicClock,
    PolicySource,
    PromptRouter,
    ProviderCircuitBreaker,
    contains_pii,
    redact_pii,
)
from src.services.prompt_safety import PROMPT_INJECTION_FLAG, detect_prompt_injection
from src.services.response_cache import STORE_ERRORS, CachedResponse, ResponseCache
from src.services.smart_routing.contracts import FinalRoutingDecision, SmartRoutingObjective
from src.services.smart_routing.irt_router import IrtRouter, tag_tool_calls
from src.services.smart_routing.request_extractor import DEFAULT_EXPECTED_OUTPUT_TOKENS
from src.services.smart_routing.router import NoEligibleModelError, SmartRouter

logger = logging.getLogger(__name__)

_ERRORS = {
    "access_denied": (403, "FORBIDDEN"),
    "invalid_prompt": (400, "VALIDATION_ERROR"),
    "no_route": (503, "NO_ROUTE"),
    "request_deadline": (504, "GATEWAY_TIMEOUT"),
    "provider_error": (502, "PROVIDER_ERROR"),
    "output_token_limit": (502, "OUTPUT_TOKEN_LIMIT"),
    "empty_completion": (502, "EMPTY_COMPLETION"),
}
_ROUTING_REASONS = {
    "llm": "Small LLM classification",
    "llm_low_confidence": "Low classifier confidence; policy safe route",
    "rubric": "Difficulty-based routing",
    "policy_uncertain": "Policy default for uncertain prompt",
    "explicit": "Model specified by caller",
}


@dataclass(frozen=True)
class RequestRouting:
    policy: PolicySnapshot
    providers: Mapping[str, ModelProvider]
    pricing: VersionedPricing
    cache_policy: F03PolicySnapshot | None = None
    activation_id: str | None = None
    preview: bool = False
    policy_name: str | None = None
    config_hash: str | None = None
    experiment: ExperimentAttribution | None = None
    guardrails: tuple[GuardrailPolicySnapshot, ...] = ()
    smart_routing: SmartRoutingObjective | None = None
    requested_output_tokens: int | None = None
    attempt_timeout_ms: int | None = None
    catalog: list | None = None
    options: CompletionOptions | None = None

    @property
    def smart_objective(self) -> SmartRoutingObjective | None:
        return self.smart_routing or (self.cache_policy.smart_routing if self.cache_policy else None)


def no_route_error(exc: NoEligibleModelError, *, include_models: bool) -> tuple[str, dict]:
    """Thông điệp và `details` của NO_ROUTE: chỉ mã lý do, không có nội dung prompt.

    Danh sách model chỉ dành cho dashboard; Gateway key chỉ nhận phần đếm theo mã lý do.
    """
    counts: dict[str, int] = {}
    for item in exc.excluded_models:
        counts[item.reason] = counts.get(item.reason, 0) + 1
    details: dict = {"reason": "NO_ELIGIBLE_MODEL", "excluded_reasons": counts}
    if include_models:
        details["excluded_models"] = [{"model_id": i.model_id, "reason": i.reason} for i in exc.excluded_models]
    if not counts:
        return "No eligible model: no registered model satisfies the request and application policy", details
    parts = ", ".join(f"{n} excluded by {reason}" for reason, n in counts.items())
    return f"No eligible model: {parts}", details


class Gateway:
    def __init__(
        self,
        policies: PolicySource,
        providers: Mapping[str, ModelProvider],
        traces: TraceStore,
        pricing: VersionedPricing,
        *,
        classifier: PromptClassifier | None = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
        classifier_timeout_ms: float = DEFAULT_CLASSIFIER_TIMEOUT_MS,
        telemetry: TelemetryExporter | None = None,
        classifier_model_id: str | None = None,
        response_cache: ResponseCache | None = None,
        guardrail_resolver: Callable[[str], tuple[GuardrailPolicySnapshot, ...]] | None = None,
        smart_router: IrtRouter | SmartRouter | None = None,
    ) -> None:
        self.classifier = classifier
        # Định danh trùng với mục giá của classifier; mặc định suy ra từ tên model trong trace.
        self.classifier_model_id = classifier_model_id
        self.confidence_threshold = confidence_threshold
        self.classifier_timeout_ms = classifier_timeout_ms
        self.policies = policies
        self.providers = dict(providers)
        self.traces = traces
        self.trace_pipeline = None
        self.pricing = pricing
        self.telemetry = telemetry
        self.response_cache = response_cache
        self.guardrail_resolver = guardrail_resolver
        self.smart_router = smart_router
        self.routing_fingerprint = ''
        self.clock = MonotonicClock()
        self.fault_injection_app_ids: frozenset[str] = frozenset()
        self.circuit_breaker: ProviderCircuitBreaker | None = None

    @staticmethod
    def _available_models(routing: RequestRouting) -> tuple[str, ...]:
        policy = routing.policy
        objective = routing.smart_objective
        if objective is None:
            routed = {model_id for route in chain(policy.routes.values(), policy.task_routes.values()) for model_id in route}
        else:
            routed = {
                model.model_id for model in policy.models
                if (not objective.allowed_model_ids or model.model_id in objective.allowed_model_ids)
                and (not objective.allowed_provider_ids or model.provider_id in objective.allowed_provider_ids)
            }
        allowed = routed - policy.blocked_models - policy.unsafe_models
        return tuple(
            sorted(
                candidate.model_id
                for candidate in policy.models
                if candidate.model_id in allowed
                and candidate.provider_id in routing.providers
                and (policy.allow_external_egress or not candidate.external)
            )
        )

    def _policy(self, caller: CallerContext) -> PolicySnapshot:
        policy = self.policies.get(caller.application_id) if caller.application_id else None
        if policy is None or policy.app_id != caller.application_id:
            raise RoutingError(503, "NO_ROUTE", "No active routing policy for this application")
        return policy

    async def _resolve(
        self, caller: CallerContext, messages: list[ChatMessage], at: datetime, *, max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> RequestRouting:
        guardrails = (
            self.guardrail_resolver(caller.application_id)
            if self.guardrail_resolver and caller.application_id
            else ()
        )
        return RequestRouting(
            self._policy(caller), self.providers, self.pricing, guardrails=guardrails,
            requested_output_tokens=max_output_tokens, options=options,
        )

    async def _experiment_routing(
        self, routing: RequestRouting, caller: CallerContext, messages: list[ChatMessage],
        created_at: datetime, request_id: str,
    ) -> RequestRouting:
        return routing

    async def models(self, caller: CallerContext) -> tuple[str, ...]:
        routing = await self._resolve(caller, [], datetime.now(UTC))
        return self._available_models(self._with_guardrail_egress(routing))

    @staticmethod
    def _with_guardrail_egress(routing: RequestRouting) -> RequestRouting:
        policy = routing.policy
        for guardrail in routing.guardrails:
            policy = apply_egress_to_routing_policy(policy, guardrail)
        return routing if policy is routing.policy else replace(routing, policy=policy)

    def _fault_delay_ms(self, caller: CallerContext) -> int | None:
        return 0 if caller.application_id in self.fault_injection_app_ids else None

    @staticmethod
    def _strip_fault_tag(messages: list[ChatMessage]) -> list[ChatMessage]:
        return [
            message.model_copy(update={"content": message.content.replace(FAULT_TAG, "").strip()})
            if FAULT_TAG in message.content else message
            for message in messages
        ]

    async def route(
        self,
        caller: CallerContext,
        messages: list[ChatMessage],
        temperature: float | None,
        *,
        model: str = "auto",
        request_id: str | None = None,
        max_output_tokens: int | None = None,
        options: CompletionOptions | None = None,
    ) -> dict:
        has_fault_tag = any(FAULT_TAG in message.content for message in messages if message.role == "user")
        simulated_timeout_ms = self._fault_delay_ms(caller) if has_fault_tag else None
        messages = self._strip_fault_tag(messages)
        prompt = next((msg.content for msg in reversed(messages) if msg.role == "user" and msg.content.strip()), None)
        if prompt is None:
            raise RoutingError(400, "VALIDATION_ERROR", "At least one non-empty user message is required")
        created_at = datetime.now(UTC)
        started_ms = self.clock.now_ms()
        routing = await self._resolve(
            caller, messages, created_at,
            **({"max_output_tokens": max_output_tokens} if max_output_tokens is not None else {}),
            **({"options": options} if options is not None else {}),
        )
        request_id = request_id or f"req_{uuid4().hex}"
        if model == "auto" and not has_fault_tag and not routing.preview:
            routing = await self._experiment_routing(routing, caller, messages, created_at, request_id)
        guardrails = routing.guardrails
        routing = self._with_guardrail_egress(routing)
        policy = routing.policy
        dashboard = caller.source == "dashboard"
        available = self._available_models(routing)
        if model != "auto" and model not in available:
            raise RoutingError(403, "FORBIDDEN", "Model is not allowed for this application")

        identity = RouterCaller(caller.key_id or caller.user_id, "ai_engineer", frozenset({policy.app_id}))
        router = PromptRouter(
            providers=routing.providers,
            policies={policy.app_id: policy},
            clock=self.clock,
            classifier=self.classifier,
            confidence_threshold=self.confidence_threshold,
            classifier_timeout_ms=self.classifier_timeout_ms,
            circuit_breaker=self.circuit_breaker,
        )
        bypass = self._cache_bypass(routing, caller, messages, options)
        guardrail_pii_count = 0
        if guardrails:
            input_eval = evaluate_app_input(guardrails, messages)
            guardrail_pii_count = input_eval.pii_masked_count
            if guardrail_pii_count and bypass is None:
                bypass = "pii"
            safety_flags = tuple(flag for flag in input_eval.safety_flags if flag == PROMPT_INJECTION_FLAG)
            if input_eval.decision == "block":
                error_code = input_eval.error_code or "GUARDRAIL_BLOCKED"
                blocked = RequestTrace(
                    id=request_id, application_id=policy.app_id, created_at=created_at, status="error",
                    error_code=error_code, estimated_cost_usd=Decimal(0),
                    latency_ms=int(self.clock.now_ms() - started_ms),
                    cache="bypass" if bypass is not None else None,
                    cache_bypass_reason=bypass, safety_flags=safety_flags, experiment=routing.experiment,
                    pii_masked_count=guardrail_pii_count,
                )
                saved = await self._save_trace(blocked)
                self._emit_trace(saved, None, started_ms)
                raise RoutingError(
                    400, error_code, input_eval.block_message or "Request blocked by guardrail policy",
                    request_id=request_id,
                    cache_metadata=self._cache_metadata(saved),
                )
            messages = input_eval.sanitized_messages
            prompt = next((msg.content for msg in reversed(messages) if msg.role == "user" and msg.content.strip()), prompt)
        else:
            # Chỉ ghi nhận: request vẫn được định tuyến. Log mã mẫu, không log nội dung prompt.
            injection_patterns = detect_prompt_injection(msg.content for msg in messages if msg.role in UNTRUSTED_ROLES)
            if injection_patterns:
                logger.warning(
                    "f01 request=%s app=%s prompt_injection_suspected patterns=%s",
                    request_id, policy.app_id, ",".join(injection_patterns),
                )
            safety_flags = (PROMPT_INJECTION_FLAG,) if injection_patterns else ()
            if injection_patterns and policy.injection_action == "block":
                blocked = RequestTrace(
                    id=request_id, application_id=policy.app_id, created_at=created_at, status="error",
                    error_code="SAFETY_BLOCKED", estimated_cost_usd=Decimal(0),
                    latency_ms=int(self.clock.now_ms() - started_ms),
                    cache="bypass" if bypass is not None else None,
                    cache_bypass_reason=bypass, safety_flags=safety_flags, experiment=routing.experiment,
                )
                saved = await self._save_trace(blocked)
                self._emit_trace(saved, None, started_ms)
                raise RoutingError(
                    400, "SAFETY_BLOCKED", "Request blocked by prompt injection safety policy",
                    request_id=request_id,
                    cache_metadata=self._cache_metadata(saved),
                )
        if simulated_timeout_ms is not None and bypass is None:
            bypass = "client"
        cache = self.response_cache
        snapshot = routing.cache_policy
        smart_objective = routing.smart_objective
        irt_timeout_ms = (
            routing.attempt_timeout_ms
            if model == "auto" and smart_objective is not None and isinstance(self.smart_router, IrtRouter)
            else None
        )
        ttl = snapshot.response_cache.ttl_seconds if snapshot is not None else 300
        lookup = None
        if bypass is None and cache is not None and routing.activation_id is not None:
            fingerprint = self._cache_fingerprint(guardrails, irt_timeout_ms)
            if caller.routing_mode:
                fingerprint += f":level={caller.routing_mode}"
            key = cache.key(
                policy.app_id, policy.version, routing.activation_id, fingerprint, model, temperature, messages,
                max_output_tokens=max_output_tokens, options=options,
            )
            try:
                lookup = await cache.lookup(policy.app_id, key, ttl, available_models=available)
            except STORE_ERRORS:
                bypass = "store_unavailable"
            if lookup is not None and (entry := lookup.response) is not None:
                if entry.source_request_id != request_id:
                    hit = RequestTrace(
                        id=request_id, application_id=policy.app_id, created_at=created_at, status="success",
                        routing=entry.routing, classification=entry.classification, estimated_cost_usd=Decimal(0),
                        latency_ms=int(self.clock.now_ms() - started_ms),
                        cache="hit", cache_source_request_id=entry.source_request_id, safety_flags=safety_flags,
                    )
                    saved = await self._save_trace(hit)
                    self._emit_trace(saved, None, started_ms)
                    return self._completion(
                        entry.answer, "stop", saved, dashboard=dashboard, policy_name=routing.policy_name,
                    )
        smart_decision: FinalRoutingDecision | None = None
        if model == "auto" and self.smart_router is not None and smart_objective is not None:
            smart_decision = await self._smart_decision(
                routing, smart_objective, messages, options, request_id=request_id, at=created_at,
                max_output_tokens=max_output_tokens, level=caller.routing_mode, include_models=dashboard,
            )
            ordered_chain = (smart_decision.selected_model, *smart_decision.fallback_models)
            dynamic_policy = replace(
                policy,
                routes={"easy": ordered_chain, "medium": ordered_chain, "hard": ordered_chain},
                task_routes={},
            )
            router = PromptRouter(
                providers=routing.providers,
                policies={dynamic_policy.app_id: dynamic_policy},
                clock=self.clock,
                classifier=None,  # Router IRT v3 chọn model; bỏ qua classifier Easy/Medium/Hard cũ
                confidence_threshold=self.confidence_threshold,
                classifier_timeout_ms=self.classifier_timeout_ms,
                circuit_breaker=self.circuit_breaker,
            )

        try:
            result = await router.route_prompt(
                identity,
                policy.app_id,
                prompt,
                messages=tuple(messages),
                temperature=temperature,
                model_id=None if model == "auto" else model,
                request_id=request_id,
                started_ms=started_ms,
                simulated_timeout_ms=simulated_timeout_ms,
                max_output_tokens=max_output_tokens,
                options=options,
            )
        except asyncio.CancelledError:
            try:
                await self._record_trace(
                    router, request_id, created_at, started_ms, routing.pricing, bypass, safety_flags,
                    routing.experiment, smart_decision=smart_decision, guardrail_pii_count=guardrail_pii_count,
                )
            except RoutingError:
                pass  # Preserve cancellation even if trace storage failed.
            raise

        trace = await self._record_trace(
            router, request_id, created_at, started_ms, routing.pricing, bypass, safety_flags,
            routing.experiment, smart_decision=smart_decision, guardrail_pii_count=guardrail_pii_count,
        )
        if isinstance(self.smart_router, IrtRouter) and (routed := router.traces.get(request_id)) is not None:
            answer_chars = len(result.answer or "") + sum(
                len(call.function.name) + len(call.function.arguments) for call in result.tool_calls)
            self.smart_router.report_attempts(routed.attempts, answer_chars)
        if result.error_code:
            status, code = _ERRORS[result.error_code]
            raise RoutingError(
                status, code, result.error_message, request_id=request_id,
                cache_metadata=self._cache_metadata(trace) if trace else None,
            )
        if trace is None:
            raise RoutingError(503, "SERVICE_UNAVAILABLE", "Request trace is unavailable", request_id=request_id)
        answer_text = result.answer
        tool_calls, finish_reason = result.tool_calls, result.finish_reason
        output_filtered = result.response_filtered
        if guardrails and answer_text:
            output_eval = evaluate_app_output(guardrails, answer_text)
            answer_text = output_eval.content
            if output_eval.blocked or output_eval.hits:
                output_filtered = True
            if output_eval.blocked:
                tool_calls, finish_reason = (), "stop"
        if guardrails and tool_calls:
            tool_calls, blocked_call = evaluate_app_tool_calls(guardrails, tool_calls)
            if blocked_call is not None:
                answer_text, finish_reason, output_filtered = blocked_call.content, "stop", True
        if tool_calls and smart_decision is not None and isinstance(self.smart_router, IrtRouter):
            # Request gửi kết quả tool sẽ quay lại đúng model vừa chạy (kể cả model dự phòng).
            tool_calls = tag_tool_calls(tool_calls, trace.routing.actual_model)
        if (
            lookup is not None and cache is not None and snapshot is not None and finish_reason == "stop"
            and answer_text and answer_text.strip() and not output_filtered and not trace.pii_masked_count
            and not contains_pii(answer_text) and not trace.fallback_used and len(trace.attempts) == 1 and trace.routing
        ):
            # A removed primary can make the first actual dispatch a configured fallback.
            classification = trace.classification
            primary = model
            if smart_decision is not None:
                primary = smart_decision.selected_model
            elif model == "auto" and classification:
                task = classification.task_type if trace.routing.reason == _ROUTING_REASONS["llm"] else "default"
                rule = snapshot.route(task, classification.difficulty)
                primary = rule.primary_model if rule else None
            if primary == trace.routing.actual_model:
                try:
                    await cache.write(
                        policy.app_id, lookup,
                        CachedResponse(
                            answer=answer_text, source_request_id=request_id, routing=trace.routing,
                            classification=trace.classification,
                        ),
                        ttl,
                    )
                except STORE_ERRORS:
                    pass  # The already persisted miss and its provider response stay valid.
        return self._completion(
            answer_text, finish_reason, trace,
            dashboard=dashboard, policy_name=routing.policy_name, tool_calls=tool_calls,
        )

    async def _smart_decision(
        self, routing: RequestRouting, objective: SmartRoutingObjective, messages: list[ChatMessage],
        options: CompletionOptions | None, *, request_id: str, at: datetime, max_output_tokens: int | None = None,
        level: RoutingMode | None = None, include_models: bool = False,
    ) -> FinalRoutingDecision:
        """Hỏi smart router chọn model cho request này; không gọi model trả lời."""
        policy = routing.policy
        irt = isinstance(self.smart_router, IrtRouter)
        try:
            return await self.smart_router.route(
                request_id=request_id,
                application_id=policy.app_id,
                messages=messages,
                objective=objective,
                policy_version=policy.version,
                allow_external_egress=policy.allow_external_egress,
                blocked_model_ids=policy.blocked_models | policy.unsafe_models,
                circuit_open_providers=self.circuit_breaker.open_providers() if self.circuit_breaker is not None else (),
                available_provider_ids=set(routing.providers.keys()),
                available_model_ids={m.model_id for m in policy.models} if policy.models else None,
                expected_output_tokens=min(DEFAULT_EXPECTED_OUTPUT_TOKENS, max_output_tokens) if max_output_tokens else None,
                at=at,
                **self._router_options(options),
                **({"catalog": routing.catalog} if routing.catalog is not None else {}),
                **({"max_latency_ms": routing.attempt_timeout_ms} if irt and routing.attempt_timeout_ms is not None else {}),
                **({"level": level} if irt and level is not None else {}),
            )
        except NoEligibleModelError as exc:
            message, details = no_route_error(exc, include_models=include_models)
            raise RoutingError(503, "NO_ROUTE", message, request_id=request_id, details=details) from None

    async def compare_levels(
        self, caller: CallerContext, messages: list[ChatMessage], *, options: CompletionOptions | None = None,
    ) -> list[dict]:
        """Model và chi phí ước tính ở từng mức độ. Chỉ hỏi router, không gọi model nên không tốn tiền."""
        at = datetime.now(UTC)
        routing = self._with_guardrail_egress(
            await self._resolve(caller, messages, at, **({"options": options} if options is not None else {}))
        )
        objective = routing.smart_objective
        if objective is None or not isinstance(self.smart_router, IrtRouter):
            raise RoutingError(409, "CONFLICT", "This application's policy does not use the IRT router")
        if routing.guardrails:
            checked = evaluate_app_input(routing.guardrails, messages)
            if checked.decision == "block":
                raise RoutingError(
                    400, checked.error_code or "GUARDRAIL_BLOCKED",
                    checked.block_message or "Request blocked by guardrail policy",
                )
            messages = checked.sanitized_messages
        decisions = await asyncio.gather(*(
            self._smart_decision(
                routing, objective, messages, options, request_id=f"req_{uuid4().hex}", at=at, level=level,
                include_models=True,
            )
            for level in ROUTING_LEVELS
        ))
        return [
            {
                "level": level,
                "model": item.selected_model,
                "estimated_cost_usd": (
                    str(item.decision.estimated_cost_usd) if item.decision.estimated_cost_usd is not None else None
                ),
                "source": item.decision.source,
            }
            for level, item in zip(ROUTING_LEVELS, decisions, strict=True)
        ]

    def _router_options(self, options: CompletionOptions | None) -> dict:
        if options is None:
            return {}
        fields = {"tools": list(options.tools) or None, "response_format": options.response_format}
        if isinstance(self.smart_router, IrtRouter):
            fields["tool_choice"] = options.tool_choice
        return fields

    def _cache_fingerprint(self, guardrails: tuple[GuardrailPolicySnapshot, ...], irt_timeout_ms: int | None) -> str:
        fingerprint = ":".join((self.routing_fingerprint, *(guardrail.config_hash for guardrail in guardrails)))
        if irt_timeout_ms is not None:
            fingerprint += f":irt-attempt-timeout={irt_timeout_ms}"
        return fingerprint

    def _cache_bypass(
        self, routing: RequestRouting, caller: CallerContext, messages: list[ChatMessage],
        options: CompletionOptions | None = None,
    ) -> CacheBypassReason | None:
        if routing.experiment:
            return "experiment"
        if routing.preview:
            return "preview"
        if not routing.cache_policy or not routing.cache_policy.response_cache.enabled:
            return "disabled"
        if not routing.policy.allow_external_egress:
            return "egress_denied"
        if caller.bypass_response_cache:
            return "client"
        try:
            texts = [text for message in messages for text in message.texts()]
            if options is not None:
                texts.append(json.dumps(options.body(), ensure_ascii=False))
            if any(redact_pii(text) != text for text in texts):
                return "pii"
            if detect_prompt_injection(texts):
                return "safety"
        except Exception:  # noqa: BLE001 — never use the cache if eligibility checks fail
            return "safety_check"
        if self.response_cache is None or routing.activation_id is None:
            return "store_unavailable"
        return None

    @staticmethod
    def _cache_metadata(trace: RequestTrace) -> dict[str, str | None]:
        return {
            "cache": trace.cache,
            "cache_bypass_reason": trace.cache_bypass_reason,
            "cache_source_request_id": trace.cache_source_request_id,
        }

    async def _record_trace(
        self, router: PromptRouter, request_id: str, created_at: datetime, started_ms: float, pricing: VersionedPricing,
        bypass: CacheBypassReason | None, safety_flags: tuple[SafetyFlag, ...],
        experiment: ExperimentAttribution | None = None,
        smart_decision: FinalRoutingDecision | None = None,
        guardrail_pii_count: int = 0,
    ) -> RequestTrace | None:
        trace = router.traces.get(request_id)
        if trace is None:
            return None
        record = _to_observability(
            trace, created_at, started_ms, int(self.clock.now_ms() - started_ms),
            classifier_model_id=self.classifier_model_id,
        )
        updates: dict = {
            "cache": "bypass" if bypass else "miss",
            "cache_bypass_reason": bypass,
            "safety_flags": safety_flags,
            "experiment": experiment,
            "pii_masked_count": (record.pii_masked_count or 0) + guardrail_pii_count,
        }
        if smart_decision is not None:
            reason_by_source = {
                "irt_router": "IRT router v3",
                "tool_loop": "Tool loop; same model",
                "jev": "Dynamic Jev smart routing",
                "single_candidate": "Single eligible model (Jev bypassed)",
                "deterministic_fallback": "Deterministic policy fallback",
            }
            reason = reason_by_source.get(smart_decision.decision.source, "IRT router v3")
            if smart_decision.strategy == "irt_router_v3:single_candidate":
                reason = "Single eligible model (IRT bypassed)"
            if smart_decision.strategy.startswith("irt_router") and smart_decision.decision.source == "deterministic_fallback":
                reason = "IRT router unavailable; default model"
            updates["classification"] = None
            updates["routing_decision"] = smart_decision.model_dump(mode="json")
            if record.routing is not None:
                updates["routing"] = record.routing.model_copy(update={"reason": reason})
            if smart_decision.decision.source == "jev":
                jev_call = RequestAttempt(
                    model_id="jev-router",
                    attempt_number=len(record.auxiliary_calls) + 1,
                    dispatched_at=created_at,
                    status="success",
                    latency_ms=smart_decision.routing_latency_ms,
                    estimated_cost_usd=smart_decision.decision.routing_cost_usd,
                )
                updates["auxiliary_calls"] = (*record.auxiliary_calls, jev_call)
        record = record.model_copy(update=updates)
        saved = await self._save_trace(pricing.price_trace(self._annotate(record)))
        self._emit_trace(saved, trace, started_ms)
        return saved

    def _emit_trace(self, trace: RequestTrace, routing_trace: RoutingTrace | None, started_ms: float) -> None:
        if self.telemetry is not None:
            try:
                self.telemetry.emit(trace, routing_trace, started_ms=started_ms)
            except Exception as exc:  # noqa: BLE001 — telemetry errors never disrupt Gateway or F04
                logger.warning("f04 request=%s telemetry_emit_failed type=%s", trace.id, type(exc).__name__)

    async def _save_trace(self, record: RequestTrace) -> RequestTrace:
        try:
            if self.trace_pipeline is not None:
                return await self.trace_pipeline.submit(record)
            return await asyncio.to_thread(self.traces.save, record)
        except (TraceWriteError, TraceConflictError):
            logger.error("f04 request=%s trace_commit_failed", record.id)
            raise RoutingError(
                503, "SERVICE_UNAVAILABLE", "Request trace is unavailable", request_id=record.id,
            ) from None

    def _annotate(self, record: RequestTrace) -> RequestTrace:
        """Điểm mở rộng cho subclass bổ sung metadata đã kiểm duyệt trước khi lưu trace."""
        return record

    @staticmethod
    def _completion(
        answer: str, finish_reason: str, trace: RequestTrace, *,
        dashboard: bool = False, policy_name: str | None = None, tool_calls: tuple[ToolCall, ...] = (),
    ) -> dict:
        message: dict = {"role": "assistant", "content": answer}
        if tool_calls:
            message |= {"content": answer or None, "tool_calls": [call.model_dump() for call in tool_calls]}
        classification, routing = trace.classification, trace.routing
        dashboard_metadata = {}
        if dashboard:
            recorded_cost = trace.recorded_cost()
            dashboard_metadata = {
                "policy_name": policy_name,
                "difficulty_source": routing.difficulty_source,
                "routing_decision": trace.routing_decision,
                "recorded_cost_usd": str(recorded_cost) if recorded_cost is not None else None,
                "call_costs": {
                    key: [
                        call.model_dump(
                            mode="json", include={"model_id", "status", "error_code", "estimated_cost_usd", "latency_ms"},
                        )
                        for call in calls
                    ]
                    for key, calls in (("generation", trace.attempts), ("classifier", trace.auxiliary_calls))
                },
            }
        return {
            "id": f"chatcmpl_{trace.id}",
            "object": "chat.completion",
            "created": int(trace.created_at.timestamp()),
            "model": routing.actual_model,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": finish_reason,
                }
            ],
            "usage": trace.usage.model_dump() if trace.usage else None,
            "gateway_metadata": {
                "request_id": trace.id,
                "task_type": classification.task_type if classification else None,
                "difficulty": classification.difficulty if classification else None,
                "classification_confidence": classification.confidence if classification else None,
                "selected_model": routing.selected_model,
                "actual_model": routing.actual_model,
                "policy_version": routing.policy_version,
                **dashboard_metadata,
                "routing_reason": routing.reason,
                "fallback_used": trace.fallback_used,
                "latency_ms": trace.latency_ms,
                "estimated_cost_usd": str(trace.estimated_cost_usd) if trace.estimated_cost_usd is not None else None,
                "safety_flags": list(trace.safety_flags),
                **Gateway._cache_metadata(trace),
            },
        }


def _to_observability(
    trace: RoutingTrace, created_at: datetime, started_ms: float, elapsed_ms: int,
    *, classifier_model_id: str | None = None,
) -> RequestTrace:
    attempts = tuple(
        RequestAttempt(
            model_id=attempt.model_id,
            attempt_number=attempt.seq,
            dispatched_at=created_at + timedelta(milliseconds=attempt.started_ms - started_ms),
            status=attempt.outcome,
            latency_ms=int(attempt.ended_ms - attempt.started_ms),
            usage=attempt.usage,
            error_code=attempt.error_code,
        )
        for attempt in trace.attempts
    )
    classifier = classifier_call(trace, created_at=created_at, started_ms=started_ms, model_id=classifier_model_id)
    success = trace.final_status == "success"
    status = trace.final_status if trace.final_status in ("success", "cancelled") else "error"
    return RequestTrace(
        id=trace.request_id,
        application_id=trace.app_id,
        created_at=created_at,
        status=status,
        classification=(
            None
            if trace.difficulty_source == "explicit"
            else Classification(
                task_type=trace.task_type or "general", difficulty=trace.difficulty, confidence=trace.confidence
            )
        ),
        routing=RoutingMetadata(
            selected_model=attempts[0].model_id,
            actual_model=attempts[-1].model_id if success else None,
            policy_version=trace.policy_version,
            reason=_ROUTING_REASONS[trace.difficulty_source],
            fallback_models=tuple(attempt.model_id for attempt in attempts[1:]),
        )
        if attempts
        else None,
        attempts=attempts,
        auxiliary_calls=(classifier,) if classifier is not None else (),
        latency_ms=elapsed_ms,
        fallback_used=trace.fallback_used,
        pii_masked_count=trace.pii_masked_count,
        error_code=_ERRORS[trace.final_status][1] if status == "error" else None,
    )
