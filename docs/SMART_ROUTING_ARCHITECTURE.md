# Dynamic Capability-Aware Zero-Shot Smart Routing Architecture (AIP-01)

## Overview

AIP-01 replaces static difficulty-tier routing (`Easy/Medium/Hard` → `Cheap/Medium/Strong`) with **Dynamic Capability-Aware Zero-Shot Smart Routing** powered by the **Jev Decision Model** (TypeSafe `/v1/systemone` or OpenRouter `/api/alpha/decisions`).

## Pipeline

```text
Incoming Request
  ↓
Authentication & Application Context (F02)
  ↓
Load Active Routing Policy & Active Guardrail Policy (1 App = 1 Policy)
  ↓
Pre-Request Guardrails (PII, Prompt Injection, DLP, Egress)
  ↓
Deterministic Request Metadata Extraction (zero LLM calls)
  ↓
Dynamic Model Discovery (Catalog DB -> Normalized Capability Profiles)
  ↓
Deterministic Hard-Constraint Candidate Filtering
  ↓
[0 eligible -> NO_ROUTE | 1 eligible -> Bypass Jev | >=2 eligible -> Dynamic Jev Choice]
  ↓
Decision Validation & Policy-Constrained Ranking
  ↓
Selected Model + Policy-Compliant Fallback Chain
  ↓
LiteLLM / Provider Execution (single target LLM on happy path)
  ↓
Post-Response Guardrails (Output PII, Prompt Leakage, Blocked Keywords)
  ↓
Response + Explainable Routing Trace + Metrics
```

## Module Layout (`src/services/smart_routing/`)

| Module | Responsibility |
| --- | --- |
| `contracts.py` | Normalized Pydantic contracts (`ModelCapabilityProfile`, `SmartRoutingObjective`, `RequestMetadata`, `JevDecisionResult`, `FinalRoutingDecision`). |
| `metadata_resolver.py` | Resolves capability metadata from verified registry, LiteLLM `model_cost`, OpenRouter API (on explicit refresh only), and admin overrides. Never fabricates unknown metrics. |
| `model_registry.py` | Discovers enabled models and capability profiles directly from `PolicyStore` / PostgreSQL. Zero hardcoded model lists. |
| `request_extractor.py` | Deterministically estimates input/expected-output tokens, tools, modalities, and structured-output needs. |
| `candidate_filter.py` | Enforces hard constraints (enabled, provider active, allowlists, modalities, tools, structured output, context window, max output tokens, egress, budget, circuit breaker). |
| `decision_builder.py` | Dynamically generates Jev `choice` criteria from eligible profiles, isolates untrusted prompt data from trusted policy instructions, and shortlists deterministically when candidate count exceeds `JEV_MAX_CHOICES`. |
| `jev_client.py` | Async `httpx.AsyncClient` with connection reuse, timeout, bounded retries, TypeSafe/OpenRouter schema normalization, latency & cost tracking, and zero secret leakage. |
| `decision_validator.py` | Rejects unknown/excluded selections and enforces optional `min_selection_probability`. |
| `policy_engine.py` | Policy-constrained ranking combining Jev suitability with normalized cost and observed latency efficiency (missing observations get neutral 0.5). |
| `fallback_manager.py` | Builds bounded, policy-compliant fallback chains (explicit fallbacks → ranked eligible candidates). |
| `router.py` | End-to-end `SmartRouter` orchestration. |

## Key Guarantees

- **Zero-Shot Model Onboarding**: Registering and enabling a new model immediately makes it discoverable and selectable by Jev without changing routing code, assigning tiers, or retraining.
- **No Confused Metrics**: Jev `selection_probability` represents relative selection preference among candidates, strictly separated from `measured_quality_score` (stored as `null` when unmeasured).
- **Single-Model Execution**: Normal successful requests invoke only one target LLM; fallback models are called only on retryable execution failures.
