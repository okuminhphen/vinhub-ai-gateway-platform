# Feature Specification: F04 — AI Gateway Observability & Monitoring

**Created** 2026-11-16 · **Status** Bản dự thảo để team duyệt

AI Engineer theo dõi các app được cấp quyền. Platform Admin theo dõi toàn hệ thống và cấu hình ngưỡng cảnh báo. [PRD G1](../../docs/g1/PRD.md#f04-ai-gateway-observability--monitoring) · [Hợp đồng tích hợp](../001-aip-01-gateway/feature-map.md)

## User Scenarios & Testing

### Story 1 — Theo dõi metrics theo app và model (P1)

Engineer chọn khoảng thời gian, app và model để xem số request, tỷ lệ thành công/lỗi, usage, chi phí, latency và chất lượng khi có nguồn đánh giá. Admin xem tổng thể hoặc lọc theo cùng tiêu chí. Kiểm thử riêng bằng fixture hai app, hai model và mốc đổi giá; đối chiếu thống kê với dữ liệu gốc và kiểm tra không rò dữ liệu app khác qua bộ lọc.

### Story 2 — Truy vết một kết quả routing (P1)

Từ Request History hoặc mã request ở Playground, người dùng mở chi tiết để thấy classification, policy version, model ưu tiên/thực thi, thứ tự các lượt, lỗi hoặc timeout, lý do fallback và số liệu khi có. Dùng fixture gồm một success, một lỗi và một fallback. Truy cập trực tiếp mã request của app ngoài phạm vi phải bị từ chối.

Lịch sử và chi tiết hiển thị tên ứng dụng, tên model ưu tiên, model trả kết quả và model ở từng lượt fallback. API giữ ID cho bộ lọc và dùng tên hiện tại trong danh mục theo phạm vi được đọc. Khi thiếu tên, giao diện ghi rõ tên chưa có. Lịch sử và chi tiết nằm trên hai hàng riêng ở mọi kích thước màn hình, với lịch sử ở trên.

KPI lỗi và fallback mở lịch sử đã lọc theo phạm vi Overview. Lịch sử phân biệt mã lỗi request với trạng thái và mã lỗi lượt gọi để tìm được request thành công nhờ fallback sau khi provider chính timeout.

### Story 3 — Cảnh báo vượt ngưỡng (P2)

Admin đặt ngưỡng chi phí và độ trễ theo phạm vi và cửa sổ đo đã cấu hình. Dashboard hiển thị cảnh báo và số liệu khi vượt ngưỡng. Engineer xem cảnh báo của app được cấp quyền. Kiểm thử với dữ liệu dưới, bằng và trên ngưỡng cho từng chỉ số.

### Edge Cases

- Phân biệt cửa sổ không có request, giá trị đo được bằng 0 và request có dữ liệu thiếu. Hiển thị `N/A` khi thiếu giá, usage, latency hoặc nguồn chất lượng tương ứng. Nếu chỉ tổng hợp được một phần, thể hiện phạm vi dữ liệu tính được.
- Trace mặc định chỉ lưu metadata cần thiết. Trace không lưu key, provider credentials hoặc PII chưa che. Nếu chính sách cho phép lưu nội dung prompt/response, dữ liệu phải được che trước khi ghi lưu trữ.
- Một request logic có thể có nhiều lượt gọi model. Metrics request không đếm fallback thành request mới, trong khi lượt có usage tính được vẫn được quy về đúng model và giá hiệu lực.
- Lượt gọi classifier của F01 là lượt gọi phụ (`auxiliary_calls`) của request. Chi phí và token của request gồm cả lượt này, theo cùng cách F05 tính chi phí eval. Lượt phụ không thuộc chuỗi fallback, không đổi model ưu tiên, model trả kết quả hay tỷ lệ fallback. Giá classifier lấy từ cấu hình F01 (`F01_CLASSIFIER_PRICE_*`, hoặc `LIVE_DEMO_CLASSIFIER_PRICE_*` ở demo local) và được ghi cùng trace. Breakdown theo model có dòng riêng cho model classifier. Model classifier không thuộc catalog F03 nên breakdown provider xếp nó vào nhóm không xác định. Langfuse nhận chi phí classifier qua `cost_details` do Gateway đã tính.

### Cờ an toàn trong trace

- Trace có `safety_flags`, danh sách cờ an toàn của request, mặc định rỗng. Giá trị cho phép là allowlist ở backend, bắt đầu với `prompt_injection`. Giá trị ngoài allowlist bị từ chối trước khi ghi; giá trị lặp được gộp. Trace ghi trước migration 014 có danh sách rỗng.
- F01 điền giá trị khi phát hiện. F04 lưu trong `requests.safety_flags` và chỉ nhận mã cờ, không nhận nội dung prompt hay đoạn khớp.
- Khi vận hành xóa app và routing policy riêng của app, Request Traces vẫn cho phép lọc theo app nhận hoặc app gốc, mở Request ID cũ và đọc model, phiên bản policy, thời gian và từng lượt gọi trong thời hạn lưu trace. Engineer giữ quyền đọc lịch sử của app đã được cấp trước khi xóa, Admin xem lịch sử toàn hệ thống.
- `GET /api/v1/requests?safety_flag=prompt_injection` lọc lịch sử, áp dụng cùng phạm vi app, bộ lọc và cursor như các bộ lọc khác. Giá trị ngoài allowlist trả 422.
- Chi tiết trace hiển thị “Cờ an toàn” cạnh “Số mục PII đã che”. Danh sách rỗng hiển thị “Không ghi nhận”, không khẳng định request đã được kiểm tra an toàn.

### Routing có đáng không

`GET /api/v1/metrics/summary` trả thêm các trường sau, trên cùng bộ lọc và phạm vi app.

- `classifier_cost_usd` — tổng phí các lượt gọi phụ (`auxiliary_calls`), là một phần của `total_cost_usd`; `classifier_cost_coverage` ghi số lượt có phí trên tổng. Giá trị 0 chỉ khi có request và không có lượt phụ nào. Có lượt mà thiếu hết giá, hoặc cửa sổ rỗng, trả null.
- `routing_distribution` — số request theo cặp (`difficulty`, model trả kết quả); thiếu phân loại hoặc chưa có kết quả giữ null.
- `cost_comparison` — so chi phí thật của routing với “luôn dùng một model”. Tham số tùy chọn `compare_model_id` chọn model; bỏ trống thì lấy model đắt nhất (giá hiệu lực bình quân mỗi token trên các request so được) trong số model sinh xuất hiện trong bộ lọc, và `is_default` true. `candidate_model_ids` liệt kê các model đó.
- Request so được là request không phải cache hit, thành công, có usage của lượt trả lời, có đủ chi phí mọi lượt gọi, và model được so có giá hiệu lực tại thời điểm dispatch lượt trả lời. `estimated_cost_usd` = token thật của lượt trả lời × giá đó, không gồm classifier hay fallback. `actual_cost_usd` = toàn bộ chi phí của đúng các request đó, gồm classifier và fallback. `coverage` ghi số request so được trên số request không qua cache. Không có request so được thì cả hai tổng là null, không phải 0.
- `estimated` và `ignores_output_token_difference` luôn true: đây là ước tính, chưa tính việc model khác sinh số token đầu ra khác.
- Overview hiển thị ô “So với luôn dùng <model>” (chọn được model), dòng “trong đó classifier” dưới ô chi phí và biểu đồ phân bố độ khó → model.

## Requirements

| Mã PRD | Yêu cầu chức năng |
| --- | --- |
| `F04-01`, `F04-02`, `F04-03` | Tổng hợp toàn hệ thống cho Admin, theo app cho người có quyền, và breakdown theo model. Có bộ lọc thời gian/app/model; hiển thị request, tỷ lệ thành công/lỗi, token input/output/total, tổng và trung bình chi phí, latency trung bình/p50/p95, phân bố model, tỷ lệ fallback và chất lượng khi có nguồn phù hợp. |
| `F04-04`, `F04-05` | Lọc và xem lịch sử request cùng chi tiết trace theo mã request. Trace thể hiện classification, model/policy version, dữ liệu chi phí/latency nếu có và quá trình fallback hoặc lỗi. Backend áp dụng quyền app cho cả danh sách, chi tiết và thống kê. |
| `F04-06`, `F04-07`, `F04-08` | Tính chi phí từ token và bảng giá F03 theo thời điểm/model, ghi thời gian xử lý và kết quả ở cấp request/lượt gọi khi có dữ liệu, ghi nhận lỗi provider và fallback. Điểm chất lượng lấy từ F05 hoặc nguồn đánh giá đã cấu hình. |
| `F04-09`, `F04-10` | Admin cấu hình ngưỡng chi phí/độ trễ, người có quyền xem cảnh báo vượt ngưỡng trong Dashboard. Cảnh báo ghi loại chỉ số, giá trị đo, ngưỡng và phạm vi liên quan. |

**Dữ liệu chính** gồm Gateway Request, Routing Attempt, Request Trace, Metrics Summary, Alert Threshold và Alert. F04 sở hữu schema thu/đọc trace; F01 ghi sự kiện và F03/F05 cung cấp giá và chất lượng.

## Success Criteria

- Với tập fixture cố định, Dashboard, History và Trace khớp số request, lỗi, model, token, chi phí, latency, fallback và policy version. Bộ test có giá đổi theo thời gian và trường hợp dữ liệu thiếu.
- Ca kiểm thử hai app chứng minh Engineer không xem được metrics, cảnh báo, history hoặc trace của app ngoài quyền; Admin xem được tổng hợp và chi tiết.
- Với cùng cửa sổ đo, vượt ngưỡng chi phí hoặc độ trễ tạo cảnh báo trong đúng phạm vi. Dữ liệu chưa có nguồn không xuất hiện dưới dạng chi phí hoặc điểm chất lượng bằng 0.

### Tiêu chí nghiệm thu PR 1

- Overview mở với bảy ngày UTC gồm hôm nay. KPI, biểu đồ, cảnh báo, request gần đây và drill-down dùng cùng bộ lọc. Truy vấn API cũ bỏ trống ngày vẫn giữ cửa sổ mở.
- Biểu đồ ngày có request, chi phí ước tính, token, tỷ lệ lỗi và p95. Ngày không có request có số request bằng 0 và số đo khác là `N/A`. Ngày có số đo bằng 0 giữ giá trị 0. Khi thiếu một phần, hiển thị độ bao phủ, giữ cùng quy tắc tổng hợp của KPI.
- Breakdown provider tính theo provider của từng lượt gọi, gồm cả lượt lỗi và fallback, dựa trên catalog PostgreSQL. Request logic tính một lần trong tổng chung. Kiểm thử Admin và Engineer đối chiếu hình, API và PostgreSQL.
- Nghiệm thu job trên PostgreSQL test theo T030. Chạy lại cửa sổ đã đánh giá không tạo cảnh báo trùng. Retention dọn trace cùng attempts và alert hết hạn, giữ dữ liệu còn hạn.
- Đối chiếu ID Playground, Trace, Overview và Langfuse cho ca tổng hợp dùng provider thật khi có quyền. Chỉ xác nhận Langfuse thật sau khi thấy trace trên instance thật. Ghi riêng kết quả collector loopback và sự cố collector.

## Assumptions

- Team chốt cửa sổ, cách tính percentile/phân bố model và retention khi lập plan. Dashboard, lịch sử và chi tiết theo [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md). Cảnh báo G1 hiển thị trên Dashboard.
