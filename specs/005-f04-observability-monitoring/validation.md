# Hồ sơ nghiệm thu F04

**Mốc kiểm tra** — Nhánh `codex/005-f04-observability-monitoring`, commit `32a5a93`, ngày 17/11/2026. Hồ sơ ghi kết quả với trace mẫu và các ca cần chạy trên tích hợp G1. T033 chờ đủ phụ thuộc trong [danh sách task](tasks.md).

## Kết quả với trace mẫu

| Kiểm tra | Kết quả |
| --- | --- |
| `python -m ruff check src/ tests/` | Đạt. |
| `python -m pytest tests/ -v` | 136 ca đạt, gồm 28 ca API F04 cho metrics, lịch sử, trace, ngưỡng và cảnh báo. |
| `npm run lint` và `npm run build` trong `client/` | Đạt với cấu hình preview F04. |
| Overview | Ở lần duyệt UI, số request của Admin, Engineer A và Engineer B khớp API mẫu với 5, 3 và 2. Bộ lọc app/model/ngày, dữ liệu rỗng, số 0, N/A và độ bao phủ qua kiểm tra. |
| Request Traces trên Edge qua API mẫu | Mở từ Overview và Playground mẫu. Đạt các ca phân trang, lọc theo app/model/ngày/trạng thái, thành công, lỗi, fallback, hủy, số 0 và N/A. Trace ngoài quyền và mã vắng cùng trả 404. Đã kiểm tra bố cục desktop và màn hình hẹp. |
| Cảnh báo trên Edge qua API mẫu | Admin thấy 2 cảnh báo, Engineer A thấy 1, Engineer B thấy 0. Đã đối chiếu UTC, USD/ms, tạo/sửa/tắt ngưỡng, snapshot ngưỡng lúc phát, khoảng ngày rỗng và bố cục màn hình hẹp. |

Quy trình nạp dữ liệu và các URL mẫu nằm trong [hướng dẫn preview](ui-preview.md). Trace `req_001` có một request, hai lượt gọi và 470 token ở kết quả cuối. Metrics cộng 590 token của hai lượt và 0,0051 USD.

## Ca nghiệm thu tích hợp G1

| Task | Kiểm tra khi phụ thuộc sẵn sàng |
| --- | --- |
| T025 | Trên PostgreSQL dùng chung, gửi lại cùng ID và payload để xác nhận chỉ một request được lưu. Gửi cùng ID với payload khác để xác nhận từ chối. Làm lỗi khi ghi attempt và xác nhận rollback cả request. Đối chiếu cursor với các trace cùng timestamp thuộc hai app. Ghi và đọc lại latency `null` và `0` ở cả cấp request lẫn attempt. |
| T026 | Dùng token và grants thử từ F02. Xác nhận 401 khi thiếu xác thực, 403 khi Engineer quản trị ngưỡng và cùng phản hồi 404 cho trace ngoài quyền hoặc chưa tồn tại. Đối chiếu phạm vi Dashboard, lịch sử và cảnh báo với Engineer A, Engineer B và Admin. |
| T027 | Nạp hai phiên bản giá F03 của cùng model. Đối chiếu attempt ngay trước và đúng mốc đổi giá. Xác nhận attempt cũ giữ giá tại lúc dispatch, giá hoặc usage thiếu trả null và usage đo được bằng 0 giữ nguyên. |
| T028 | Gọi Gateway và Playground thật ở bốn ca success, error, fallback và cancelled. So ID trong API metadata, header và trace. Xác nhận trace đọc được ngay sau response khi có kết quả HTTP. Với ca hủy, tra trace theo ID tương quan của lượt gọi. Đối chiếu thứ tự lượt, policy, usage, app scope và metadata đã lọc. |
| T029 | Nối kết quả F05 có khóa model/app và nhãn nguồn. Xác nhận Engineer chỉ thấy điểm đúng phạm vi và UI hiển thị N/A khi thiếu nguồn phù hợp. |
| T031–T032 | Dùng [chính sách production đã duyệt](plan.md#t030--chính-sách-production-đã-duyệt) và cơ sở dữ liệu thử. Chạy các ca biên bên dưới khi có migration và job. |
| T033 | Chạy toàn bộ pytest, lint, production build và luồng Gateway → Playground → Trace, Overview và cảnh báo trên trình duyệt với quyền thật của hai vai trò. |

### Ca biên theo chính sách T030

| Ca | Kỳ vọng |
| --- | --- |
| Cửa sổ 08:00–09:00 UTC, job được gọi trước 09:10 | Cửa sổ còn trong thời gian chờ. |
| Request thuộc cửa sổ, trace ghi lúc 09:09:59 hoặc 09:10:00 UTC | Được tính vào cửa sổ nếu đủ số đo, kể cả khi job bắt đầu sau 09:10. |
| Request thuộc cửa sổ, trace ghi sau 09:10:00 UTC | Trace vẫn xuất hiện trong lịch sử và metrics trong thời hạn lưu. Kết quả cảnh báo của cửa sổ đã chốt được giữ nguyên. |
| Job đánh giá cùng phạm vi, ngưỡng, phiên bản và đầu cửa sổ hai lần | Chỉ có một cảnh báo nếu vượt ngưỡng. |
| Trace và cảnh báo đạt mốc 30 ngày UTC | Job dọn trace cùng attempts và cảnh báo hết hạn. Các bản ghi mới hơn mốc giữ lại theo chính sách. |
| Khôi phục snapshot thử | Áp dụng retention trước khi mở API và đối chiếu quyền đọc theo app. Snapshot đến hạn 7 ngày được loại theo chính sách backup. |
