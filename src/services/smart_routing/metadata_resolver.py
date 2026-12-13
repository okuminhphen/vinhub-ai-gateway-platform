"""Automatic Model Metadata Resolver (Section 6).

Resolves normalized capability profiles from:
1. Existing catalog / provider configuration.
2. Verified built-in alias registry & LiteLLM metadata (when installed).
3. Optional OpenRouter Models API (on explicit refresh only, never per-request).
4. Administrator-provided overrides (always take highest precedence).

Unknown capabilities are represented explicitly as None (never fabricated).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import httpx

from src.services.smart_routing.contracts import (
    ModelCapabilityFlags,
    ModelCapabilityProfile,
    ModelPerformanceInfo,
    ModelPricingInfo,
)

if TYPE_CHECKING:
    from src.models.policy import Model, Provider

logger = logging.getLogger(__name__)

# Verified canonical metadata for common models (explicit ID/alias match only).
_VERIFIED_REGISTRY: dict[str, dict[str, Any]] = {
    "gpt-4o": {
        "display_name": "GPT-4o",
        "description": "Multimodal flagship model for general reasoning, coding, and tool calling.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 128_000, "max_output_tokens": 16_384,
        "price_in": Decimal("2.50"), "price_out": Decimal("10.00"),
    },
    "gpt-4o-mini": {
        "display_name": "GPT-4o mini",
        "description": "Fast, low-cost multimodal model for everyday tasks, extraction, and tool use.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 128_000, "max_output_tokens": 16_384,
        "price_in": Decimal("0.15"), "price_out": Decimal("0.60"),
    },
    "gpt-4.1": {
        "display_name": "GPT-4.1",
        "description": "High-precision coding, instruction following, and long-context reasoning model.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 1_047_576, "max_output_tokens": 32_768,
        "price_in": Decimal("2.00"), "price_out": Decimal("8.00"),
    },
    "gpt-4.1-mini": {
        "display_name": "GPT-4.1 mini",
        "description": "Balanced speed and coding accuracy with 1M context window.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 1_047_576, "max_output_tokens": 32_768,
        "price_in": Decimal("0.40"), "price_out": Decimal("1.60"),
    },
    "gpt-4.1-nano": {
        "display_name": "GPT-4.1 nano",
        "description": "Ultra-fast, lowest-cost model for simple classification, extraction, and short replies.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 1_047_576, "max_output_tokens": 32_768,
        "price_in": Decimal("0.10"), "price_out": Decimal("0.40"),
    },
    "o3-mini": {
        "display_name": "o3-mini",
        "description": "Dedicated STEM, math, and multi-step algorithmic reasoning model.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 200_000, "max_output_tokens": 100_000,
        "price_in": Decimal("1.10"), "price_out": Decimal("4.40"),
    },
    "gemini-2.5-flash": {
        "display_name": "Gemini 2.5 Flash",
        "description": "High-throughput multimodal model with strong reasoning and low latency.",
        "text": True, "vision": True, "audio": True,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 1_048_576, "max_output_tokens": 65_536,
        "price_in": Decimal("0.15"), "price_out": Decimal("0.60"),
    },
    "gemini-2.5-pro": {
        "display_name": "Gemini 2.5 Pro",
        "description": "Advanced multimodal reasoning, long-context analysis, and complex coding model.",
        "text": True, "vision": True, "audio": True,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 1_048_576, "max_output_tokens": 65_536,
        "price_in": Decimal("1.25"), "price_out": Decimal("10.00"),
    },
    "gemini-2.0-flash": {
        "display_name": "Gemini 2.0 Flash",
        "description": "Low-latency multimodal model for fast generation and tool calling.",
        "text": True, "vision": True, "audio": True,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 1_048_576, "max_output_tokens": 8_192,
        "price_in": Decimal("0.10"), "price_out": Decimal("0.40"),
    },
    "claude-3-5-sonnet-20241022": {
        "display_name": "Claude 3.5 Sonnet",
        "description": "Strong software engineering, structured analysis, and nuanced writing model.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 200_000, "max_output_tokens": 8_192,
        "price_in": Decimal("3.00"), "price_out": Decimal("15.00"),
    },
    "claude-3-5-haiku-20241022": {
        "display_name": "Claude 3.5 Haiku",
        "description": "Fast, cost-effective model for responsive chat, summarization, and tool use.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 200_000, "max_output_tokens": 8_192,
        "price_in": Decimal("0.80"), "price_out": Decimal("4.00"),
    },
    "llama-3.3-70b-versatile": {
        "display_name": "Llama 3.3 70B Versatile",
        "description": "Fast open-weights model for general text generation, summarization, and tool calling.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 128_000, "max_output_tokens": 32_768,
        "price_in": Decimal("0.59"), "price_out": Decimal("0.79"),
    },
    "llama-3.1-8b-instant": {
        "display_name": "Llama 3.1 8B Instant",
        "description": "Ultra-low latency open-weights model for lightweight text tasks.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": False, "reasoning": False,
        "context_window": 128_000, "max_output_tokens": 8_192,
        "price_in": Decimal("0.05"), "price_out": Decimal("0.08"),
    },
    "gpt-5.4": {
        "display_name": "GPT-5.4",
        "description": "Frontier flagship model for complex multi-step reasoning, STEM, coding, and high-stakes analysis.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 272_000, "max_output_tokens": 32_768,
        "price_in": Decimal("2.50"), "price_out": Decimal("15.00"),
    },
    "gpt-5.4-mini": {
        "display_name": "GPT-5.4 mini",
        "description": "Strong mid-tier reasoning and coding model balancing quality and cost.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 272_000, "max_output_tokens": 32_768,
        "price_in": Decimal("0.75"), "price_out": Decimal("4.50"),
    },
    "gpt-5-mini": {
        "display_name": "GPT-5 mini",
        "description": "Fast, cost-effective OpenAI reasoning model for everyday tasks and structured outputs.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 272_000, "max_output_tokens": 32_768,
        "price_in": Decimal("0.25"), "price_out": Decimal("2.00"),
    },
    "gpt-5-nano": {
        "display_name": "GPT-5 nano",
        "description": "Ultra-fast, lowest-cost model for simple classification, extraction, and short replies.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 272_000, "max_output_tokens": 16_384,
        "price_in": Decimal("0.05"), "price_out": Decimal("0.40"),
    },
    "gpt-6-luna": {
        "display_name": "GPT-6 Luna",
        "description": "High-throughput low-cost OpenAI model for lightweight generation and routing.",
        "text": True, "vision": True, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 272_000, "max_output_tokens": 16_384,
        "price_in": Decimal("0.10"), "price_out": Decimal("0.50"),
    },
    "gemini-3.5-flash-lite": {
        "display_name": "Gemini 3.5 Flash-Lite",
        "description": "Ultra-fast, low-cost Gemini model suited for straightforward Q&A, summaries, and routine tasks.",
        "text": True, "vision": True, "audio": True,
        "function_calling": True, "structured_output": True, "reasoning": False,
        "context_window": 1_048_576, "max_output_tokens": 8_192,
        "price_in": Decimal("0.30"), "price_out": Decimal("2.50"),
    },
    "gemini-3.6-flash": {
        "display_name": "Gemini 3.6 Flash",
        "description": "Balanced speed and multimodal reasoning Gemini model for general workloads.",
        "text": True, "vision": True, "audio": True,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 1_048_576, "max_output_tokens": 65_536,
        "price_in": Decimal("0.75"), "price_out": Decimal("3.75"),
    },
    "qwen/qwen3.8-27b": {
        "display_name": "Qwen 3.8 27B",
        "description": "Fast open-weights 27B model on Groq for structured output, reasoning, and multilingual tasks.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 131_072, "max_output_tokens": 8_192,
        "price_in": Decimal("0.20"), "price_out": Decimal("0.60"),
    },
    "openai/gpt-oss-120b": {
        "display_name": "GPT-OSS 120B",
        "description": "Large 120B open-weights reasoning model on Groq for complex analysis and coding.",
        "text": True, "vision": False, "audio": False,
        "function_calling": True, "structured_output": True, "reasoning": True,
        "context_window": 131_072, "max_output_tokens": 16_384,
        "price_in": Decimal("0.15"), "price_out": Decimal("0.60"),
    },
}

_EXPLICIT_ALIASES: dict[str, str] = {
    "openai/gpt-4o": "gpt-4o",
    "openai/gpt-4o-mini": "gpt-4o-mini",
    "openai/gpt-4.1": "gpt-4.1",
    "openai/gpt-4.1-mini": "gpt-4.1-mini",
    "openai/gpt-4.1-nano": "gpt-4.1-nano",
    "openai/o3-mini": "o3-mini",
    "google/gemini-2.5-flash": "gemini-2.5-flash",
    "google/gemini-2.5-pro": "gemini-2.5-pro",
    "google/gemini-2.0-flash": "gemini-2.0-flash",
    "gemini/gemini-2.5-flash": "gemini-2.5-flash",
    "gemini/gemini-2.5-pro": "gemini-2.5-pro",
    "gemini/gemini-2.0-flash": "gemini-2.0-flash",
    "anthropic/claude-3-5-sonnet-20241022": "claude-3-5-sonnet-20241022",
    "anthropic/claude-3-5-haiku-20241022": "claude-3-5-haiku-20241022",
    "groq/llama-3.3-70b-versatile": "llama-3.3-70b-versatile",
    "groq/llama-3.1-8b-instant": "llama-3.1-8b-instant",
}


def _lookup_litellm_metadata(model_name: str) -> dict[str, Any] | None:
    """Best-effort lookup in local litellm.model_cost (no network calls)."""
    try:
        import litellm  # type: ignore[import-untyped]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to load litellm metadata for %s: %s", model_name, exc)
        return None
    table = getattr(litellm, "model_cost", None)
    if not isinstance(table, dict):
        return None
    entry = table.get(model_name)
    if not isinstance(entry, dict):
        return None
    in_cost = entry.get("input_cost_per_token")
    out_cost = entry.get("output_cost_per_token")
    return {
        "text": True,
        "vision": entry.get("supports_vision"),
        "audio": entry.get("supports_audio_input"),
        "function_calling": entry.get("supports_function_calling"),
        "structured_output": entry.get("supports_response_schema"),
        "reasoning": entry.get("supports_reasoning"),
        "context_window": entry.get("max_input_tokens") or entry.get("max_tokens"),
        "max_output_tokens": entry.get("max_output_tokens"),
        "price_in": Decimal(str(in_cost)) * Decimal(1_000_000) if isinstance(in_cost, (int, float)) else None,
        "price_out": Decimal(str(out_cost)) * Decimal(1_000_000) if isinstance(out_cost, (int, float)) else None,
    }


def _bool_or_none(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


class ModelMetadataResolver:
    """Resolves and normalizes model metadata without making per-request network calls."""

    def __init__(self, *, openrouter_cache: dict[str, dict[str, Any]] | None = None):
        self._openrouter_cache: dict[str, dict[str, Any]] = openrouter_cache or {}

    def lookup_static(self, model_name: str) -> tuple[dict[str, Any] | None, str]:
        normalized = model_name.strip().lower()
        canonical = _EXPLICIT_ALIASES.get(normalized, normalized)
        if canonical in _VERIFIED_REGISTRY:
            return dict(_VERIFIED_REGISTRY[canonical]), "verified_registry"
        if normalized in self._openrouter_cache:
            return dict(self._openrouter_cache[normalized]), "openrouter"
        litellm_meta = _lookup_litellm_metadata(model_name)
        if litellm_meta is not None:
            return litellm_meta, "litellm"
        return None, "catalog"

    async def fetch_openrouter_model(self, model_name: str, *, timeout_seconds: float = 5.0) -> dict[str, Any] | None:
        """Explicit refresh helper (called only on registration/refresh, never per user request)."""
        target = model_name.strip().lower()
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.get("https://openrouter.ai/api/v1/models")
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch OpenRouter metadata for %s: %s", model_name, exc)
            return None
        for item in payload.get("data", []):
            item_id = str(item.get("id", "")).strip().lower()
            if item_id == target:
                arch = item.get("architecture") or {}
                modalities = arch.get("input_modalities") or []
                supported_params = set(item.get("supported_parameters") or [])
                pricing = item.get("pricing") or {}
                top_provider = item.get("top_provider") or {}
                parsed = {
                    "display_name": item.get("name") or model_name,
                    "description": item.get("description"),
                    "text": "text" in modalities if modalities else True,
                    "vision": "image" in modalities if modalities else None,
                    "audio": "audio" in modalities if modalities else None,
                    "function_calling": "tools" in supported_params if supported_params else None,
                    "structured_output": "structured_outputs" in supported_params or "response_format" in supported_params
                    if supported_params else None,
                    "reasoning": "reasoning" in supported_params if supported_params else None,
                    "context_window": _int_or_none(item.get("context_length")),
                    "max_output_tokens": _int_or_none(top_provider.get("max_completion_tokens")),
                    "price_in": (
                        Decimal(str(pricing["prompt"])) * Decimal(1_000_000)
                        if pricing.get("prompt") not in (None, "") else None
                    ),
                    "price_out": (
                        Decimal(str(pricing["completion"])) * Decimal(1_000_000)
                        if pricing.get("completion") not in (None, "") else None
                    ),
                }
                self._openrouter_cache[target] = parsed
                return parsed
        return None

    def enrich_catalog_fields(
        self,
        model_name: str,
        *,
        existing_capabilities: dict[str, Any] | None = None,
        existing_context_limit: int | None = None,
        existing_display_name: str | None = None,
        existing_description: str | None = None,
        external_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compute merged metadata for model registration / refresh. Admin overrides win."""
        caps = dict(existing_capabilities or {})
        base, source = (external_override, "openrouter") if external_override else self.lookup_static(model_name)
        merged_caps = dict(caps)
        if base:
            for key in ("text", "vision", "audio", "function_calling", "structured_output", "reasoning", "max_output_tokens"):
                if key not in merged_caps and base.get(key) is not None:
                    merged_caps[key] = base[key]
        context_limit = existing_context_limit or (base.get("context_window") if base else None)
        display_name = existing_display_name or (base.get("display_name") if base else None) or model_name
        description = existing_description or (base.get("description") if base else None)
        return {
            "capabilities": merged_caps,
            "context_limit": context_limit,
            "display_name": display_name,
            "description": description,
            "metadata_source": "admin_override" if caps and base is None else source,
            "metadata_updated_at": datetime.now(UTC),
        }

    def resolve_profile(
        self,
        model: Model,
        provider: Provider,
        *,
        at: datetime | None = None,
        performance: ModelPerformanceInfo | None = None,
    ) -> ModelCapabilityProfile:
        """Build a normalized `ModelCapabilityProfile` from catalog + cached metadata."""
        now = at or datetime.now(UTC)
        caps = model.capabilities or {}
        static_meta, static_source = self.lookup_static(model.model_name)

        def pick_bool(key: str, default: bool | None = None) -> bool | None:
            if key in caps and isinstance(caps[key], bool):
                return caps[key]
            if static_meta and key in static_meta:
                return _bool_or_none(static_meta[key])
            return default

        def pick_int(key: str, model_val: int | None = None) -> int | None:
            if model_val is not None and model_val > 0:
                return model_val
            if key in caps:
                parsed = _int_or_none(caps[key])
                if parsed is not None:
                    return parsed
            if static_meta and key in static_meta:
                return _int_or_none(static_meta[key])
            return None

        # Effective price at `now`
        active_price = next(
            (p for p in reversed(model.prices) if p.effective_from <= now),
            model.prices[-1] if model.prices else None,
        )
        price_in = active_price.price_in if active_price and active_price.price_in is not None else (
            static_meta.get("price_in") if static_meta else None
        )
        price_out = active_price.price_out if active_price and active_price.price_out is not None else (
            static_meta.get("price_out") if static_meta else None
        )

        is_available = model.enabled and provider.status == "active"
        return ModelCapabilityProfile(
            model_id=model.id,
            model_name=model.model_name,
            display_name=model.display_name or (static_meta.get("display_name") if static_meta else None) or model.model_name,
            provider_id=provider.id,
            provider=provider.name,
            provider_kind=provider.kind,
            description=model.description or (static_meta.get("description") if static_meta else None),
            enabled=model.enabled,
            status="available" if is_available else "disabled",
            capabilities=ModelCapabilityFlags(
                text=pick_bool("text", True if model.supports_chat else False),
                vision=pick_bool("vision"),
                audio=pick_bool("audio"),
                function_calling=pick_bool("function_calling"),
                structured_output=pick_bool("structured_output"),
                reasoning=pick_bool("reasoning"),
                context_window=pick_int("context_window", model.context_limit),
                max_output_tokens=pick_int("max_output_tokens"),
            ),
            pricing=ModelPricingInfo(
                currency="USD",
                input_per_million_tokens=price_in,
                output_per_million_tokens=price_out,
            ),
            performance=performance or ModelPerformanceInfo(),
            metadata_source=model.metadata_source or static_source,
            metadata_updated_at=model.metadata_updated_at,
        )
