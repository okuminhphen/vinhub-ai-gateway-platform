# Smart Routing API & Data Contracts (AIP-01)

> **Một phần đã cũ.** Mục 1 (biến `JEV_*`, `TYPESAFE_API_KEY`) không còn tác dụng từ 10/12/2026: Gateway gọi router IRT qua `ROUTER_URL`, `ROUTER_MODE`, `ROUTER_TIMEOUT_MS`, `ROUTER_DEFAULT_MODEL`, `ROUTER_CATALOG_TTL_S` (xem [.env.example](../.env.example)). Trong `routing_decision`, `decision.source` của request mới là `irt_router` hoặc `deterministic_fallback`, `candidate_probabilities` là xác suất trả lời đúng do router IRT đoán, `strategy` có dạng `irt_router_v3:<chế độ>`. Trace cũ vẫn giữ giá trị thời Jev. [ADR 001](adr/001-irt-router-thay-jev.md)

## 1. Environment Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `TYPESAFE_API_KEY` | `""` | TypeSafe Jev API Bearer token (never logged/exposed). |
| `JEV_PROVIDER` | `"typesafe"` | `"typesafe"` or `"openrouter"`. |
| `JEV_BASE_URL` | `"https://api.typesafe.ai/v1/systemone"` | Jev decision endpoint URL. |
| `JEV_MODEL` | `"jev-1.14.0"` | Pinned Jev model identifier. |
| `JEV_TIMEOUT_MS` | `5000` | Request timeout in milliseconds. |
| `JEV_MAX_RETRIES` | `1` | Bounded retries on transient 5xx/429/timeout. |
| `JEV_MAX_CHOICES` | `12` | Maximum candidate choices sent to Jev per request. |

## 2. Dynamic Model Capability Profile (`GET /api/v1/admin/models/capabilities`)

```json
{
  "model_id": "model_001",
  "model_name": "gpt-4o-mini",
  "display_name": "GPT-4o mini",
  "provider_id": "provider_001",
  "provider": "OpenAI",
  "provider_kind": "external",
  "description": "Fast, low-cost multimodal model...",
  "enabled": true,
  "status": "available",
  "capabilities": {
    "text": true,
    "vision": true,
    "audio": false,
    "function_calling": true,
    "structured_output": true,
    "reasoning": false,
    "context_window": 128000,
    "max_output_tokens": 16384
  },
  "pricing": {
    "currency": "USD",
    "input_per_million_tokens": "0.15",
    "output_per_million_tokens": "0.60"
  },
  "performance": {
    "average_latency_ms": null,
    "p95_latency_ms": null,
    "success_rate": null,
    "quality_score": null,
    "sample_count": 0
  },
  "metadata_source": "verified_registry",
  "metadata_updated_at": "2026-12-06T02:00:00Z"
}
```

## 3. Metadata Refresh (`POST /api/v1/admin/models/{model_id}/refresh-metadata?fetch_remote=false`)

Refreshes normalized capability metadata from local registries (and optionally OpenRouter when `fetch_remote=true`) without running on user request traffic.

## 4. Routing Policy (`POST/PATCH /api/v1/admin/routing-policies`)

Policies configure `smart_routing` (`SmartRoutingObjective`) with a single unified model pool (`allowed_model_ids`, empty = all enabled models). Jev scores and ranks candidates automatically (`#1` primary, `#2 → #3…` fallback chain); `balanced` defaults to `(0.7 / 0.2 / 0.1)` (validated on MMLU-Pro 420 cases):

```json
{
  "name": "Support Bot Dynamic Routing",
  "application_id": "app_001",
  "rules": [],
  "smart_routing": {
    "strategy": "balanced",
    "suitability_weight": 0.7,
    "cost_weight": 0.2,
    "latency_weight": 0.1,
    "allowed_model_ids": ["model_001", "model_002"],
    "allowed_provider_ids": [],
    "max_estimated_cost_usd": "0.02",
    "min_selection_probability": 0.4,
    "explicit_fallback_models": []
  }
}
```

## 5. Final Routing Decision (`gateway_metadata.routing_decision` & `requests.routing_decision`)

Persisted in PostgreSQL `requests.routing_decision` (JSONB), with Jev's call recorded in `request_auxiliary_calls` (`model_id = "jev-router"`) and added to `requests.cost_usd`:

```json
{
  "request_id": "req_001",
  "application_id": "app_001",
  "strategy": "dynamic_jev_routing:balanced",
  "selected_model": "model_001",
  "selected_provider": "provider_001",
  "fallback_models": ["model_002"],
  "decision": {
    "source": "jev",
    "selection_probability": 0.82,
    "candidate_probabilities": { "model_001": 0.82, "model_002": 0.18 },
    "candidate_count": 2,
    "eligible_models": ["model_001", "model_002"],
    "policy_version": "policy_v1",
    "estimated_cost_usd": "0.00045000",
    "predicted_latency_ms": null,
    "measured_quality_score": null,
    "routing_cost_usd": null
  },
  "decision_reasons": [
    "Discovered 2 eligible candidate models dynamically",
    "All candidates passed hard capability, budget, and security filters",
    "Evaluated 2 candidates with Jev (jev-1.14.0)",
    "Selected Jev top choice under strategy 'balanced'"
  ],
  "excluded_models": [],
  "routing_latency_ms": 145,
  "status": "success"
}
```
