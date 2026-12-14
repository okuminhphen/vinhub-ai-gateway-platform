# Hợp đồng dịch vụ — F01 định tuyến prompt

Điểm gọi dành cho phía server. Các tên hàm dưới đây là hợp đồng Python dự kiến. Hợp đồng bên ngoài của prototype được mô tả trong [spec kỹ thuật chung](../../../docs/team-spec.md).

| Thao tác | Đầu vào | Đầu ra |
| --- | --- | --- |
| route_prompt (async) | CallerContext đã xác thực, ID ứng dụng, prompt | RoutingResult với ID request và câu trả lời đã lọc, hoặc mã cùng thông báo lỗi công khai. |
| read_trace | CallerContext đã xác thực, ID ứng dụng, ID request | Trace metadata nếu người gọi được cấp quyền và trace thuộc ứng dụng này. Khi bị từ chối, phản hồi không chứa trace hoặc xác nhận trace tồn tại. |
| Provider invoke (async) | ID model, payload đã chuẩn bị, thời hạn lượt gọi | Kết quả thành công hoặc lỗi đã phân loại. Chỉ timeout được xác định bởi thời hạn hoặc adapter đã phân loại mới cho phép fallback. |

CallerContext đến từ phía server. Mã phiên chat, prompt và giá trị do client tự khai không cấp quyền ứng dụng hay chọn policy. Phiên bản policy được lấy từ nguồn policy của ứng dụng sau bước phân quyền.

V6 dùng hậu tố ` / v6_semantic`, strategy `irt_router_v6:<mode>` và lý do `IRT router v6`. Ngoài các tín hiệu V5, trường tùy chọn `signals.semantic_score` là kỳ vọng mức khó từ 1 đến 5 trước khi áp dụng quy tắc rủi ro và tác vụ đơn giản. Giá trị này không thay xác suất đúng của IRT. Giữ giới hạn đọc trace như V5.

Thử nghiệm V5 trả hậu tố ` / v5_context` trong `router_version`, với `signals` bổ sung `domain`, `task`, `complexity` (easy, medium, hard, very_hard hoặc extreme), `risk`, `context` và `capability` khi dùng Auto. Gateway ghi `IRT router v5` trong `routing_reason`, `irt_router_v5:<mode>` trong strategy và các nhãn trong `decision_reasons` của trace. Trường difficulty của bộ phân loại cũ giữ nguyên. Không mở rộng quyền đọc trace.

Khi `POST /route` trả `router_version` có hậu tố ` / v4_archive_isotonic`, Gateway ghi `routing_reason` là `IRT router v4` và tiền tố strategy trong trace là `irt_router_v4:`. Các phản hồi V3 và phản hồi cũ thiếu trường này giữ nguyên nhãn V3. Quyết định đổi tuyến cho phép tính có lý do bắt đầu bằng `simple_arithmetic:` trong trace. Giữ phạm vi truy cập trace hiện tại.

Gateway tự tạo header nội bộ `X-IRT-Deadline-Unix-Ms` cho `POST /route` trên IRT. Giá trị là hạn tuyệt đối tính từ đầu bước đọc catalog IRT, gồm cả thời gian truyền mạng và chờ suy luận. IRT trả `503 IRT_DEADLINE_EXCEEDED` nếu hết hạn trước khi nhận hoặc trong khi xử lý. Khi header vắng mặt, IRT dùng giới hạn suy luận cục bộ. Nguồn quyết định `single_candidate` dùng khi chỉ còn một ứng viên hợp lệ và không có xác suất từ IRT.

## Điều kiện gọi provider

- Chụp policy một lần và chốt nhãn `easy`, `medium` hoặc `hard`. Khi không chắc chắn, dùng `uncertain_difficulty` của policy đã chụp. Duyệt tuyến của nhãn theo thứ tự policy. Kiểm tra model có quyền, đạt yêu cầu an toàn, chưa được thử và phù hợp ngân sách.
- Hạn chờ ứng viên phải nhỏ hơn hoặc bằng thời gian còn lại và thời gian còn lại phải dương. Hạch toán định mức chi phí khi dispatch nếu nó nhỏ hơn hoặc bằng phần còn lại. Kiểm tra lại ngân sách ngay trước dispatch sau khi chuẩn bị payload. Ứng viên bị bỏ qua không tiêu chi phí.
- Mỗi lượt gửi ra ngoài phải quyết định lại quyền egress và xử lý PII trên payload sắp gửi. Khi quyền gửi bị từ chối hoặc che không an toàn, bỏ qua các ứng viên ngoài còn lại và chỉ xét ứng viên nội bộ được policy cho phép trong tuyến. Điều kiện cấm một model riêng lẻ chỉ loại model đó.
- Hạn của lượt tính từ lúc dispatch và luôn bị chặn bởi deadline tuyệt đối của request. Kết quả phải đến trước cả hai hạn. Nếu hai hạn cùng tới, ưu tiên chốt lỗi deadline toàn request. Kết quả đến muộn bị bỏ qua kể cả sau tín hiệu hủy. Hủy từ bên gọi không phải timeout để kích hoạt fallback.
- Trả đúng một kết quả cuối. Lọc PII và bí mật trước khi công bố phản hồi, kể cả phản hồi từ model nội bộ. Kiểm tra deadline toàn request lần cuối sau bước lọc và trước khi công bố. Nếu hết hạn, trả request_deadline. Nếu còn hạn nhưng không thể lọc an toàn, trả provider_error. Trace và log không chứa payload, key hoặc lỗi thô.

## Mã lỗi công khai dự kiến

| Mã | Khi dùng | Thông báo |
| --- | --- | --- |
| access_denied | Caller không có quyền trên ứng dụng hoặc trace mục tiêu | Bạn không có quyền truy cập tài nguyên này. |
| invalid_prompt | Prompt rỗng hoặc chỉ chứa khoảng trắng | Prompt không hợp lệ. |
| no_route | Không có policy áp dụng, không còn ứng viên hợp lệ hoặc các lượt hợp lệ đều timeout trước deadline toàn request | Không còn model phù hợp để xử lý yêu cầu. |
| request_deadline | Đã tới hạn tuyệt đối của request | Yêu cầu đã hết thời gian chờ. |
| provider_error | Lỗi khác timeout hoặc không thể lọc an toàn phản hồi | Không thể hoàn tất yêu cầu. |

## Biên kiểm thử

Fixture đăng ký A1 và B1 là provider ngoài, A2 là provider nội bộ. Mỗi adapter ghi thời điểm, model và bản sao payload nó thực nhận, rồi phát kết quả theo kịch bản. Đồng hồ và cơ chế chờ giả lập dùng cùng trục thời gian. Chi tiết trạng thái và các ca kiểm tra nằm trong [mô hình dữ liệu](../data-model.md) và [quickstart](../quickstart.md).

## T023 — Giao diện active và dữ liệu bàn giao F05

- Gateway và Playground dùng chung chu trình. Sau kiểm tra quyền app, đọc `read_active_snapshot(database_url, application_id)` đúng một lần. Bản riêng của app được ưu tiên trước global. Thiếu policy trả `503 NO_ROUTE` trước khi phân loại hay gọi model. [Hợp đồng snapshot F03](../../004-f03-model-routing-policy/contracts/integration.md)
- Khi confidence đạt ngưỡng, chọn đúng cặp `task_type` và `difficulty`, sau đó thử `default` cùng độ khó nếu thiếu cặp đó. Nếu classifier lỗi, hết hạn, dưới ngưỡng hoặc bị chặn egress, chọn `default/<uncertain_difficulty>`. Model chỉ định cần thuộc các tuyến của app, đi qua kiểm tra binding, egress và ngân sách, bỏ qua classifier và chỉ thử model đó.
- F03 ghim thứ tự tuyến chính, tuyến dự phòng và `fallback_on`. Gateway chỉ chuyển tuyến khi [loại lỗi của lượt](../spec.md#f01-07--fallback-theo-loại-lỗi) nằm trong `fallback_on` và model kế tiếp còn phù hợp ngân sách. Adapter báo `ProviderTimeoutError` hoặc `ProviderCallError(kind, status_code, usage)`; ngoại lệ khác là `unknown`. Lỗi `OUTPUT_TOKEN_LIMIT` dùng khi hết token mà chưa có nội dung hiển thị. `EMPTY_COMPLETION` dùng khi phản hồi còn lại rỗng. Cả hai trả HTTP 502 và kết thúc lượt xử lý. Phản hồi có nội dung và `finish_reason=length` giữ finish reason để client biết nội dung bị cắt.
- Runtime đối chiếu metadata model/provider hiện hành cùng lịch giá ghim, đồng thời kiểm tra trạng thái bật và quyền egress. Giá mới trong catalog chỉ vào snapshot khi lưu phiên bản mới. Nếu cấu hình `capabilities.max_output_tokens`, dùng số nguyên dương làm giới hạn đầu vào cho bước tính cap theo context và ngân sách.
- Gate F03 giữ nguyên. Ứng viên F05 được đọc bằng policy ID cùng version. Nhận diện policy qua `routing.policy_version` trên trace. Nếu cần policy ID, lấy từ bản ghi `routing_policy_versions` có cùng version trước khi gọi candidate reader. Ghim `config_hash`, `catalog_revision` và `models[].prices` theo hợp đồng F03.

Ví dụ request để F05 chạy lại với cùng đầu vào và quyền app hợp lệ.

```http
POST /v1/chat/completions
Authorization: Bearer <gateway-key-cua-app-thu>
Content-Type: application/json

{"model":"auto","messages":[{"role":"user","content":"Compare PostgreSQL and MongoDB for an internal ticketing system and recommend one in 5 short bullet points."}]}
```

Ghi `X-Request-ID` và đối chiếu `GET /api/v1/requests/{request_id}` bằng phiên Dashboard có quyền đọc app. Trace chứa `application_id`, `classification.{task_type,difficulty,confidence}`, `routing.{policy_version,selected_model,actual_model,reason}`, `fallback_used`, `latency_ms` và các `attempts`. Mỗi attempt có `attempt_number`, `model_id`, `status`, `error_code`, `dispatched_at`, `latency_ms`, `usage`, `model_price_id` và `estimated_cost_usd`. `selected_model` là model đầu tiên thật sự được gọi. `actual_model` là lượt thành công cuối. Giá áp dụng tại thời điểm dispatch. Chi phí có thể là `null` khi provider timeout và thiếu usage. Chi phí classifier được dự trữ riêng và chưa xuất trong trace. Lưu bộ prompt đánh giá ngoài trace để có thể tái hiện theo quyền dữ liệu. Khi replay qua Gateway, xác nhận app đang áp dụng đúng version cần so sánh. Khi chấm draft, F05 ghim snapshot ứng viên theo cặp ID/version trong runner.
