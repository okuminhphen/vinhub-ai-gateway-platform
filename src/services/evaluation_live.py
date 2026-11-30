"""F05 isolated execution adapter: shares F01 egress rules and classifier billing outside F04 traffic."""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from src.models.evaluation import (
    BaselineSnapshot,
    CaseResult,
    ExecutionOutcome,
    ExecutionRequest,
    Report,
    content_hash,
)
from src.models.f02 import ChatMessage
from src.models.observability import QualityScore, RequestAttempt, TokenUsage
from src.models.routing import CallerContext as RouterCaller
from src.models.routing import PolicySnapshot
from src.services.evaluation_quality import scored_responses
from src.services.postgres_observability import PostgresQualityStore
from src.services.prompt_classifier import ClassifierOutputError, LLMClassification, PromptClassifier
from src.services.prompt_routing import (
    DEFAULT_CLASSIFIER_TIMEOUT_MS,
    DEFAULT_CONFIDENCE_THRESHOLD,
    InMemoryTraceStore,
    ModelProvider,
    MonotonicClock,
    PromptRouter,
)

# Preserve only the F01 classifications already allowed as public trace metadata.
_GENERATION_ATTEMPT_ERRORS = {
    "timeout": "ATTEMPT_TIMEOUT",
    "rate_limited": "PROVIDER_RATE_LIMITED",
    "server_error": "PROVIDER_SERVER_ERROR",
    "connection": "PROVIDER_CONNECTION_ERROR",
    "bad_request": "PROVIDER_BAD_REQUEST",
    "auth": "PROVIDER_AUTH_ERROR",
    "content": "PROVIDER_CONTENT_REJECTED",
    "unknown": "PROVIDER_ERROR",
    "output_token_limit": "OUTPUT_TOKEN_LIMIT",
    "empty_completion": "EMPTY_COMPLETION",
}


def parse_external_egress_apps(raw: str) -> frozenset[str]:
    """Parse F01_EXTERNAL_EGRESS_APP_IDS using the exact same rule as ActivePolicyGateway."""
    return frozenset(value.strip() for value in raw.split(",") if value.strip())


def classifier_model_identifier(model_name: str) -> str:
    """Convert a classifier model name into a valid F04/F05 Identifier."""
    sanitized = re.sub(r"[^A-Za-z0-9_-]", "-", model_name.strip())
    sanitized = sanitized.lstrip("_-") or "classifier"
    return f"classifier-{sanitized}"[:128]


class _MeasuredClassifier:
    """Carry confirmed usage for a rejected classification past the F01 trace boundary."""

    def __init__(self, classifier: PromptClassifier):
        self.classifier = classifier
        self.model = getattr(classifier, "model", None)
        self.rejected_usage: TokenUsage | None = None

    async def classify(self, prompt: str) -> LLMClassification:
        try:
            return await self.classifier.classify(prompt)
        except ClassifierOutputError as error:
            self.rejected_usage = error.usage
            raise


class IsolatedGatewayExecutor:
    """Executes F05 benchmark cases via F01 PromptRouter without writing to F04 operational traces.

    - Enforces the exact same external egress allowlist as live Gateway for BOTH
      Fixed Model and Intelligent Routing (0 classifier & 0 provider calls if denied).
    - Records invoked classifier calls in `auxiliary_calls` so F05 `price_execution`
      includes classifier cost and reports INCOMPLETE_BILLING if usage or price is missing.
    - Uses an ephemeral InMemoryTraceStore so operational Overview/Traces stay clean.
    """

    def __init__(
        self,
        policy: PolicySnapshot,
        providers: Mapping[str, ModelProvider] | None = None,
        *,
        classifier: PromptClassifier | None = None,
        classifier_model_id: str | None = None,
        allowed_external_egress_apps: Iterable[str] | None = None,
        runtime_factory: Callable[
            [], AbstractAsyncContextManager[tuple[Mapping[str, ModelProvider], PromptClassifier | None]]
        ]
        | None = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
        classifier_timeout_ms: float = DEFAULT_CLASSIFIER_TIMEOUT_MS,
        latency_source: str = "gateway",
    ) -> None:
        if providers is None and runtime_factory is None:
            raise ValueError("Provide either providers or runtime_factory")
        self._policy = policy
        self._providers = dict(providers) if providers is not None else None
        self._classifier = classifier
        self._classifier_model_id = classifier_model_id
        self._allowed_egress_apps = (
            frozenset(allowed_external_egress_apps) if allowed_external_egress_apps is not None else None
        )
        self._runtime_factory = runtime_factory
        self._confidence_threshold = confidence_threshold
        self._classifier_timeout_ms = classifier_timeout_ms
        self._latency_source = latency_source

    @asynccontextmanager
    async def _acquire_runtime(self):
        if self._runtime_factory is not None:
            async with self._runtime_factory() as runtime:
                yield runtime
            return
        yield self._providers or {}, self._classifier

    def _effective_policy(self, request: ExecutionRequest) -> PolicySnapshot:
        policy = self._policy
        allow_egress = policy.allow_external_egress and (
            self._allowed_egress_apps is None or request.application_id in self._allowed_egress_apps
        )
        # Giữ mọi trường của policy ứng viên (kể cả fallback_on), chỉ đổi phạm vi lượt eval.
        # Dựng lại từng trường từng làm rơi fallback_on, khiến hồi quy đo hành vi khác production.
        return replace(
            policy,
            app_id=request.application_id,
            max_latency_ms=min(policy.max_latency_ms, request.settings.timeout_ms),
            allow_external_egress=allow_egress,
        )

    async def run_case(self, request: ExecutionRequest) -> ExecutionOutcome:
        clock = MonotonicClock()
        ephemeral_traces = InMemoryTraceStore()
        policy = self._effective_policy(request)

        async with self._acquire_runtime() as (providers, classifier):
            measured_classifier = (
                _MeasuredClassifier(classifier)
                if classifier is not None and request.strategy == "intelligent_router" else None
            )
            router = PromptRouter(
                providers=providers,
                policies={request.application_id: policy},
                clock=clock,
                traces=ephemeral_traces,
                classifier=measured_classifier,
                confidence_threshold=self._confidence_threshold,
                classifier_timeout_ms=self._classifier_timeout_ms,
            )
            caller = RouterCaller(f"eval_{request.run_id}", "ai_engineer", frozenset({request.application_id}))
            chat_messages = tuple(ChatMessage(role=msg.role, content=msg.content) for msg in request.messages)
            prompt = next(
                (msg.content for msg in reversed(chat_messages) if msg.role == "user"),
                chat_messages[-1].content,
            )

            baseline_model_id: str | None = None
            if request.strategy == "fixed_model":
                if not isinstance(request.snapshot, BaselineSnapshot):
                    raise ValueError("fixed_model strategy requires BaselineSnapshot")
                baseline_model_id = request.snapshot.baseline_model_id

            created_at = datetime.now(UTC)
            started_ms = clock.now_ms()
            result = await router.route_prompt(
                caller,
                request.application_id,
                prompt,
                messages=chat_messages,
                temperature=request.settings.temperature,
                model_id=baseline_model_id,
                request_id=request.request_id,
                started_ms=started_ms,
            )
            elapsed_ms = max(0, int(clock.now_ms() - started_ms))
        trace = ephemeral_traces.get(request.request_id)

        attempts: tuple[RequestAttempt, ...] = ()
        auxiliary_calls: tuple[RequestAttempt, ...] = ()
        if trace is not None:
            attempts = tuple(
                RequestAttempt(
                    model_id=attempt.model_id,
                    attempt_number=attempt.seq,
                    dispatched_at=created_at + timedelta(milliseconds=max(0.0, attempt.started_ms - started_ms)),
                    status=attempt.outcome,
                    latency_ms=max(0, int(attempt.ended_ms - attempt.started_ms)),
                    usage=attempt.usage,
                    error_code=_GENERATION_ATTEMPT_ERRORS.get(attempt.output_error or attempt.failure or ""),
                )
                for attempt in trace.attempts
            )
            if trace.classifier_status in ("success", "low_confidence", "timeout", "error"):
                cls_id = self._classifier_model_id or classifier_model_identifier(
                    trace.classifier_model or "classifier"
                )
                cls_start = trace.classifier_started_ms if trace.classifier_started_ms is not None else started_ms
                cls_end = trace.classifier_ended_ms if trace.classifier_ended_ms is not None else cls_start
                cls_status = (
                    "timeout"
                    if trace.classifier_status == "timeout"
                    else ("error" if trace.classifier_status == "error" else "success")
                )
                cls_error = (
                    "ATTEMPT_TIMEOUT"
                    if cls_status == "timeout"
                    else ("PROVIDER_ERROR" if cls_status == "error" else None)
                )
                auxiliary_calls = (
                    RequestAttempt(
                        model_id=cls_id,
                        attempt_number=1,
                        dispatched_at=created_at + timedelta(milliseconds=max(0.0, cls_start - started_ms)),
                        status=cls_status,
                        latency_ms=max(0, int(cls_end - cls_start)),
                        usage=trace.classifier_usage or (
                            measured_classifier.rejected_usage if measured_classifier is not None else None
                        ),
                        error_code=cls_error,
                    ),
                )

        billing_complete = trace is not None
        if result.status == "success":
            actual_model = attempts[-1].model_id if attempts else baseline_model_id
            return ExecutionOutcome(
                outcome="success",
                response=result.answer,
                actual_model=actual_model,
                attempts=attempts,
                auxiliary_calls=auxiliary_calls,
                billing_complete=billing_complete,
                latency_ms=elapsed_ms,
                latency_source=self._latency_source,
                safety_violations=0,
                safety_source="f01_egress_guard",
            )

        if not attempts and not auxiliary_calls:
            denied_egress = not policy.allow_external_egress and (
                not policy.models or trace is not None and any(item.reason == "egress_denied" for item in trace.skipped)
            )
            return ExecutionOutcome(
                outcome="error", billing_complete=True,
                latency_ms=elapsed_ms, latency_source=self._latency_source,
                safe_error_code="EGRESS_DENIED" if denied_egress else "NOT_DISPATCHED",
            )
        if result.error_code == "request_deadline":
            return ExecutionOutcome(
                outcome="timeout",
                attempts=attempts,
                auxiliary_calls=auxiliary_calls,
                billing_complete=billing_complete,
                latency_ms=elapsed_ms,
                latency_source=self._latency_source,
                safe_error_code="GATEWAY_TIMEOUT",
            )
        return ExecutionOutcome(
            outcome="error",
            attempts=attempts,
            auxiliary_calls=auxiliary_calls,
            billing_complete=billing_complete,
            latency_ms=elapsed_ms,
            latency_source=self._latency_source,
            safe_error_code="PROVIDER_ERROR",
        )

    def execute(self, request: ExecutionRequest) -> ExecutionOutcome:
        return asyncio.run(self.run_case(request))


def publish_benchmark_quality(
    quality_store: PostgresQualityStore,
    report: Report,
    results: Iterable[CaseResult],
    *,
    application_id: str,
    grant_id: str,
    strategy: str = "intelligent_router",
    valid_days: int = 7,
    min_samples: int = 1,
    minimum_coverage: Decimal = Decimal("1.0"),
) -> list[QualityScore]:
    """Persist per-model F05 quality scores for an existing report share grant (T029/T041).

    Only completed, successful responses with non-null quality scores are aggregated
    per actual winning model; failed/timed-out attempts never inherit fallback quality.
    """
    if report.kind != "benchmark" or application_id not in report.scope:
        raise ValueError("Quality requires a development benchmark for this app")
    selected_by_model: dict[str, list[CaseResult]] = defaultdict(list)
    for row in results:
        if (
            row.application_id == application_id
            and row.strategy == strategy
            and row.outcome == "success"
            and row.actual_model is not None
        ):
            selected_by_model[row.actual_model].append(row)

    evaluated_at = report.completed_at.astimezone(UTC)
    valid_until = evaluated_at + timedelta(days=valid_days)
    snapshot = report.baseline if strategy == "fixed_model" else report.candidate
    source_type = next((item.source.execution for item in report.results if item.strategy == strategy), report.execution_mode)
    published: list[QualityScore] = []
    for model_id, rows in sorted(selected_by_model.items()):
        binding = next((item for item in snapshot.model_revisions if item.model_id == model_id), None)
        if binding is None:
            raise ValueError(f"Model {model_id} is not bound in run snapshot")
        scored = scored_responses(rows, run_id=report.run_id, binding=binding, rubric=report.rubric)
        cfg_hash = binding.configuration_hash
        if cfg_hash is None:
            if report.execution_mode != "fixture":
                raise ValueError(f"Model binding configuration_hash is required for {model_id}")
            cfg_hash = content_hash({"model_id": binding.model_id, "revision": binding.revision})
        if not scored:
            continue
        score = float(sum(scored, Decimal(0)) / len(scored))
        source = f"f05_{report.run_id[:16]}_{grant_id[-8:]}_{strategy}_{model_id}"[:120]
        published.append(
            quality_store.save_observation(
                source=source,
                report_id=report.report_id,
                run_id=report.run_id,
                grant_id=grant_id,
                application_id=application_id,
                model_id=model_id,
                model_revision=binding.revision,
                model_configuration_hash=cfg_hash,
                score=score,
                strategy=strategy,
                rubric_version=report.rubric_version,
                rubric_hash=report.rubric_hash,
                scorer_version=report.rubric.scorer_version,
                dataset_id=report.dataset_id,
                dataset_version=report.dataset_version,
                source_type=source_type,
                coverage_available=len(scored),
                coverage_expected=len(rows),
                min_samples=min_samples,
                minimum_coverage=minimum_coverage,
                evaluated_at=evaluated_at,
                valid_until=valid_until,
            )
        )
    return published
