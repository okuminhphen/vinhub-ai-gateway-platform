# Bản đồ code backend

Backend là một **modular monolith**: một ứng dụng FastAPI duy nhất, chia thành các module theo nghiệp vụ F01–F05. Trong mỗi module, nghiệp vụ gọi database và dịch vụ ngoài qua interface (`Protocol`); phần cài đặt cụ thể nằm trong thư mục `adapters/` (PostgreSQL, LiteLLM, Langfuse). [`src/main.py`](../../src/main.py) là nơi duy nhất lắp ráp: nó chọn adapter PostgreSQL hay bộ nhớ trong, chọn gateway và gắn router của từng module.

## Các module

```mermaid
flowchart TB
  main["main.py<br/>lắp ráp lúc khởi động"]
  subgraph modules["Module nghiệp vụ"]
    gw["gateway/ · F01<br/>/v1, định tuyến, fallback, cache"]
    app["applications/ · F02<br/>đăng nhập, app, key, playground"]
    pol["policy/ · F03<br/>catalog, routing policy, kích hoạt"]
    gr["guardrail/ · F01/F03<br/>injection, PII, policy an toàn"]
    obs["observability/ · F04<br/>trace, chi phí, cảnh báo"]
    ev["evaluation/ · F05<br/>benchmark, gate, Advisor, A/B"]
  end
  core["core/<br/>config, db, errors, security"]
  models["models/<br/>hợp đồng dữ liệu dùng chung"]
  ext[("PostgreSQL · Redis · Router IRT<br/>5 hãng LLM · Langfuse")]
  main --> modules
  modules --> core
  modules --> models
  modules -. "chỉ qua adapters/" .-> ext
```

| Module | Nghiệp vụ | Cửa vào HTTP | File chính | Adapter |
|---|---|---|---|---|
| [`gateway/`](../../src/gateway) | F01: Gateway OpenAI-compatible, router IRT, fallback, cache, rate limit | [`api.py`](../../src/gateway/api.py) (`/v1/models`, `/v1/chat/completions`) | [`service.py`](../../src/gateway/service.py) (luồng chính, dùng chung với Playground), [`active_gateway.py`](../../src/gateway/active_gateway.py) (đọc policy đang active), [`prompt_routing.py`](../../src/gateway/prompt_routing.py) (gọi model, che PII, fallback), [`smart_routing/irt_router.py`](../../src/gateway/smart_routing/irt_router.py) | [`litellm_provider.py`](../../src/gateway/adapters/litellm_provider.py), [`provider_credentials.py`](../../src/gateway/adapters/provider_credentials.py) |
| [`applications/`](../../src/applications) | F02: đăng nhập, app, Gateway key, quyền theo app, Playground | [`api.py`](../../src/applications/api.py), [`audit_api.py`](../../src/applications/audit_api.py) | [`service.py`](../../src/applications/service.py), [`auth.py`](../../src/applications/auth.py), [`deps.py`](../../src/applications/deps.py) (user hiện tại, kiểm quyền app) | [`postgres_store.py`](../../src/applications/adapters/postgres_store.py) |
| [`policy/`](../../src/policy) | F03: catalog provider/model/giá, routing policy, phiên bản, kích hoạt | [`api.py`](../../src/policy/api.py) | [`service.py`](../../src/policy/service.py), [`activation.py`](../../src/policy/activation.py), [`catalog.py`](../../src/policy/catalog.py), [`evidence.py`](../../src/policy/evidence.py) | [`postgres_store.py`](../../src/policy/adapters/postgres_store.py) |
| [`guardrail/`](../../src/guardrail) | F01/F03: Guardrail Policy theo app, nhận diện injection, che PII | [`api.py`](../../src/guardrail/api.py) | [`engine.py`](../../src/guardrail/engine.py) (kiểm đầu vào, egress, đầu ra), [`prompt_safety.py`](../../src/guardrail/prompt_safety.py), [`safety_rules.py`](../../src/guardrail/safety_rules.py), [`service.py`](../../src/guardrail/service.py) | (dùng adapter của `policy/`) |
| [`observability/`](../../src/observability) | F04: trace, metrics, chi phí, cảnh báo, chẩn đoán và mô phỏng từ trace | [`api.py`](../../src/observability/api.py), [`simulation_api.py`](../../src/observability/simulation_api.py) | [`service.py`](../../src/observability/service.py), [`trace_pipeline.py`](../../src/observability/trace_pipeline.py), [`alert_delivery.py`](../../src/observability/alert_delivery.py), [`diagnostics.py`](../../src/observability/diagnostics.py) | [`postgres_store.py`](../../src/observability/adapters/postgres_store.py), [`postgres_metrics.py`](../../src/observability/adapters/postgres_metrics.py), [`langfuse_telemetry.py`](../../src/observability/adapters/langfuse_telemetry.py) |
| [`evaluation/`](../../src/evaluation) | F05: dataset, benchmark, chấm điểm, cổng hồi quy, Policy Advisor, A/B routing | [`api.py`](../../src/evaluation/api.py), [`advisor/api.py`](../../src/evaluation/advisor/api.py), [`experiments/api.py`](../../src/evaluation/experiments/api.py) | [`runner.py`](../../src/evaluation/runner.py), [`gate.py`](../../src/evaluation/gate.py), [`live.py`](../../src/evaluation/live.py), [`advisor/service.py`](../../src/evaluation/advisor/service.py), [`experiments/service.py`](../../src/evaluation/experiments/service.py) | [`adapters/`](../../src/evaluation/adapters) (4 file PostgreSQL) |
| [`core/`](../../src/core) | Dùng chung | — | [`config.py`](../../src/core/config.py), [`db.py`](../../src/core/db.py) (pool + chạy migration), [`errors.py`](../../src/core/errors.py) (error contract), [`security.py`](../../src/core/security.py) (CORS, header) | — |
| [`models/`](../../src/models) | Hợp đồng dữ liệu giữa các module | — | [`f02.py`](../../src/models/f02.py) (user, app, message chat), [`routing.py`](../../src/models/routing.py) (snapshot policy, lượt gọi), [`smart_routing.py`](../../src/models/smart_routing.py) (quyết định của router) | — |

## Một request `/v1/chat/completions` đi qua đâu

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant API as gateway/api.py
  participant AUTH as applications/
  participant GW as gateway/service.py
  participant POL as gateway/active_gateway.py + policy/
  participant GR as guardrail/engine.py
  participant IRT as smart_routing/irt_router.py
  participant PR as gateway/prompt_routing.py
  participant LLM as adapters/litellm_provider.py
  participant OBS as observability/
  C->>API: POST /v1/chat/completions + Gateway key
  API->>AUTH: xác thực key, lấy app (CallerContext)
  API->>API: rate limit (gateway/rate_limit.py)
  API->>GW: route(caller, messages)
  GW->>POL: lấy policy đang active của app (có cache)
  GW->>GR: kiểm đầu vào: injection, che PII
  alt bị chặn
    GW->>OBS: ghi trace, chi phí 0
    GW-->>C: 400 SAFETY_BLOCKED
  end
  GW->>GW: tra cache phản hồi (response_cache.py)
  GW->>IRT: model="auto" → router IRT chọn model + chuỗi dự phòng
  GW->>PR: gọi model theo chuỗi
  PR->>LLM: gọi API hãng (prompt đã che PII)
  LLM-->>PR: câu trả lời hoặc lỗi
  PR->>PR: lỗi thuộc fallback_on → thử model kế tiếp
  GW->>GR: kiểm đầu ra
  GW->>OBS: ghi trace (model, token, chi phí, độ trễ)
  GW-->>C: 200 + câu trả lời
```

## Quy tắc phụ thuộc

- `core/` và `models/` không import module nghiệp vụ nào. Đã đúng sau đợt sắp xếp này.
- Chỉ `adapters/` nên import thư viện hạ tầng (psycopg, redis, litellm, langfuse). `api.py` được dùng FastAPI.
- `main.py` là nơi duy nhất chọn adapter cụ thể.

**Nợ kỹ thuật còn lại** (đo bằng cách quét import, 16/12/2026):

- Các module còn gọi qua lại lẫn nhau. Ví dụ `gateway` đọc policy của `policy`, `policy` kiểm bằng chứng của `evaluation`, `evaluation` lại chạy `gateway` để benchmark. Bước tiếp theo là để module khác chỉ gọi qua interface công khai của module đó.
- Một số service ngoài `adapters/` vẫn viết SQL trực tiếp, ví dụ [`gateway/active_gateway.py`](../../src/gateway/active_gateway.py), [`evaluation/experiments/service.py`](../../src/evaluation/experiments/service.py) và [`observability/api.py`](../../src/observability/api.py). Chuyển dần vào `adapters/` khi có người sửa các file này.
- [`evaluation/regression_support.py`](../../src/evaluation/regression_support.py) còn import lớp `CandidateExecutor` từ CLI `src/manage_regression.py`.

## Đọc code theo thứ tự nào

1. [`src/main.py`](../../src/main.py): xem các module được lắp với nhau ra sao.
2. [`src/gateway/api.py`](../../src/gateway/api.py) rồi [`src/gateway/service.py`](../../src/gateway/service.py) (hàm `route`): luồng chính ở sơ đồ trên.
3. [`src/gateway/smart_routing/irt_router.py`](../../src/gateway/smart_routing/irt_router.py): cách hỏi router IRT và lọc model theo năng lực, quyền egress.
4. [`src/gateway/prompt_routing.py`](../../src/gateway/prompt_routing.py) (lớp `PromptRouter`): gọi model, che PII, fallback.
5. [`src/guardrail/engine.py`](../../src/guardrail/engine.py): guardrail đầu vào và đầu ra.
6. Muốn hiểu F03, F04 hay F05 thì mở `api.py` của module đó trước, rồi đi theo hàm được gọi.

## Đường dẫn cũ → mới (đợt sắp xếp 16/12/2026)

Chỉ chuyển file và sửa import, không đổi logic. Nhánh đang làm dựa trên bố cục cũ thì rebase rồi đổi import theo bảng này.

| Cũ | Mới |
|---|---|
| `src/config.py` | [`src/core/config.py`](../../src/core/config.py) |
| `src/db.py` | [`src/core/db.py`](../../src/core/db.py) |
| `src/api/errors.py` | [`src/core/errors.py`](../../src/core/errors.py) |
| `src/api/security.py` | [`src/core/security.py`](../../src/core/security.py) |
| `src/api/f02_routes.py` | [`src/applications/api.py`](../../src/applications/api.py) |
| `src/api/f02_audit.py` | [`src/applications/audit_api.py`](../../src/applications/audit_api.py) |
| `src/api/deps.py` | [`src/applications/deps.py`](../../src/applications/deps.py) |
| `src/services/applications.py` | [`src/applications/service.py`](../../src/applications/service.py) |
| `src/services/auth.py` | [`src/applications/auth.py`](../../src/applications/auth.py) |
| `src/services/login_guard.py` | [`src/applications/login_guard.py`](../../src/applications/login_guard.py) |
| `src/services/f02_audit.py` | [`src/applications/audit.py`](../../src/applications/audit.py) |
| `src/services/playground.py` | [`src/applications/playground.py`](../../src/applications/playground.py) |
| `src/services/postgres_applications.py` | [`src/applications/adapters/postgres_store.py`](../../src/applications/adapters/postgres_store.py) |
| `src/api/gateway.py` | [`src/gateway/api.py`](../../src/gateway/api.py) |
| `src/services/gateway.py` | [`src/gateway/service.py`](../../src/gateway/service.py) |
| `src/services/active_gateway.py` | [`src/gateway/active_gateway.py`](../../src/gateway/active_gateway.py) |
| `src/services/live_gateway.py` | [`src/gateway/live_gateway.py`](../../src/gateway/live_gateway.py) |
| `src/services/live_demo.py` | [`src/gateway/live_demo.py`](../../src/gateway/live_demo.py) |
| `src/services/prompt_routing.py` | [`src/gateway/prompt_routing.py`](../../src/gateway/prompt_routing.py) |
| `src/services/prompt_classifier.py` | [`src/gateway/prompt_classifier.py`](../../src/gateway/prompt_classifier.py) |
| `src/services/embedding_classifier.py` | [`src/gateway/embedding_classifier.py`](../../src/gateway/embedding_classifier.py) |
| `src/services/learned_router.py` | [`src/gateway/learned_router.py`](../../src/gateway/learned_router.py) |
| `src/services/response_cache.py` | [`src/gateway/response_cache.py`](../../src/gateway/response_cache.py) |
| `src/services/rate_limit.py` | [`src/gateway/rate_limit.py`](../../src/gateway/rate_limit.py) |
| `src/services/policy_cache.py` | [`src/gateway/policy_cache.py`](../../src/gateway/policy_cache.py) |
| `src/services/litellm_provider.py` | [`src/gateway/adapters/litellm_provider.py`](../../src/gateway/adapters/litellm_provider.py) |
| `src/services/provider_credentials.py` | [`src/gateway/adapters/provider_credentials.py`](../../src/gateway/adapters/provider_credentials.py) |
| `src/services/smart_routing/contracts.py` | [`src/models/smart_routing.py`](../../src/models/smart_routing.py) |
| `src/services/smart_routing/` | [`src/gateway/smart_routing/`](../../src/gateway/smart_routing/) |
| `src/api/admin_guardrail.py` | [`src/guardrail/api.py`](../../src/guardrail/api.py) |
| `src/services/guardrail.py` | [`src/guardrail/service.py`](../../src/guardrail/service.py) |
| `src/services/guardrail_engine.py` | [`src/guardrail/engine.py`](../../src/guardrail/engine.py) |
| `src/services/prompt_safety.py` | [`src/guardrail/prompt_safety.py`](../../src/guardrail/prompt_safety.py) |
| `src/services/safety_rules.py` | [`src/guardrail/safety_rules.py`](../../src/guardrail/safety_rules.py) |
| `src/services/guardrail_advisor.py` | [`src/guardrail/advisor.py`](../../src/guardrail/advisor.py) |
| `src/api/admin_policy.py` | [`src/policy/api.py`](../../src/policy/api.py) |
| `src/services/policy.py` | [`src/policy/service.py`](../../src/policy/service.py) |
| `src/services/activation.py` | [`src/policy/activation.py`](../../src/policy/activation.py) |
| `src/services/catalog.py` | [`src/policy/catalog.py`](../../src/policy/catalog.py) |
| `src/services/catalog_verification.py` | [`src/policy/catalog_verification.py`](../../src/policy/catalog_verification.py) |
| `src/services/local_catalog.py` | [`src/policy/local_catalog.py`](../../src/policy/local_catalog.py) |
| `src/services/policy_bootstrap.py` | [`src/policy/bootstrap.py`](../../src/policy/bootstrap.py) |
| `src/services/policy_store.py` | [`src/policy/store.py`](../../src/policy/store.py) |
| `src/services/f03_evidence.py` | [`src/policy/evidence.py`](../../src/policy/evidence.py) |
| `src/services/runtime_drift.py` | [`src/policy/runtime_drift.py`](../../src/policy/runtime_drift.py) |
| `src/services/postgres_policy_store.py` | [`src/policy/adapters/postgres_store.py`](../../src/policy/adapters/postgres_store.py) |
| `src/api/observability.py` | [`src/observability/api.py`](../../src/observability/api.py) |
| `src/services/observability.py` | [`src/observability/service.py`](../../src/observability/service.py) |
| `src/services/observability_access.py` | [`src/observability/access.py`](../../src/observability/access.py) |
| `src/services/metrics_cache.py` | [`src/observability/metrics_cache.py`](../../src/observability/metrics_cache.py) |
| `src/services/trace_pipeline.py` | [`src/observability/trace_pipeline.py`](../../src/observability/trace_pipeline.py) |
| `src/services/alert_delivery.py` | [`src/observability/alert_delivery.py`](../../src/observability/alert_delivery.py) |
| `src/services/trace_diagnostics.py` | [`src/observability/diagnostics.py`](../../src/observability/diagnostics.py) |
| `src/api/trace_simulation.py` | [`src/observability/simulation_api.py`](../../src/observability/simulation_api.py) |
| `src/services/trace_simulation.py` | [`src/observability/simulation.py`](../../src/observability/simulation.py) |
| `src/services/postgres_observability.py` | [`src/observability/adapters/postgres_store.py`](../../src/observability/adapters/postgres_store.py) |
| `src/services/postgres_metrics.py` | [`src/observability/adapters/postgres_metrics.py`](../../src/observability/adapters/postgres_metrics.py) |
| `src/services/langfuse_telemetry.py` | [`src/observability/adapters/langfuse_telemetry.py`](../../src/observability/adapters/langfuse_telemetry.py) |
| `src/api/evaluations.py` | [`src/evaluation/api.py`](../../src/evaluation/api.py) |
| `src/services/evaluation_datasets.py` | [`src/evaluation/datasets.py`](../../src/evaluation/datasets.py) |
| `src/services/evaluation_gate.py` | [`src/evaluation/gate.py`](../../src/evaluation/gate.py) |
| `src/services/evaluation_live.py` | [`src/evaluation/live_execution.py`](../../src/evaluation/live_execution.py) |
| `src/services/evaluation_quality.py` | [`src/evaluation/quality.py`](../../src/evaluation/quality.py) |
| `src/services/evaluation_reports.py` | [`src/evaluation/reports.py`](../../src/evaluation/reports.py) |
| `src/services/evaluation_repository.py` | [`src/evaluation/repository.py`](../../src/evaluation/repository.py) |
| `src/services/evaluation_runner.py` | [`src/evaluation/runner.py`](../../src/evaluation/runner.py) |
| `src/services/evaluation_scoring.py` | [`src/evaluation/scoring.py`](../../src/evaluation/scoring.py) |
| `src/services/live_evaluation.py` | [`src/evaluation/live.py`](../../src/evaluation/live.py) |
| `src/services/manage_regression_support.py` | [`src/evaluation/regression_support.py`](../../src/evaluation/regression_support.py) |
| `src/services/llm.py` | [`src/evaluation/llm.py`](../../src/evaluation/llm.py) |
| `src/services/postgres_evaluation_repository.py` | [`src/evaluation/adapters/postgres_repository.py`](../../src/evaluation/adapters/postgres_repository.py) |
| `src/services/postgres_regression.py` | [`src/evaluation/adapters/postgres_regression.py`](../../src/evaluation/adapters/postgres_regression.py) |
| `src/api/policy_optimization.py` | [`src/evaluation/advisor/api.py`](../../src/evaluation/advisor/api.py) |
| `src/services/policy_optimization.py` | [`src/evaluation/advisor/service.py`](../../src/evaluation/advisor/service.py) |
| `src/services/policy_recommendations.py` | [`src/evaluation/advisor/recommendations.py`](../../src/evaluation/advisor/recommendations.py) |
| `src/services/policy_chat.py` | [`src/evaluation/advisor/chat.py`](../../src/evaluation/advisor/chat.py) |
| `src/services/postgres_policy_optimization.py` | [`src/evaluation/adapters/postgres_advisor.py`](../../src/evaluation/adapters/postgres_advisor.py) |
| `src/api/routing_experiments.py` | [`src/evaluation/experiments/api.py`](../../src/evaluation/experiments/api.py) |
| `src/services/routing_experiments.py` | [`src/evaluation/experiments/service.py`](../../src/evaluation/experiments/service.py) |
| `src/services/postgres_routing_experiments.py` | [`src/evaluation/adapters/postgres_experiments.py`](../../src/evaluation/adapters/postgres_experiments.py) |
