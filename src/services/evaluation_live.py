"""F05 isolated execution adapter: runs paired Fixed vs Intelligent Routing outside F04 traffic."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta

from src.models.evaluation import (
    BaselineSnapshot,
    CaseResult,
    ExecutionOutcome,
    ExecutionRequest,
    Report,
)
from src.models.f02 import ChatMessage
from src.models.observability import QualityScore, RequestAttempt
from src.models.routing import CallerContext as RouterCaller
from src.models.routing import PolicySnapshot
from src.services.postgres_observability import PostgresQualityStore
from src.services.prompt_classifier import PromptClassifier
from src.services.prompt_routing import (
    DEFAULT_CLASSIFIER_TIMEOUT_MS,
    DEFAULT_CONFIDENCE_THRESHOLD,
    InMemoryTraceStore,
    ModelProvider,
    MonotonicClock,
    PromptRouter,
)


class IsolatedGatewayExecutor:
    """Executes F05 benchmark cases via F01 PromptRouter without writing to F04 operational traces.

    Benchmark traffic uses an ephemeral InMemoryTraceStore inside PromptRouter,
    ensuring operational Overview / Request Traces metrics are never polluted.
    """

    def __init__(
        self,
        policy: PolicySnapshot,
        providers: Mapping[str, ModelProvider] | None = None,
        *,
        classifier: PromptClassifier | None = None,
        runtime_factory: Callable[[], AbstractAsyncContextManager[tuple[Mapping[str, ModelProvider], PromptClassifier | None]]]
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

    async def _run_case(self, request: ExecutionRequest) -> ExecutionOutcome:
        clock = MonotonicClock()
        ephemeral_traces = InMemoryTraceStore()
        policy = self._policy
        if policy.app_id != request.application_id:
            policy = PolicySnapshot(
                version=policy.version,
                app_id=request.application_id,
                models=policy.models,
                routes=policy.routes,
                task_routes=policy.task_routes,
                uncertain_difficulty=policy.uncertain_difficulty,
                max_latency_ms=min(policy.max_latency_ms, request.settings.timeout_ms),
                max_cost_units=policy.max_cost_units,
                blocked_models=policy.blocked_models,
                unsafe_models=policy.unsafe_models,
                allow_external_egress=policy.allow_external_egress,
                use_rubric_on_classifier_failure=policy.use_rubric_on_classifier_failure,
                classifier_cost_units=policy.classifier_cost_units,
            )

        async with self._acquire_runtime() as (providers, classifier):
            router = PromptRouter(
                providers=providers,
                policies={request.application_id: policy},
                clock=clock,
                traces=ephemeral_traces,
                classifier=classifier if request.strategy == "intelligent_router" else None,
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
        if trace is not None:
            attempts = tuple(
                RequestAttempt(
                    model_id=attempt.model_id,
                    attempt_number=attempt.seq,
                    dispatched_at=created_at + timedelta(milliseconds=max(0.0, attempt.started_ms - started_ms)),
                    status=attempt.outcome,
                    latency_ms=max(0, int(attempt.ended_ms - attempt.started_ms)),
                    usage=attempt.usage,
                    error_code=(
                        "ATTEMPT_TIMEOUT"
                        if attempt.outcome == "timeout"
                        else ("PROVIDER_ERROR" if attempt.outcome == "error" else None)
                    ),
                )
                for attempt in trace.attempts
            )

        billing_complete = bool(attempts) and all(attempt.usage is not None for attempt in attempts)
        if result.status == "success":
            actual_model = attempts[-1].model_id if attempts else baseline_model_id
            return ExecutionOutcome(
                outcome="success",
                response=result.answer,
                actual_model=actual_model,
                attempts=attempts,
                billing_complete=billing_complete,
                latency_ms=elapsed_ms,
                latency_source=self._latency_source,
                safety_violations=0,
                safety_source="f01_egress_guard",
            )

        if result.error_code == "request_deadline":
            return ExecutionOutcome(
                outcome="timeout",
                attempts=attempts,
                billing_complete=billing_complete,
                latency_ms=elapsed_ms,
                latency_source=self._latency_source,
                safe_error_code="GATEWAY_TIMEOUT",
            )
        return ExecutionOutcome(
            outcome="error",
            attempts=attempts,
            billing_complete=billing_complete,
            latency_ms=elapsed_ms,
            latency_source=self._latency_source,
            safe_error_code="PROVIDER_ERROR",
        )

    def execute(self, request: ExecutionRequest) -> ExecutionOutcome:
        return asyncio.run(self._run_case(request))


def publish_benchmark_quality(
    quality_store: PostgresQualityStore,
    report: Report,
    results: Iterable[CaseResult],
    *,
    application_id: str,
    strategy: str = "intelligent_router",
    valid_days: int = 7,
) -> list[QualityScore]:
    """Persist per-model F05 quality scores for F04 Model Breakdown (T029/T041).

    Only completed, successful responses with non-null quality scores are aggregated
    per actual winning model; failed/timed-out attempts never inherit fallback quality.
    """
    by_model: dict[str, list[float]] = defaultdict(list)
    for row in results:
        if (
            row.application_id == application_id
            and row.strategy == strategy
            and row.outcome == "success"
            and row.actual_model is not None
            and row.quality.value is not None
        ):
            by_model[row.actual_model].append(float(row.quality.value))

    evaluated_at = report.completed_at.astimezone(UTC)
    valid_until = evaluated_at + timedelta(days=valid_days)
    published: list[QualityScore] = []
    for model_id, values in sorted(by_model.items()):
        score = sum(values) / len(values)
        source = f"f05_{report.run_id[:16]}_{strategy}_{model_id}"[:120]
        published.append(
            quality_store.save_observation(
                source=source,
                application_id=application_id,
                model_id=model_id,
                score=score,
                strategy=strategy,
                rubric_version=report.rubric_version,
                dataset_version=report.dataset_version,
                evaluated_at=evaluated_at,
                valid_until=valid_until,
            )
        )
    return published
