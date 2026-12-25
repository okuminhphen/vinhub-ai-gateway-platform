"""Metadata-only, non-blocking Langfuse OTLP/HTTP telemetry exporter for F01/F04 Gateway traces."""

from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any, Literal, Protocol

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.models.observability import RequestTrace
from src.models.routing import RoutingTrace

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SENSITIVE_RE = re.compile(
    r"(?i)(?<![\w-])(?:(?:sk|pk|rk)-lf-[A-Za-z0-9_-]{6,}|(?:sk|pk|rk)-[A-Za-z0-9_-]{6,}|gw_[A-Za-z0-9_-]{16,}"
    r"|AIza[A-Za-z0-9_-]{20,}|AQ\.[A-Za-z0-9_.-]{20,})"
    r"|(?<!\w)(?:api[_-]?key|token|secret|password)\s*[=:]\s*\S+"
)

OTLP_TRACES_PATH = "/api/public/otel/v1/traces"
LANGFUSE_INGESTION_VERSION = "4"
MAX_TRACES_PER_SEND = 50


class LangfuseIngestRejectedError(RuntimeError):
    """Raised when the Langfuse OTLP endpoint rejects spans (4xx/5xx or partialSuccess.rejectedSpans)."""


def sanitize_metadata_value(value: Any) -> Any:
    """Defense-in-depth scrubbing so PII or secrets can never enter exported metadata."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _EMAIL_RE.sub("[REDACTED]", _SENSITIVE_RE.sub("[REDACTED]", value))
    if isinstance(value, (list, tuple)):
        return [sanitize_metadata_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): sanitize_metadata_value(v) for k, v in value.items()}
    return sanitize_metadata_value(str(value))


def _unix_nano(ts: datetime) -> str:
    utc = ts.astimezone(UTC)
    return str(int(utc.timestamp() * 1_000_000_000))


def _otlp_trace_id(request_id: str) -> str:
    return sha256(request_id.encode("utf-8")).hexdigest()[:32]


def _otlp_span_id(seed: str) -> str:
    return sha256(seed.encode("utf-8")).hexdigest()[:16]


def _otlp_value(value: Any) -> dict[str, Any]:
    clean = sanitize_metadata_value(value)
    if isinstance(clean, bool):
        return {"boolValue": clean}
    if isinstance(clean, int):
        return {"intValue": str(clean)}
    if isinstance(clean, float):
        return {"doubleValue": clean}
    if isinstance(clean, list):
        return {"arrayValue": {"values": [_otlp_value(item) for item in clean]}}
    if isinstance(clean, dict):
        return {"stringValue": json.dumps(clean, ensure_ascii=False, sort_keys=True)}
    return {"stringValue": str(clean)}


def _otlp_attr(key: str, value: Any) -> dict[str, Any]:
    return {"key": key, "value": _otlp_value(value)}


class LangfuseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LANGFUSE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    enabled: bool = False
    public_key: str = Field(default="", repr=False)
    secret_key: str = Field(default="", repr=False)
    host: str = ""
    base_url: str = ""
    environment: str = "staging"
    timeout_seconds: float = Field(default=3.0, gt=0, le=30.0)
    max_queue_size: int = Field(default=256, ge=1, le=4096)

    @property
    def resolved_host(self) -> str:
        raw = (self.host or self.base_url or os.getenv("LANGFUSE_BASE_URL", "")).strip()
        return raw.rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.enabled and self.public_key.strip() and self.secret_key.strip() and self.resolved_host)


@dataclass(frozen=True)
class LangfuseObservation:
    id: str
    kind: Literal["span", "generation"]
    name: str
    start_time: datetime
    end_time: datetime
    model: str | None = None
    level: Literal["DEFAULT", "WARNING", "ERROR"] = "DEFAULT"
    status_message: str | None = None
    usage: dict[str, int] | None = None
    cost_details: dict[str, float] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_otlp_span(
        self,
        otlp_trace_id: str,
        parent_span_id: str,
        *,
        environment: str,
        tags: tuple[str, ...],
    ) -> dict[str, Any]:
        attrs: list[dict[str, Any]] = [
            _otlp_attr("langfuse.environment", environment),
            _otlp_attr("langfuse.trace.tags", list(tags)),
            _otlp_attr("langfuse.observation.type", self.kind),
            _otlp_attr("langfuse.observation.level", self.level),
        ]
        if self.status_message is not None:
            attrs.append(_otlp_attr("langfuse.observation.status_message", self.status_message))
        if self.model is not None:
            attrs.append(_otlp_attr("gen_ai.request.model", self.model))
        if self.usage is not None:
            attrs.append(_otlp_attr("gen_ai.usage.input_tokens", self.usage["prompt_tokens"]))
            attrs.append(_otlp_attr("gen_ai.usage.output_tokens", self.usage["completion_tokens"]))
            attrs.append(
                _otlp_attr(
                    "langfuse.observation.usage_details",
                    {
                        "input": self.usage["prompt_tokens"],
                        "output": self.usage["completion_tokens"],
                        "total": self.usage["total_tokens"],
                    },
                )
            )
        if self.cost_details is not None:
            attrs.append(_otlp_attr("langfuse.observation.cost_details", self.cost_details))
        for key, value in sorted(self.metadata.items()):
            if value is not None:
                attrs.append(_otlp_attr(f"langfuse.observation.metadata.{key}", value))

        status_code = 2 if self.level == "ERROR" else 1  # OTLP STATUS_CODE_ERROR=2, OK=1
        span: dict[str, Any] = {
            "traceId": otlp_trace_id,
            "spanId": _otlp_span_id(self.id),
            "parentSpanId": parent_span_id,
            "name": self.name,
            "kind": 3 if self.kind == "generation" else 1,  # CLIENT=3, INTERNAL=1
            "startTimeUnixNano": _unix_nano(self.start_time),
            "endTimeUnixNano": _unix_nano(self.end_time),
            "attributes": attrs,
            "status": {"code": status_code, **({"message": sanitize_metadata_value(self.status_message)} if self.status_message else {})},
        }
        return span


@dataclass(frozen=True)
class LangfuseTracePayload:
    trace_id: str  # Gateway request_id (preserved for direct correlation)
    otlp_trace_id: str  # Deterministic 32-hex OTel traceId derived from request_id
    name: str
    timestamp: datetime
    end_time: datetime
    environment: str
    tags: tuple[str, ...]
    metadata: dict[str, Any]
    observations: tuple[LangfuseObservation, ...]

    def to_otlp_payload(self) -> dict[str, Any]:
        root_span_id = _otlp_span_id(f"{self.trace_id}:root")
        root_attrs: list[dict[str, Any]] = [
            _otlp_attr("langfuse.trace.name", self.name),
            _otlp_attr("langfuse.environment", self.environment),
            _otlp_attr("langfuse.trace.tags", list(self.tags)),
            _otlp_attr("langfuse.observation.type", "span"),
        ]
        for key, value in sorted(self.metadata.items()):
            if value is not None:
                root_attrs.append(_otlp_attr(f"langfuse.trace.metadata.{key}", value))

        root_status_code = 2 if self.metadata.get("status") == "error" else 1
        root_span: dict[str, Any] = {
            "traceId": self.otlp_trace_id,
            "spanId": root_span_id,
            "name": self.name,
            "kind": 2,  # SERVER=2
            "startTimeUnixNano": _unix_nano(self.timestamp),
            "endTimeUnixNano": _unix_nano(self.end_time),
            "attributes": root_attrs,
            "status": {"code": root_status_code},
        }
        spans = [
            root_span,
            *(
                obs.to_otlp_span(
                    self.otlp_trace_id,
                    root_span_id,
                    environment=self.environment,
                    tags=self.tags,
                )
                for obs in self.observations
            ),
        ]
        return {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            _otlp_attr("service.name", "p135-ai-gateway"),
                            _otlp_attr("deployment.environment", self.environment),
                        ]
                    },
                    "scopeSpans": [
                        {
                            "scope": {"name": "p135.observability.langfuse", "version": "2.0"},
                            "spans": spans,
                        }
                    ],
                }
            ]
        }


def _offset_time(base: datetime, started_ms: float, point_ms: float | None, fallback: datetime) -> datetime:
    if point_ms is None:
        return fallback
    delta_ms = max(0.0, point_ms - started_ms)
    return (base + timedelta(milliseconds=delta_ms)).astimezone(UTC)


def _classifier_observation(
    trace: RequestTrace, routing_trace: RoutingTrace, *, created_at: datetime, started_ms: float,
    shared_child_meta: dict[str, Any],
) -> LangfuseObservation:
    cls_start = _offset_time(created_at, started_ms, routing_trace.classifier_started_ms, created_at)
    cls_end = _offset_time(created_at, started_ms, routing_trace.classifier_ended_ms, cls_start)
    if cls_end < cls_start:
        cls_end = cls_start
    cls_meta: dict[str, Any] = {
        **shared_child_meta,
        "difficulty_source": routing_trace.difficulty_source,
        "classifier_status": routing_trace.classifier_status or "skipped",
        "task_type": trace.classification.task_type if trace.classification else None,
        "difficulty": trace.classification.difficulty if trace.classification else routing_trace.difficulty,
        "confidence": trace.classification.confidence if trace.classification else None,
        "classifier_model": routing_trace.classifier_model,
    }
    cls_usage = routing_trace.classifier_usage.model_dump() if routing_trace.classifier_usage else None
    # Chi phí classifier do Gateway tính khi ghi trace F04; Langfuse nhận đúng số đó, không tự định giá.
    cls_cost = next((call.estimated_cost_usd for call in trace.auxiliary_calls), None)
    cls_meta["estimated_cost_usd"] = str(cls_cost) if cls_cost is not None else None
    cls_level: Literal["DEFAULT", "WARNING", "ERROR"] = (
        "WARNING" if routing_trace.classifier_status in ("timeout", "error", "low_confidence") else "DEFAULT"
    )
    return LangfuseObservation(
        id=f"{trace.id}_classifier",
        kind="generation" if routing_trace.classifier_model else "span",
        name="classifier",
        start_time=cls_start,
        end_time=cls_end,
        model=routing_trace.classifier_model,
        level=cls_level,
        status_message=routing_trace.classifier_status,
        usage=cls_usage,
        cost_details={"total": float(cls_cost)} if cls_cost is not None else None,
        metadata=cls_meta,
    )


def _observations(
    trace: RequestTrace, routing_trace: RoutingTrace | None, *, created_at: datetime, started_ms: float,
    environment: str, tags: tuple[str, ...],
) -> tuple[list[LangfuseObservation], datetime]:
    observations: list[LangfuseObservation] = []
    shared_child_meta: dict[str, Any] = {
        "gateway_request_id": trace.id,
        "application_id": trace.application_id,
        "environment": environment,
        "tags": list(tags),
    }

    if routing_trace is not None:
        classifier = _classifier_observation(
            trace, routing_trace, created_at=created_at, started_ms=started_ms, shared_child_meta=shared_child_meta,
        )
        observations.append(classifier)
        decision_start = classifier.end_time
        decision_end = _offset_time(created_at, started_ms, routing_trace.decision_at_ms, decision_start)
        candidate_route = list(routing_trace.selected_route)
        skipped = [{"model_id": skipped.model_id, "reason": skipped.reason} for skipped in routing_trace.skipped]
    else:
        # Gateway Go không có classifier. Nó để quyết định của router trong trace, chỉ lấy ID model và lý do loại.
        decision_start = created_at
        decision_end = trace.attempts[0].dispatched_at.astimezone(UTC) if trace.attempts else created_at
        decision = trace.routing_decision
        candidate_route = (
            [decision["selected_model"], *decision["fallback_models"]]
            if decision else [attempt.model_id for attempt in trace.attempts]
        )
        skipped = [
            {"model_id": excluded["model_id"], "reason": excluded["reason"]}
            for excluded in (decision or {}).get("excluded_models") or ()
        ]
    decision_end = max(decision_start, decision_end)
    routing_meta: dict[str, Any] = {
        **shared_child_meta,
        "policy_version": _policy_version(trace, routing_trace),
        "selected_model": trace.routing.selected_model if trace.routing else None,
        "actual_model": trace.routing.actual_model if trace.routing else None,
        "routing_reason": trace.routing.reason if trace.routing else None,
        "candidate_route": candidate_route,
        "fallback_models": list(trace.routing.fallback_models) if trace.routing else [],
        "fallback_used": trace.fallback_used,
        "skipped_candidates": skipped,
    }
    observations.append(
        LangfuseObservation(
            id=f"{trace.id}_routing_decision",
            kind="span",
            name="routing_decision",
            start_time=decision_start,
            end_time=decision_end,
            level="DEFAULT",
            metadata=routing_meta,
        )
    )

    last_end = decision_end
    for attempt in trace.attempts:
        attempt_start = attempt.dispatched_at.astimezone(UTC)
        attempt_end = (
            attempt_start + timedelta(milliseconds=attempt.latency_ms)
            if attempt.latency_ms is not None
            else attempt_start
        )
        if attempt_end > last_end:
            last_end = attempt_end
        attempt_usage = attempt.usage.model_dump() if attempt.usage is not None else None
        cost_details = (
            {"total": float(attempt.estimated_cost_usd)} if attempt.estimated_cost_usd is not None else None
        )
        attempt_level: Literal["DEFAULT", "WARNING", "ERROR"] = (
            "DEFAULT" if attempt.status == "success" else ("WARNING" if attempt.status == "timeout" else "ERROR")
        )
        observations.append(
            LangfuseObservation(
                id=f"{trace.id}_attempt_{attempt.attempt_number}",
                kind="generation",
                name=f"provider_attempt_{attempt.attempt_number}",
                start_time=attempt_start,
                end_time=attempt_end,
                model=attempt.model_id,
                level=attempt_level,
                status_message=attempt.error_code or attempt.status,
                usage=attempt_usage,
                cost_details=cost_details,
                metadata={
                    **shared_child_meta,
                    "attempt_number": attempt.attempt_number,
                    "model_id": attempt.model_id,
                    "status": attempt.status,
                    "latency_ms": attempt.latency_ms,
                    "error_code": attempt.error_code,
                    "estimated_cost_usd": (
                        str(attempt.estimated_cost_usd) if attempt.estimated_cost_usd is not None else None
                    ),
                    "is_fallback": attempt.attempt_number > 1,
                },
            )
        )

    return observations, last_end


def _policy_version(trace: RequestTrace, routing_trace: RoutingTrace | None) -> str | None:
    if trace.routing is not None:
        return trace.routing.policy_version
    return routing_trace.policy_version if routing_trace is not None else None


def build_langfuse_payload(
    trace: RequestTrace,
    routing_trace: RoutingTrace | None,
    *,
    started_ms: float,
    environment: str = "staging",
) -> LangfuseTracePayload:
    """Build a strictly allowlisted, metadata-only Langfuse OTLP trace with ordered spans.

    `routing_trace` is missing for cache hits and for traces written by the Go gateway.
    """
    created_at = trace.created_at.astimezone(UTC)
    tags = (
        f"env:{environment}",
        f"app:{trace.application_id}",
        f"status:{trace.status}",
        *(("fallback",) if trace.fallback_used else ()),
    )
    if trace.cache == "hit":
        observations, last_end = [], created_at
    else:
        observations, last_end = _observations(
            trace, routing_trace, created_at=created_at, started_ms=started_ms, environment=environment, tags=tags,
        )
    trace_end = (
        max(last_end, created_at + timedelta(milliseconds=trace.latency_ms))
        if trace.latency_ms is not None
        else last_end
    )
    trace_metadata = sanitize_metadata_value({
        "gateway_request_id": trace.id,
        "application_id": trace.application_id,
        "policy_version": _policy_version(trace, routing_trace),
        "status": trace.status,
        "selected_model": trace.routing.selected_model if trace.routing else None,
        "actual_model": trace.routing.actual_model if trace.routing else None,
        "routing_reason": trace.routing.reason if trace.routing else None,
        "fallback_used": trace.fallback_used,
        "error_code": trace.error_code,
        "pii_masked_count": trace.pii_masked_count,
        "latency_ms": trace.latency_ms,
        "estimated_cost_usd": str(trace.estimated_cost_usd) if trace.estimated_cost_usd is not None else None,
        "attempt_count": len(trace.attempts),
        "cache": trace.cache,
        "cache_bypass_reason": trace.cache_bypass_reason,
        "cache_source_request_id": trace.cache_source_request_id,
        "environment": environment,
    })
    return LangfuseTracePayload(
        trace_id=trace.id,
        otlp_trace_id=_otlp_trace_id(trace.id),
        name="gateway.route",
        timestamp=created_at,
        end_time=trace_end,
        environment=environment,
        tags=tags,
        metadata=trace_metadata,
        observations=tuple(observations),
    )


def _parse_rejected_spans(partial: Any) -> int:
    """Parse OTLP ExportTracePartialSuccess.rejectedSpans across JSON int and proto3 string forms."""
    if not isinstance(partial, dict):
        return 0
    raw = partial.get("rejectedSpans")
    if raw is None or isinstance(raw, bool):
        return 0
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return 0
        try:
            return int(stripped)
        except ValueError:
            return 1
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 1


class LangfuseSink(Protocol):
    def send(self, *payloads: LangfuseTracePayload) -> None: ...

    def close(self) -> None: ...


class LangfuseOtlpHttpSink:
    """Modern Langfuse OTLP/HTTP JSON sink posting to /api/public/otel/v1/traces."""

    def __init__(self, settings: LangfuseSettings, *, client: httpx.Client | None = None) -> None:
        self._endpoint = f"{settings.resolved_host}{OTLP_TRACES_PATH}"
        self._owns_client = client is None
        self._client = client or httpx.Client(
            auth=(settings.public_key.strip(), settings.secret_key.strip()),
            timeout=settings.timeout_seconds,
            follow_redirects=False,
            headers={
                "Content-Type": "application/json",
                "x-langfuse-ingestion-version": LANGFUSE_INGESTION_VERSION,
            },
        )

    def send(self, *payloads: LangfuseTracePayload) -> None:
        response = self._client.post(
            self._endpoint,
            json={"resourceSpans": [
                resource for payload in payloads for resource in payload.to_otlp_payload()["resourceSpans"]
            ]},
            headers={"x-langfuse-ingestion-version": LANGFUSE_INGESTION_VERSION},
            follow_redirects=False,
        )
        if response.status_code != 200:
            raise LangfuseIngestRejectedError(f"OTLP ingest rejected with HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise LangfuseIngestRejectedError("Invalid OTLP JSON response") from None
        if not isinstance(body, dict):
            raise LangfuseIngestRejectedError("Invalid OTLP JSON response")
        partial = body.get("partialSuccess")
        if partial is not None and not isinstance(partial, dict):
            raise LangfuseIngestRejectedError("Invalid OTLP partial success response")
        rejected = _parse_rejected_spans(partial)
        if rejected > 0:
            raise LangfuseIngestRejectedError(f"OTLP ingest partially rejected {rejected} span(s)")

    def close(self) -> None:
        if self._owns_client:
            self._client.close()


class TelemetryExporter(Protocol):
    def emit(
        self,
        trace: RequestTrace,
        routing_trace: RoutingTrace | None,
        *,
        started_ms: float,
    ) -> None: ...

    def emit_stored(self, traces: Sequence[RequestTrace]) -> None: ...

    def flush(self, timeout: float = 2.0) -> None: ...

    def close(self) -> None: ...


class LangfuseTelemetryExporter:
    """Out-of-band, fault-isolated OTLP exporter from F01/F04 metadata to Langfuse."""

    def __init__(
        self,
        settings: LangfuseSettings,
        *,
        sink: LangfuseSink | None = None,
    ) -> None:
        self._settings = settings
        self._enabled = False
        self._sink: LangfuseSink | None = None
        self._queue: queue.Queue[tuple[LangfuseTracePayload, ...] | None] = queue.Queue(maxsize=settings.max_queue_size)
        self._worker: threading.Thread | None = None
        self._closed = False
        self.exported_count = 0
        self.error_count = 0
        self.dropped_count = 0

        if not settings.enabled:
            return
        if sink is not None:
            self._sink = sink
            self._enabled = True
        elif settings.configured:
            self._sink = LangfuseOtlpHttpSink(settings)
            self._enabled = True
        else:
            logger.warning("langfuse_disabled reason=missing_credentials_or_host")
            return

        self._worker = threading.Thread(target=self._run, name="langfuse-telemetry", daemon=True)
        self._worker.start()

    @classmethod
    def from_settings(cls, settings: LangfuseSettings | None = None) -> LangfuseTelemetryExporter:
        return cls(settings or LangfuseSettings())

    @property
    def enabled(self) -> bool:
        return self._enabled

    def emit(
        self,
        trace: RequestTrace,
        routing_trace: RoutingTrace | None,
        *,
        started_ms: float,
    ) -> None:
        if not self._enabled or self._closed:
            return
        payload = self._build(trace, routing_trace, started_ms)
        if payload is not None:
            self._enqueue((payload,))

    def emit_stored(self, traces: Sequence[RequestTrace]) -> None:
        """Export traces read back from the F04 stream. A flush is larger than the queue, so several share one request."""
        if not self._enabled or self._closed:
            return
        payloads = [payload for trace in traces if (payload := self._build(trace, None, 0.0)) is not None]
        for start in range(0, len(payloads), MAX_TRACES_PER_SEND):
            self._enqueue(tuple(payloads[start:start + MAX_TRACES_PER_SEND]))

    def _build(
        self, trace: RequestTrace, routing_trace: RoutingTrace | None, started_ms: float,
    ) -> LangfuseTracePayload | None:
        try:
            return build_langfuse_payload(
                trace,
                routing_trace,
                started_ms=started_ms,
                environment=self._settings.environment,
            )
        except Exception as exc:  # noqa: BLE001 — telemetry must never affect Gateway or F04
            self.error_count += 1
            logger.warning("langfuse_build_failed request=%s type=%s", trace.id, type(exc).__name__)
            return None

    def _enqueue(self, payloads: tuple[LangfuseTracePayload, ...]) -> None:
        try:
            self._queue.put_nowait(payloads)
        except queue.Full:
            self.dropped_count += len(payloads)
            logger.warning("langfuse_drop request=%s traces=%d reason=queue_full", payloads[0].trace_id, len(payloads))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                if self._sink is not None:
                    self._sink.send(*item)
                    self.exported_count += len(item)
            except Exception as exc:  # noqa: BLE001 — isolate export failures completely
                self.error_count += len(item)
                logger.warning(
                    "langfuse_export_failed request=%s traces=%d type=%s", item[0].trace_id, len(item), type(exc).__name__,
                )
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 2.0) -> None:
        if not self._enabled:
            return
        done = threading.Event()

        def _wait() -> None:
            self._queue.join()
            done.set()

        waiter = threading.Thread(target=_wait, daemon=True)
        waiter.start()
        done.wait(timeout=timeout)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._enabled and self._worker is not None:
            try:
                self._queue.put(None, timeout=1.0)
            except queue.Full:
                pass
            self._worker.join(timeout=2.0)
        if self._sink is not None:
            try:
                self._sink.close()
            except Exception as exc:  # noqa: BLE001
                logger.warning("langfuse_close_failed type=%s", type(exc).__name__)
