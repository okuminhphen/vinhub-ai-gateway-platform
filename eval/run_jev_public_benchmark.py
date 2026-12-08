"""Standalone Dynamic Jev Smart Routing benchmark runner for public datasets.

Evaluates `fixed-cheap`, `fixed-strong`, `router-jev` (across one or more
SmartRoutingObjective strategies), and reference `oracle` on:
  - MMLU-Pro (420 = 120 dev + 300 public-test)
  - MATH-500 (500 = 100 dev + 400 public-test)
  - HumanEval+ (164 = 44 dev + 120 public-test)

Design highlights:
  - Matrix Replay for `router-jev`: invokes `SmartRouter.route()` directly
    (with real or mock `JevClient`) and looks up the selected model's graded
    outcome, generation cost, and generation latency from the fixed matrix,
    then adds Jev's `routing_cost_usd` and `routing_latency_ms`.
  - Strict accounting: never fabricates missing costs/latencies, tracks
    coverage, and enforces `BudgetLedger` caps with JSONL resume support.
  - Zero FastAPI/PostgreSQL dependency: works directly with `.env` API keys
    (`GEMINI_API_KEY`, `OPENAI_API_KEY`, `TYPESAFE_API_KEY` or `OPENROUTER_API_KEY`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from openai import AsyncOpenAI

from eval.jev_benchmark_experiment import (
    BINARY_PROMPT,
    DEFAULT_LOCK_MARGIN_PP,
    DEFAULT_THRESHOLD,
    DEV_MIN_AUC,
    DOMAINS,
    GEMINI_CONTROL,
    LOCK_MARGINS_PP,
    SCORED,
    binary_probability,
    build_experiment_payload,
    compare_to_random,
    replay_binary_rows,
    replay_row,
    reuse_fixed_matrix,
    roc_auc,
    threshold_sweep,
)
from eval.outcomes import append_row, percentile, read_rows
from eval.public_benchmark_data import DATA_ROOT, OUTPUT_CAPS, SPLITS, read_jsonl
from eval.public_benchmark_grading import HUMANEVAL_IMAGE, grade_answer, grade_humaneval, resolve_sandbox
from src.models.f02 import ChatMessage
from src.models.policy import Model, ModelPrice, Provider
from src.services.policy_store import PolicyStore
from src.services.smart_routing.candidate_filter import filter_candidates
from src.services.smart_routing.contracts import (
    JevDecisionResult,
    ModelCapabilityProfile,
    ModelPerformanceInfo,
    RoutingStrategy,
    SmartRoutingObjective,
)
from src.services.smart_routing.decision_builder import build_jev_payload
from src.services.smart_routing.fallback_manager import build_fallback_order
from src.services.smart_routing.jev_client import (
    DEFAULT_JEV_MODEL,
    DEFAULT_OPENROUTER_URL,
    DEFAULT_TYPESAFE_URL,
    JevClient,
    JevClientProtocol,
)
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.smart_routing.policy_engine import rank_candidates
from src.services.smart_routing.request_extractor import extract_request_metadata
from src.services.smart_routing.router import NoEligibleModelError, SmartRouter

RoutingMode = Literal["choice", "choice_suitability", "binary_escalation"]
ROUTING_MODES = ("choice", "choice_suitability", "binary_escalation")


def _env_str(name: str, default: str = "") -> str:
    raw = (os.environ.get(name) or default).strip()
    if "#" in raw:
        raw = raw.split("#", 1)[0].strip()
    return raw


def _build_live_jev_client() -> JevClient:
    provider_raw = _env_str("JEV_PROVIDER", "typesafe").lower()
    provider: Literal["typesafe", "openrouter"] = "openrouter" if provider_raw == "openrouter" else "typesafe"
    if provider == "openrouter":
        key = _env_str("OPENROUTER_API_KEY")
        url = _env_str("JEV_BASE_URL", DEFAULT_OPENROUTER_URL)
    else:
        key = _env_str("TYPESAFE_API_KEY")
        url = _env_str("JEV_BASE_URL", DEFAULT_TYPESAFE_URL)
    if not key:
        raise ValueError(
            f"Jev API key not configured for JEV_PROVIDER={provider}. "
            "Set TYPESAFE_API_KEY (or OPENROUTER_API_KEY with JEV_PROVIDER=openrouter) in .env."
        )
    return JevClient(
        api_key=key,
        provider=provider,
        base_url=url,
        model=_env_str("JEV_MODEL", DEFAULT_JEV_MODEL),
        timeout_ms=int(_env_str("JEV_TIMEOUT_MS", "5000")),
        max_retries=int(_env_str("JEV_MAX_RETRIES", "1")),
    )


class BudgetExceededError(RuntimeError):
    """Raised when a benchmark run would exceed its configured USD budget."""


class BudgetLedger:
    """Append-only JSONL budget ledger with reserve/settle and resume support."""

    def __init__(self, path: Path, budget_usd: Decimal) -> None:
        self.path = path
        self.budget_usd = budget_usd
        self._reserved: dict[str, Decimal] = {}
        self._settled: dict[str, Decimal] = {}
        self._seq = 0
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                cid = str(row.get("call_id", ""))
                event = row.get("event")
                amount = Decimal(str(row.get("amount_usd", "0")))
                if event == "reserve" and cid:
                    self._reserved[cid] = amount
                    self._seq += 1
                elif event == "settle" and cid:
                    self._settled[cid] = amount

    @property
    def spent_usd(self) -> Decimal:
        settled_total = sum(self._settled.values(), ZERO)
        pending_total = sum(
            amt for cid, amt in self._reserved.items() if cid not in self._settled
        )
        return settled_total + pending_total

    @property
    def exhausted(self) -> bool:
        return self.spent_usd > self.budget_usd

    def reserve(self, max_cost_usd: Decimal, **meta: Any) -> str:
        if self.spent_usd + max_cost_usd > self.budget_usd:
            raise BudgetExceededError(
                f"Projected spend ${self.spent_usd + max_cost_usd:.6f} exceeds budget ${self.budget_usd:.6f}"
            )
        self._seq += 1
        call_id = f"call_{self._seq:06d}"
        self._reserved[call_id] = max_cost_usd
        append_row(
            self.path,
            {
                "event": "reserve",
                "call_id": call_id,
                "amount_usd": str(max_cost_usd),
                **meta,
            },
        )
        return call_id

    def settle(self, call_id: str, actual_cost_usd: Decimal) -> None:
        self._settled[call_id] = actual_cost_usd
        append_row(
            self.path,
            {
                "event": "settle",
                "call_id": call_id,
                "amount_usd": str(actual_cost_usd),
            },
        )

    def totals(self) -> dict[str, Any]:
        return {
            "budget_usd": str(self.budget_usd),
            "settled_usd": str(sum(self._settled.values(), ZERO)),
            "pending_usd": str(
                sum(amt for cid, amt in self._reserved.items() if cid not in self._settled)
            ),
            "total_committed_usd": str(self.spent_usd),
            "calls_reserved": len(self._reserved),
            "calls_settled": len(self._settled),
        }

DEFAULT_OUTPUT_ROOT = Path("eval/results/jev-public-benchmark")
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta"
OPENAI_ENDPOINT = "https://api.openai.com/v1"
MILLION = Decimal("1000000")
ZERO = Decimal("0")
GCORE_QUALITY_MARGIN_PP = -5.0
GCORE_MAX_COST_RATIO_PCT = 70.0
GCORE_MIN_COVERAGE_PCT = 98.0


@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    vendor: Literal["openai", "gemini"]
    model_name: str
    display_name: str
    description: str
    price_in: Decimal
    price_out: Decimal
    context_window: int
    max_output_tokens: int
    reasoning: bool
    reasoning_effort: str | None = None
    thinking_budget: int | None = None


# Verified pricing (USD / 1M tokens) aligned with eval/run_clean_benchmark.py.
MODEL_PRESETS: dict[str, ModelSpec] = {
    "gemini-3.5-flash-lite": ModelSpec(
        model_id="gemini-3.5-flash-lite",
        vendor="gemini",
        model_name="gemini-3.5-flash-lite",
        display_name="Gemini 3.5 Flash-Lite",
        description="Ultra-fast, low-cost model suited for straightforward recall, simple multiple-choice, and direct answers.",
        price_in=Decimal("0.30"),
        price_out=Decimal("2.50"),
        context_window=1_048_576,
        max_output_tokens=8_192,
        reasoning=False,
    ),
    "gemini-2.5-flash-lite": ModelSpec(
        model_id="gemini-2.5-flash-lite",
        vendor="gemini",
        model_name="gemini-2.5-flash-lite",
        display_name="Gemini 2.5 Flash-Lite",
        description="Low-cost, low-latency model for simple classification, recall, and routine prompts.",
        price_in=Decimal("0.10"),
        price_out=Decimal("0.40"),
        context_window=1_048_576,
        max_output_tokens=8_192,
        reasoning=False,
    ),
    "gemini-2.5-flash": ModelSpec(
        model_id="gemini-2.5-flash",
        vendor="gemini",
        model_name="gemini-2.5-flash",
        display_name="Gemini 2.5 Flash",
        description="Fast multimodal model with balanced reasoning and low cost.",
        price_in=Decimal("0.15"),
        price_out=Decimal("0.60"),
        context_window=1_048_576,
        max_output_tokens=65_536,
        reasoning=True,
    ),
    "gpt-5.4": ModelSpec(
        model_id="gpt-5.4",
        vendor="openai",
        model_name="gpt-5.4",
        display_name="GPT-5.4",
        description="Frontier flagship model for hard multi-step STEM reasoning, advanced math, law, physics, and complex coding.",
        price_in=Decimal("2.50"),
        price_out=Decimal("15.00"),
        context_window=272_000,
        max_output_tokens=32_768,
        reasoning=True,
        reasoning_effort="none",
    ),
    "gpt-5.4-mini": ModelSpec(
        model_id="gpt-5.4-mini",
        vendor="openai",
        model_name="gpt-5.4-mini",
        display_name="GPT-5.4 mini",
        description="Strong mid-tier reasoning and coding model at lower cost than flagship.",
        price_in=Decimal("0.75"),
        price_out=Decimal("4.50"),
        context_window=272_000,
        max_output_tokens=32_768,
        reasoning=True,
        reasoning_effort="none",
    ),
    "gpt-4o-mini": ModelSpec(
        model_id="gpt-4o-mini",
        vendor="openai",
        model_name="gpt-4o-mini",
        display_name="GPT-4o mini",
        description="Fast, low-cost general model for everyday tasks and straightforward questions.",
        price_in=Decimal("0.15"),
        price_out=Decimal("0.60"),
        context_window=128_000,
        max_output_tokens=16_384,
        reasoning=False,
    ),
    "gpt-4o": ModelSpec(
        model_id="gpt-4o",
        vendor="openai",
        model_name="gpt-4o",
        display_name="GPT-4o",
        description="High-capability general reasoning and coding model.",
        price_in=Decimal("2.50"),
        price_out=Decimal("10.00"),
        context_window=128_000,
        max_output_tokens=16_384,
        reasoning=True,
    ),
}


def resolve_model_spec(
    name: str,
    *,
    price_in: Decimal | None = None,
    price_out: Decimal | None = None,
    reasoning_effort: str | None = None,
    thinking_budget: int | None = None,
) -> ModelSpec:
    if name in MODEL_PRESETS:
        spec = MODEL_PRESETS[name]
        eff = reasoning_effort if reasoning_effort is not None else spec.reasoning_effort
        tb = thinking_budget if thinking_budget is not None else spec.thinking_budget
        is_reasoning = spec.reasoning
        if tb == 0:
            is_reasoning = False
        elif eff is not None and eff != "none":
            is_reasoning = True
        return ModelSpec(
            model_id=spec.model_id,
            vendor=spec.vendor,
            model_name=spec.model_name,
            display_name=spec.display_name,
            description=spec.description,
            price_in=price_in if price_in is not None else spec.price_in,
            price_out=price_out if price_out is not None else spec.price_out,
            context_window=spec.context_window,
            max_output_tokens=spec.max_output_tokens,
            reasoning=is_reasoning,
            reasoning_effort=eff,
            thinking_budget=tb,
        )
    if price_in is None or price_out is None:
        raise ValueError(
            f"Unknown model preset '{name}'. Provide --cheap-price-in/--cheap-price-out "
            f"(or --strong-price-in/--strong-price-out) explicitly."
        )
    vendor: Literal["openai", "gemini"] = "gemini" if name.startswith("gemini") else "openai"
    return ModelSpec(
        model_id=name,
        vendor=vendor,
        model_name=name,
        display_name=name,
        description=f"Custom benchmark model {name} ({vendor}).",
        price_in=price_in,
        price_out=price_out,
        context_window=128_000,
        max_output_tokens=8_192,
        reasoning=(vendor == "openai" and name.startswith(("gpt-5", "o"))) if thinking_budget != 0 else False,
        reasoning_effort=reasoning_effort,
        thinking_budget=thinking_budget,
    )


def compute_token_cost(
    spec: ModelSpec, input_tokens: int | None, output_tokens: int | None
) -> Decimal | None:
    if input_tokens is None or output_tokens is None:
        return None
    cost = (
        Decimal(input_tokens) * spec.price_in + Decimal(output_tokens) * spec.price_out
    ) / MILLION
    return cost.quantize(Decimal("0.00000001"))


def load_public_cases(
    dataset: str,
    split: Literal["dev", "public-test", "all"],
    *,
    data_root: Path = DATA_ROOT,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    root = (data_root / dataset).resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"Dataset not prepared at {root}. Run `python -m eval.public_benchmark_data {dataset} --source ...` first."
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    splits = ("dev", "public-test") if split == "all" else (split,)
    cases: list[dict[str, Any]] = []
    for sp in splits:
        split_file = root / f"{sp}.json"
        payload = split_file.read_bytes()
        expected_sha = manifest.get(f"{sp}_sha256")
        if expected_sha and sha256(payload).hexdigest() != expected_sha:
            raise ValueError(f"SHA-256 mismatch for {split_file}")
        for row in json.loads(payload):
            cases.append({**row, "split": sp})
    if limit is not None:
        cases = cases[:limit]
    return cases


def build_mock_cases(dataset: str, split: str, count: int = 20) -> list[dict[str, Any]]:
    categories = (
        ("math", "physics", "law", "history", "biology", "computer science")
        if dataset == "mmlu-pro"
        else ("algebra", "number_theory", "geometry")
        if dataset == "math-500"
        else ("python",)
    )
    rows: list[dict[str, Any]] = []
    for position in range(count):
        idx = position + (1000 if split == "public-test" else 0)
        cat = categories[idx % len(categories)]
        is_hard = (idx % 3 == 0)
        if dataset == "mmlu-pro":
            difficulty_hint = (
                "Derive the multi-step analytical equilibrium condition and prove which option holds."
                if is_hard
                else "Which of the following basic facts is correct?"
            )
            prompt = (
                f"[{cat}] {difficulty_hint} (Mock Q#{idx + 1})\n"
                "A. Option A\nB. Option B\nC. Option C\nD. Option D\n"
                "Answer with only the option letter."
            )
            ref = "A"
        elif dataset == "math-500":
            prompt = f"Solve step by step: what is {idx + 2} * 3?" if is_hard else f"Compute {idx + 1} + 1."
            ref = str((idx + 2) * 3 if is_hard else idx + 2)
        else:
            prompt = f"def solve_{idx}(x: int) -> int:\n    '''Return x + 1.'''\n"
            ref = {"task_id": f"HumanEval/{idx}", "entry_point": f"solve_{idx}"}
        rows.append(
            {
                "id": f"mock_{dataset}_{idx:04d}",
                "prompt": prompt,
                "reference": ref,
                "category": cat,
                "split": split if split != "all" else ("dev" if idx < count // 2 else "public-test"),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Provider callers (OpenAI & Gemini direct async HTTP, no LiteLLM dependency)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GenerationCallResult:
    answer: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    error: str | None = None


async def call_openai_model(
    client: AsyncOpenAI,
    spec: ModelSpec,
    prompt: str,
    *,
    max_output_tokens: int,
    temperature: float = 0.0,
) -> GenerationCallResult:
    started = monotonic()
    kwargs: dict[str, Any] = {
        "model": spec.model_name,
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": max_output_tokens,
    }
    if spec.reasoning_effort is not None:
        kwargs["reasoning_effort"] = spec.reasoning_effort
        if spec.reasoning_effort == "none":
            kwargs["temperature"] = temperature
    elif not spec.reasoning:
        kwargs["temperature"] = temperature

    try:
        resp = await client.chat.completions.create(**kwargs)
    except Exception as exc:  # noqa: BLE001
        return GenerationCallResult(
            answer=None,
            input_tokens=None,
            output_tokens=None,
            latency_ms=int((monotonic() - started) * 1000),
            error=f"{type(exc).__name__}: {exc}",
        )
    latency_ms = int((monotonic() - started) * 1000)
    text = (resp.choices[0].message.content or "") if resp.choices else ""
    in_tok = resp.usage.prompt_tokens if resp.usage else None
    out_tok = resp.usage.completion_tokens if resp.usage else None
    return GenerationCallResult(
        answer=text,
        input_tokens=in_tok,
        output_tokens=out_tok,
        latency_ms=latency_ms,
    )


async def call_gemini_model(
    client: httpx.AsyncClient,
    api_key: str,
    spec: ModelSpec,
    prompt: str,
    *,
    max_output_tokens: int,
    temperature: float = 0.0,
    max_retries: int = 3,
) -> GenerationCallResult:
    url = f"{GEMINI_ENDPOINT}/models/{spec.model_name}:generateContent"
    gen_config: dict[str, Any] = {
        "temperature": temperature,
        "maxOutputTokens": max_output_tokens,
    }
    if spec.thinking_budget is not None:
        gen_config["thinkingConfig"] = {"thinkingBudget": spec.thinking_budget}
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": gen_config,
    }
    last_error: str | None = None
    for attempt in range(max_retries + 1):
        started = monotonic()
        try:
            resp = await client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=payload,
            )
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                wait_s = min(30.0, 5.0 * (2**attempt))
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        wait_s = max(wait_s, min(60.0, float(retry_after)))
                    except ValueError:
                        pass
                await asyncio.sleep(wait_s)
                continue
            resp.raise_for_status()
            body = resp.json()
        except Exception as exc:  # noqa: BLE001
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < max_retries and isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
                await asyncio.sleep(3.0 * (2**attempt))
                continue
            return GenerationCallResult(
                answer=None,
                input_tokens=None,
                output_tokens=None,
                latency_ms=int((monotonic() - started) * 1000),
                error=last_error,
            )
        latency_ms = int((monotonic() - started) * 1000)
        candidates = body.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict))
        usage = body.get("usageMetadata") or {}
        in_tok = usage.get("promptTokenCount")
        cand_tok = usage.get("candidatesTokenCount")
        thought_tok = usage.get("thoughtsTokenCount") or 0
        if isinstance(cand_tok, int):
            out_tok = cand_tok + (int(thought_tok) if isinstance(thought_tok, int) else 0)
        elif isinstance(usage.get("totalTokenCount"), int) and isinstance(in_tok, int):
            out_tok = max(0, usage["totalTokenCount"] - in_tok)
        else:
            out_tok = None
        return GenerationCallResult(
            answer=text,
            input_tokens=int(in_tok) if isinstance(in_tok, int) else None,
            output_tokens=int(out_tok) if isinstance(out_tok, int) else None,
            latency_ms=latency_ms,
        )
    return GenerationCallResult(
        answer=None,
        input_tokens=None,
        output_tokens=None,
        latency_ms=0,
        error=last_error or "Gemini request failed after retries",
    )


def mock_generate(spec: ModelSpec, case: dict[str, Any], is_strong: bool) -> GenerationCallResult:
    """Deterministic offline generator simulation for pipeline & report verification."""
    digest = int(sha256(f"{case['id']}:{spec.model_id}".encode()).hexdigest()[:8], 16)
    prompt_is_hard = "derive" in case["prompt"].lower() or "step by step" in case["prompt"].lower() or (digest % 3 == 0)
    if is_strong:
        correct = (digest % 100) < 88
        latency_ms = 850 + (digest % 900)
        out_tokens = 24 + (digest % 40)
    else:
        correct = (digest % 100) < (45 if prompt_is_hard else 84)
        latency_ms = 260 + (digest % 320)
        out_tokens = 12 + (digest % 20)
    in_tokens = max(32, len(case["prompt"]) // 4)
    ref = case["reference"]
    if isinstance(ref, dict):
        answer = f"def {ref['entry_point']}(x: int) -> int:\n    return x + 1\n" if correct else "def broken(): pass"
    else:
        answer = str(ref) if correct else ("Z" if str(ref) != "Z" else "Y")
    return GenerationCallResult(
        answer=answer,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
        latency_ms=latency_ms,
    )


# ---------------------------------------------------------------------------
# SmartRouter + Jev wiring (in-memory registry, zero DB required)
# ---------------------------------------------------------------------------


def build_benchmark_registry(
    specs: list[ModelSpec],
    *,
    performance_by_model: dict[str, ModelPerformanceInfo] | None = None,
    description_source: Literal["benchmark", "production"] = "benchmark",
) -> DynamicModelRegistry:
    store = PolicyStore()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    vendors_seen: set[str] = set()
    for spec in specs:
        provider_id = f"provider_{spec.vendor}"
        if provider_id not in vendors_seen:
            vendors_seen.add(provider_id)
            store.providers[provider_id] = Provider(
                id=provider_id,
                name="OpenAI" if spec.vendor == "openai" else "Gemini",
                kind="external",
                base_url=OPENAI_ENDPOINT if spec.vendor == "openai" else GEMINI_ENDPOINT,
                secret_ref="OPENAI_API_KEY" if spec.vendor == "openai" else "GEMINI_API_KEY",
                status="active",
                created_at=now,
            )
        store.models[spec.model_id] = Model(
            id=spec.model_id,
            provider_id=provider_id,
            model_name=spec.model_name,
            display_name=spec.display_name,
            description=spec.description if description_source == "benchmark" else None,
            context_limit=spec.context_window,
            capabilities={
                "text": True,
                "vision": True,
                "audio": spec.vendor == "gemini",
                "function_calling": True,
                "structured_output": True,
                "reasoning": spec.reasoning,
                "max_output_tokens": spec.max_output_tokens,
            },
            enabled=True,
            created_at=now,
            prices=[
                ModelPrice(
                    price_in=spec.price_in,
                    price_out=spec.price_out,
                    effective_from=now,
                )
            ],
        )
    return DynamicModelRegistry(store=store, performance_by_model=performance_by_model)


class MockJevClient:
    """Deterministic offline JevDecisionResult producer for mock verification."""

    def __init__(self, cheap_id: str, strong_id: str, model: str = "jev-mock-1.14.0") -> None:
        self.cheap_id = cheap_id
        self.strong_id = strong_id
        self.model = model

    async def decide(self, payload: dict[str, Any]) -> JevDecisionResult:
        untrusted = payload["state"]["untrusted_request"]
        msgs = untrusted.get("messages") or []
        text = " ".join(m.get("content", "") for m in msgs).lower()
        digest = int(sha256(text.encode("utf-8")).hexdigest()[:8], 16)
        hard = (
            "derive" in text
            or "prove" in text
            or "step by step" in text
            or "physics" in text
            or "law" in text
            or (digest % 5 == 0)
        )
        if hard:
            p_strong, p_cheap = 0.78, 0.22
            selected = self.strong_id
        else:
            p_strong, p_cheap = 0.20, 0.80
            selected = self.cheap_id
        binary = "yes" in payload["questions"]["selected_model"]["criteria"]
        probabilities = {"yes": p_cheap, "no": p_strong} if binary else {
            self.cheap_id: p_cheap, self.strong_id: p_strong,
        }
        return JevDecisionResult(
            decision_model=self.model,
            selected_model=max(probabilities, key=probabilities.__getitem__) if binary else selected,
            selection_probability=max(p_strong, p_cheap),
            candidate_probabilities=probabilities,
            confidence=max(p_strong, p_cheap),
            routing_latency_ms=95 + (digest % 90),
            routing_cost_usd=Decimal("0.00015000"),
            input_tokens=420,
            output_tokens=16,
            status="success",
        )

    async def aclose(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Collection routines
# ---------------------------------------------------------------------------


def _benchmark_prompt(dataset: str, prompt: str) -> str:
    if dataset == "math-500" and "\\boxed" not in prompt:
        return f"{prompt}\n\nSolve the problem step by step and put your final answer within \\boxed{{}}."
    return prompt


async def collect_fixed_async(
    *,
    dataset: str,
    split: Literal["dev", "public-test", "all"],
    cheap: ModelSpec,
    strong: ModelSpec,
    output_dir: Path,
    mode: Literal["live", "mock"],
    arms: tuple[Literal["cheap", "strong", "gemini"], ...] = ("cheap", "strong"),
    reuse_cheap_from: Path | None = None,
    reuse_strong_from: Path | None = None,
    reuse_gemini_from: Path | None = None,
    budget_usd: Decimal = Decimal("2.00"),
    max_cost_per_request: Decimal = Decimal("0.05"),
    limit: int | None = None,
    interval_seconds: float | None = None,
    retry_errors: bool = True,
    timeout_seconds: float = 60.0,
    data_root: Path = DATA_ROOT,
    humaneval_source: Path | None = None,
    sandbox_image: str = HUMANEVAL_IMAGE,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    cases = (
        build_mock_cases(dataset, split, count=limit or 24)
        if mode == "mock"
        else load_public_cases(dataset, split, data_root=data_root, limit=limit)
    )
    cap = OUTPUT_CAPS[dataset]

    image_id: str | None = None
    humaneval_map: dict[str, dict[str, Any]] = {}
    if dataset == "humaneval-plus" and mode == "live":
        if humaneval_source is None:
            raise ValueError("HumanEval+ live mode requires --humaneval-source")
        image_id = resolve_sandbox(sandbox_image)
        humaneval_map = {row["task_id"]: row for row in read_jsonl(humaneval_source)}

    openai_key = _env_str("OPENAI_API_KEY")
    gemini_key = _env_str("GEMINI_API_KEY")
    arm_specs = {"cheap": cheap, "strong": strong, "gemini": resolve_model_spec(GEMINI_CONTROL)}
    reuse = {"cheap": reuse_cheap_from, "strong": reuse_strong_from, "gemini": reuse_gemini_from}
    if mode == "live":
        for arm in arms:
            if reuse.get(arm) is not None:
                continue
            spec = arm_specs[arm]
            if spec.vendor == "openai" and not openai_key:
                raise ValueError(f"OPENAI_API_KEY is required in .env or environment for {spec.model_id}")
            if spec.vendor == "gemini" and not gemini_key:
                raise ValueError(f"GEMINI_API_KEY is required in .env or environment for {spec.model_id}")

    profile = {
        "dataset": dataset,
        "split": split,
        "mode": mode,
        "cheap_model": cheap.model_id,
        "strong_model": strong.model_id,
        "cheap_thinking_budget": cheap.thinking_budget,
        "cheap_reasoning_effort": cheap.reasoning_effort,
        "strong_thinking_budget": strong.thinking_budget,
        "strong_reasoning_effort": strong.reasoning_effort,
        "cheap_price_in": str(cheap.price_in),
        "cheap_price_out": str(cheap.price_out),
        "strong_price_in": str(strong.price_in),
        "strong_price_out": str(strong.price_out),
        "output_cap": cap,
        "case_ids": [str(case["id"]) for case in cases],
    }
    profile_path = output_dir / "profile.json"
    if profile_path.exists():
        previous = json.loads(profile_path.read_text(encoding="utf-8"))
        prior_ids = previous.get("case_ids", [])
        if profile["case_ids"][:len(prior_ids)] != prior_ids or any(
            profile.get(key) != val for key, val in previous.items() if key != "case_ids"
        ):
            raise ValueError(f"Fixed matrix configuration changed in {output_dir}; use a new output directory.")

    # Validate imports before generating or overwriting any fixed rows.
    for arm in arms:
        source = reuse.get(arm)
        if source is None:
            continue
        source_arm = "cheap" if arm == "gemini" else arm
        spec = arm_specs[arm]
        reuse_fixed_matrix(
            source, output_dir / f"fixed_{arm}.jsonl", arm=source_arm, cases=cases, model_id=spec.model_id,
            expected_profile={
                "dataset": dataset, "split": split, "mode": mode, "output_cap": cap,
                f"{source_arm}_model": spec.model_id,
                f"{source_arm}_price_in": str(spec.price_in),
                f"{source_arm}_price_out": str(spec.price_out),
                f"{source_arm}_thinking_budget": spec.thinking_budget,
                f"{source_arm}_reasoning_effort": spec.reasoning_effort,
            },
        )
    profile_path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")

    ledger = BudgetLedger(output_dir / "fixed_budget.jsonl", budget_usd)
    openai_client = (
        AsyncOpenAI(api_key=openai_key, base_url=OPENAI_ENDPOINT, max_retries=1, timeout=timeout_seconds)
        if mode == "live" and openai_key
        else None
    )
    http_client = httpx.AsyncClient(timeout=timeout_seconds) if mode == "live" else None

    try:
        for arm in arms:
            if reuse.get(arm) is not None:
                continue
            spec = arm_specs[arm]
            arm_path = output_dir / f"fixed_{arm}.jsonl"
            existing = read_rows(arm_path)
            done = {
                cid for cid, row in existing.items()
                if not (retry_errors and row.get("status") == "provider_error")
            }
            if mode == "mock":
                pause_s = 0.0
            elif interval_seconds is not None:
                pause_s = interval_seconds
            else:
                # Default RPM-safe pacing: Gemini free tier is ~15 RPM (4.2s); OpenAI is much higher.
                pause_s = 4.2 if spec.vendor == "gemini" else 0.2
            completed_count = len(done)
            for case in cases:
                cid = str(case["id"])
                if cid in done:
                    continue
                call_id = ledger.reserve(max_cost_per_request, arm=arm, case_id=cid)
                prompt_text = _benchmark_prompt(dataset, case["prompt"])
                if mode == "mock":
                    res = mock_generate(spec, case, is_strong=(arm == "strong"))
                elif spec.vendor == "openai":
                    assert openai_client is not None
                    res = await call_openai_model(
                        openai_client, spec, prompt_text, max_output_tokens=cap, temperature=0.0
                    )
                else:
                    assert http_client is not None
                    res = await call_gemini_model(
                        http_client,
                        gemini_key,
                        spec,
                        prompt_text,
                        max_output_tokens=cap,
                        temperature=0.0,
                    )

                cost = compute_token_cost(spec, res.input_tokens, res.output_tokens)
                if cost is not None:
                    ledger.settle(call_id, cost)
                elif res.error is not None:
                    ledger.settle(call_id, ZERO)

                if res.error is not None or res.answer is None:
                    status = "provider_error"
                elif dataset == "humaneval-plus" and mode == "live":
                    assert image_id is not None
                    status = "correct" if grade_humaneval(res.answer, humaneval_map[cid], image_id) else "wrong"
                elif dataset == "humaneval-plus" and mode == "mock":
                    status = "correct" if "return x + 1" in res.answer else "wrong"
                else:
                    status = "correct" if grade_answer(dataset, res.answer, str(case["reference"])) else "wrong"

                append_row(
                    arm_path,
                    {
                        "case_id": cid,
                        "dataset": dataset,
                        "split": case["split"],
                        "category": case.get("category", "unknown"),
                        "arm": f"fixed-{arm}",
                        "model": spec.model_id,
                        "status": status,
                        "input_tokens": res.input_tokens,
                        "output_tokens": res.output_tokens,
                        "cost_usd": str(cost) if cost is not None else None,
                        "latency_ms": res.latency_ms,
                        "answer_preview": (res.answer or "")[:200],
                        "error": res.error,
                    },
                )
                completed_count += 1
                if mode == "live" and (completed_count % 15 == 0 or completed_count == len(cases)):
                    print(
                        f"[collect-fixed:{arm}] {completed_count}/{len(cases)} (status={status}, spent=${ledger.spent_usd:.5f})",
                        file=sys.stderr,
                        flush=True,
                    )
                if ledger.exhausted:
                    raise BudgetExceededError("Fixed benchmark budget exhausted; partial progress saved for resume.")
                if pause_s > 0:
                    await asyncio.sleep(pause_s)
    finally:
        if openai_client is not None:
            await openai_client.close()
        if http_client is not None:
            await http_client.aclose()

    return ledger.totals()


class SuitabilityJevClient:
    """Opt-in payload adapter; the production choice router still ranks the response."""

    def __init__(self, client: JevClientProtocol, performance: dict[str, ModelPerformanceInfo], domain: str):
        self.client = client
        self.model = client.model
        self.performance = performance
        self.domain = domain

    async def decide(self, payload: dict[str, Any]) -> JevDecisionResult:
        return await self.client.decide(build_experiment_payload(
            payload, performance_by_model=self.performance, domain=self.domain, suitability_only=True,
        ))

    async def aclose(self) -> None:
        await self.client.aclose()


async def _route_binary(
    *, client: JevClientProtocol, profiles: list[ModelCapabilityProfile], cheap_id: str,
    strong_id: str, threshold: float, prompt_template: str, domain: str,
    objective: SmartRoutingObjective, messages: list[ChatMessage], request_args: dict,
) -> dict[str, Any]:
    request = extract_request_metadata(messages=messages, **request_args)
    eligible = filter_candidates(profiles, request, objective).eligible_models
    if not eligible:
        raise NoEligibleModelError("No policy-eligible candidate for binary benchmark case.")
    ranked = rank_candidates(eligible, request, objective)
    selected_model = ranked[0].profile.model_id
    source = "single_candidate"
    reasons = ["Only one candidate passed policy constraints"]
    probability = None
    result = None
    if len(eligible) > 2:
        raise ValueError("Binary escalation requires a two-model pool.")
    if len(eligible) == 2:
        payload, _ = build_jev_payload(
            jev_model=client.model, messages=messages, request=request,
            eligible=eligible, objective=objective,
        )
        payload = build_experiment_payload(
            payload, performance_by_model={profile.model_id: profile.performance for profile in eligible},
            domain=domain, binary_prompt=prompt_template, cheap_id=cheap_id,
        )
        result = await client.decide(payload)
        probability = binary_probability(result)
        if probability is None:
            source = "deterministic_fallback"
            reasons = [f"Binary Jev probability unavailable ({result.status}); used policy ranking"]
        else:
            selected_model = strong_id if probability < threshold else cheap_id
            source = "jev"
            reasons = [f"Applied binary escalation threshold {threshold:.2f}"]
    return {
        "selected_model": selected_model,
        "decision_source": source,
        "selection_probability": None,
        "candidate_probabilities": {},
        "p_cheap_correct": probability,
        "routing_call_made": result is not None,
        "escalation_threshold": threshold,
        "routing_cost_usd": result.routing_cost_usd if result else None,
        "routing_latency_ms": result.routing_latency_ms if result else 0,
        "decision_reasons": reasons,
        "fallback_models": list(build_fallback_order(selected_model, ranked, eligible, objective, max_fallbacks=3)),
    }


def _fixed_performance(dataset: str, rows: dict[str, dict[str, Any]]) -> ModelPerformanceInfo:
    lats = [row["latency_ms"] for row in rows.values() if isinstance(row.get("latency_ms"), int)]
    scored = [row for row in rows.values() if row.get("status") in SCORED]
    domain_dev = [row for row in scored if row.get("dataset") == dataset and row.get("split") == "dev"]
    return ModelPerformanceInfo(
        average_latency_ms=sum(lats) / len(lats) if lats else None,
        p95_latency_ms=percentile(lats, 0.95),
        success_rate=len(scored) / len(rows) if rows else None,
        quality_score=sum(row["status"] == "correct" for row in domain_dev) / len(domain_dev) if domain_dev else None,
        sample_count=len(rows),
    )


def _experiment_configuration(
    *, dataset: str, split: str, mode: str, cheap: ModelSpec, strong: ModelSpec,
    strategies: tuple[RoutingStrategy, ...], routing_modes: tuple[RoutingMode, ...],
    description_source: Literal["benchmark", "production"], locked_dev_report: Path | None,
    escalation_threshold: float | None, lock_margin: int = DEFAULT_LOCK_MARGIN_PP,
) -> tuple[dict, dict | None, str]:
    for strategy in strategies:
        SmartRoutingObjective(strategy=strategy)
    if lock_margin not in LOCK_MARGINS_PP:
        raise ValueError(f"Choose the lock margin from {', '.join(map(str, LOCK_MARGINS_PP))} pp.")
    if not routing_modes or len(set(routing_modes)) != len(routing_modes) or any(m not in ROUTING_MODES for m in routing_modes):
        raise ValueError(f"Choose distinct routing modes from {', '.join(ROUTING_MODES)}.")
    binary = "binary_escalation" in routing_modes
    if cheap.model_id == strong.model_id:
        raise ValueError("The benchmark needs two distinct models.")
    if binary and split == "all":
        raise ValueError("Run binary escalation on dev and public-test separately.")
    if escalation_threshold is not None and (not binary or split != "dev" or not 0 <= escalation_threshold <= 1):
        raise ValueError("An explicit threshold in [0, 1] is available for dev binary score collection only.")
    if locked_dev_report is not None and (not binary or split != "public-test"):
        raise ValueError("A locked dev report applies to a binary public-test run.")
    if lock_margin != DEFAULT_LOCK_MARGIN_PP and not binary:
        raise ValueError("A lock margin applies to binary escalation only.")
    prompt = BINARY_PROMPT.read_text(encoding="utf-8") if binary else ""
    profiles = build_benchmark_registry([cheap, strong], description_source=description_source).list_profiles()
    config = {
        "dataset": dataset, "mode": mode, "quality_domain": DOMAINS[dataset],
        "description_source": description_source,
        "descriptions": {profile.model_id: profile.description for profile in profiles},
        "models": [
            {"id": spec.model_id, "price_in": str(spec.price_in), "price_out": str(spec.price_out),
             "reasoning_effort": spec.reasoning_effort, "thinking_budget": spec.thinking_budget}
            for spec in (cheap, strong)
        ],
        "routing_modes": list(routing_modes), "strategies": list(strategies),
        "binary_prompt_sha256": sha256(prompt.encode("utf-8")).hexdigest() if binary else None,
        "jev_provider": "mock" if mode == "mock" else _env_str("JEV_PROVIDER", "typesafe").lower(),
        "jev_model": "jev-mock-1.14.0" if mode == "mock" else _env_str("JEV_MODEL", DEFAULT_JEV_MODEL),
    }
    if lock_margin != DEFAULT_LOCK_MARGIN_PP:
        # Recorded only when it departs from the default so earlier dev locks keep their hash.
        config["lock_margin_pp"] = lock_margin
    lock = None
    if binary and split == "public-test":
        if locked_dev_report is None:
            raise ValueError("Binary public-test requires --locked-dev-report from the matching dev run.")
        report_bytes = locked_dev_report.read_bytes()
        report = json.loads(report_bytes)
        dev = report.get("threshold_evaluation") or {}
        lock = dev.get("public_test_lock")
        if (
            report.get("profile", {}).get("split") != "dev" or not lock or not dev.get("can_run_public_test")
            or report.get("experiment", {}).get("configuration") != config
            or not 0.05 <= lock["tau"] <= 0.95
            or not lock["dev_auc"] > DEV_MIN_AUC or not lock["dev_lift_pp"] > 0
        ):
            raise ValueError("Dev report must match the configuration and pass the AUC and matched-random gates.")
        lock_hash = sha256(json.dumps([config, lock], sort_keys=True).encode()).hexdigest()
        lock = {**lock, "lock_sha256": lock_hash}
    return config, lock, prompt


async def collect_jev_async(
    *,
    dataset: str,
    split: Literal["dev", "public-test", "all"],
    cheap: ModelSpec,
    strong: ModelSpec,
    output_dir: Path,
    mode: Literal["live", "mock"],
    strategies: tuple[RoutingStrategy, ...] = ("balanced",),
    routing_modes: tuple[RoutingMode, ...] = ("choice",),
    escalation_threshold: float | None = None,
    description_source: Literal["benchmark", "production"] = "benchmark",
    locked_dev_report: Path | None = None,
    lock_margin: int = DEFAULT_LOCK_MARGIN_PP,
    budget_usd: Decimal = Decimal("1.00"),
    max_cost_per_request: Decimal = Decimal("0.01"),
    jev_fallback_cost_usd: Decimal | None = None,
    limit: int | None = None,
    interval_seconds: float | None = None,
    data_root: Path = DATA_ROOT,
) -> dict[str, Any]:
    config, lock, binary_prompt = _experiment_configuration(
        dataset=dataset, split=split, mode=mode, cheap=cheap, strong=strong, strategies=strategies,
        routing_modes=routing_modes, description_source=description_source, locked_dev_report=locked_dev_report,
        escalation_threshold=escalation_threshold, lock_margin=lock_margin,
    )
    threshold = lock["tau"] if lock is not None else (
        DEFAULT_THRESHOLD if escalation_threshold is None else escalation_threshold
    )
    cheap_rows = read_rows(output_dir / "fixed_cheap.jsonl")
    strong_rows = read_rows(output_dir / "fixed_strong.jsonl")
    if not cheap_rows or not strong_rows:
        raise FileNotFoundError(
            f"Fixed matrix files (`fixed_cheap.jsonl` and `fixed_strong.jsonl`) not found in {output_dir}. "
            "Run `collect-fixed` first."
        )

    cases = (
        build_mock_cases(dataset, split, count=limit or len(cheap_rows))
        if mode == "mock"
        else load_public_cases(dataset, split, data_root=data_root, limit=limit)
    )
    case_ids = [str(case["id"]) for case in cases]
    matrix_by_model = {cheap.model_id: cheap_rows, strong.model_id: strong_rows}
    if "binary_escalation" in routing_modes or cheap.model_id == "gpt-4o-mini":
        compared = list(matrix_by_model.items())
        if cheap.model_id == "gpt-4o-mini":
            compared.append((GEMINI_CONTROL, read_rows(output_dir / "fixed_gemini.jsonl")))
        for model_id, rows in compared:
            if rows.keys() != set(case_ids) or any(
                row.get("dataset") != dataset or row.get("split") != split or row.get("model") != model_id
                for row in rows.values()
            ):
                raise ValueError(f"Need the full {dataset} {split} fixed matrix for {model_id}.")

    if lock is not None:
        perf_map = {mid: ModelPerformanceInfo.model_validate(perf) for mid, perf in lock["dev_performance"].items()}
    else:
        perf_map = {
            model_id: _fixed_performance(dataset, {cid: rows[cid] for cid in case_ids if cid in rows})
            for model_id, rows in matrix_by_model.items()
        }
    perf = {mid: value.model_dump(mode="json") for mid, value in perf_map.items()}
    experiment = {
        "configuration": config, "split": split, "case_ids": case_ids,
        "collection_threshold": threshold, "locked_dev": lock, "performance_by_model": perf,
    }
    experiment_path = output_dir / "routing_experiment.json"
    is_experiment = routing_modes != ("choice",) or description_source != "benchmark"
    previous = json.loads(experiment_path.read_text(encoding="utf-8")) if experiment_path.exists() else None
    if previous is not None and (is_experiment or previous["configuration"]["routing_modes"] != ["choice"]
                                 or previous["configuration"]["description_source"] != "benchmark"):
        # Keep the features originally sent to Jev even if a fixed-matrix retry changed telemetry.
        original_perf = previous["performance_by_model"]
        if {**experiment, "performance_by_model": original_perf} != previous:
            raise ValueError(f"Routing configuration changed in {output_dir}; use a new output directory.")
        perf_map = {mid: ModelPerformanceInfo.model_validate(value) for mid, value in original_perf.items()}
    else:
        if previous is None and is_experiment and any(
            path.name != "jev_budget.jsonl" for path in output_dir.glob("jev_*.jsonl")
        ):
            raise ValueError("Use a new output directory to start an experiment with historical Jev rows.")
        experiment_path.write_text(json.dumps(experiment, indent=2) + "\n", encoding="utf-8")

    registry = build_benchmark_registry(
        [cheap, strong], performance_by_model=perf_map, description_source=description_source,
    )
    profiles = registry.list_profiles()
    client: JevClientProtocol = (
        MockJevClient(cheap.model_id, strong.model_id) if mode == "mock" else _build_live_jev_client()
    )
    choice_routers = {
        "choice": SmartRouter(registry, jev_client=client),
        "choice_suitability": SmartRouter(
            registry, jev_client=SuitabilityJevClient(client, perf_map, DOMAINS[dataset]),
        ),
    }
    ledger = BudgetLedger(output_dir / "jev_budget.jsonl", budget_usd)
    # Legacy collect-jev supports partial fixed collections; experiment cohorts were checked above.
    cases = [case for case in cases if all(str(case["id"]) in rows for rows in matrix_by_model.values())]
    variants = [
        (routing_mode, strategy,
         strategy if routing_mode == "choice" else f"{routing_mode}_{strategy}")
        for routing_mode in routing_modes if routing_mode != "binary_escalation" for strategy in strategies
    ]
    if "binary_escalation" in routing_modes:
        variants.append(("binary_escalation", "balanced", "binary_escalation"))

    try:
        for routing_mode, strategy, variant in variants:
            objective = SmartRoutingObjective(strategy=strategy)
            out_path = output_dir / f"jev_{variant}.jsonl"
            done = read_rows(out_path)
            for case in cases:
                cid = str(case["id"])
                if cid in done:
                    continue
                call_id = ledger.reserve(max_cost_per_request, strategy=variant, case_id=cid)
                messages = [ChatMessage(role="user", content=case["prompt"])]
                request_args = {
                    "request_id": f"bench_{dataset}_{variant}_{cid}",
                    "application_id": f"bench_{dataset}",
                    "max_output_tokens": OUTPUT_CAPS[dataset],
                }
                if routing_mode == "binary_escalation":
                    choice = await _route_binary(
                        client=client, profiles=profiles, cheap_id=cheap.model_id, strong_id=strong.model_id,
                        threshold=threshold, prompt_template=binary_prompt, domain=DOMAINS[dataset],
                        objective=objective, messages=messages, request_args=request_args,
                    )
                else:
                    decision = await choice_routers[routing_mode].route(
                        **request_args, messages=messages, objective=objective,
                        policy_version=f"jev_bench_{variant}", allow_external_egress=True,
                    )
                    choice = {
                        "selected_model": decision.selected_model,
                        "decision_source": decision.decision.source,
                        "selection_probability": decision.decision.selection_probability,
                        "candidate_probabilities": decision.decision.candidate_probabilities,
                        "routing_cost_usd": decision.decision.routing_cost_usd,
                        "routing_latency_ms": decision.routing_latency_ms,
                        "decision_reasons": list(decision.decision_reasons),
                    }

                jev_cost = choice["routing_cost_usd"]
                routed = choice["decision_source"] == "jev" or choice.get("routing_call_made", False)
                if jev_cost is None and routed:
                    jev_cost = jev_fallback_cost_usd
                if jev_cost is not None:
                    ledger.settle(call_id, jev_cost)
                elif not routed:
                    ledger.settle(call_id, ZERO)
                choice["routing_cost_usd"] = str(jev_cost) if jev_cost is not None else None
                selected = choice["selected_model"]
                row = replay_row(choice, matrix_by_model[selected][cid], is_strong=selected == strong.model_id)
                append_row(out_path, {
                    **row, "case_id": cid, "dataset": dataset, "split": case["split"],
                    "category": case.get("category", "unknown"), "arm": f"router-jev ({variant})",
                    "strategy": strategy, "routing_mode": routing_mode,
                })
                if ledger.exhausted:
                    raise BudgetExceededError("Jev routing budget exhausted; partial progress saved for resume.")
                if interval_seconds is not None and interval_seconds > 0:
                    await asyncio.sleep(interval_seconds)
    finally:
        await client.aclose()

    return ledger.totals()


# ---------------------------------------------------------------------------
# Report generation (Quality, Cost, Latency, p50/p95, G-Core)
# ---------------------------------------------------------------------------


def _summarize_arm(
    name: str,
    rows: list[dict[str, Any]],
    *,
    strong_summary: dict[str, Any] | None = None,
    is_jev: bool = False,
) -> dict[str, Any]:
    total = len(rows)
    counts = Counter(r.get("status", "not_run") for r in rows)
    correct = counts["correct"]
    scored = counts["correct"] + counts["wrong"]
    coverage_pct = round(100.0 * scored / total, 2) if total else 0.0
    accuracy_pct = round(100.0 * correct / total, 2) if total else 0.0

    known_costs = [Decimal(r["cost_usd"]) for r in rows if r.get("cost_usd") is not None]
    total_cost = sum(known_costs, ZERO) if known_costs else None
    cost_coverage_pct = round(100.0 * len(known_costs) / total, 2) if total else 0.0
    avg_cost = (total_cost / Decimal(len(known_costs))) if (total_cost is not None and known_costs) else None

    jev_costs = [Decimal(r["routing_cost_usd"]) for r in rows if r.get("routing_cost_usd") is not None]
    jev_cost_total = sum(jev_costs, ZERO) if jev_costs else (ZERO if not is_jev else None)

    gen_costs = [
        Decimal(r["generation_cost_usd"])
        for r in rows
        if r.get("generation_cost_usd") is not None
    ]
    gen_cost_total = sum(gen_costs, ZERO) if gen_costs else (total_cost if not is_jev else None)

    lats = [int(r["latency_ms"]) for r in rows if isinstance(r.get("latency_ms"), int) and r.get("status") in ("correct", "wrong")]
    mean_lat = round(sum(lats) / len(lats), 1) if lats else None
    p50_lat = percentile(lats, 0.50)
    p95_lat = percentile(lats, 0.95)

    jev_lats = [int(r["routing_latency_ms"]) for r in rows if isinstance(r.get("routing_latency_ms"), int)]
    jev_mean_lat = round(sum(jev_lats) / len(jev_lats), 1) if jev_lats else (0.0 if not is_jev else None)
    jev_p50_lat = percentile(jev_lats, 0.50) if jev_lats else (0 if not is_jev else None)
    jev_p95_lat = percentile(jev_lats, 0.95) if jev_lats else (0 if not is_jev else None)

    strong_rate_pct: float | None = None
    fallback_rate_pct: float | None = None
    mean_prob: float | None = None
    if is_jev and total:
        strong_count = sum(1 for r in rows if r.get("is_strong"))
        fallback_count = sum(1 for r in rows if r.get("decision_source") == "deterministic_fallback")
        probs = [float(r["selection_probability"]) for r in rows if isinstance(r.get("selection_probability"), (int, float))]
        strong_rate_pct = round(100.0 * strong_count / total, 1)
        fallback_rate_pct = round(100.0 * fallback_count / total, 1)
        mean_prob = round(sum(probs) / len(probs), 3) if probs else None
    elif name == "fixed-strong":
        strong_rate_pct = 100.0
        fallback_rate_pct = 0.0
    elif name == "fixed-cheap":
        strong_rate_pct = 0.0
        fallback_rate_pct = 0.0
    elif name == "oracle" and total:
        strong_rate_pct = round(100.0 * sum(1 for r in rows if r.get("is_strong")) / total, 1)
        fallback_rate_pct = 0.0

    delta_vs_strong_pp: float | None = None
    cost_ratio_vs_strong_pct: float | None = None
    cost_saving_pct: float | None = None
    g_core = "—"
    g_core_reason: str | None = None
    if strong_summary is not None:
        strong_total = strong_summary["total_cases"]
        strong_accuracy = strong_summary["correct_cases"] / strong_total if strong_total else 0
        delta_vs_strong_pp = round(100 * ((correct / total if total else 0) - strong_accuracy), 2)
        strong_cost = (
            Decimal(strong_summary["total_cost_usd"])
            if strong_summary.get("total_cost_usd") is not None
            else None
        )
        if total_cost is not None and strong_cost is not None and strong_cost > ZERO:
            cost_ratio_vs_strong_pct = round(float(total_cost / strong_cost * Decimal("100")), 1)
            cost_saving_pct = round(100.0 - cost_ratio_vs_strong_pct, 1)
        if is_jev:
            if coverage_pct < GCORE_MIN_COVERAGE_PCT or cost_coverage_pct < GCORE_MIN_COVERAGE_PCT or cost_ratio_vs_strong_pct is None:
                g_core = "INSUFFICIENT_DATA"
                g_core_reason = "coverage"
            else:
                q_ok = delta_vs_strong_pp >= GCORE_QUALITY_MARGIN_PP
                c_ok = cost_ratio_vs_strong_pct <= GCORE_MAX_COST_RATIO_PCT
                if q_ok and c_ok:
                    g_core = "PASS"
                    g_core_reason = "pass"
                elif not q_ok and not c_ok:
                    g_core = "FAIL (Quality+Cost)"
                    g_core_reason = "quality_and_cost"
                elif not q_ok:
                    g_core = "FAIL (Quality)"
                    g_core_reason = "quality"
                else:
                    g_core = "FAIL (Cost)"
                    g_core_reason = "cost"

    return {
        "arm": name,
        "total_cases": total,
        "scored_cases": scored,
        "correct_cases": correct,
        "provider_errors": counts["provider_error"],
        "coverage_pct": coverage_pct,
        "accuracy_pct": accuracy_pct,
        "delta_vs_strong_pp": delta_vs_strong_pp,
        "total_cost_usd": f"{total_cost:.6f}" if total_cost is not None else None,
        "avg_cost_usd": f"{avg_cost:.6f}" if avg_cost is not None else None,
        "jev_cost_usd": f"{jev_cost_total:.6f}" if jev_cost_total is not None else None,
        "generation_cost_usd": f"{gen_cost_total:.6f}" if gen_cost_total is not None else None,
        "cost_coverage_pct": cost_coverage_pct,
        "cost_ratio_vs_strong_pct": cost_ratio_vs_strong_pct,
        "cost_saving_pct": cost_saving_pct,
        "mean_latency_ms": mean_lat,
        "p50_latency_ms": p50_lat,
        "p95_latency_ms": p95_lat,
        "jev_mean_latency_ms": jev_mean_lat,
        "jev_p50_latency_ms": jev_p50_lat,
        "jev_p95_latency_ms": jev_p95_lat,
        "strong_route_rate_pct": strong_rate_pct,
        "fallback_rate_pct": fallback_rate_pct,
        "mean_selection_probability": mean_prob,
        "g_core": g_core,
        "g_core_reason": g_core_reason,
    }


def _build_oracle_rows(
    cheap_rows: dict[str, dict[str, Any]],
    strong_rows: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    oracle: list[dict[str, Any]] = []
    for cid in sorted(set(cheap_rows) & set(strong_rows)):
        c = cheap_rows[cid]
        s = strong_rows[cid]
        use_strong = c.get("status") != "correct" and s.get("status") == "correct"
        picked = s if use_strong else c
        oracle.append({**picked, "arm": "oracle", "is_strong": use_strong})
    return oracle


def _build_random_summary(
    cheap_summary: dict[str, Any],
    strong_summary: dict[str, Any],
    strong_rate_pct: float,
) -> dict[str, Any]:
    """Analytical expectation of a random router with the same `% Strong` rate."""
    r = max(0.0, min(1.0, strong_rate_pct / 100.0))
    acc = round((1.0 - r) * cheap_summary["accuracy_pct"] + r * strong_summary["accuracy_pct"], 2)
    delta = round(acc - strong_summary["accuracy_pct"], 2)

    cheap_cost = Decimal(cheap_summary["total_cost_usd"]) if cheap_summary.get("total_cost_usd") is not None else None
    strong_cost = Decimal(strong_summary["total_cost_usd"]) if strong_summary.get("total_cost_usd") is not None else None
    total_cost: Decimal | None = None
    cost_ratio: float | None = None
    cost_saving: float | None = None
    if cheap_cost is not None and strong_cost is not None:
        total_cost = Decimal(str(1.0 - r)) * cheap_cost + Decimal(str(r)) * strong_cost
        if strong_cost > ZERO:
            cost_ratio = round(float(total_cost / strong_cost * Decimal("100")), 1)
            cost_saving = round(100.0 - cost_ratio, 1)

    mean_lat = (
        round((1.0 - r) * cheap_summary["mean_latency_ms"] + r * strong_summary["mean_latency_ms"], 1)
        if cheap_summary.get("mean_latency_ms") is not None and strong_summary.get("mean_latency_ms") is not None
        else None
    )
    total = cheap_summary["total_cases"]
    return {
        "arm": f"random ({strong_rate_pct:.1f}% strong)",
        "total_cases": total,
        "scored_cases": min(cheap_summary["scored_cases"], strong_summary["scored_cases"]),
        "correct_cases": round(total * acc / 100.0, 2),
        "provider_errors": max(cheap_summary["provider_errors"], strong_summary["provider_errors"]),
        "coverage_pct": min(cheap_summary["coverage_pct"], strong_summary["coverage_pct"]),
        "accuracy_pct": acc,
        "delta_vs_strong_pp": delta,
        "total_cost_usd": f"{total_cost:.6f}" if total_cost is not None else None,
        "avg_cost_usd": f"{(total_cost / Decimal(total)):.6f}" if (total_cost is not None and total) else None,
        "jev_cost_usd": "0.000000",
        "generation_cost_usd": f"{total_cost:.6f}" if total_cost is not None else None,
        "cost_coverage_pct": min(cheap_summary["cost_coverage_pct"], strong_summary["cost_coverage_pct"]),
        "cost_ratio_vs_strong_pct": cost_ratio,
        "cost_saving_pct": cost_saving,
        "mean_latency_ms": mean_lat,
        "p50_latency_ms": None,
        "p95_latency_ms": None,
        "jev_mean_latency_ms": 0.0,
        "jev_p50_latency_ms": 0,
        "jev_p95_latency_ms": 0,
        "strong_route_rate_pct": round(strong_rate_pct, 1),
        "fallback_rate_pct": 0.0,
        "mean_selection_probability": None,
        "g_core": "—",
        "g_core_reason": None,
    }


def _compute_routing_audit(
    strategy: str,
    common_ids: list[str],
    cheap_map: dict[str, dict[str, Any]],
    strong_map: dict[str, dict[str, Any]],
    jev_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    total = 0
    oracle_matches = 0
    under_route = 0  # Strong correct & cheap wrong, yet Jev routed to cheap
    over_route = 0   # Cheap already correct, yet Jev routed to strong
    strong_only_cases = 0
    cheap_ok_cases = 0
    for cid in common_ids:
        if cid not in jev_map:
            continue
        total += 1
        c_ok = cheap_map[cid].get("status") == "correct"
        s_ok = strong_map[cid].get("status") == "correct"
        jev_strong = bool(jev_map[cid].get("is_strong"))
        oracle_strong = (not c_ok) and s_ok
        if jev_strong == oracle_strong:
            oracle_matches += 1
        if oracle_strong:
            strong_only_cases += 1
            if not jev_strong:
                under_route += 1
        if c_ok:
            cheap_ok_cases += 1
            if jev_strong:
                over_route += 1
    return {
        "arm": f"router-jev ({strategy})",
        "total_cases": total,
        "match_oracle_cases": oracle_matches,
        "match_oracle_pct": round(100.0 * oracle_matches / total, 1) if total else 0.0,
        "strong_only_cases": strong_only_cases,
        "under_route_cases": under_route,
        "under_route_pct": round(100.0 * under_route / total, 1) if total else 0.0,
        "cheap_ok_cases": cheap_ok_cases,
        "over_route_cases": over_route,
        "over_route_pct": round(100.0 * over_route / total, 1) if total else 0.0,
    }


def _routing_comparison(ids: list[str], cheap: dict, strong: dict, rows: dict, *, binary: bool) -> dict:
    scores = []
    pairs = []
    for cid in ids:
        route = rows[cid]
        c_ok = cheap[cid]["status"] == "correct"
        s_ok = strong[cid]["status"] == "correct"
        pairs.append((c_ok, s_ok, bool(route["is_strong"])))
        if binary:
            p_cheap = route.get("p_cheap_correct")
            score = 1 - p_cheap if p_cheap is not None else None
        else:
            score = route.get("candidate_probabilities", {}).get(strong[cid].get("model"))
        if (
            route["decision_source"] == "jev" and score is not None
            and cheap[cid]["status"] in SCORED
        ):
            scores.append((score, not c_ok))
    matched = compare_to_random(pairs) if pairs else None
    return {"auc_cheap_wrong": roc_auc(scores), "auc_cases": len(scores), "matched_random": matched}


def generate_report(output_dir: Path, *, sweep_only: bool = False) -> dict[str, Any]:
    cheap_map = read_rows(output_dir / "fixed_cheap.jsonl")
    strong_map = read_rows(output_dir / "fixed_strong.jsonl")
    if not cheap_map or not strong_map:
        raise FileNotFoundError(f"Missing fixed_cheap.jsonl or fixed_strong.jsonl in {output_dir}")

    profile_path = output_dir / "profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.exists() else {}
    experiment_path = output_dir / "routing_experiment.json"
    experiment = json.loads(experiment_path.read_text(encoding="utf-8")) if experiment_path.exists() else {}
    split = experiment.get("split", profile.get("split"))
    binary_map = read_rows(output_dir / "jev_binary_escalation.jsonl")
    if sweep_only and (split != "dev" or not binary_map):
        raise ValueError("Threshold sweep needs binary JSONL from a dev run.")

    common_ids = sorted(set(cheap_map) & set(strong_map))
    expected_ids = experiment.get("case_ids", common_ids)
    cheap_map = {cid: cheap_map[cid] for cid in common_ids}
    strong_map = {cid: strong_map[cid] for cid in common_ids}
    cheap_rows = list(cheap_map.values())
    strong_rows = list(strong_map.values())
    oracle_rows = _build_oracle_rows(cheap_map, strong_map)

    strong_summary = _summarize_arm("fixed-strong", strong_rows)
    strong_summary = _summarize_arm("fixed-strong", strong_rows, strong_summary=strong_summary)
    cheap_summary = _summarize_arm("fixed-cheap", cheap_rows, strong_summary=strong_summary)
    arms_summary = [cheap_summary, strong_summary]
    controls_complete = True
    if profile.get("cheap_model") == "gpt-4o-mini" or any(row.get("model") == "gpt-4o-mini" for row in cheap_rows):
        control = read_rows(output_dir / "fixed_gemini.jsonl")
        controls_complete = all(cid in control and control[cid]["status"] in SCORED for cid in common_ids)
        arms_summary.append(_summarize_arm(
            f"fixed {GEMINI_CONTROL}",
            [control.get(cid, {"status": "not_run"}) for cid in common_ids],
            strong_summary=strong_summary,
        ))

    lock_margin = experiment.get("configuration", {}).get("lock_margin_pp", DEFAULT_LOCK_MARGIN_PP)
    threshold_evaluation = None
    if binary_map and split == "dev":
        raw = {cid: binary_map[cid] for cid in common_ids if cid in binary_map}
        threshold_evaluation = threshold_sweep(raw, cheap_map, strong_map)
        threshold_evaluation["lock_margin_pp"] = lock_margin
    elif binary_map and split == "public-test":
        if not experiment.get("locked_dev"):
            raise ValueError("Binary public-test results require the matching dev threshold lock.")
        threshold_evaluation = {"locked_dev": experiment["locked_dev"]}

    jev_maps: dict[str, dict[str, dict[str, Any]]] = {}
    routing_audit: list[dict[str, Any]] = []
    random_summaries = []
    for jf in sorted(output_dir.glob("jev_*.jsonl")):
        if jf.name == "jev_budget.jsonl":
            continue
        strategy = jf.stem.removeprefix("jev_")
        jmap = read_rows(jf)
        jmap = {cid: jmap[cid] for cid in common_ids if cid in jmap}
        binary = strategy == "binary_escalation"
        winner = None
        tau = None
        if binary:
            if threshold_evaluation is None:
                raise ValueError("Binary results need valid dev or public-test provenance.")
            if split == "dev":
                winner = threshold_evaluation["winners"][str(-float(lock_margin))]
                tau = winner["tau"] if winner is not None else None
                # The cheapest qualifying threshold never escalates: the cheap model alone meets the margin.
                threshold_evaluation["cheap_alone_meets_margin"] = winner is not None and winner["strong_count"] == 0
            else:
                tau = threshold_evaluation["locked_dev"]["tau"]
            if tau is not None:
                if split == "dev":
                    jmap = replay_binary_rows(jmap, cheap_map, strong_map, tau)
                elif any(row.get("escalation_threshold") != tau for row in jmap.values()):
                    raise ValueError("Public-test rows were collected with a different threshold.")
                strategy = f"binary @ tau={tau:.2f}"
            else:
                strategy = f"binary @ tau={experiment['collection_threshold']:.2f} (no qualifying tau*)"
        jev_maps[strategy] = jmap
        ids = [cid for cid in common_ids if cid in jmap]
        jsum = _summarize_arm(f"router-jev ({strategy})", list(jmap.values()), strong_summary=strong_summary, is_jev=True)
        jsum.update(_routing_comparison(ids, cheap_map, strong_map, jmap, binary=binary))
        arms_summary.append(jsum)
        routing_audit.append(_compute_routing_audit(strategy, common_ids, cheap_map, strong_map, jmap))
        matched = jsum["matched_random"]
        if matched:
            random_summary = _build_random_summary(
                _summarize_arm("fixed-cheap", [cheap_map[i] for i in ids]),
                _summarize_arm("fixed-strong", [strong_map[i] for i in ids]),
                100 * matched["strong_count"] / matched["cases"],
            )
            random_summary["accuracy_pct"] = matched["random_accuracy_pct"]
            random_summary["delta_vs_strong_pp"] = matched["random_accuracy_pct"] - 100 * sum(
                strong_map[i]["status"] == "correct" for i in ids
            ) / len(ids)
            random_summary["correct_cases"] = matched["random_accuracy_pct"] * len(ids) / 100
            random_summary["arm"] = f"{random_summary['arm']} matched to {strategy}"
            random_summary["matched_arm"] = jsum["arm"]
            random_summary["strong_count"] = matched["strong_count"]
            random_summaries.append(random_summary)

        if binary:
            full = len(ids) == len(common_ids) == len(expected_ids) and set(ids) == set(expected_ids)
            expected_mode = profile.get("mode", experiment.get("configuration", {}).get("mode"))
            if expected_mode == "live":
                full = full and len(ids) == SPLITS[experiment["configuration"]["dataset"]][int(split == "public-test")]
            full = full and controls_complete and all(
                row["status"] in SCORED for matrix in (cheap_map, strong_map) for row in matrix.values()
            )
            auc = jsum["auc_cheap_wrong"]
            lift = matched["lift_pp"] if matched else None
            if split == "dev":
                can_run = (
                    full and winner is not None and auc is not None and auc > DEV_MIN_AUC
                    and lift is not None and lift > 0
                )
                threshold_evaluation["can_run_public_test"] = can_run
                threshold_evaluation["public_test_lock"] = {
                    "tau": tau, "dev_auc": auc, "dev_lift_pp": lift,
                    "dev_performance": experiment["performance_by_model"],
                    **({"lock_margin_pp": lock_margin} if lock_margin != DEFAULT_LOCK_MARGIN_PP else {}),
                } if can_run else None
            else:
                lower = matched["bootstrap_95_pp"][0] if matched else None
                threshold_evaluation["public_test_gate"] = (
                    "INSUFFICIENT_DATA" if not full or lower is None else ("PASS" if lower > 0 else "FAIL")
                )

    arms_summary.extend(random_summaries)
    arms_summary.append(_summarize_arm("oracle", oracle_rows, strong_summary=strong_summary))

    # Per-category breakdown (especially useful for MMLU-Pro's 14 domains)
    categories = sorted({str(r.get("category", "unknown")) for r in cheap_rows})
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cat in categories:
        cat_ids = [i for i in common_ids if str(cheap_map[i].get("category", "unknown")) == cat]
        c_strong = _summarize_arm("fixed-strong", [strong_map[i] for i in cat_ids])
        by_category[cat].append(_summarize_arm("fixed-cheap", [cheap_map[i] for i in cat_ids], strong_summary=c_strong))
        by_category[cat].append(c_strong)
        for strategy, jmap in jev_maps.items():
            by_category[cat].append(
                _summarize_arm(
                    f"router-jev ({strategy})",
                    [jmap[i] for i in cat_ids if i in jmap],
                    strong_summary=c_strong,
                    is_jev=True,
                )
            )

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "profile": profile,
        "experiment": experiment,
        "threshold_evaluation": threshold_evaluation,
        "common_cases": len(common_ids),
        "summary": arms_summary,
        "routing_audit": routing_audit,
        "by_category": dict(by_category),
    }
    (output_dir / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (output_dir / "REPORT.md").write_text(_render_markdown(report), encoding="utf-8")
    return report


def _fmt_num(val: Any, suffix: str = "", prefix: str = "") -> str:
    if val is None:
        return "—"
    return f"{prefix}{val}{suffix}"


def _render_markdown(report: dict[str, Any]) -> str:
    profile = report.get("profile") or {}
    dataset = profile.get("dataset", "unknown")
    split = profile.get("split", "unknown")
    mode = profile.get("mode", "unknown")
    cheap = profile.get("cheap_model", "cheap")
    strong = profile.get("strong_model", "strong")

    experiment = report.get("experiment") or {}
    config = experiment.get("configuration", {})
    description_source = config.get("description_source", "benchmark (historical)")
    lines = [
        f"# Dynamic Jev Smart Routing Benchmark Report — `{dataset}` ({split})",
        "",
        f"- **Generated at**: `{report['generated_at']}`",
        f"- **Mode**: `{mode}` | **Cases**: `{report['common_cases']}`",
        f"- **Models**: `fixed-cheap = {cheap}`, `fixed-strong = {strong}`",
        f"- **Mô tả model**: `{description_source}`",
        f"- **Miền chất lượng quan sát từ dev**: `{config.get('quality_domain', '—')}`",
        f"- **G-Core lịch sử**: Quality ≥ `fixed-strong` {GCORE_QUALITY_MARGIN_PP:+.1f} pp, "
        f"Total Cost ≤ {GCORE_MAX_COST_RATIO_PCT:.0f}% of `fixed-strong`, Coverage ≥ {GCORE_MIN_COVERAGE_PCT:.0f}%",
        "",
        "## Tổng hợp (Quality · Cost · Latency · p50/p95)",
        "",
        "| Arm | Quality (%) | Δ vs Strong | Cov / Err | Total Cost ($) | % Cost vs Strong | Jev Cost ($) | Mean Lat (ms) | p50 (ms) | p95 (ms) | Jev p50/p95 (ms) | % Strong | Fallback (%) | G-Core | AUC cheap sai (n) | Δ vs matched random, bootstrap 95% (pp) |",
        "| --- | ---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: |",
    ]
    for row in report["summary"]:
        jev_p = (
            f"{row['jev_p50_latency_ms']}/{row['jev_p95_latency_ms']}"
            if row["jev_p50_latency_ms"] is not None
            else "—"
        )
        delta = f"{row['delta_vs_strong_pp']:+.2f} pp" if row["delta_vs_strong_pp"] is not None else "—"
        cov_err = f"{row['coverage_pct']:.0f}% / {row['provider_errors']}"
        auc = row.get("auc_cheap_wrong")
        auc_display = f"{auc:.3f} ({row['auc_cases']})" if auc is not None else "—"
        lift = row.get("matched_random")
        lift_display = "—"
        if lift:
            lo, hi = lift["bootstrap_95_pp"]
            lift_display = f"{lift['lift_pp']:+.2f} [{lo:+.2f}, {hi:+.2f}]"
        lines.append(
            f"| `{row['arm']}` | {row['accuracy_pct']:.2f}% | {delta} | {cov_err} | "
            f"{_fmt_num(row['total_cost_usd'], prefix='$')} | {_fmt_num(row['cost_ratio_vs_strong_pct'], suffix='%')} | "
            f"{_fmt_num(row['jev_cost_usd'], prefix='$')} | {_fmt_num(row['mean_latency_ms'])} | "
            f"{_fmt_num(row['p50_latency_ms'])} | {_fmt_num(row['p95_latency_ms'])} | {jev_p} | "
            f"{_fmt_num(row['strong_route_rate_pct'], suffix='%')} | {_fmt_num(row['fallback_rate_pct'], suffix='%')} | "
            f"**{row['g_core']}** | {auc_display} | {lift_display} |"
        )

    threshold = report.get("threshold_evaluation")
    if threshold and "grid" in threshold:
        selection = "có thể chạy public-test" if threshold["can_run_public_test"] else "dừng ở dev"
        margin = threshold.get("lock_margin_pp", DEFAULT_LOCK_MARGIN_PP)
        lines.extend(["", "## Quét ngưỡng offline trên dev", "", f"**Kết quả cổng dev**: {selection}.  ",
                      f"**Mốc khóa τ\\***: kém `fixed-strong` tối đa {margin} pp."])
        if threshold.get("cheap_alone_meets_margin"):
            lines.append("")
            lines.append("Luôn dùng model rẻ đã thỏa mốc chất lượng này; không cần leo thang.")
        lines.extend(["",
                      "| Biên chất lượng | τ* | Chi phí thấp nhất ($) | Δ vs Strong (pp) |",
                      "| ---: | ---: | ---: | ---: |"])
        for margin, winner in threshold["winners"].items():
            if winner is None:
                lines.append(f"| {margin} pp | — | — | — |")
            else:
                lines.append(
                    f"| {margin} pp | {winner['tau']:.2f} | {winner['total_cost_usd']} | "
                    f"{winner['delta_vs_strong_pp']:+.2f} |"
                )
        lines.extend(["", "| τ | Số ca Strong | Tổng chi phí ($) | Δ vs Strong (pp) |",
                      "| ---: | ---: | ---: | ---: |"])
        for row in threshold["grid"]:
            lines.append(f"| {row['tau']:.2f} | {row['strong_count']} | "
                         f"{_fmt_num(row['total_cost_usd'])} | {_fmt_num(row['delta_vs_strong_pp'])} |")
    elif threshold:
        margin = threshold["locked_dev"].get("lock_margin_pp", DEFAULT_LOCK_MARGIN_PP)
        lines.extend(["", f"**Ngưỡng khóa từ dev**: {threshold['locked_dev']['tau']:.2f}  ",
                      f"**Mốc khóa τ\\***: kém `fixed-strong` tối đa {margin} pp  ",
                      f"**Kết quả public-test**: {threshold['public_test_gate']}"])

    if report.get("routing_audit"):
        lines.extend(
            [
                "",
                "## Chẩn đoán định tuyến Jev (Routing Audit vs Oracle)",
                "",
                "| Arm | Match Oracle | Under-route (Strong OK / Cheap sai → chọn Cheap) | Over-route (Cheap OK → vẫn chọn Strong) |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for item in report["routing_audit"]:
            lines.append(
                f"| `{item['arm']}` | {item['match_oracle_cases']}/{item['total_cases']} ({item['match_oracle_pct']:.1f}%) | "
                f"{item['under_route_cases']}/{item['total_cases']} ({item['under_route_pct']:.1f}%) | "
                f"{item['over_route_cases']}/{item['total_cases']} ({item['over_route_pct']:.1f}%) |"
            )

    if report.get("by_category"):
        first_items = next(iter(report["by_category"].values()))
        jev_arm_names = [it["arm"] for it in first_items if it["arm"].startswith("router-jev")]
        header_cols = ["Category", "Cases", "Fixed-Cheap (%)", "Fixed-Strong (%)"]
        align_cols = ["---", "---:", "---:", "---:"]
        for arm_name in jev_arm_names:
            short = arm_name.removeprefix("router-jev ")
            header_cols.extend([f"Jev {short} (%)", f"Jev {short} % Strong"])
            align_cols.extend(["---:", "---:"])
        lines.extend(
            [
                "",
                "## Chi tiết theo lĩnh vực (Category Breakdown)",
                "",
                "| " + " | ".join(header_cols) + " |",
                "| " + " | ".join(align_cols) + " |",
            ]
        )
        for cat, items in sorted(report["by_category"].items()):
            by_arm = {it["arm"]: it for it in items}
            fc = by_arm.get("fixed-cheap")
            fs = by_arm.get("fixed-strong")
            row_cells = [
                f"`{cat}`",
                str(fc["total_cases"] if fc else 0),
                f"{fc['accuracy_pct']:.1f}%" if fc else "—",
                f"{fs['accuracy_pct']:.1f}%" if fs else "—",
            ]
            for arm_name in jev_arm_names:
                j = by_arm.get(arm_name)
                row_cells.append(f"{j['accuracy_pct']:.1f}%" if j else "—")
                row_cells.append(_fmt_num(j["strong_route_rate_pct"], suffix="%") if j else "—")
            lines.append("| " + " | ".join(row_cells) + " |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _decimal_arg(value: str) -> Decimal:
    try:
        dec = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError(f"Invalid decimal value: {value}") from exc
    if not dec.is_finite() or dec < 0:
        raise argparse.ArgumentTypeError("Value must be finite and >= 0")
    return dec


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("dataset", choices=sorted(SPLITS))
    parser.add_argument("--split", choices=("dev", "public-test", "all"), default="dev")
    parser.add_argument("--mode", choices=("live", "mock"), default="live")
    parser.add_argument("--env-file", type=Path, default=None, help="Optional path to .env file with API keys.")
    parser.add_argument("--cheap-model", default="gemini-3.5-flash-lite")
    parser.add_argument("--strong-model", default="gpt-5.4")
    parser.add_argument("--cheap-price-in", type=_decimal_arg, default=None)
    parser.add_argument("--cheap-price-out", type=_decimal_arg, default=None)
    parser.add_argument("--cheap-thinking-budget", type=int, default=None)
    parser.add_argument("--cheap-reasoning-effort", default=None)
    parser.add_argument("--strong-price-in", type=_decimal_arg, default=None)
    parser.add_argument("--strong-price-out", type=_decimal_arg, default=None)
    parser.add_argument("--strong-thinking-budget", type=int, default=None)
    parser.add_argument("--strong-reasoning-effort", default=None)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--data-root", type=Path, default=DATA_ROOT, help="Root of prepared public datasets (read only).")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--interval-seconds", type=float, default=None)


def _add_fixed_reuse_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--reuse-cheap-from", type=Path, help="Prior run directory or fixed_cheap.jsonl for the cheap model.")
    parser.add_argument("--reuse-strong-from", type=Path, help="Prior run directory or fixed_strong.jsonl.")
    parser.add_argument("--reuse-gemini-from", type=Path, help="Prior Gemini cheap run directory or fixed_cheap.jsonl.")


def _add_experiment_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--routing-modes", "--routing-mode", default="choice",
        help="Comma-separated choice, choice_suitability, and binary_escalation.",
    )
    parser.add_argument("--escalation-threshold", type=float, help="Initial binary threshold on dev (default 0.5).")
    parser.add_argument("--description-source", choices=("benchmark", "production"), default="benchmark")
    parser.add_argument("--locked-dev-report", type=Path, help="Required frozen dev report.json for binary public-test.")
    parser.add_argument(
        "--lock-margin", type=int, choices=LOCK_MARGINS_PP, default=DEFAULT_LOCK_MARGIN_PP,
        help="Points below fixed-strong the locked binary threshold may give up (default 5).",
    )


def main(argv: list[str] | None = None) -> int:
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(description="Dynamic Jev Smart Routing public benchmark runner.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fixed = sub.add_parser("collect-fixed", help="Collect fixed-cheap and fixed-strong answer matrix.")
    _add_common_args(p_fixed)
    _add_fixed_reuse_args(p_fixed)
    p_fixed.add_argument("--arms", help="Comma-separated cheap,strong,gemini. Defaults include Gemini for gpt-4o-mini.")
    p_fixed.add_argument("--budget", type=_decimal_arg, default=Decimal("1.50"))
    p_fixed.add_argument("--max-cost-per-request", type=_decimal_arg, default=Decimal("0.05"))
    p_fixed.add_argument("--humaneval-source", type=Path, default=None)
    p_fixed.add_argument("--sandbox-image", default=HUMANEVAL_IMAGE)

    p_jev = sub.add_parser("collect-jev", help="Replay SmartRouter + Jev on top of the fixed matrix.")
    _add_common_args(p_jev)
    _add_experiment_args(p_jev)
    p_jev.add_argument("--strategies", default="balanced", help="Comma-separated strategies (e.g. balanced,cost_optimized).")
    p_jev.add_argument("--budget", type=_decimal_arg, default=Decimal("0.50"))
    p_jev.add_argument("--max-cost-per-request", type=_decimal_arg, default=Decimal("0.01"))
    p_jev.add_argument("--jev-fallback-cost-usd", type=_decimal_arg, default=None)

    p_rep = sub.add_parser("report", help="Generate report.json and REPORT.md from collected JSONL files.")
    p_rep.add_argument("--output-dir", type=Path, required=True)
    p_sweep = sub.add_parser("sweep", help="Sweep dev thresholds using existing JSONL only.")
    p_sweep.add_argument("--output-dir", type=Path, required=True)

    p_run = sub.add_parser("run", help="Run collect-fixed -> collect-jev -> report end-to-end.")
    _add_common_args(p_run)
    _add_fixed_reuse_args(p_run)
    _add_experiment_args(p_run)
    p_run.add_argument("--strategies", default="balanced")
    p_run.add_argument("--fixed-budget", type=_decimal_arg, default=Decimal("1.50"))
    p_run.add_argument("--jev-budget", type=_decimal_arg, default=Decimal("0.50"))
    p_run.add_argument("--max-cost-per-request", type=_decimal_arg, default=Decimal("0.05"))
    p_run.add_argument("--jev-fallback-cost-usd", type=_decimal_arg, default=None)
    p_run.add_argument("--humaneval-source", type=Path, default=None)
    p_run.add_argument("--sandbox-image", default=HUMANEVAL_IMAGE)

    args = parser.parse_args(argv)
    if getattr(args, "env_file", None) is not None:
        load_dotenv(dotenv_path=args.env_file, override=True)

    if args.command in {"report", "sweep"}:
        report = generate_report(args.output_dir, sweep_only=args.command == "sweep")
        print(json.dumps(report["threshold_evaluation"] if args.command == "sweep" else report["summary"], indent=2))
        return 0

    cheap = resolve_model_spec(
        args.cheap_model,
        price_in=args.cheap_price_in,
        price_out=args.cheap_price_out,
        reasoning_effort=args.cheap_reasoning_effort,
        thinking_budget=args.cheap_thinking_budget,
    )
    strong = resolve_model_spec(
        args.strong_model,
        price_in=args.strong_price_in,
        price_out=args.strong_price_out,
        reasoning_effort=args.strong_reasoning_effort,
        thinking_budget=args.strong_thinking_budget,
    )
    out_dir = args.output_dir or (DEFAULT_OUTPUT_ROOT / f"{args.dataset}_{args.split}_{args.mode}")

    arms = ("cheap", "strong", "gemini") if cheap.model_id == "gpt-4o-mini" else ("cheap", "strong")
    fixed_options = {}
    if args.command in {"run", "collect-fixed"}:
        if getattr(args, "arms", None):
            arms = tuple(a.strip() for a in args.arms.split(",") if a.strip())
        if not arms or len(set(arms)) != len(arms) or set(arms) - {"cheap", "strong", "gemini"}:
            parser.error("--arms requires distinct entries from cheap,strong,gemini.")
        reuse_sources = {
            "cheap": args.reuse_cheap_from, "strong": args.reuse_strong_from, "gemini": args.reuse_gemini_from,
        }
        for arm, source in reuse_sources.items():
            if source is not None and arm not in arms:
                parser.error(f"--reuse-{arm}-from requires the {arm} fixed arm.")
        fixed_options = {
            "arms": arms, "data_root": args.data_root,
            **{f"reuse_{arm}_from": source for arm, source in reuse_sources.items()},
        }

    if args.command == "collect-fixed":
        totals = asyncio.run(
            collect_fixed_async(
                dataset=args.dataset,
                split=args.split,
                cheap=cheap,
                strong=strong,
                output_dir=out_dir,
                mode=args.mode,
                **fixed_options,
                budget_usd=args.budget,
                max_cost_per_request=args.max_cost_per_request,
                limit=args.limit,
                interval_seconds=args.interval_seconds,
                humaneval_source=args.humaneval_source,
                sandbox_image=args.sandbox_image,
            )
        )
        print(json.dumps({"output_dir": str(out_dir), "budget": totals}, default=str))
        return 0

    strategies = tuple(s.strip() for s in args.strategies.split(",") if s.strip())
    routing_modes = tuple(m.strip() for m in args.routing_modes.split(",") if m.strip())
    experiment_options = {
        "strategies": strategies, "routing_modes": routing_modes, "description_source": args.description_source,
        "locked_dev_report": args.locked_dev_report, "escalation_threshold": args.escalation_threshold,
        "lock_margin": args.lock_margin,
    }
    if "binary_escalation" in routing_modes and args.split == "public-test" and args.mode == "live" and args.limit is not None:
        parser.error("Binary live public-test must use the complete held-out split without --limit.")
    try:
        # Validate holdout authorization and the lock before collecting any paid fixed rows.
        _experiment_configuration(
            dataset=args.dataset, split=args.split, mode=args.mode, cheap=cheap, strong=strong, **experiment_options,
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

    if args.command == "collect-jev":
        totals = asyncio.run(
            collect_jev_async(
                dataset=args.dataset,
                split=args.split,
                cheap=cheap,
                strong=strong,
                output_dir=out_dir,
                mode=args.mode,
                **experiment_options,
                data_root=args.data_root,
                budget_usd=args.budget,
                max_cost_per_request=args.max_cost_per_request,
                jev_fallback_cost_usd=args.jev_fallback_cost_usd,
                limit=args.limit,
                interval_seconds=args.interval_seconds,
            )
        )
        print(json.dumps({"output_dir": str(out_dir), "budget": totals}, default=str))
        return 0

    # `run`: collect-fixed -> collect-jev -> report
    fixed_totals = asyncio.run(
        collect_fixed_async(
            dataset=args.dataset,
            split=args.split,
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode=args.mode,
            **fixed_options,
            budget_usd=args.fixed_budget,
            max_cost_per_request=args.max_cost_per_request,
            limit=args.limit,
            interval_seconds=args.interval_seconds,
            humaneval_source=args.humaneval_source,
            sandbox_image=args.sandbox_image,
        )
    )
    jev_totals = asyncio.run(
        collect_jev_async(
            dataset=args.dataset,
            split=args.split,
            cheap=cheap,
            strong=strong,
            output_dir=out_dir,
            mode=args.mode,
            **experiment_options,
            data_root=args.data_root,
            budget_usd=args.jev_budget,
            max_cost_per_request=Decimal("0.001"),
            jev_fallback_cost_usd=args.jev_fallback_cost_usd,
            limit=args.limit,
            interval_seconds=args.interval_seconds,
        )
    )
    report = generate_report(out_dir)
    print(
        json.dumps(
            {
                "output_dir": str(out_dir),
                "report_md": str(out_dir / "REPORT.md"),
                "fixed_budget": fixed_totals,
                "jev_budget": jev_totals,
                "summary": report["summary"],
                "threshold_evaluation": report["threshold_evaluation"],
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
