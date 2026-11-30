# Kiến trúc P-135

P-135 là AI Agent Gateway định tuyến request qua nhiều nhà cung cấp. Hệ thống gồm dashboard Next.js, một backend FastAPI chứa các phần F01–F05, PostgreSQL, Redis và adapter gọi model qua LiteLLM.

[PRD G1](docs/g1/PRD.md) xác định phạm vi sản phẩm. [System Contracts](docs/Contracts.md) quy định API và dữ liệu giữa các nhóm. [Thiết kế database](docs/Database_Design.md) mô tả schema, còn `migrations/` chứa SQL đang chạy. [Bảng feature](specs/001-aip-01-gateway/feature-map.md) chỉ ra bên cung cấp và bên sử dụng từng giao diện. [Sơ đồ kiến trúc hệ thống](docs/architecture_diagram.md) vẽ luồng triển khai chi tiết.

## Hiện trạng

Cập nhật theo `develop` ngày 30/11/2026.

| Phần | Trạng thái |
|---|---|
| Gateway `/v1` | `GET /v1/models` và `POST /v1/chat/completions` tương thích OpenAI, JSON non-streaming, xác thực bằng Gateway key. Gateway và Playground dùng chung luồng F01. |
| Management API `/api/v1` | Auth, app, key, Playground (F02), catalog và policy (F03), metrics, trace, cảnh báo (F04), evaluation (F05). Dashboard dùng access token người dùng. |
| Chọn gateway lúc khởi động | `LocalDemoGateway` khi `LIVE_DEMO_ENABLED=true` (chỉ development), nếu không thì `ActivePolicyGateway` đọc policy active của F03. Cả hai cần PostgreSQL. Thiếu gateway thì `/v1` trả `503 NO_ROUTE`. |
| Lưu trữ | PostgreSQL khi `DATABASE_URL` là PostgreSQL. Backend chạy `migrations/*.sql` lúc khởi động. Không có PostgreSQL thì dùng store trong bộ nhớ cho dev và test. |
| Provider | OpenAI, Gemini và Groq qua LiteLLM, key provider mã hóa và lưu theo kết nối ở server. |
| Redis | Bộ đếm rate limit theo app và kho cache phản hồi mã hóa, có TTL theo policy. |
| Langfuse | Xuất metadata trace qua OTLP khi được cấu hình. Cache hit có span gốc và liên kết trace nguồn. |
| Evaluation | Benchmark và hồi quy, quality D08 và biên Pareto từ báo cáo benchmark đã lưu. |
| Chat prototype | `/api/v1/chat`, `/api/v1/chat/resume` với agent LangGraph trong `src/agents/`. Không thuộc luồng Gateway. |

```mermaid
flowchart LR
    Dashboard["Dashboard Next.js"] -->|"Management API /api/v1"| Management
    Caller["Ứng dụng tích hợp"] -->|"Gateway API /v1"| Gateway
    subgraph Backend["FastAPI · Modular Monolith"]
        Management["Management API"]
        Gateway["Gateway API"]
        Access["F02 · App, auth và quyền"]
        Routing["F01 · Classifier, router, egress, PII, cache"]
        Policy["F03 · Catalog và policy snapshot"]
        Trace["F04 · Trace, classifier cost, metrics, cảnh báo"]
        Evaluation["F05 · Benchmark, regression, Pareto"]
        Management -->|"Xác thực và quyền app"| Access
        Gateway -->|"Xác thực Gateway key"| Access
        Management -->|"Playground · ngữ cảnh app"| Routing
        Gateway -->|"Ngữ cảnh app"| Routing
        Routing -->|"Đọc policy active"| Policy
        Routing -->|"Kết quả và attempts đã lọc"| Trace
        Management -->|"Đọc theo quyền app"| Trace
        Management -->|"Chạy và đọc báo cáo theo quyền"| Evaluation
        Evaluation -->|"Bằng chứng regression"| Policy
        Evaluation -->|"Điểm chất lượng đã công bố"| Trace
    end
    Routing -->|"LiteLLM SDK"| Provider["OpenAI · Gemini · Groq"]
    Gateway -->|"Rate limit theo app"| Redis[(Redis)]
    Routing -->|"Cache phản hồi mã hóa"| Redis
    Trace -.->|"OTLP metadata"| Langfuse["Langfuse (tùy chọn)"]
    Access --> DB[(PostgreSQL)]
    Policy --> DB
    Trace --> DB
    Evaluation --> DB
```

## Backend

Backend là **modular monolith**. Các phần F01–F05 cùng chạy trong một FastAPI và dùng chung PostgreSQL. Mỗi phần sở hữu nghiệp vụ và dữ liệu của mình và phối hợp qua giao diện Python, được ghép tại `src/main.py`.

| Phần | Router | Service chính |
|---|---|---|
| F01 Gateway | `src/api/gateway.py` | `gateway.py`, `active_gateway.py`, `live_gateway.py`, `prompt_routing.py`, `prompt_classifier.py`, `prompt_safety.py`, `safety_rules.py`, `rate_limit.py`, `response_cache.py`, `litellm_provider.py` |
| F02 Applications | `src/api/f02_routes.py` | `applications.py`, `postgres_applications.py`, `auth.py`, `playground.py` |
| F03 Model & Policy | `src/api/admin_policy.py` | `catalog.py`, `catalog_verification.py`, `policy.py`, `policy_store.py`, `postgres_policy_store.py`, `activation.py`, `provider_credentials.py`, `f03_evidence.py`, `runtime_drift.py` |
| F04 Observability | `src/api/observability.py` | `observability.py`, `observability_access.py`, `postgres_observability.py`, `langfuse_telemetry.py` |
| F05 Evaluation | `src/api/evaluations.py` | `evaluation_*.py`, `live_evaluation.py`, `postgres_evaluation_repository.py`, `postgres_regression.py` |

### Cấu trúc và chiều phụ thuộc

```text
src/
├── main.py              # Khởi tạo FastAPI, chọn store và gateway, ghép router
├── config.py, db.py     # Settings; kết nối psycopg và chạy migration
├── manage_*.py          # CLI tạo tài khoản, seed catalog demo, chạy regression
├── api/                 # Router HTTP theo F01–F05, chat prototype, deps và error contract
├── services/            # Nghiệp vụ F01–F05, store PostgreSQL và in-memory
├── models/              # Pydantic và kiểu dữ liệu theo tính năng
└── agents/              # LangGraph của chat prototype
migrations/              # SQL đánh số, chạy theo thứ tự và ghi checksum
```

- **HTTP ở biên.** Router xác thực, đọc schema Pydantic, gọi service và chuyển lỗi sang error contract chung.
- **Store theo giao diện.** Mỗi phần định nghĩa store trong bộ nhớ cho test và bản `postgres_*.py` cho môi trường thật, chọn tại `src/main.py`.
- **Gọi qua giao diện công bố.** F01 đọc snapshot active từ F03 và ghi trace cho F04. F03 đọc bằng chứng từ F05 qua `F05GateProvider`. F05 chạy snapshot ứng viên qua cùng luồng F01 với cùng egress và PII, nhưng không ghi vào metrics traffic của F04.
- **Migration.** Đổi schema bằng file mới trong `migrations/`. Không sửa file đã áp dụng vì backend kiểm tra checksum lúc khởi động.

Kế hoạch ban đầu có cây `src/modules/<feature>/` với SQLAlchemy và Alembic. Team đã triển khai bằng `src/services/` + `src/models/`, psycopg và SQL migration. Nếu sau này tách module, cập nhật plan, tasks và đường dẫn test trong cùng thay đổi.

### Luồng Gateway, Playground và Trace

1. Ứng dụng tích hợp gửi Gateway key. Dashboard gửi access token người dùng và chọn app ở Playground. Backend xác thực credential, kiểm tra quyền app, giới hạn tần suất theo app và dựng `CallerContext` từ dữ liệu server.
2. Gateway và Playground chuyển request đã validate vào luồng F01. F01 chụp policy active một lần, chạy classifier nếu cần và điều phối các lượt gọi qua LiteLLM. Mỗi lượt gửi ra ngoài, kể cả classifier và fallback, kiểm tra `F01_EXTERNAL_EGRESS_APP_IDS`, che PII và tuân ngân sách/deadline. Fallback chỉ chạy với loại lỗi trong `fallback_on` của policy (`timeout`, `rate_limited`, `server_error`, `connection`); lỗi 400/401/403 và lỗi nội dung kết thúc request.
3. Trước classifier, Gateway có thể đọc cache theo app, lần kích hoạt, fingerprint và input khi policy cho phép. Hit tạo request ID mới, usage null, chi phí 0 và liên kết trace nguồn. Miss hoặc bypass tiếp tục routing. Chỉ phản hồi chính đủ điều kiện mới ghi cache mã hóa. [Spec cache](specs/007-gateway-response-cache/spec.md)
4. F04 ghi trace, lượt sinh và lượt classifier (usage, chi phí khi đo được) trước khi trả kết quả. Cấu hình Langfuse tùy chọn xuất metadata qua OTLP. Playground dùng request ID để mở Trace theo quyền app.
5. F05 chạy regression trên dữ liệu held-out và snapshot ứng viên. F03 chỉ đổi policy active khi bằng chứng đạt, còn hiệu lực, đúng snapshot và có xác nhận Admin. Request đang chạy tiếp tục dùng snapshot đã chụp. Evaluation tính biên Pareto chi phí × p95 × chất lượng từ báo cáo benchmark theo quyền đọc. [Spec Pareto](specs/008-routing-pareto/spec.md)

PostgreSQL lưu user, app, key hash, catalog, giá, policy version, request, attempts, cảnh báo và dữ liệu eval. Job cảnh báo và retention chạy qua `scripts/run_f04_jobs.py`, cần lịch chạy định kỳ khi triển khai. Eval live hiện chạy trong tiến trình API. Rate limit Gateway dùng bộ đếm chung trong Redis khi có `REDIS_URL`; Redis lỗi thì tạm đếm trong bộ nhớ từng tiến trình. Lúc khởi động và khi đọc trạng thái policy, backend so fingerprint runtime (cấu hình F01, prompt classifier, quy tắc an toàn) với bằng chứng hồi quy của policy active và chỉ cảnh báo khi lệch (`F03_RUNTIME_DRIFT_MODE`).

## Frontend

Frontend dùng **Next.js App Router, React, TypeScript và Tailwind CSS**. Hiện chưa dùng TanStack Query hay Zustand.

| Phần | Quy ước |
|---|---|
| App Router | `client/src/app/(dashboard)/` chứa Overview, Request Traces, Playground, Applications, Models, Policies và Evaluations với layout và sidebar dùng chung. `login/` cho đăng nhập, `/` là màn chat prototype. |
| API client | `client/src/lib/` (`f02Api.ts`, `f03Api.ts`, `observability.ts`, `evaluations.ts`) gọi FastAPI kèm token và chuyển lỗi theo contract. |
| State | Dữ liệu API và state form dùng React state trong từng trang. Bộ lọc cần chia sẻ giữa Overview và Request Traces đi qua URL. Token phiên nằm trong `sessionStorage`. |
| Thành phần chung | `client/src/components/` chứa AppShell, RoutingDecisionPanel và thành phần UI dùng chung theo mẫu đã duyệt. |

Tham chiếu dashboard LiteLLM được cố định theo commit trong [hướng dẫn frontend](client/AGENTS.md). Menu, quyền và nội dung theo [wireframe G1](docs/g1/Wireframe_UI_Flow.md). Dùng quy trình duyệt preview trong hướng dẫn frontend trước khi chốt mẫu và tái sử dụng trên các màn khác.

## Cách triển khai và kiểm chứng

1. **Chốt biên tích hợp.** Bên cung cấp và bên sử dụng cùng review schema trong [contract](docs/Contracts.md) trước khi đổi API, mã lỗi hoặc định danh.
2. **Làm trên fixture rồi nối thật.** Mỗi phần có store và provider giả lập để làm song song, sau đó nối PostgreSQL và provider thật qua `src/main.py`.
3. **Nối và kiểm tra xuyên suốt.** Kiểm tra thành công, fallback, truy cập ngoài quyền và hết deadline. So mã request, model ban đầu, model thực tế và thứ tự attempts giữa kết quả và trace.
4. **Kiểm thử theo tầng.** Unit test cho luật routing và ngân sách, integration test cho API và quyền app, test PostgreSQL trong `tests/postgres/`. Chạy `scripts/check_local.py` trước khi push. Quy tắc bàn giao và kiểm thử nằm trong [AGENTS.md](AGENTS.md).
