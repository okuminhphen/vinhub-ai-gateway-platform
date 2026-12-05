# Mô hình dữ liệu

## TraceDiagnosticReport · US1

Tính từ `RequestTrace` và `RequestAttempt` trong scope một app. `current` và `baseline` là hai cửa sổ UTC liền nhau theo quy tắc [contract](contracts/trace-analysis.md), lưu trạng thái độ phủ và số trace đọc. Không ghi báo cáo vào DB.

- `group` gồm stage, provider/model ID có thể trống nếu thiếu metadata, mã tín hiệu, và loại mẫu số `attempt` hoặc `request`.
- `current` và `baseline` mỗi bên có `denominator`, `events`, `rate` có thể trống khi mẫu số 0. `delta_pp` trống nếu một tỷ lệ không xác định.
- `affected_requests` và `recovered_requests` đếm ID duy nhất trong nhóm của cửa sổ hiện tại. `trace_ids` tối đa 5 ID đang được phép đọc.
- `status` thuộc `increased`, `below_threshold`, `insufficient_sample`, `incomplete_data`. `stage=unknown` vẫn có thể đếm tín hiệu request đã xác nhận.

## TracePolicyComparison · US2

Đọc một tập trace từ app, hai snapshot policy khác nhau thuộc app đó và một kịch bản `reprice` hoặc `stop_after_primary_failure`. Ghim thời điểm đọc và sắp tập theo thời gian rồi ID để kết quả có thể đối chiếu trong cùng snapshot dữ liệu.

- Mỗi nhóm đo lưu `eligible`, `expected`, giá trị gốc và ứng viên và danh sách lý do thiếu. Các số đối chiếu luôn dùng cặp ca đủ dữ liệu cho metric đó.
- Cost và p95 có nguồn `observed` hoặc `estimated`. `quality` là `null` khi chỉ có metadata. Provider/price ID, thời điểm giá và lý do loại là dữ liệu kiểm chứng.
- Mã loại ca gồm `UNOBSERVED_ROUTE`, `UNSUPPORTED_CHANGE`, `MISSING_USAGE`, `MISSING_TIMING`, `EXCLUDED_TRACE` và `SNAPSHOT_MISMATCH`.

## ApprovedTraceCohort · US3

Một manifest gắn một app với một `dataset_id`/version/content hash F05. Mỗi liên kết giữa `case_id` và `trace_id` thuộc app đó. Một tập dùng tối đa một liên kết nguồn trên mỗi ca. Trace ID lưu ở metadata nội bộ, tách khỏi nội dung case. Manifest có mã ghi nhận phê duyệt từ chủ dữ liệu, Admin ghi nhận, thời điểm duyệt, mục đích, hạn hiệu lực và dấu thu hồi tùy chọn. Chỉ `approved` còn hiệu lực được dùng cho luồng so sánh có nhãn production. Trạng thái `expired` hoặc `revoked` chặn liên kết và báo cáo so sánh mới, kể cả đọc lại cùng truy vấn. Trace hết hạn hiện `unavailable` và giữ quyền truy cập theo báo cáo F05 còn hiệu lực nếu manifest vẫn hợp lệ.

## MeasuredPolicyComparison · US3

Hai báo cáo F05 loại benchmark, hai cấu hình router khác nhau và cùng manifest, dùng chung các điều kiện đo đã ghim. Cặp hợp lệ xác định bởi `case_id` và `repetition`. Kết quả có summary chi phí, điểm và p95, trạng thái Pareto của từng policy và danh sách case suy thoái có liên kết còn quyền đọc. Đo quality theo rubric F05. Chỉ ghi chất lượng suy giảm ở mức case khi hai phía có điểm hợp lệ.
