# Kiến trúc P-135

P-135 là AI Agent Gateway định tuyến request qua nhiều nhà cung cấp. Kiến trúc mục tiêu của G1 gồm dashboard Next.js, một backend FastAPI chứa các module F01–F05, PostgreSQL và các adapter gọi model qua LiteLLM.

[PRD G1](docs/g1/PRD.md) xác định phạm vi sản phẩm. [System Contracts](docs/Contracts.md) quy định API và dữ liệu giữa các nhóm. [Thiết kế database](docs/Database_Design.md) mô tả schema và migration dự kiến. [Bảng feature](specs/001-aip-01-gateway/feature-map.md) chỉ ra bên cung cấp và bên sử dụng từng giao diện.

## Hiện trạng và đích G1

| Mốc | Giao diện và phạm vi |
|---|---|
| Prototype đang có | Next.js gọi API chat FastAPI qua `/api/v1/chat` và `/api/v1/chat/resume`. LangGraph xử lý hội thoại và các hành động cần duyệt. Xem [spec kỹ thuật hiện tại](docs/team-spec.md). |
| F01 giả lập theo plan | `route_prompt` dùng đồng hồ, policy và provider giả lập. Timeout của attempt là tín hiệu fallback cho mốc này. Xem [plan F01](specs/002-f01-prompt-routing/plan.md) và [hợp đồng Python](specs/002-f01-prompt-routing/contracts/f01-routing.md). |
| Đích tích hợp G1 | Gateway ở `/v1`, Management API ở `/api/v1`. Gateway và Playground dùng chung `route_prompt`. Mốc đầu dùng JSON non-streaming và lưu trace theo app. |

```mermaid
flowchart LR
    Dashboard["Dashboard Next.js"] -->|"Management API /api/v1"| Management
    Caller["Ứng dụng tích hợp"] -->|"Gateway API /v1"| Gateway
    subgraph Backend["FastAPI · Modular Monolith"]
        Management["Management API"]
        Gateway["Gateway API"]
        Access["F02 · App, auth và quyền"]
        Routing["F01 · route_prompt"]
        Policy["F03 · Policy snapshot"]
        Trace["F04 · Trace và metrics"]
        Evaluation["F05 · Benchmark và regression"]
        Management -->|"Xác thực và quyền app"| Access
        Gateway -->|"Xác thực Gateway key"| Access
        Management -->|"Playground · ngữ cảnh app"| Routing
        Gateway -->|"Ngữ cảnh app"| Routing
        Routing -->|"Đọc policy"| Policy
        Routing -->|"Kết quả và attempts đã lọc"| Trace
        Management -->|"Đọc theo quyền app"| Trace
        Management -->|"Chạy và đọc báo cáo theo quyền"| Evaluation
        Evaluation -->|"Bằng chứng regression"| Policy
    end
    Routing -->|"LiteLLM SDK"| Provider["LLM providers"]
    Access --> DB[(PostgreSQL)]
    Policy --> DB
    Trace --> DB
    Evaluation --> DB
```

## Backend

Backend là **modular monolith**. Các module cùng chạy trong một FastAPI và dùng chung PostgreSQL. Mỗi module sở hữu nghiệp vụ và dữ liệu của phần mình. Cách chia này cho phép team kiểm thử từng module độc lập và phối hợp qua các giao diện Python trong cùng ứng dụng.

| Module mục tiêu | Trách nhiệm |
|---|---|
| `gateway` · F01 | Gateway API, phân loại, chọn model, quản lý ngân sách, timeout, retry và fallback. Công bố `route_prompt`. |
| `applications` · F02 | Xác thực người dùng và Gateway key, quyền theo app, quản lý app/key và endpoint Playground. Cấp `CallerContext` đã xác thực. |
| `routing_policy` · F03 | Danh mục provider và model, giá, lưu phiên bản policy, cung cấp snapshot và vận hành kích hoạt hoặc khôi phục. |
| `observability` · F04 | Lưu request và từng lượt gọi model, đọc trace theo quyền, tổng hợp metrics và cảnh báo. |
| `evaluation` · F05 | Chạy benchmark và regression, lưu báo cáo và cấp bằng chứng hồi quy cho đúng snapshot ứng viên. |

### Cấu trúc và chiều phụ thuộc

```text
src/
├── main.py                       # Khởi tạo FastAPI, ghép module và adapter
├── api/                          # Chat prototype và phần HTTP dùng chung
├── agents/                       # LangGraph của prototype
├── modules/
│   ├── gateway/
│   │   ├── domain.py             # Kiểu và quy tắc routing, ngân sách, fallback
│   │   ├── application.py        # Điều phối ca sử dụng route_prompt
│   │   ├── ports.py              # Biên provider, policy reader, clock và trace writer
│   │   ├── router.py             # Endpoint và chuyển lỗi thành HTTP
│   │   ├── schemas.py            # Pydantic request/response và OpenAPI
│   │   └── adapters/            # LiteLLM và adapter tích hợp các module
│   ├── applications/
│   ├── routing_policy/
│   ├── observability/
│   └── evaluation/
└── db/                           # Engine và session SQLAlchemy dùng chung

alembic/                          # Một chuỗi migration cho PostgreSQL
```

- **HTTP và adapter hướng vào application và domain.** Route FastAPI xác thực, đọc schema Pydantic, gọi use case và chuyển kết quả sang HTTP. Domain chứa quy tắc nghiệp vụ thuần Python. Application điều phối use case qua các giao diện do module khai báo.
- **Framework nằm ở biên.** Ghép adapter LiteLLM, PostgreSQL hoặc fixture tại điểm khởi tạo. Domain và application dùng kiểu dữ liệu Python ở biên nội bộ. Pydantic schema HTTP, SQLAlchemy model và response SDK được chuyển kiểu tại adapter tương ứng.
- **Module gọi giao diện công bố của module khác.** F01 đọc snapshot từ F03 và gửi metadata cho F04. F03 đọc bằng chứng từ F05. F05 đánh giá snapshot ứng viên qua điểm chạy của F01 trong môi trường eval. Ghép các giao diện ở điểm khởi tạo để tránh vòng import hoặc truy cập trực tiếp repository của module khác.
- **Tách lớp theo nhu cầu.** Ưu tiên tách nghiệp vụ và adapter ở F01 và luồng kích hoạt policy của F03. Endpoint đọc đơn giản có thể bắt đầu với router, schema và service.

Cây thư mục trên là đích G1. Plan/tasks F01 giả lập hiện dùng layout `src/services/` và `src/models/`. Khi giao task triển khai dưới `src/modules/`, cập nhật plan, tasks và đường dẫn test trong cùng thay đổi để các nhánh dùng chung điểm vào.

### Luồng Gateway, Playground và Trace

1. Ứng dụng tích hợp gửi Gateway key. Dashboard gửi access token người dùng và chọn app ở Playground. Backend xác thực credential, kiểm tra quyền app và dựng `CallerContext` từ dữ liệu server.
2. Gateway và Playground chuyển request đã validate vào `route_prompt`. F01 chụp policy một lần, phân loại nếu cần và điều phối các lượt gọi qua LiteLLM. Mỗi dispatch kiểm tra quyền egress, che PII và tuân ngân sách/deadline. LiteLLM thực thi lượt đã chọn, còn F01 quyết định retry hoặc fallback theo policy.
3. F04 ghi kết quả đã lọc và attempts theo cùng `request_id` trước khi trả kết quả cuối cho request đã vào router và còn kết nối. Playground dùng mã đó để mở Trace. Backend kiểm tra quyền app khi đọc danh sách hoặc chi tiết trace.
4. F05 chạy regression trên dữ liệu held-out và snapshot ứng viên. F03 chỉ thay policy active khi bằng chứng đạt, còn hiệu lực, đúng snapshot và có xác nhận Admin. Request đang chạy tiếp tục dùng snapshot đã chụp.

PostgreSQL lưu app, key metadata, policy version, request, attempts và dữ liệu vận hành. Dùng SQLAlchemy để truy cập dữ liệu và Alembic để quản lý migration. Thiết kế triển khai worker cho benchmark dài thuộc plan F05. Kho vector, Redis và hạ tầng bổ sung được cân nhắc khi spec cần.

## Frontend

Frontend G1 dùng **Next.js App Router, TypeScript, Tailwind CSS, TanStack Query và Zustand**. Stack này phân công rõ vị trí của trang, trạng thái giao diện và dữ liệu từ backend.

| Phần | Quy ước |
|---|---|
| App Router | `client/src/app/` chứa route, layout và page. Layout dashboard dùng chung. Client Components xử lý form, bộ lọc, thao tác và các view dùng TanStack Query hoặc Zustand. |
| API client | `client/src/lib/` là điểm gọi FastAPI và chuyển lỗi theo contract. Sinh type từ bản OpenAPI G1 đã chốt. Dùng fixture chung trong lúc chờ API. |
| TanStack Query | Quản lý dữ liệu API như app, model, trace, metrics và trạng thái eval. Query key chứa phạm vi app và bộ lọc tương ứng. Làm mới dữ liệu liên quan sau mutation. Retry tự động cho mutation chỉ dùng khi contract công bố idempotency. |
| Zustand, URL và React state | Zustand giữ state UI thực sự dùng chung, ví dụ trạng thái sidebar. Đưa bộ lọc cần chia sẻ vào URL. Prompt đang nhập và state form cục bộ dùng React state. |
| Tailwind và thành phần chung | Dùng chung layout, màu, spacing, KPI card, bộ lọc, bảng, badge và trạng thái loading/empty/error từ mẫu đã duyệt. |

Tham chiếu dashboard LiteLLM được cố định theo commit trong [hướng dẫn frontend](client/AGENTS.md). Dựng **Overview** bằng fixture để chốt sidebar, header, KPI và biểu đồ. Dùng bố cục trang Logs của LiteLLM cho **Request Traces** trên cùng layout P-135. Menu, quyền và nội dung theo [wireframe G1](docs/g1/Wireframe_UI_Flow.md). Dùng quy trình duyệt preview trong hướng dẫn frontend trước khi chốt mẫu và tái sử dụng trên các màn khác.

## Cách triển khai và kiểm chứng

1. **Chốt biên tích hợp.** BE và các bên sử dụng cùng review schema OpenAPI và fixture Gateway–Playground–Trace. AI đối chiếu các kiểu Python và thứ tự attempts trong [contract](docs/Contracts.md).
2. **Làm song song trên cùng fixture.** BE làm auth, quyền app, HTTP và nơi lưu trace. AI làm `route_prompt` với provider và clock giả lập. FE dựng Overview để duyệt mẫu, rồi triển khai Playground và Request Traces với schema đã chốt.
3. **Nối và kiểm tra xuyên suốt.** Kiểm tra thành công, fallback thành công, truy cập ngoài quyền và hết deadline. So mã request, model ban đầu, model thực tế và thứ tự attempts giữa kết quả và trace. Khi khác lượt gọi, đối chiếu mỗi response với trace riêng của nó.
4. **Kiểm thử theo tầng.** Unit test cho luật routing và ngân sách. Integration test cho API, quyền app và ghi/đọc trace. Chạy lint/build frontend và kiểm tra hành vi Playground–Trace trên trình duyệt. Quy tắc bàn giao và kiểm thử nằm trong [AGENTS.md](AGENTS.md).
