# Phase 1 · Hợp đồng API, tool, Gateway và dashboard

Các đường sau lấy prefix `/api/v1`. Route quản trị dùng phiên Platform Admin hiện có. App ở URL được kiểm tra theo actor. Request body không được đổi app của phiên. `401` khi thiếu phiên, `403` khi sai vai trò, `404` khi app/tài nguyên không có trong phạm vi, `422` khi dữ liệu sai, `409` khi trạng thái xung đột và `503` khi dịch vụ bắt buộc không khả dụng. Mã lỗi dùng [error envelope hiện có](../../../docs/Contracts.md). Response chứa dữ liệu quản trị dùng `Cache-Control: no-store`.

## 1. Chính sách, đề xuất và preference

Các route trong bảng dùng prefix `/admin/applications/{application_id}`.

| Method và path | Input | Kết quả |
| --- | --- | --- |
| `GET /policy-recommendations?days=7` | Ngày 1–30. Dùng API đọc hiện có. | `200` có proposal tạm hoặc trạng thái thiếu tín hiệu/chưa có policy riêng. Không ghi policy. |
| `GET /policy-proposals`, `GET /policy-proposals/{id}` | Cursor/limit cho danh sách, filter trạng thái hữu hạn. | `200` có `status`, mode, app, policy trước/sau từ server, diff, số đo, coverage, evidence, eligibility và quyết định nếu có. |
| `POST /policy-proposals/{id}/decision` | `{action, expected_base_version, expected_base_hash, expected_preference_version, reason}`. `Idempotency-Key` bắt buộc. Base có thể rỗng cho bootstrap. | `200` có quyết định và draft nếu tạo. `409` với `PROPOSAL_STALE`, `DECISION_CONFLICT` hoặc `IDEMPOTENCY_CONFLICT` tương ứng. |
| `GET /policy-preferences`, `PATCH /policy-preferences` | PATCH gửi expected version, ràng buộc và ưu tiên theo model dữ liệu. | Profile mới có version và audit. `409` khi version cũ. Không thay policy active. |

Decision yêu cầu một thao tác xác nhận hữu hình của Admin. Endpoint đọc proposal trả snapshot nguồn/candidate có cấu trúc, danh tính hiệu lực khi kế thừa global, mục tiêu đổi, phần đo được và phần giả định. Phiên bản F03 và evaluation run giữ nguyên cơ chế ghi riêng.

## 2. Chat và tool schemas

| Method và path sau prefix app | Input | Kết quả |
| --- | --- | --- |
| `POST /policy-chat` | `{session_id?, message}`. Giới hạn đầu vào 4.000 ký tự cho pilot, session do backend sinh. Client SDK phải gửi idempotency key theo từng lượt chat retry. | `200` có session, câu trả lời, trạng thái tool và `proposal_id` tùy chọn. Câu trả lời dùng reference đã được tool trả. |
| `GET /policy-chat/{session_id}`, `DELETE /policy-chat/{session_id}` | Session hợp lệ cùng actor/app. | Trả hội thoại đã lưu hoặc `204` khi xóa. Session đã hết hạn/ngoài quyền trả `404`. |

Tool không nhận user ID hoặc app ID. App và actor được bind ở đầu luồng, mỗi tool kiểm lại quyền. Chỉ schema allowlist, cửa sổ và query filter hữu hạn.

| Tool | Input được phép | Output đáng tin cậy |
| --- | --- | --- |
| `read_policy_context` | Rỗng | Preference version, policy active riêng/kế thừa/chưa có, hash, catalog được phép và số đo có nguồn nếu sẵn. |
| `read_routing_metrics` | `days` 1–30, scope phiên bản app, difficulty và model tùy chọn | Counts, coverage, cap mẫu, chi phí có nguồn, p95, lỗi theo mã, trace references. |
| `read_trace_metadata` | `request_id` thuộc kết quả tool hiện tại | Trạng thái, routing, attempt và cost metadata đã lọc. |
| `prepare_policy_proposal` | `mode` là optimize/bootstrap, preference tạm giới hạn cho lượt hỏi | Output bộ phân tích, candidate và validation. Candidate không được dùng làm version F03 tại bước này. |
| `read_guardrail_context` | Rỗng | Tên đã lọc, phiên bản và nhóm biện pháp bảo vệ của guardrail đang gán cho app. |
| `read_guardrail_metrics` | Rỗng | Số request, số request bị chặn đầu vào và số request ghi nhận có lượt che PII trong 7 ngày. Tính theo app gốc của trace. Bỏ lượt hủy và cache hit. |
| `prepare_guardrail_proposal` | Rỗng | Chỉ chạy khi Admin yêu cầu đề xuất hoặc tạo draft Guardrail. Kiểm tra đủ 30 request và tín hiệu phù hợp trước khi lưu bản nháp riêng cho app. Trả mã phiên bản hoặc lý do chưa tạo. |
| `explain_policy_recommendation` | Rỗng | Bằng chứng của proposal gần nhất trong phiên và tình trạng hiện tại. Nếu chưa có proposal, dùng phạm vi model của routing policy active. |
| `decline_off_topic` | Rỗng | Phản hồi cố định cho câu hỏi ngoài Routing Policy và Guardrail Policy. Tool này không đọc dữ liệu ứng dụng. |


Tool đọc policy trả rule active, tên model và điều kiện fallback. Với model được nêu, phần bằng chứng đếm trace hard đã thử model trong mẫu bảy ngày. Tool metrics ghi bộ lọc, tỷ lệ lỗi và độ phủ chi phí, độ trễ.

Chat tối đa ba lần gọi model mỗi lượt. Lần đầu dùng tool choice `required`, các lần sau dùng `auto`. Khi không có tool hợp lệ hoàn tất, trả `status=no_tool` và `outcome=no_tool`. `outcome` còn có `proposal_ready`, `no_signal`, `blocked`, `answered`, `tool_error` và `model_unavailable`. `reason` ghi mã khi không đủ tín hiệu hoặc đang vướng điều kiện. Lượt lưu từ trước có thể thiếu `outcome`. Lỗi gọi model trả trạng thái rõ, proposal đã có vẫn đọc được. Một lượt gặp lỗi tool trả `200` với `status=tool_error`, ghi lượt vào phiên và có thể tiếp tục chat. Lỗi xảy ra ngoài vòng tool nhả claim để client retry cùng key. Trước khi hiện thẻ, backend kiểm lại app, proposal và base hiện tại. LLM không được trả một proposal ID chưa có, tự điền số đo hoặc đổi diff đã được kiểm. Backend lưu proposal đủ schema và render UI từ dữ liệu có kiểu. Backend dựng câu trả lời từ kết quả tool.

API chat trả `latency_ms` và `cost_usd` cho Admin. Tổng chi phí là null nếu một lần gọi thiếu usage hoặc giá. Mỗi lần gọi lưu model ID, thứ tự, finish reason, trạng thái, thời gian, token, chi phí và tên tool. Telemetry cùng phạm vi actor/app và vòng đời của session. Dữ liệu này được ghi riêng với F04.

## 3. Thử nghiệm và quyết định final

| Method và path sau prefix app | Input | Kết quả |
| --- | --- | --- |
| `POST /routing-experiments` | App ở path, B policy ID/version và held-out run ID, thời hạn, assignment unit, tỷ lệ B, cap, eligibility, bộ chỉ số và ngưỡng. | Tạo manifest draft. A được lấy từ policy active có hiệu lực. |
| `POST /routing-experiments/{id}/start` | Idempotency key, confirm, manifest version và lý do. | Phê duyệt thử riêng. Kiểm actor, live opt-in theo app/môi trường, scope và held-out B. Gate thiếu/hết hạn/lệch trả `409`. |
| `POST /routing-experiments/{id}/stop` | Lý do và idempotency key. | Chặn cấp B mới. Giữ audit và hiệu lực idempotency. |
| `GET /routing-experiments/{id}` | Phân quyền app. | Manifest, trạng thái, A/B theo assignment và snapshot phục vụ, sample ratio, coverage, metrics, lý do dừng hoặc chưa kết luận. |

Gateway chỉ đọc manifest đã duyệt. Khi thử đang chạy, tạo assignment trước provider dispatch và giữ trường `assigned_arm` độc lập với `served_arm`, `served_policy_version` và `served_config_hash`. Mọi attempt thuộc request giữ nguyên attribution. Khi không thể reserve cho B, ghi lý do và dùng bộ chọn active theo F01. Các trường trace mới nullable để dữ liệu cũ vẫn đọc được. Cache bypass thống nhất cả hai nhánh khi fixture hoặc live pilot được chọn.

Thử live chỉ nhận request xác thực bằng Gateway key và yêu cầu app có opt-in. Với `assignment_unit=request`, Gateway băm ID request do server tạo với ID thử nghiệm. `eligible_key_ids` có thể bỏ trống để mọi Gateway key đang hiệu lực của app tham gia. Với `assignment_unit=gateway_key`, Gateway băm ID key đã xác thực với ID thử nghiệm. Chế độ này cần danh sách key và đủ key phân biệt theo tỷ lệ gán và cỡ mẫu. Start kiểm mọi ID được nêu trong danh sách còn hiệu lực và thuộc app. Playground và traffic ngoài danh sách dùng policy active và không có attribution A/B. Fixture chỉ dùng ID request và danh sách key rỗng.

`results.assignment_unit` là đơn vị dùng để đếm mẫu và phát hiện SRM. `results.warnings` chứa `request_unit_shared_clients` với live theo request vì một client có thể vào cả hai nhánh. Cảnh báo này độc lập với `results.inconclusive`.

Khi Admin chốt, dashboard dẫn tới endpoint kích hoạt F03 hiện có. Báo cáo A/B và quyết định live không thay thế held-out evidence khi gọi endpoint kích hoạt.

## 4. Cảnh báo và UI

Các event F04 giữ nguyên cửa sổ ngưỡng, thêm trạng thái gửi phân kênh cho Platform Admin. Mỗi destination là reference có kênh cố định và allowlist cấu hình phía server. Chỉ gửi app, loại cảnh báo, thời gian, số đo có coverage, ngưỡng và link đã xác thực. Webhook/SMTP secret nằm ở backend. Status gửi không cần xuất hiện ở API công khai.

Admin đọc `GET /admin/applications/{application_id}/alert-deliveries` và `GET /admin/applications/{application_id}/alert-destinations`. Admin bật hoặc tắt đích bằng `PATCH /admin/applications/{application_id}/alert-destinations` với `channel`, `destination_ref` và `enabled`.

Trong Policies, Admin chọn app trước khi mở chat. Thẻ proposal có nguồn, trước/sau, trạng thái kiểm, đo được/ước tính và hai thao tác rõ ràng. Mở experiment cho thấy scope, cap, cỡ mẫu và trạng thái. Ô alert ghi hiện trạng gửi theo từng kênh, rút gọn thông tin lỗi và hỗ trợ màn hình hẹp. View cho AI Engineer tiếp tục dùng quyền đọc F04 hiện hành, các thao tác quản trị ở trên dành cho Platform Admin. [Hợp đồng F01–F05](../../../docs/Contracts.md)
