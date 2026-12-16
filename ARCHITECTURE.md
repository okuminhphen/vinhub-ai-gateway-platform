# Kiến trúc VinHub (P-135)

VinHub (dự án P-135) là AI Agent Gateway định tuyến request qua nhiều nhà cung cấp LLM theo chi phí và chất lượng. Hệ thống gồm **Dashboard Next.js**, **Backend FastAPI** (F01–F05), **dịch vụ Router IRT v3 tự host** (`router/`), **PostgreSQL**, **Redis** và adapter gọi trực tiếp API các hãng qua LiteLLM.

> **Sơ đồ triển khai chi tiết hiện hành:** [Sơ đồ kiến trúc hệ thống](docs/architecture_diagram.md) · [ADR 001 — Router IRT v3 thay Jev](docs/adr/001-irt-router-thay-jev.md) · [PRD G1 v0.3](docs/g1/PRD.md) · [Hợp đồng API](docs/Contracts.md) · [Thiết kế dữ liệu](docs/Database_Design.md)

## Hiện trạng hệ thống

Cập nhật theo `main` (14/12/2026 — kiến trúc Router IRT v3).

| Phần | Trạng thái |
|---|---|
| Gateway `/v1` | `GET /v1/models` và `POST /v1/chat/completions` tương thích OpenAI (văn bản non-streaming ở G1), xác thực bằng Gateway key. Gateway và Playground dùng chung luồng F01. |
| Router IRT v3 (`router/`) | Dịch vụ chọn model tự huấn luyện và tự host (embedding `multilingual-e5-small` + LightGBM + IRT 2PL + isotonic). Chọn model tối ưu `P − λ × giá` theo chế độ policy kèm `fallback_chain`; timeout 2 s, lỗi thì ghi `logger.warning` và rơi về `ROUTER_DEFAULT_MODEL` / xếp hạng giá–độ trễ. |
| Management API `/api/v1` | Auth, app, key, Playground (F02), catalog 12 model / 6 hãng và policy phiên bản (F03), metrics, trace, cảnh báo (F04), Trace Simulation & Policy/Guardrail Advisor (F05). |
| Health checks | `GET /health` trả trạng thái Gateway, `env`, `router_configured`, `commit_sha` (khi gắn biến môi trường); `GET /health/router` kiểm tra kết nối trực tiếp tới dịch vụ Router IRT. |
| Lưu trữ & Cache | PostgreSQL lưu cấu hình, policy, trace metadata (không lưu nội dung prompt/response), key hash và bảng giá theo thời điểm. Redis dùng cho rate limit theo app và Response Cache mã hóa theo TTL. |
| Bảo mật & PII | Che PII và khóa bí mật trong mọi message trước khi gửi Router IRT và trước mọi lượt gọi provider (kể cả khi app chưa gắn Guardrail Policy). Chặn/gắn cờ prompt injection (`safety-5`). Kiểm quyền `allow_external_egress` theo app. Trang minh bạch dữ liệu tại `/privacy`. |
| Dashboard (`client/`) | Next.js App Router, React, TypeScript, Tailwind CSS và TanStack Query; hỗ trợ Light/Dark, VI/EN, `Overview`, `Request Traces`, `Trace Simulation`, `Applications & Keys`, `Playground`, `Models & Providers`, `Routing Policy`, `Guardrail Policy`, `/privacy`. |

```mermaid
flowchart LR
    Dashboard["Dashboard Next.js · /privacy"] -->|"Management API /api/v1"| Management
    Caller["Ứng dụng tích hợp"] -->|"Gateway API /v1"| Gateway
    subgraph Backend["FastAPI · Modular Monolith"]
        Management["Management API"]
        Gateway["Gateway API"]
        Access["F02 · App, auth & quyền egress"]
        Routing["F01 · Guardrail, che PII, lọc ứng viên, fallback & cache"]
        Policy["F03 · Catalog 12 model, Routing & Guardrail Policy"]
        Trace["F04 · Trace metadata, metrics & cảnh báo"]
        Eval["F05 · Evaluation, Trace Simulation & Advisor"]
        Management --> Access
        Gateway --> Access
        Management --> Routing
        Gateway --> Routing
        Routing --> Policy
        Routing --> Trace
        Management --> Trace
        Management --> Eval
    end
    Routing -->|"Hội thoại đã che PII · POST /route"| IRT["Router IRT v3 (tự host · router/)"]
    Routing -->|"LiteLLM · hội thoại đã che PII"| Provider["OpenAI · Anthropic · Gemini · DeepSeek · Alibaba · Groq"]
    Gateway --> Redis[(Redis)]
    Routing --> Redis
    Access --> DB[(PostgreSQL)]
    Policy --> DB
    Trace --> DB
    Eval --> DB
```

## Cấu trúc mã nguồn

Chi tiết từng module và luồng một request: [Bản đồ code backend](docs/architecture/code-map.md).

```text
src/
├── main.py                      # Khởi tạo FastAPI, lifespan, /health, /health/router; lắp adapter cho từng module
├── core/                        # config, db (psycopg + migration SQL), errors, security
├── models/                      # Hợp đồng dữ liệu dùng chung giữa các module
├── gateway/                     # F01: /v1, định tuyến, smart_routing/irt_router.py, fallback, cache
├── applications/                # F02: đăng nhập, app, key, playground
├── policy/                      # F03: catalog, routing policy, kích hoạt
├── guardrail/                   # F01/F03: guardrail, injection, PII
├── observability/               # F04: trace, chi phí, cảnh báo
└── evaluation/                  # F05: benchmark, gate, Advisor, A/B
                                 # mỗi module: api.py, service, adapters/ (PostgreSQL, LiteLLM, Langfuse)
router/                          # Dịch vụ Router IRT v3 tự host (src, configs, artifacts, tests)
client/                          # Dashboard Next.js (App Router, TanStack Query, Tailwind)
migrations/                      # SQL migration đánh số tuần tự
```

## Luồng xử lý chính của F01 (`model=auto`)

1. Xác thực Gateway key (hoặc phiên Dashboard ở Playground), kiểm tra rate limit theo app (Redis) và trạng thái app.
2. Áp Guardrail Policy (`safety-5` prompt injection `block`/`flag`), kiểm tra Response Cache mã hóa (bỏ qua nếu gắn cờ an toàn hoặc A/B).
3. Lọc ứng viên cứng: model bật, provider có key & circuit đóng, quyền `allow_external_egress`, ngân sách, context.
4. Che PII trong toàn bộ hội thoại rồi gọi `POST {ROUTER_URL}/route` (tối đa 2 s). Nếu router lỗi/timeout, ghi log cảnh báo kèm `request_id` và rơi về `ROUTER_DEFAULT_MODEL` + xếp hạng giá/độ trễ.
5. Gọi model được chọn với payload đã che PII; khi gặp lỗi thuộc `fallback_on` hoặc phản hồi rỗng thì chuyển tiếp theo `fallback_chain` trong giới hạn thời gian và chi phí.
6. Ghi trace metadata (mã request, xác suất P, lý do định tuyến, từng lượt gọi, số mục PII đã che, chi phí, độ trễ) vào PostgreSQL và trả kết quả về ứng dụng.
