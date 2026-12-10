# P-135 — Spec kỹ thuật chung cho team

Bản `0.3.0` mô tả code hiện có và các phương án kỹ thuật cho AIP-01. Dùng PRD G1 để xác định yêu cầu sản phẩm và spec tính năng để xác định phạm vi nghiệm thu của lần triển khai. [PRD G1](g1/PRD.md) · [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md)

## 1. Mục tiêu và phạm vi

P-135 xây dựng **AI Agent Gateway đa nhà cung cấp theo chi phí và chất lượng** cho ứng dụng nội bộ. Kỹ sư AI tích hợp ứng dụng và dùng gateway. Admin nền tảng quản lý model, policy, quan sát và eval. Repo hiện có Gateway OpenAI-compatible ở `/v1`, Management API ở `/api/v1` cho dashboard, lưu trữ PostgreSQL và dashboard Next.js cho F01–F05. Hợp đồng chi tiết của F01–F05 nằm ở [System Contracts](Contracts.md). Spec này ghi ranh giới các tầng, bản đồ API, cách kiểm tra và quy trình làm tính năng.

## 2. Ranh giới giữa các tầng

| Tầng | Thư mục | Trách nhiệm |
| --- | --- | --- |
| Frontend | `client/` | Next.js App Router, TypeScript, Tailwind CSS. Dashboard trong `app/(dashboard)/` gồm Overview, Request Traces, Playground, Applications, Models, Routing Policy và Guardrail Policy. Đường dẫn `/` chuyển hướng đến `/login`. Frontend gọi Management API kèm access token `Bearer`. |
| Backend | `src/main.py`, `src/api/`, `src/models/`, `src/services/`, `src/db.py`, `migrations/` | FastAPI xử lý HTTP, validation qua Pydantic, xác thực người dùng và Gateway key, kiểm tra quyền theo app. Nghiệp vụ F02–F05 nằm trong `src/services/` với store PostgreSQL (`postgres_*.py`). Backend chạy migration SQL lúc khởi động. CI dùng Python 3.11. |
| AI và định tuyến | `src/services/` (F01), `prompts/` | Router theo policy F03: router IRT v3 tự host (`router/`, gọi qua `ROUTER_URL`) chọn model khi snapshot có `smart_routing`, classifier LLM nhỏ cho policy cũ theo độ khó. Gateway áp dụng guardrail, che PII, kiểm tra egress, ngân sách, timeout và fallback khi gọi provider qua LiteLLM. |

Hướng gọi chính là **ứng dụng hoặc Playground → Gateway → guardrail → classifier và router F01 → LiteLLM → provider**, kết quả và từng lượt gọi được ghi vào trace F04. Dashboard gọi Management API. Frontend nhận URL backend qua `NEXT_PUBLIC_API_BASE_URL`. Key provider, `AUTH_SECRET` và thiết lập model thuộc cấu hình backend; key provider không bao giờ trả về client. Môi trường phát triển mặc định dùng frontend cổng `3000`, backend cổng `8000` và `CORS_ORIGINS` của backend cho phép origin frontend.

## 3. Hợp đồng API

Với Gateway G1 và các giao diện giữa FE, BE, AI và Evaluation, dùng [AIP-01 System Contracts](Contracts.md) để review schema và fixture chung. Schema PostgreSQL được mô tả trong [Thiết kế database](Database_Design.md) và triển khai trong `migrations/`. Swagger của backend chạy ở `http://localhost:8000/docs`.

| Nhóm | Router | Path chính | Contracts |
| --- | --- | --- | --- |
| F01 Gateway | `src/api/gateway.py` | `GET /v1/models`, `POST /v1/chat/completions` (Gateway key) | [§3.2](Contracts.md#32-f01--gateway--intelligent-auto-routing) |
| F02 Auth, App và Playground | `src/api/f02_routes.py` | `/api/v1/auth/*`, `/api/v1/applications/*`, `/api/v1/keys/{key_id}`, `/api/v1/applications/{app_id}/playground` | [§3.1](Contracts.md#31-f02--auth-application--api-key) |
| F03 Model và Policy | `src/api/admin_policy.py` | `/api/v1/admin/providers`, `/api/v1/admin/models`, `/api/v1/admin/routing-policies/*`, `/api/v1/models`, `/api/v1/routing-policy/active` | [§3.3](Contracts.md#33-f03--provider-model--routing-policy) |
| F04 Observability | `src/api/observability.py` | `/api/v1/metrics/*`, `/api/v1/requests/*`, `/api/v1/admin/alert-thresholds`, `/api/v1/alerts` | [§3.4](Contracts.md#34-f04--monitoring--trace) |
| F05 Evaluation | `src/api/evaluations.py` | `/api/v1/admin/evaluations/*` (datasets, runs, rubrics, criteria, reports) | [§3.5](Contracts.md#35-f05--evaluation) |

Mã lỗi dùng chung theo [Contracts §2.1](Contracts.md#21-error-contract-dùng-chung). `GET /health` trả JSON có `status: "ok"` và `env`.

## 4. Tiêu chí kiểm tra

Tiêu chí nghiệm thu F01–F05 nằm trong `specs/00x-*/spec.md` của từng tính năng. Kết quả nghiệm thu đã ghi nằm trong `validation.md` của F01, F03, F04 và F05. Test backend nằm trong `tests/test_api/`, `tests/test_services/`, `tests/test_f02/` và `tests/postgres/`. Contract F05 giữa client và backend kiểm tra bằng `npm --prefix client run test:evaluations`.

## 5. Chạy và kiểm tra

Cài đặt, biến môi trường và khởi động theo mục "Chạy cục bộ" của [README](../README.md). Tóm tắt trên Windows PowerShell:

```powershell
docker compose -f infrastructure.yml up -d --wait     # PostgreSQL + Redis
.\.venv\Scripts\python.exe scripts/run_dev.py         # backend :8000 + dashboard :3000
```

Trước khi push, chạy cùng bộ kiểm tra với CI. Xem các bước và tùy chọn trong [CONTRIBUTING.md](../CONTRIBUTING.md).

```powershell
.\.venv\Scripts\python.exe scripts/check_local.py           # secrets, lint, docs, tests, eval-gate, frontend
.\.venv\Scripts\python.exe scripts/check_local.py --infra   # thêm PostgreSQL test cho tests/postgres
```

Kiểm tra API và Gateway bằng provider giả lập trong `tests/conftest.py`. Các ca PostgreSQL bị bỏ qua khi thiếu `P135_TEST_POSTGRES_URL`. Khi đổi luồng Gateway, Playground hoặc dashboard, thử thêm trên trình duyệt và ghi kết quả vào `validation.md` của tính năng. Test provider thật phụ thuộc vào API key, hạn mức tài khoản và quyền egress. App có quyền nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`.

## 6. Cách team làm tính năng mới

1. Mở repo ở nhánh chứa spec và tạo chat agent tại gốc `P-135`. Codex và Cursor nạp `AGENTS.md`. Claude Code import file này từ `CLAUDE.md`.
2. Với AIP-01 G1, chọn đặc tả hiện có trong [bảng F01–F05 và hợp đồng tích hợp](../specs/001-aip-01-gateway/feature-map.md). Dùng `$speckit-specify` khi cần tạo đặc tả cho một tính năng mới. Team chốt các quyết định ảnh hưởng đến FE, BE hoặc AI trước khi code phần đó.
3. Dùng `$speckit-plan` và `$speckit-tasks`. Mỗi task chỉ rõ tầng, hợp đồng liên quan và cách kiểm tra. Người làm có thể yêu cầu agent triển khai đúng một task và ghi kết quả test vào PR.
4. Dùng `$speckit-implement` hoặc giao task cụ thể trong chat. Khi cần đổi API hay state AI, cập nhật spec tính năng, contract chung và test tương ứng trong cùng thay đổi.

Khi tiếp tục AIP-01 trên một checkout mới, chỉ rõ thư mục của F01, F02, F03, F04 hoặc F05 trong yêu cầu lập kế hoạch để agent chọn đúng spec. Spec Kit lưu tính năng đang chọn trong `.specify/feature.json` của từng checkout.

## 7. Công nghệ và dữ liệu

Team đã chọn LiteLLM để gọi provider, classifier LLM nhỏ cho F01, PostgreSQL cho dữ liệu Gateway và Langfuse (OTLP, chỉ metadata) cho telemetry F04. FastAPI và Next.js/Tailwind là nền của backend và dashboard. Redis trong `infrastructure.yml` làm bộ đếm rate limit dùng chung; cache phản hồi theo [spec 007](../specs/007-gateway-response-cache/spec.md) cũng sẽ dùng Redis. Embeddings, pgvector và OpenTelemetry GenAI vẫn là ứng viên. Docker trên Render, Railway hoặc VPS là các phương án triển khai được đề bài gợi ý.

- **Routing và chất lượng** — RouterBench và LMSYS Chatbot Arena là nguồn tham chiếu để chọn tác vụ, baseline và chỉ số phù hợp.
- **Truy hồi** — RAGBench và BEIR phù hợp để xem xét nếu phạm vi eval bao gồm tác vụ truy hồi.
- **An toàn và chẩn đoán** — Xem xét BIPIA, HarmBench, Garak và TRAIL theo mục tiêu kiểm thử. Trace nội bộ dùng cho eval phải được phép truy cập và xử lý theo chính sách dữ liệu của team.

Team chốt model khả dụng, thang đo chất lượng, ngưỡng hồi quy, ngân sách và quyền egress trong plan của từng tính năng. Hiện trạng chọn classifier và bằng chứng benchmark nằm ở [handoff eval định tuyến](../eval/handoff/README.md).
