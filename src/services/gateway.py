"""Shared Gateway and Playground entry point for the F01 router and F04 trace store."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import chain
from uuid import uuid4

from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import Classification, RequestAttempt, RequestTrace, RoutingMetadata
from src.models.routing import CallerContext as RouterCaller
from src.models.routing import PolicySnapshot, RoutingTrace
from src.services.langfuse_telemetry import TelemetryExporter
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
)
from src.services.prompt_safety import PROMPT_INJECTION_FLAG, detect_prompt_injection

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
# Mã lỗi công khai ghi vào từng lượt gọi trong trace.
_ATTEMPT_ERRORS = {
    "timeout": "ATTEMPT_TIMEOUT",
    "rate_limited": "PROVIDER_RATE_LIMITED",
    "server_error": "PROVIDER_SERVER_ERROR",
    "connection": "PROVIDER_CONNECTION_ERROR",
    "bad_request": "PROVIDER_BAD_REQUEST",
    "auth": "PROVIDER_AUTH_ERROR",
    "content": "PROVIDER_CONTENT_REJECTED",
    "unknown": "PROVIDER_ERROR",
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
    ) -> None:
        self.classifier = classifier
        # Định danh trùng với mục giá của classifier; mặc định suy ra từ tên model trong trace.
        self.classifier_model_id = classifier_model_id
        self.confidence_threshold = confidence_threshold
        self.classifier_timeout_ms = classifier_timeout_ms
        self.policies = policies
        self.providers = dict(providers)
        self.traces = traces
        self.pricing = pricing
        self.telemetry = telemetry
        self.clock = MonotonicClock()

    @staticmethod
    def _available_models(routing: RequestRouting) -> tuple[str, ...]:
        policy = routing.policy
        routed = {model_id for route in chain(policy.routes.values(), policy.task_routes.values()) for model_id in route}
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
        self, caller: CallerContext, messages: list[ChatMessage], at: datetime,
    ) -> RequestRouting:
        return RequestRouting(self._policy(caller), self.providers, self.pricing)

    async def models(self, caller: CallerContext) -> tuple[str, ...]:
        return self._available_models(await self._resolve(caller, [], datetime.now(UTC)))

    async def route(
        self,
        caller: CallerContext,
        messages: list[ChatMessage],
        temperature: float | None,
        *,
        model: str = "auto",
        request_id: str | None = None,
    ) -> dict:
        prompt = next((msg.content for msg in reversed(messages) if msg.role == "user" and msg.content.strip()), None)
        if prompt is None:
            raise RoutingError(400, "VALIDATION_ERROR", "At least one non-empty user message is required")
        created_at = datetime.now(UTC)
        started_ms = self.clock.now_ms()
        routing = await self._resolve(caller, messages, created_at)
        policy = routing.policy
        if model != "auto" and model not in self._available_models(routing):
            raise RoutingError(403, "FORBIDDEN", "Model is not allowed for this application")

        identity = RouterCaller(caller.key_id or caller.user_id, "ai_engineer", frozenset({policy.app_id}))
        router = PromptRouter(
            providers=routing.providers,
            policies={policy.app_id: policy},
            clock=self.clock,
            classifier=self.classifier,
            confidence_threshold=self.confidence_threshold,
            classifier_timeout_ms=self.classifier_timeout_ms,
        )
        request_id = request_id or f"req_{uuid4().hex}"
        # Chỉ ghi nhận: request vẫn được định tuyến. Log mã mẫu, không log nội dung prompt.
        injection_patterns = detect_prompt_injection(msg.content for msg in messages if msg.role == "user")
        if injection_patterns:
            logger.warning(
                "f01 request=%s app=%s prompt_injection_suspected patterns=%s",
                request_id, policy.app_id, ",".join(injection_patterns),
            )
        safety_flags = [PROMPT_INJECTION_FLAG] if injection_patterns else []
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
            )
        except asyncio.CancelledError:
            try:
                await self._record_trace(router, request_id, created_at, started_ms, routing.pricing)
            except RoutingError:
                pass  # Preserve cancellation even if trace storage failed.
            raise

        trace = await self._record_trace(router, request_id, created_at, started_ms, routing.pricing)
        if result.error_code:
            status, code = _ERRORS[result.error_code]
            raise RoutingError(status, code, result.error_message, request_id=request_id)
        if trace is None:
            raise RoutingError(503, "SERVICE_UNAVAILABLE", "Request trace is unavailable", request_id=request_id)
        return self._completion(result.answer, result.finish_reason, trace, safety_flags)

    async def _record_trace(
        self, router: PromptRouter, request_id: str, created_at: datetime, started_ms: float, pricing: VersionedPricing,
    ) -> RequestTrace | None:
        trace = router.traces.get(request_id)
        if trace is None:
            return None
        record = _to_observability(
            trace, created_at, started_ms, int(self.clock.now_ms() - started_ms),
            classifier_model_id=self.classifier_model_id,
        )
        record = pricing.price_trace(self._annotate(record))
        try:
            saved = await asyncio.to_thread(self.traces.save, record)
        except (TraceWriteError, TraceConflictError):
            logger.error("f04 request=%s trace_commit_failed", request_id)
            raise RoutingError(503, "SERVICE_UNAVAILABLE", "Request trace is unavailable", request_id=request_id) from None
        if self.telemetry is not None:
            try:
                self.telemetry.emit(saved, trace, started_ms=started_ms)
            except Exception as exc:  # noqa: BLE001 — telemetry errors never disrupt Gateway or F04
                logger.warning("f04 request=%s telemetry_emit_failed type=%s", request_id, type(exc).__name__)
        return saved

    def _annotate(self, record: RequestTrace) -> RequestTrace:
        """Điểm mở rộng cho subclass bổ sung metadata đã kiểm duyệt trước khi lưu trace."""
        return record

    @staticmethod
    def _completion(answer: str, finish_reason: str, trace: RequestTrace, safety_flags: list[str]) -> dict:
        classification, routing = trace.classification, trace.routing
        return {
            "id": f"chatcmpl_{trace.id}",
            "object": "chat.completion",
            "created": int(trace.created_at.timestamp()),
            "model": routing.actual_model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer},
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
                "routing_reason": routing.reason,
                "fallback_used": trace.fallback_used,
                "latency_ms": trace.latency_ms,
                "estimated_cost_usd": str(trace.estimated_cost_usd) if trace.estimated_cost_usd is not None else None,
                "safety_flags": safety_flags,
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
            error_code=(
                _ERRORS[attempt.output_error][1] if attempt.output_error else _ATTEMPT_ERRORS.get(attempt.failure)
            ),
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
