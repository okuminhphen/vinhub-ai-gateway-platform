"""Async Jev Decision Model HTTP Client (Section 10 & Section 12).

Supports both:
- TypeSafe native Jev API (`POST https://api.typesafe.ai/v1/systemone`, `choice` key)
- OpenRouter Decisions API (`POST https://openrouter.ai/api/alpha/decisions`, `selected` key)

Features:
- Async `httpx.AsyncClient` with connection reuse.
- Configurable timeout and bounded retries on transient errors.
- Strict response schema validation and normalization into `JevDecisionResult`.
- Routing latency and routing cost measurement.
- Never logs or leaks API keys.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal, Protocol

import httpx

from src.services.smart_routing.contracts import JevDecisionResult

if TYPE_CHECKING:
    from src.config import Settings

logger = logging.getLogger(__name__)

DEFAULT_TYPESAFE_URL = "https://api.typesafe.ai/v1/systemone"
DEFAULT_OPENROUTER_URL = "https://openrouter.ai/api/alpha/decisions"
DEFAULT_JEV_MODEL = "jev-1.14.0"


class JevClientProtocol(Protocol):
    model: str

    async def decide(self, payload: dict[str, Any]) -> JevDecisionResult: ...

    async def aclose(self) -> None: ...


class JevClient:
    def __init__(
        self,
        *,
        api_key: str,
        provider: Literal["typesafe", "openrouter"] = "typesafe",
        base_url: str | None = None,
        model: str = DEFAULT_JEV_MODEL,
        timeout_ms: int = 5000,
        max_retries: int = 1,
        http_client: httpx.AsyncClient | None = None,
    ):
        clean_key = api_key.split("#", 1)[0].strip() if "#" in api_key else api_key.strip()
        self._api_key = clean_key
        self.provider = provider
        self.base_url = (
            base_url
            or (DEFAULT_OPENROUTER_URL if provider == "openrouter" else DEFAULT_TYPESAFE_URL)
        ).rstrip("/")
        self.model = model
        self.timeout_ms = timeout_ms
        self.max_retries = max_retries
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_ms / 1000.0),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> JevClient | None:
        if settings.jev_provider == "openrouter":
            raw_key = settings.openrouter_api_key
            url = settings.jev_base_url or DEFAULT_OPENROUTER_URL
        else:
            raw_key = settings.typesafe_api_key
            url = settings.jev_base_url or DEFAULT_TYPESAFE_URL
        key = raw_key.split("#", 1)[0].strip() if "#" in raw_key else raw_key.strip()
        if not key:
            return None
        return cls(
            api_key=key,
            provider=settings.jev_provider,
            base_url=url,
            model=settings.jev_model,
            timeout_ms=settings.jev_timeout_ms,
            max_retries=settings.jev_max_retries,
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def decide(self, payload: dict[str, Any]) -> JevDecisionResult:
        if not self._api_key:
            return JevDecisionResult(
                decision_model=self.model,
                status="unconfigured",
                error="Jev API key is not configured.",
            )

        started = monotonic()
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_error: str | None = None
        last_status: Literal["timeout", "error", "invalid_response"] = "error"

        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.post(
                    self.base_url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_ms / 1000.0,
                )
            except httpx.TimeoutException:
                last_status = "timeout"
                last_error = f"Jev request timed out after {self.timeout_ms}ms."
                continue
            except httpx.HTTPError as exc:
                last_status = "error"
                last_error = f"Jev HTTP transport error: {type(exc).__name__}"
                continue

            if response.status_code >= 500 or response.status_code == 429:
                last_status = "error"
                last_error = f"Jev upstream returned HTTP {response.status_code}."
                if attempt < self.max_retries:
                    continue
                break

            if response.status_code >= 400:
                latency_ms = int((monotonic() - started) * 1000)
                return JevDecisionResult(
                    decision_model=self.model,
                    routing_latency_ms=latency_ms,
                    status="error",
                    error=f"Jev rejected request with HTTP {response.status_code}.",
                )

            try:
                body = response.json()
            except ValueError:
                latency_ms = int((monotonic() - started) * 1000)
                return JevDecisionResult(
                    decision_model=self.model,
                    routing_latency_ms=latency_ms,
                    status="invalid_response",
                    error="Jev returned invalid JSON.",
                )

            latency_ms = int((monotonic() - started) * 1000)
            return normalize_jev_response(body, default_model=self.model, routing_latency_ms=latency_ms)

        latency_ms = int((monotonic() - started) * 1000)
        logger.warning("jev_decision_failed status=%s latency_ms=%d error=%s", last_status, latency_ms, last_error)
        return JevDecisionResult(
            decision_model=self.model,
            routing_latency_ms=latency_ms,
            status=last_status,
            error=last_error,
        )


def normalize_jev_response(
    body: Any,
    *,
    default_model: str = DEFAULT_JEV_MODEL,
    routing_latency_ms: int = 0,
    question_key: str = "selected_model",
) -> JevDecisionResult:
    """Normalize TypeSafe native or OpenRouter Decisions response into `JevDecisionResult`."""
    if not isinstance(body, dict):
        return JevDecisionResult(
            decision_model=default_model,
            routing_latency_ms=routing_latency_ms,
            status="invalid_response",
            error="Jev response root is not a JSON object.",
        )

    answers = body.get("answers")
    if not isinstance(answers, dict) or question_key not in answers:
        return JevDecisionResult(
            decision_model=str(body.get("model") or default_model),
            routing_latency_ms=routing_latency_ms,
            status="invalid_response",
            error=f"Jev response missing answers['{question_key}'].",
        )

    answer = answers[question_key]
    if not isinstance(answer, dict):
        return JevDecisionResult(
            decision_model=str(body.get("model") or default_model),
            routing_latency_ms=routing_latency_ms,
            status="invalid_response",
            error="Jev answer entry is not an object.",
        )

    # TypeSafe native uses `choice`; OpenRouter Decisions uses `selected`.
    selected = answer.get("choice") if answer.get("choice") is not None else answer.get("selected")
    if not isinstance(selected, str) or not selected.strip():
        return JevDecisionResult(
            decision_model=str(body.get("model") or default_model),
            routing_latency_ms=routing_latency_ms,
            status="invalid_response",
            error="Jev answer missing selected model choice.",
        )

    raw_probs = answer.get("probabilities")
    probabilities: dict[str, float] = {}
    if isinstance(raw_probs, dict):
        for k, v in raw_probs.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= float(v) <= 1.0:
                probabilities[str(k)] = float(v)

    selection_prob = probabilities.get(selected)
    raw_conf = answer.get("confidence")
    confidence = (
        float(raw_conf)
        if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) and 0.0 <= float(raw_conf) <= 1.0
        else None
    )

    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    in_tok = usage.get("input_tokens") if usage.get("input_tokens") is not None else usage.get("prompt_tokens")
    out_tok = usage.get("output_tokens") if usage.get("output_tokens") is not None else usage.get("completion_tokens")
    raw_cost = usage.get("cost")
    if isinstance(raw_cost, (int, float, str)) and raw_cost != "":
        routing_cost = Decimal(str(raw_cost))
    elif isinstance(in_tok, int) and in_tok >= 0:
        # TypeSafe published pricing for Jev System One: $0.042 / 1M input tokens, $0.00 output.
        routing_cost = (Decimal(in_tok) * Decimal("0.042") / Decimal("1000000")).quantize(
            Decimal("0.00000001")
        )
    else:
        routing_cost = None

    return JevDecisionResult(
        decision_model=str(body.get("model") or default_model),
        selected_model=selected,
        selection_probability=selection_prob,
        candidate_probabilities=probabilities,
        confidence=confidence,
        routing_latency_ms=routing_latency_ms,
        routing_cost_usd=routing_cost,
        input_tokens=int(in_tok) if isinstance(in_tok, int) and in_tok >= 0 else None,
        output_tokens=int(out_tok) if isinstance(out_tok, int) and out_tok >= 0 else None,
        status="success",
    )
