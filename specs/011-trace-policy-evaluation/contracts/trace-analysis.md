# Contract dự kiến · F04/F05

Dùng xác thực Management API và error contract hiện có. Mọi truy vấn có app bắt buộc. Dùng UTC và cửa sổ dạng [bắt đầu, kết thúc). Trả 401 khi thiếu phiên, 404 cho app hoặc báo cáo ngoài quyền, 403 cho hành động cần Admin, 422 cho tham số không hợp lệ. Không trả nội dung prompt, response hoặc credential.

## US1 · Báo cáo chẩn đoán

`GET /api/v1/metrics/trace-diagnostics?application_id=…&end=…&window_hours=1` cho Admin hoặc kỹ sư có quyền đọc app. `end` bắt buộc có timezone. `window_hours` nhận 1 hoặc 24, mặc định 1. Baseline liền trước. `groups` gồm stage, model/provider, tín hiệu, tỷ lệ, chênh lệch, số request ảnh hưởng/được cứu, trạng thái và tối đa 5 trace mẫu. Hai cửa sổ dùng chung thời điểm chốt đọc. Lấy tối đa 5.000 trace mỗi cửa sổ và đọc thêm một dòng để biết có bị cắt. Dữ liệu được giới hạn theo `F04_RETENTION_DAYS` ngay ở truy vấn.

Stage `classifier`, `primary`, `fallback`, `guardrail`, `unknown` dựa trên metadata quan sát. Chỉ ghi `fallback` khi có bằng chứng đi dự phòng. Trace mô phỏng hiển thị riêng và loại khỏi mẫu số lỗi provider. `increased` cần đủ độ phủ, ít nhất 20 quan sát mỗi cửa sổ, ít nhất 3 lỗi hiện tại, tăng ít nhất 5 điểm phần trăm và gấp ít nhất 2 lần nền, bỏ điều kiện gấp đôi khi nền bằng 0. Khi dữ liệu trong retention nhưng ít lượt dùng `insufficient_sample`. Khi cửa sổ bị cắt hoặc không xác nhận được độ phủ lịch sử dùng `incomplete_data`. Hàng đầy đủ còn lại dùng `below_threshold`.

## US2 · Mô phỏng metadata

`POST /api/v1/admin/evaluations/trace-simulations` chạy tính toán chỉ đọc. Body gồm `application_id`, `from`, `to`, `baseline_policy_version`, `candidate_policy_version`, `scenario`. Tối đa 24 giờ, 500 trace, chỉ một app. Policy phải thuộc đúng app. Đối chiếu version trace với snapshot gốc. Tập bị cắt trả `incomplete_data` và không công bố delta. Hai kịch bản dùng cùng tập trace cố định và giao ca có dữ liệu theo từng metric.

- `reprice` giữ chuỗi lượt thực tế và thời gian thực tế. Tính input/output token theo phiên bản giá của snapshot ứng viên tại cuối cửa sổ. Ghi phiên bản giá và thời điểm hiệu lực. Nếu snapshot không đủ giá cho lượt cần tính, ghi thiếu dữ liệu.
- `stop_after_primary_failure` cắt các lượt dự phòng đã gọi sau lỗi lượt chính khi thay đổi tương thích với hai snapshot. Baseline giữ toàn bộ lượt. Ứng viên giữ classifier, lượt chính và các chi phí còn lại tương ứng. Độ trễ ước tính bằng thời gian request gốc trừ tổng thời gian của các lượt bỏ, giả định các lượt tuần tự và phần thời gian còn lại giữ nguyên. Thiếu thời gian, không xác nhận tuần tự hoặc tổng bị trừ lớn hơn request thì loại khỏi đối chiếu độ trễ.
- Giữ các chi phí quan sát được, kể cả classifier. Chỉ tính cost giả định cho lượt có usage và giá đủ để tính. Lượt giá trị 0 đã đo phân biệt với usage chưa ghi. Cost trả tổng trên các ca ghép cặp. P95 dùng nearest-rank trên cùng giao ca có số đo. Quality trả `null`.
- Mọi kết quả kèm số ca dự kiến, đủ dữ liệu theo metric, nguồn, lý do loại và giả định. Model hoặc thứ tự chưa quan sát trả trạng thái thiếu bằng chứng cho ca đó. Hai kịch bản chỉ hỗ trợ thay đổi đã mô tả.

## US3 · Báo cáo có đo chất lượng

`POST /api/v1/admin/evaluations/trace-benchmarks/cohorts` đăng ký manifest có một app, dataset/version/content hash F05, mỗi case một trace cùng app, mã ghi nhận duyệt và hạn sử dụng. Chỉ Admin được đăng ký dựa trên phê duyệt của chủ dữ liệu. Hai lần đăng ký nội dung giống nhau trả cùng manifest. `DELETE /api/v1/admin/evaluations/trace-benchmarks/cohorts/{cohort_id}` thu hồi, giữ audit và chặn so sánh có lineage sau khi thu hồi. Endpoint chạy benchmark F05 dùng manifest còn hiệu lực cho dataset production đã đăng ký, kiểm lại quyền và phê duyệt trước khi dispatch live.

`GET /api/v1/admin/evaluations/trace-benchmarks/compare?application_id=…&report_a=…&report_b=…` cho Admin. Kiểm mỗi báo cáo qua F05, quyền app, trạng thái manifest và sự tương thích của bộ ca. Chỉ gắn nhãn production-derived khi manifest có hiệu lực. Đối chiếu hai kết quả router với cùng cặp `case_id` và `repetition`. Áp dụng điều kiện hiện hành của Pareto cho benchmark đo. Trả metric, độ phủ, trạng thái Pareto, lý do loại và danh sách ca có chất lượng giảm hoặc tín hiệu an toàn. Kiểm scope từng trace trước khi gắn liên kết. Trường hợp nguồn hết retention hiển thị `unavailable`.

Frontend dùng Overview cho US1. Hai luồng F05 nằm ở Evaluations. Nhãn hiển thị gồm `Đo thực tế`, `Ước tính`, `Chưa đo`, `Thiếu mẫu` và `Thiếu dữ liệu`. Sau triển khai cập nhật [System Contracts](../../../docs/Contracts.md) và caller TypeScript trong cùng thay đổi.
