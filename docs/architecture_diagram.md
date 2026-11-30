# Sơ đồ kiến trúc AIP-01 AI Agent Gateway

P-135 cho phép ứng dụng nội bộ gọi nhiều nhà cung cấp LLM qua một API. Dashboard Next.js hỗ trợ tích hợp, giám sát và quản trị chính sách. Backend FastAPI tổ chức nghiệp vụ theo các module F01–F05. PostgreSQL lưu dữ liệu vận hành và bằng chứng. Redis dùng cho rate limit và cache phản hồi. [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md) · [Các module và hợp đồng tích hợp](../specs/001-aip-01-gateway/feature-map.md)

## Thành phần hệ thống

```mermaid
flowchart TB
    accTitle: Thành phần của hệ thống P-135
    accDescr: Ứng dụng và người dùng truy cập P-135 qua hai giao diện. FastAPI chứa các module F01 đến F05 và dùng PostgreSQL cho dữ liệu vận hành. F01 quyết định tuyến và dùng LiteLLM để gọi model trả lời.

    App["Ứng dụng nội bộ"]
    User["AI Engineer và Platform Admin"]
    Provider["Nhà cung cấp LLM bên ngoài"]

    subgraph System["Hệ thống P-135"]
        Dashboard["Dashboard Next.js"]
        subgraph Backend["Backend FastAPI"]
            API["Gateway API /v1 và Management API /api/v1"]
            Access["F02 · Xác thực, app, key và Playground"]
            Routing["F01 · Phân loại và định tuyến"]
            Policy["F03 · Model và policy có phiên bản"]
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
            Limit --> Cache
            Cache -->|"Miss hoặc bypass"| Routing
            Cache -->|"Hit, liên kết trace gốc, chi phí 0"| Observe
            Routing -->|"Đọc policy đang hiệu lực"| Policy
            Routing -->|"Ghi lượt sinh và chi phí classifier"| Observe
            Policy -->|"Đọc bằng chứng hồi quy"| Eval
            Routing -->|"Model đã chọn và payload đã xử lý"| LiteLLM
        end
        DB[("PostgreSQL")]
        Redis[("Redis")]
        Langfuse["Langfuse · OTLP tùy chọn"]

        Dashboard -->|"HTTPS · access token"| API
        Access -->|"App, quyền và hash key"| DB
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
| **F01 · Routing** | Phân loại và chọn model theo policy. Quản lý ngân sách, timeout và fallback. LiteLLM thực thi lượt gọi model do F01 chọn. |
| **F02 · App, key và Playground** | Xác thực Gateway key hoặc access token theo điểm vào. Backend dựng ngữ cảnh từ danh tính và quyền trên app đã xác minh. |
| **F03 · Model và policy** | Quản lý danh mục, giá, phiên bản policy và snapshot. Sở hữu thao tác kích hoạt, khôi phục và lịch sử thay đổi. |
| **F04 · Observability** | Ghi từng lượt sinh, lượt classifier và trạng thái cache. Tổng hợp metrics và cảnh báo theo quyền. Xuất metadata tới Langfuse khi cấu hình OTLP. |
| **F05 · Evaluation** | Dùng cùng bộ test và cách chấm cho Fixed Model và Intelligent Routing. Lưu báo cáo, cung cấp bằng chứng hồi quy cho F03 và tính biên Pareto chi phí × p95 × chất lượng từ báo cáo benchmark. |
| **Redis** | Rate limit theo app và cache phản hồi đã mã hóa, phân vùng theo app và lần kích hoạt policy. |
| **PostgreSQL** | Lưu ứng dụng, quyền, metadata key, catalog, phiên bản policy và trace. |

Gateway key xác định ứng dụng. Access token xác định người dùng, còn backend kiểm tra vai trò và quyền trên tài nguyên trước khi xử lý hoặc trả dữ liệu. Key nhà cung cấp được giữ phía server. [Hợp đồng xác thực và phân quyền](Contracts.md#2-xác-thực-và-phân-quyền) · [Thiết kế dữ liệu](Database_Design.md)

## Luồng request và trace

```mermaid
sequenceDiagram
    accTitle: Luồng request qua Gateway hoặc Playground
    accDescr: FastAPI xác thực ứng dụng. F01 dùng một snapshot policy cho cả request và kiểm tra quyền gửi cùng PII trước mỗi lượt gọi ngoài. F04 ghi trace và các lượt gọi để tra cứu theo mã request.

    participant Client as App hoặc Playground
    participant API as FastAPI và F02
    participant Router as F01 Routing
    participant Redis as Redis rate limit và cache
    participant Provider as Provider ngoài
    participant Trace as F04 Trace

    Client->>API: Gửi request
    alt Request hoặc quyền truy cập không hợp lệ
        API-->>Client: Trả lỗi API
    else App đã xác thực
        API->>Router: Request và ngữ cảnh app
        API->>Redis: Tính rate limit của app
        Router->>Router: Chụp snapshot policy F03
        opt Đủ điều kiện cache
            Router->>Redis: Tra mục theo app và lần kích hoạt
            Redis-->>Router: Hit hoặc miss
        end
        alt Cache hit
            Router->>Trace: Ghi chi phí 0 và liên kết trace nguồn
        else Cache miss hoặc bypass
            opt Model tự động và classifier được phép
                Router->>Provider: Phân loại trên input đã che PII
                Provider-->>Router: Nhãn và usage khi có
            end
            loop Còn model hợp lệ và còn ngân sách
                Router->>Router: Kiểm tra quyền gửi và che PII
                opt Lượt gọi ngoài được phép
                    Router->>Provider: Payload đã che PII qua LiteLLM
                    Provider-->>Router: Kết quả hoặc lỗi
                end
            end
            Router->>Trace: Ghi lượt sinh và lượt classifier
            opt Phản hồi chính đủ điều kiện ghi cache
                Router->>Redis: Lưu nội dung đã mã hóa với TTL
            end
        end
        Router-->>API: Kết quả hoặc lỗi cuối và request_id
        API-->>Client: Trả response cùng mã request
    end
```

1. `POST /v1/chat/completions` và Playground dùng chung luồng định tuyến sau khi xác thực. Request bị từ chối ở biên kết thúc trước bước phân loại và gọi model.
2. Router dùng cùng snapshot policy cho toàn bộ request. Với `model=auto`, classifier trả loại tác vụ, độ khó và độ tin cậy. Nếu phân loại lỗi hoặc thiếu tin cậy, router dùng phương án an toàn trong policy. Model chỉ định cũng phải thuộc phạm vi app được phép dùng.
3. Kiểm tra quyền gửi và che PII trước mọi lượt gọi ngoài, kể cả classifier chạy bên ngoài và model dự phòng. Nếu không thể che an toàn, chặn gửi ra ngoài. Router chỉ thử lại hoặc fallback khi policy cho phép và còn trong giới hạn số lượt, thời gian và chi phí. Router dừng khi có kết quả hợp lệ, gặp lỗi kết thúc hoặc hết phương án.
4. Với request đã vào router và còn kết nối, F04 ghi trace đã lọc trước khi trả kết quả cuối. Trace liên kết `request_id`, app, phiên bản policy và kết quả từng lượt. Backend kiểm tra quyền theo app khi đọc trace.

[Hợp đồng Gateway](Contracts.md#32-f01--gateway--intelligent-auto-routing)

## Luồng đánh giá và duyệt policy production

```mermaid
flowchart TD
    accTitle: Đánh giá và duyệt thay đổi policy production
    accDescr: Admin chọn snapshot cần áp dụng. F05 đánh giá trên held-out. F03 chỉ đổi phiên bản active khi bằng chứng đạt cho đúng cấu hình và Admin có quyền xác nhận.

    Admin["Admin chọn phiên bản cần kích hoạt hoặc khôi phục"]
    Admin --> Candidate["F03 xác định snapshot và phạm vi áp dụng"]
    Candidate --> Run["F05 chạy hồi quy trên held-out và lưu báo cáo"]
    Run --> Review["Admin xem báo cáo và xác nhận"]
    Review --> Gate{"F03 xác minh PASS và quyền xác nhận?"}
    Gate -->|"Không"| Block["Chặn thay đổi và giữ policy đang chạy"]
    Gate -->|"Có"| Activate["F03 cập nhật policy active và ghi lịch sử"]
```

Benchmark so sánh chất lượng, chi phí và độ trễ giữa Fixed Model và Intelligent Routing. Luồng kích hoạt cần nguồn bằng chứng hồi quy được cấu hình cho môi trường. Bằng chứng lấy từ tập held-out và gắn với đúng cấu hình, phiên bản dataset, bộ tiêu chí và phạm vi áp dụng. F03 yêu cầu kết quả đạt và xác nhận của Admin khi kích hoạt hoặc khôi phục policy. Request đang xử lý tiếp tục dùng snapshot đã chụp. [Hợp đồng eval và hồi quy](Contracts.md#35-f05--evaluation)
