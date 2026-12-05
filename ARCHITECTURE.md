# Kiến trúc P-135

P-135 là AI Agent Gateway định tuyến request qua nhiều nhà cung cấp. Hệ thống gồm dashboard Next.js, một backend FastAPI chứa các phần F01–F05, PostgreSQL, Redis và adapter gọi model qua LiteLLM.

[PRD G1](docs/g1/PRD.md) xác định phạm vi sản phẩm. [System Contracts](docs/Contracts.md) quy định API và dữ liệu giữa các nhóm. [Thiết kế database](docs/Database_Design.md) mô tả schema, còn `migrations/` chứa SQL đang chạy. [Bảng feature](specs/001-aip-01-gateway/feature-map.md) chỉ ra bên cung cấp và bên sử dụng từng giao diện. [Sơ đồ kiến trúc hệ thống](docs/architecture_diagram.md) vẽ luồng triển khai chi tiết.

## Hiện trạng

Cập nhật theo `develop` và phạm vi pilot của Spec 010 ngày 04/12/2026.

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
| Policy Advisor và A/B | Admin xem đề xuất theo app, duyệt tạo draft và quản lý thử nghiệm. Kết quả live đủ mẫu có thể làm bằng chứng cho phân tích kỳ sau. |
| Cảnh báo ngoài | Worker gửi metadata của cảnh báo chi phí qua email/Slack đã bật cho app. |

```mermaid
flowchart LR
    Dashboard["Dashboard Next.js"] -->|"Management API /api/v1"| Management
    Caller["Ứng dụng tích hợp"] -->|"Gateway API /v1"| Gateway
    subgraph Backend["FastAPI · Modular Monolith"]
        Management["Management API"]
        Gateway["Gateway API"]
        Access["F02 · App, auth và quyền egress"]
        Routing["F01 · Guardrail, classifier, router, PII và cache"]
        Policy["F03 · Catalog, policy theo app và Global Policy"]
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
| F05 Policy Advisor | `src/api/policy_optimization.py` | `policy_optimization.py`, `policy_chat.py`, `postgres_policy_optimization.py` |
| F01/F05 A/B routing | `src/api/routing_experiments.py` | `routing_experiments.py`, `postgres_routing_experiments.py`, `active_gateway.py` |
| F04 Cảnh báo ngoài | `src/api/observability.py` | `postgres_observability.py`, `alert_delivery.py` |

### Cấu trúc và chiều phụ thuộc

```text
src/
├── main.py              # Khởi tạo FastAPI, chọn store và gateway, ghép router
├── config.py, db.py     # Settings; kết nối psycopg và chạy migration
├── manage_*.py          # CLI tạo tài khoản, seed catalog demo, chạy regression
├── api/                 # Router HTTP theo F01–F05, deps và error contract
├── services/            # Nghiệp vụ F01–F05, store PostgreSQL và in-memory
└── models/              # Pydantic và kiểu dữ liệu theo tính năng
migrations/              # SQL đánh số, chạy theo thứ tự và ghi checksum
```

- **HTTP ở biên.** Router xác thực, đọc schema Pydantic, gọi service và chuyển lỗi sang error contract chung.
- **Store theo giao diện.** Mỗi phần định nghĩa store trong bộ nhớ cho test và bản `postgres_*.py` cho môi trường thật, chọn tại `src/main.py`.
- **Gọi qua giao diện công bố.** F01 đọc snapshot active từ F03 và ghi trace cho F04. F03 đọc bằng chứng từ F05 qua `F05GateProvider`. F05 chạy snapshot ứng viên qua cùng luồng F01 với cùng egress và PII, nhưng không ghi vào metrics traffic của F04.
- **Migration.** Đổi schema bằng file mới trong `migrations/`. Không sửa file đã áp dụng vì backend kiểm tra checksum lúc khởi động.

Kế hoạch ban đầu có cây `src/modules/<feature>/` với SQLAlchemy và Alembic. Team đã triển khai bằng `src/services/` + `src/models/`, psycopg và SQL migration. Nếu sau này tách module, cập nhật plan, tasks và đường dẫn test trong cùng thay đổi.

### Luồng Gateway, Playground và Trace

1. Ứng dụng tích hợp gửi Gateway key. Dashboard gửi access token người dùng và chọn app ở Playground. Backend xác thực credential, kiểm tra quyền app, giới hạn tần suất theo app và dựng `CallerContext` từ dữ liệu server.
2. F01 chụp policy active của app hoặc Global Policy nếu app chưa có policy riêng. Thiếu cả hai thì trả `503 NO_ROUTE`. App có quyền gửi ra ngoài nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`. F01 che PII trước lượt classifier hoặc lượt sinh gửi ra ngoài. Fallback chỉ chạy với loại lỗi được policy cho phép và trong ngân sách, thời gian còn lại.
3. Guardrail kiểm tra prompt injection trước cache và classifier. Khi khớp mẫu, `block` trả `400 SAFETY_BLOCKED` và ghi trace chi phí 0. `flag` bỏ qua cache, tiếp tục định tuyến và gắn `safety_flags`. Với request đủ điều kiện, Gateway đọc cache theo app, lần kích hoạt, fingerprint và input. Hit tạo request ID mới, usage null, chi phí 0 và liên kết trace nguồn. Miss hoặc bypass tiếp tục routing. Chỉ phản hồi chính đủ điều kiện mới ghi cache mã hóa. [Spec cache](specs/007-gateway-response-cache/spec.md)
4. F04 ghi trace, lượt sinh và lượt classifier (usage, chi phí khi đo được) trước khi trả kết quả. Cấu hình Langfuse tùy chọn xuất metadata qua OTLP. Playground dùng request ID để mở Trace theo quyền app.
5. F05 chạy regression trên dữ liệu held-out và snapshot ứng viên. F03 chỉ đổi policy active của app hoặc toàn hệ thống khi bằng chứng đạt, còn hiệu lực, đúng snapshot và fingerprint runtime, có xác nhận Admin. Request đang chạy tiếp tục dùng snapshot đã chụp. Evaluation tính biên Pareto chi phí × p95 × chất lượng từ báo cáo benchmark theo quyền đọc. [Spec Pareto](specs/008-routing-pareto/spec.md)

PostgreSQL lưu user, app, key hash, catalog, giá, policy version, request, attempts, cảnh báo và dữ liệu eval. Job cảnh báo và retention chạy qua `scripts/run_f04_jobs.py`, cần lịch chạy định kỳ khi triển khai. Eval live hiện chạy trong tiến trình API. Rate limit Gateway dùng bộ đếm chung trong Redis khi có `REDIS_URL`; Redis lỗi thì tạm đếm trong bộ nhớ từng tiến trình. Lúc khởi động và khi đọc trạng thái policy, backend so fingerprint runtime (cấu hình F01, prompt classifier, quy tắc an toàn) với bằng chứng hồi quy của policy active và chỉ cảnh báo khi lệch (`F03_RUNTIME_DRIFT_MODE`).

### Luồng Policy Advisor, A/B và cảnh báo ngoài

1. Platform Admin chọn app trong **Policies**. Advisor dùng policy đang áp dụng, preference và metadata lịch sử F04 để lập đề xuất. Chat kiểm quyền egress và che PII trước khi gọi LLM. Tool chỉ đọc metadata theo phạm vi app. Job `python -m src.manage_policy_optimization analyze` dùng cùng bộ phân tích cho mỗi kỳ UTC và không gọi LLM.
2. Admin mở đề xuất, đối chiếu bằng chứng rồi duyệt tạo draft hoặc bỏ qua. Draft muốn trở thành active phải qua xác nhận của Admin và hồi quy F03/F05.
3. Khi Admin duyệt A/B với bằng chứng held-out đúng phiên bản và fingerprint, Gateway gán nhánh ổn định theo đơn vị thử nghiệm. Live chỉ áp dụng cho app được bật. Request thử nghiệm bỏ qua cache. Gateway đặt trước ngân sách cho nhánh B và ghi nhánh gán, nhánh phục vụ vào trace. Đối soát ledger chạy sau khi trace F04 đã commit.
4. F04 ghi cảnh báo vượt ngân sách và tạo outbox trong cùng giao dịch. Worker gửi metadata tới kênh đã bật, theo dõi trạng thái và lịch thử lại. Các đích gửi và credential nằm ở server.

[Spec 010](specs/010-app-policy-optimization/spec.md) · [Hướng dẫn vận hành](specs/010-app-policy-optimization/quickstart.md)

## Frontend

Frontend dùng **Next.js App Router, React, TypeScript và Tailwind CSS**. Hiện chưa dùng TanStack Query hay Zustand.

| Phần | Quy ước |
|---|---|
| App Router | `client/src/app/(dashboard)/` chứa Overview, Request Traces, Playground, Applications, Models, Policies và Evaluations với layout và sidebar dùng chung. Đường dẫn `/` chuyển hướng đến `/login`. |
| API client | `client/src/lib/` (`f02Api.ts`, `f03Api.ts`, `observability.ts`, `evaluations.ts`) gọi FastAPI kèm token và chuyển lỗi theo contract. |
| State | Dữ liệu API và state form dùng React state trong từng trang. Bộ lọc cần chia sẻ giữa Overview và Request Traces đi qua URL. Token phiên nằm trong `sessionStorage`. |
| Thành phần chung | `client/src/components/` chứa AppShell, RoutingDecisionPanel và thành phần UI dùng chung theo mẫu đã duyệt. |

Tham chiếu dashboard LiteLLM được cố định theo commit trong [hướng dẫn frontend](client/AGENTS.md). Menu, quyền và nội dung theo [wireframe G1](docs/g1/Wireframe_UI_Flow.md). Dùng quy trình duyệt preview trong hướng dẫn frontend trước khi chốt mẫu và tái sử dụng trên các màn khác.

## Cách triển khai và kiểm chứng

1. **Chốt biên tích hợp.** Bên cung cấp và bên sử dụng cùng review schema trong [contract](docs/Contracts.md) trước khi đổi API, mã lỗi hoặc định danh.
2. **Làm trên fixture rồi nối thật.** Mỗi phần có store và provider giả lập để làm song song, sau đó nối PostgreSQL và provider thật qua `src/main.py`.
3. **Nối và kiểm tra xuyên suốt.** Kiểm tra thành công, fallback, truy cập ngoài quyền và hết deadline. So mã request, model ban đầu, model thực tế và thứ tự attempts giữa kết quả và trace.
4. **Kiểm thử theo tầng.** Unit test cho luật routing và ngân sách, integration test cho API và quyền app, test PostgreSQL trong `tests/postgres/`. Chạy `scripts/check_local.py` trước khi push. Quy tắc bàn giao và kiểm thử nằm trong [AGENTS.md](AGENTS.md).
