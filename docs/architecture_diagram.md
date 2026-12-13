# Sơ đồ kiến trúc AIP-01 AI Agent Gateway

P-135 cho phép ứng dụng nội bộ gọi nhiều nhà cung cấp LLM qua một API. Dashboard Next.js hỗ trợ tích hợp, giám sát và quản trị chính sách. Backend FastAPI tổ chức nghiệp vụ theo các module F01–F05. PostgreSQL lưu dữ liệu vận hành và bằng chứng. Redis dùng cho rate limit và cache phản hồi. [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md) · [Các module và hợp đồng tích hợp](../specs/001-aip-01-gateway/feature-map.md)

## Thành phần hệ thống

```mermaid
flowchart TB
    accTitle: Thành phần của hệ thống P-135
    accDescr: Ứng dụng và người dùng truy cập P-135 qua hai giao diện. FastAPI chứa các module F01 đến F05 và dùng PostgreSQL cho dữ liệu vận hành. F01 kiểm tra prompt injection, gọi dịch vụ router IRT tự host để chọn model rồi dùng LiteLLM gọi model trả lời.

    App["Ứng dụng nội bộ"]
    User["AI Engineer và Platform Admin"]
    Provider["Nhà cung cấp LLM bên ngoài"]

    subgraph System["Hệ thống P-135"]
        Dashboard["Dashboard Next.js"]
        subgraph Backend["Backend FastAPI"]
            API["Gateway API /v1 và Management API /api/v1"]
            Access["F02 · Xác thực, app, egress, key và Playground"]
            Guard["F01 · Guardrail prompt injection"]
            Routing["F01 · Lọc ứng viên, định tuyến và fallback"]
            Policy["F03 · Model, policy theo app và Global Policy"]
            Observe["F04 · Trace, metrics và cảnh báo"]
            Eval["F05 · Benchmark, hồi quy và Pareto"]
            Limit["Rate limit theo app"]
            Cache["F01 · Cache phản hồi theo policy"]
            LiteLLM["LiteLLM · Adapter gọi model trả lời"]

            API -->|"Xác thực và kiểm tra quyền"| Access
            API -->|"Quản trị model và policy"| Policy
            API -->|"Đọc trace và metrics"| Observe
            API -->|"Chạy eval và đọc báo cáo"| Eval
            Access -->|"Request và ngữ cảnh app"| Limit
            Limit --> Guard
            Guard -->|"Đọc policy theo app hoặc Global Policy"| Policy
            Guard -->|"Block: trace lỗi, chi phí 0"| Observe
            Guard -->|"Cho qua"| Cache
            Guard -->|"Flag: bỏ qua cache"| Routing
            Cache -->|"Miss hoặc bypass"| Routing
            Cache -->|"Hit, liên kết trace gốc, chi phí 0"| Observe
            Routing -->|"Ghi quyết định router và từng lượt sinh"| Observe
            Routing -->|"Model đã chọn và payload đã xử lý"| LiteLLM
        end
        DB[("PostgreSQL")]
        Redis[("Redis")]
        Langfuse["Langfuse · OTLP tùy chọn"]
        IRT["Router IRT v3 · dịch vụ riêng, cổng 8090"]

        Dashboard -->|"HTTPS · access token"| API
        Access -->|"App, quyền egress và hash key"| DB
        Policy -->|"Model, giá, policy và lịch sử"| DB
        Observe -->|"Request và lượt gọi đã lọc"| DB
        Observe -.->|"Telemetry metadata"| Langfuse
        Eval -->|"Dataset, báo cáo và evidence đã lọc"| DB
        Eval -->|"Điểm quality đã công bố"| Observe
        Limit -->|"Bộ đếm"| Redis
        Cache -->|"Mục mã hóa và TTL"| Redis
        Routing -->|"POST /route: hội thoại đã che PII và danh sách model hợp lệ"| IRT
        IRT -->|"Model chọn, chuỗi dự phòng, P đúng từng model"| Routing
    end

    User -->|"HTTPS"| Dashboard
    App -->|"HTTPS · Gateway API key"| API
    LiteLLM -->|"HTTPS"| Provider
```

| Thành phần | Trách nhiệm |
| --- | --- |
| **Dashboard Next.js** | Cung cấp Playground, quản lý app và key, xem trace và số liệu. Admin có màn quản trị model, policy và eval. |
| **F01 · Routing** | Kiểm tra prompt injection. Lọc model hợp lệ theo policy, gửi danh sách đó cho router IRT và chạy theo chuỗi router trả về. Quản lý ngân sách, timeout và fallback. LiteLLM thực thi lượt gọi model do F01 chọn. |
| **Router IRT v3** | Dịch vụ HTTP riêng trong thư mục `router/`, chạy trong hạ tầng của nhóm. Đoán xác suất từng model trả lời đúng (embedding e5-small và LightGBM chạy tại chỗ, không gọi ra ngoài) rồi chọn theo `P − λ × giá`. |
| **F02 · App, key và Playground** | Xác thực Gateway key hoặc access token theo điểm vào. Dựng ngữ cảnh từ danh tính và quyền đã xác minh. Lưu cờ egress theo app và ghi audit khi Platform Admin thay đổi. |
| **F03 · Model và policy** | Quản lý danh mục, giá và snapshot của policy theo app hoặc toàn hệ thống. Kích hoạt và khôi phục theo từng phạm vi, có lịch sử thay đổi. |
| **F04 · Observability** | Ghi từng lượt sinh, lượt classifier và trạng thái cache. Tổng hợp metrics và cảnh báo theo quyền. Xuất metadata tới Langfuse khi cấu hình OTLP. |
| **F05 · Evaluation** | Dùng cùng bộ test và cách chấm cho Fixed Model và Intelligent Routing. Lưu báo cáo, và tính biên Pareto chi phí × p95 × chất lượng từ báo cáo benchmark. |
| **Redis** | Rate limit theo app và cache phản hồi đã mã hóa, phân vùng theo app và lần kích hoạt policy. |
| **PostgreSQL** | Lưu ứng dụng, quyền, metadata key, catalog, phiên bản policy và trace. |

Gateway key xác định ứng dụng. Access token xác định người dùng, còn backend kiểm tra vai trò và quyền trên tài nguyên trước khi xử lý hoặc trả dữ liệu. Key nhà cung cấp được giữ phía server. [Hợp đồng xác thực và phân quyền](Contracts.md#2-xác-thực-và-phân-quyền) · [Thiết kế dữ liệu](Database_Design.md)

## Luồng request và trace

```mermaid
sequenceDiagram
    accTitle: Luồng request qua Gateway hoặc Playground
    accDescr: FastAPI xác thực và giới hạn tần suất. F01 chọn policy app hoặc Global Policy, kiểm tra prompt injection trước cache rồi hỏi router IRT chọn model. F04 ghi trace theo mã request.

    participant Client as App hoặc Playground
    participant API as FastAPI và F02
    participant Router as F01 Routing
    participant Redis as Redis rate limit và cache
    participant Policy as F03 Policy
    participant IRT as Router IRT v3
    participant Provider as Provider ngoài
    participant Trace as F04 Trace

    Client->>API: Gửi request
    alt Request hoặc quyền truy cập không hợp lệ
        API-->>Client: Trả lỗi API
    else App đã xác thực
        API->>Redis: Tính rate limit của app
        API->>Router: Request và ngữ cảnh app
        Router->>Policy: Đọc policy riêng của app, nếu thiếu thì đọc Global Policy
        Policy-->>Router: Snapshot active hoặc không có policy
        alt Không có cả hai policy
            Router-->>API: 503 NO_ROUTE
        else Có snapshot
            Router->>Router: Xét egress từ allowlist env hoặc cờ của app active
            Router->>Router: Kiểm prompt injection trước cache
            alt Khớp mẫu và policy đặt block
                Router->>Trace: Ghi trace lỗi, safety_flags và chi phí 0
                Router-->>API: 400 SAFETY_BLOCKED và request_id
            else Tiếp tục xử lý
                opt Khớp mẫu và policy đặt flag
                    Router->>Router: Gắn safety_flags và bỏ qua cache
                end
                opt Đủ điều kiện cache
                    Router->>Redis: Tra mục theo app và lần kích hoạt
                    Redis-->>Router: Hit hoặc miss
                end
                alt Cache hit
                    Router->>Trace: Ghi chi phí 0 và liên kết trace nguồn
                else Cache miss hoặc bypass
                    opt model=auto và còn model hợp lệ
                        Router->>IRT: Hội thoại đã che PII và danh sách model hợp lệ
                        IRT-->>Router: Model chọn và chuỗi dự phòng
                    end
                    loop Còn model hợp lệ và còn ngân sách
                        opt Lượt gọi ngoài được phép
                            Router->>Provider: Payload đã che PII qua LiteLLM
                            Provider-->>Router: Kết quả hoặc lỗi
                        end
                    end
                    Router->>Trace: Ghi quyết định router, lượt sinh và safety_flags
                    opt Phản hồi chính đủ điều kiện ghi cache
                        Router->>Redis: Lưu nội dung đã mã hóa với TTL
                    end
                end
                Router-->>API: Kết quả hoặc lỗi cuối và request_id
            end
        end
        API-->>Client: Trả response cùng mã request
    end
```

1. `POST /v1/chat/completions` và Playground dùng chung luồng định tuyến sau khi xác thực. Request bị từ chối ở biên kết thúc trước bước phân loại và gọi model.
2. Router giữ một snapshot cho cả request. Ưu tiên policy active của app, sau đó là Global Policy. Thiếu cả hai thì trả `503 NO_ROUTE`. Guardrail kiểm tra tin nhắn `user` trước cache. Khi khớp mẫu, `block` trả `400 SAFETY_BLOCKED` và ghi trace với `safety_flags` và chi phí 0. `flag` tiếp tục định tuyến, bỏ qua cache và gắn `safety_flags`. Với `model=auto` và policy có `smart_routing`, router IRT chọn model và chuỗi dự phòng; router lỗi thì dùng model mặc định rồi xếp theo giá và độ trễ. Policy cũ chỉ có `rules` vẫn đi đường classifier theo độ khó. Model chỉ định cũng phải thuộc phạm vi app được phép dùng.
3. App được gửi ra ngoài nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`. Với app ngoài allowlist, lỗi đọc cờ từ DB dẫn đến từ chối egress. Gateway che PII trước mọi lượt gọi ngoài, kể cả model dự phòng, và che cả hội thoại gửi router IRT. Nếu không thể che an toàn, chặn gửi ra ngoài. Router chỉ thử lại hoặc fallback khi policy cho phép và còn trong giới hạn số lượt, thời gian và chi phí. Router dừng khi có kết quả hợp lệ, gặp lỗi kết thúc hoặc hết phương án.
4. F04 lưu trace đã lọc trước khi trả kết quả định tuyến hoặc lỗi guardrail. Trace có `request_id` và app. Trace định tuyến ghi thêm phiên bản policy và kết quả từng lượt. Backend kiểm tra quyền theo app khi đọc trace.

[Hợp đồng Gateway](Contracts.md#32-f01--gateway--intelligent-auto-routing)

## Kích hoạt policy

```mermaid
flowchart TD
    Draft["Platform Admin lưu bản nháp dùng chung"] --> Confirm["Admin chọn công bố hoặc công bố và gán app, ghi lý do và xác nhận"]
    Confirm --> Validate{"Quyền Admin, phiên bản và catalog hợp lệ?"}
    Validate -->|"Công bố"| Published["Công bố phiên bản"]
    Validate -->|"Công bố và gán"| Active["Công bố phiên bản và cập nhật gán cho từng app đã chọn"]
    Validate -->|"Không"| Reject["Trả lỗi cấu hình hoặc quyền"]
```

Routing Policy và Guardrail Policy có phiên bản và lịch sử riêng. Mỗi app dùng một Routing Policy và có thể áp dụng đồng thời nhiều Guardrail Policy. Nhiều app có thể dùng cùng một phiên bản. Gateway giữ bản routing và tập guardrail theo app suốt request. Bất kỳ quy tắc guardrail nào khớp hành động chặn đều được thực thi. Các yêu cầu che PII và giới hạn egress được áp dụng cùng nhau. App chưa có gán Routing Policy dùng Global Policy đã cấu hình. F05 chạy benchmark qua API hoặc công cụ offline. [Hợp đồng F03](Contracts.md#33-f03--provider-model--routing-policy)

## Định tuyến bằng router IRT

Từ ngày 10/12/2026, request `model=auto` do router IRT v3 chọn model, thay cho Jev của TypeSafe. Lý do đổi và bằng chứng ở [ADR 001](adr/001-irt-router-thay-jev.md).

```mermaid
flowchart TD
    accTitle: Định tuyến model=auto bằng router IRT
    accDescr: Gateway lọc model hợp lệ theo policy, gửi danh sách và hội thoại đã che PII cho router IRT, chạy model theo chuỗi router trả về. Router lỗi thì dùng model mặc định rồi xếp theo giá và độ trễ.

    Request["Gateway API hoặc Playground"] --> Snapshot["Đọc Routing Policy và Guardrail Policy active"]
    Snapshot --> Dynamic{"Auto và snapshot có smart_routing?"}
    Dynamic -->|"Có"| Filter["Lọc model của 5 provider irt_* theo policy, egress, guardrail, circuit, context và ngân sách"]
    Dynamic -->|"Không"| Legacy["Model chỉ định hoặc định tuyến theo độ khó (đường cũ)"]
    Filter --> Count{"Còn model hợp lệ?"}
    Count -->|"Không"| NoRoute["Trả NO_ROUTE kèm lý do loại từng model"]
    Count -->|"Có"| Route["POST /route: hội thoại đã che PII, danh sách model, chế độ"]
    Route --> Ok{"Router trả lời hợp lệ trong 2 giây?"}
    Ok -->|"Có"| Chain["Model chọn, rồi chuỗi dự phòng của router"]
    Ok -->|"Không"| Down["ROUTER_DEFAULT_MODEL, rồi xếp theo giá và độ trễ"]
    Chain --> Dispatch["PromptRouter thực thi qua LiteLLM"]
    Down --> Dispatch
    Legacy --> Dispatch
    Dispatch --> Trace["Ghi model thực thi, P đúng từng model và từng lượt gọi vào trace"]
```

`IrtRouter` lọc model như trước rồi chỉ giữ model thuộc 5 provider `irt_openai`, `irt_google`, `irt_anthropic`, `irt_deepseek`, `irt_alibaba` (migration 027) và có trong danh sách của router. Gateway gửi `POST {ROUTER_URL}/route` với hội thoại đã che PII ở mọi vai trò, tool, `response_format` và danh sách model. Chiến lược của policy quyết định chế độ: `cost_optimized` dùng `tiet_kiem`, `quality_optimized` dùng `dam_bao`, còn lại dùng `can_bang`. `ROUTER_MODE` đặt trong `.env` thì thắng. Policy có `min_selection_probability` thì router chọn theo ngưỡng P đó, còn `max_estimated_cost_usd` thành trần giá mỗi request.

Router đoán nhóm câu hỏi, độ khó và độ phân biệt của câu, ghép với năng lực từng model theo nhóm để ra xác suất trả lời đúng, hiệu chỉnh isotonic, rồi chọn model có `P − λ × giá ước tính` lớn nhất. Embedding và bộ đoán chạy trong container router, nên nội dung câu hỏi không rời hạ tầng của nhóm ở bước chọn model. Chỉ lượt sinh câu trả lời mới gửi ra provider ngoài, và chỉ khi app có quyền egress.

Lượt gọi lỗi thuộc `fallback_on` của policy (mặc định bật cả năm loại: timeout, 429, 5xx, lỗi kết nối, lỗi xác thực provider) hoặc trả rỗng thì Gateway thử model kế tiếp trong chuỗi của router. Router không trả lời, quá thời gian hoặc trả model lạ thì Gateway dùng `ROUTER_DEFAULT_MODEL`, sau đó xếp các model còn lại theo giá và độ trễ, và trace ghi `deterministic_fallback`.

Nguồn code: [IrtRouter](../src/services/smart_routing/irt_router.py) · [Gateway](../src/services/gateway.py) · [ActivePolicyGateway](../src/services/active_gateway.py) · [Dịch vụ router](../router/README.md) · [Kiến trúc router](../router/docs/kien_truc.md)
