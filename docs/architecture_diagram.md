# Sơ đồ kiến trúc AIP-01 AI Agent Gateway

P-135 cho phép ứng dụng nội bộ gọi nhiều nhà cung cấp LLM qua một API. Dashboard Next.js hỗ trợ tích hợp, giám sát và quản trị chính sách. Backend FastAPI tổ chức nghiệp vụ theo các module F01–F05. PostgreSQL lưu dữ liệu vận hành và bằng chứng. Redis dùng cho rate limit và cache phản hồi. [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md) · [Các module và hợp đồng tích hợp](../specs/001-aip-01-gateway/feature-map.md)

## Thành phần hệ thống

```mermaid
flowchart TB
    accTitle: Thành phần của hệ thống P-135
    accDescr: Ứng dụng và người dùng truy cập P-135 qua hai giao diện. FastAPI chứa các module F01 đến F05 và dùng PostgreSQL cho dữ liệu vận hành. F01 kiểm tra prompt injection trước classifier và dùng LiteLLM để gọi model trả lời.

    App["Ứng dụng nội bộ"]
    User["AI Engineer và Platform Admin"]
    Provider["Nhà cung cấp LLM bên ngoài"]

    subgraph System["Hệ thống P-135"]
        Dashboard["Dashboard Next.js"]
        subgraph Backend["Backend FastAPI"]
            API["Gateway API /v1 và Management API /api/v1"]
            Access["F02 · Xác thực, app, egress, key và Playground"]
            Guard["F01 · Guardrail prompt injection"]
            Routing["F01 · Phân loại và định tuyến"]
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
            Routing -->|"Ghi lượt sinh và chi phí classifier"| Observe
            Routing -->|"Model đã chọn và payload đã xử lý"| LiteLLM
        end
        DB[("PostgreSQL")]
        Redis[("Redis")]
        Langfuse["Langfuse · OTLP tùy chọn"]

        Dashboard -->|"HTTPS · access token"| API
        Access -->|"App, quyền egress và hash key"| DB
        Policy -->|"Model, giá, policy và lịch sử"| DB
        Observe -->|"Request và lượt gọi đã lọc"| DB
        Observe -.->|"Telemetry metadata"| Langfuse
        Eval -->|"Dataset, báo cáo và evidence đã lọc"| DB
        Eval -->|"Điểm quality đã công bố"| Observe
        Limit -->|"Bộ đếm"| Redis
        Cache -->|"Mục mã hóa và TTL"| Redis
    end

    User -->|"HTTPS"| Dashboard
    App -->|"HTTPS · Gateway API key"| API
    LiteLLM -->|"HTTPS"| Provider
```

| Thành phần | Trách nhiệm |
| --- | --- |
| **Dashboard Next.js** | Cung cấp Playground, quản lý app và key, xem trace và số liệu. Admin có màn quản trị model, policy và eval. |
| **F01 · Routing** | Kiểm tra prompt injection trước classifier. Phân loại và chọn model theo policy. Quản lý ngân sách, timeout và fallback. LiteLLM thực thi lượt gọi model do F01 chọn. |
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
    accDescr: FastAPI xác thực và giới hạn tần suất. F01 chọn policy app hoặc Global Policy rồi kiểm tra prompt injection trước cache và classifier. F04 ghi trace theo mã request.

    participant Client as App hoặc Playground
    participant API as FastAPI và F02
    participant Router as F01 Routing
    participant Redis as Redis rate limit và cache
    participant Policy as F03 Policy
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
            Router->>Router: Kiểm prompt injection trước cache và classifier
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
                    opt Model tự động và classifier được phép gửi ra ngoài
                        Router->>Provider: Phân loại trên input đã che PII
                        Provider-->>Router: Nhãn và usage khi có
                    end
                    loop Còn model hợp lệ và còn ngân sách
                        opt Lượt gọi ngoài được phép
                            Router->>Provider: Payload đã che PII qua LiteLLM
                            Provider-->>Router: Kết quả hoặc lỗi
                        end
                    end
                    Router->>Trace: Ghi lượt sinh, lượt classifier và safety_flags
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
2. Router giữ một snapshot cho cả request. Ưu tiên policy active của app, sau đó là Global Policy. Thiếu cả hai thì trả `503 NO_ROUTE`. Guardrail kiểm tra tin nhắn `user` trước cache và classifier. Khi khớp mẫu, `block` trả `400 SAFETY_BLOCKED` và ghi trace với `safety_flags` và chi phí 0. `flag` tiếp tục định tuyến, bỏ qua cache và gắn `safety_flags`. Với `model=auto`, classifier trả loại tác vụ, độ khó và độ tin cậy. Nếu phân loại lỗi hoặc thiếu tin cậy, router dùng phương án an toàn trong policy. Model chỉ định cũng phải thuộc phạm vi app được phép dùng.
3. App được gửi ra ngoài nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`. Với app ngoài allowlist, lỗi đọc cờ từ DB dẫn đến từ chối egress. Gateway che PII trước mọi lượt gọi ngoài, kể cả classifier và model dự phòng. Nếu không thể che an toàn, chặn gửi ra ngoài. Router chỉ thử lại hoặc fallback khi policy cho phép và còn trong giới hạn số lượt, thời gian và chi phí. Router dừng khi có kết quả hợp lệ, gặp lỗi kết thúc hoặc hết phương án.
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

## Định tuyến động bằng Jev

```mermaid
flowchart TD
    Request["Gateway API hoặc Playground"] --> Snapshot["Đọc Routing Policy và Guardrail Policy active"]
    Snapshot --> Dynamic{"Auto và snapshot có smart_routing?"}
    Dynamic -->|"Có"| Filter["Lọc ứng viên từ catalog theo policy và yêu cầu"]
    Dynamic -->|"Không"| Legacy["Model chỉ định hoặc định tuyến theo độ khó"]
    Filter --> Count{"Số ứng viên hợp lệ"}
    Count -->|"0"| NoRoute["Trả NO_ROUTE"]
    Count -->|"1"| Dispatch["PromptRouter thực thi qua LiteLLM"]
    Count -->|"Nhiều"| Jev["Jev chấm mức phù hợp của shortlist"]
    Jev --> Rank["Backend xác thực đầu ra, xếp hạng và lập fallback"]
    Rank --> Dispatch
    Legacy --> Dispatch
    Dispatch --> Trace["Ghi model thực thi và từng lượt gọi vào trace"]
```

`ActivePolicyGateway` đọc snapshot, kiểm quyền egress và tạo binding LiteLLM cho catalog phù hợp với giới hạn chi phí và token. `SmartRouter` lọc profile theo allowlist, capability, egress, context và ngân sách. Với nhiều ứng viên, `JevClient` gửi shortlist đến API TypeSafe mặc định hoặc OpenRouter và nhận lựa chọn cùng xác suất. Backend kết hợp điểm phù hợp với chi phí và độ trễ theo trọng số của policy. Khi thiếu cấu hình Jev hoặc kết quả không hợp lệ, backend dùng cách xếp hạng xác định trước. `PromptRouter` gọi model sinh câu trả lời, áp dụng hạn mức và fallback của snapshot.

Jev nhận nội dung đã xử lý bởi Guardrail Policy khi app có guardrail active. Với app chưa kích hoạt guardrail, đường định tuyến thông minh hiện chuyển tiếp nội dung vào Jev trước bước che PII ở `PromptRouter`.

Nguồn code: [ActivePolicyGateway](../src/services/active_gateway.py) · [Gateway](../src/services/gateway.py) · [SmartRouter](../src/services/smart_routing/router.py) · [JevClient](../src/services/smart_routing/jev_client.py) · [Xếp hạng](../src/services/smart_routing/policy_engine.py).

## Triển khai và scale ngang

Backend là tầng duy nhất được nhân bản. Mọi dữ liệu mà hai request liên tiếp cần chung đều nằm ở PostgreSQL hoặc Redis, nên load balancer chia request cho bản nào cũng được và không cần sticky session.

```mermaid
flowchart TB
    accTitle: Triển khai nhiều bản backend
    accDescr: Load balancer chia request cho nhiều bản backend không giữ state. Các bản dùng chung PostgreSQL và Redis, và cùng gọi provider. Worker jobs chạy một bản riêng.

    Client["Ứng dụng nội bộ và Dashboard"]
    LB["Load balancer · chia vòng tròn, bỏ bản không nhận kết nối"]
    subgraph Api["Tầng API không giữ state · thêm bớt bản tự do"]
        B1["Backend 1 · pool PostgreSQL có trần"]
        B2["Backend 2 · pool PostgreSQL có trần"]
        BN["Backend N"]
    end
    Jobs["Worker jobs · một bản"]
    PG[("PostgreSQL · app, key, policy, trace")]
    Redis[("Redis · rate limit, cache phản hồi")]
    Provider["Provider LLM · quota theo key"]

    Client --> LB
    LB --> B1 & B2 & BN
    B1 & B2 & BN --> PG
    B1 & B2 & BN --> Redis
    B1 & B2 & BN --> Provider
    Jobs --> PG
```

| Dữ liệu | Nơi giữ | Hệ quả khi chạy nhiều bản |
| --- | --- | --- |
| Policy active, guardrail, catalog, key provider | PostgreSQL, đọc lại ở mỗi request | Kích hoạt hoặc khôi phục policy có hiệu lực trên mọi bản ở request kế tiếp. |
| Gateway key, phiên đăng nhập, quyền theo app | PostgreSQL | Thu hồi key hoặc phiên có hiệu lực trên mọi bản. |
| Trace và lượt gọi | PostgreSQL, ghi trước khi trả kết quả | Dashboard thấy đủ request dù bản nào phục vụ. |
| Bộ đếm rate limit | Redis, tính bằng đồng hồ của Redis | Giới hạn theo app là một con số chung. Khi Redis lỗi, mỗi bản tạm đếm riêng nên giới hạn thực tế nhân theo số bản. |
| Cache phản hồi | Redis, nội dung đã mã hoá | Bản này ghi, bản khác đọc được. Xoá cache theo app có hiệu lực chung. |
| Migration lúc khởi động | PostgreSQL advisory lock | Nhiều bản khởi động cùng lúc, chỉ một bản chạy DDL. |
| Lượt chạy eval F05 | Bảng claim trong PostgreSQL | Hai bản không chạy trùng một run. Run chạy nền trong tiến trình của bản đã nhận. |
| Circuit breaker theo provider | Bộ nhớ của từng bản | Mỗi bản tự đếm lỗi và tự mở mạch. |
| Fingerprint runtime | Biến `F01_*` của từng bản | Các bản phải dùng chung một file env, nếu không bằng chứng F05 khớp bản này mà lệch bản kia. |

Pool PostgreSQL tắt theo mặc định (`DATABASE_POOL_MAX_SIZE=0`): mỗi truy vấn mở một kết nối riêng. Khi nhân bản backend, đặt trần cho từng bản sao cho số bản × `DATABASE_POOL_MAX_SIZE` nhỏ hơn `max_connections` của PostgreSQL. Lượt mượn kết nối chờ quá `DATABASE_POOL_TIMEOUT_SECONDS` nhận `503 SERVICE_UNAVAILABLE`. Request A/B ở nhánh B giữ một kết nối trong lúc mở thêm kết nối khác, nên trần của pool cần lớn hơn số request A/B đồng thời dự kiến.

`GET /health` cho biết tiến trình còn chạy. `GET /ready` chạy thêm một truy vấn tới PostgreSQL và trả `503` khi bản đó không dùng được DB, để load balancer có kiểm tra chủ động loại bản đó ra. Thêm bản backend không làm tăng quota của provider: khi provider trả 429, Gateway xử lý bằng fallback theo policy.

Nguồn code: [Pool và migration](../src/db.py) · [Lifespan, `/health` và `/ready`](../src/main.py) · [Rate limit](../src/services/rate_limit.py) · [Cache phản hồi](../src/services/response_cache.py) · [Compose demo nhiều bản](../deploy/scale-demo/compose.yml) · [Kịch bản demo](deploy/scale-out-demo.md)
