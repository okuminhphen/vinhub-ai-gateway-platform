# Preview F05 — Evaluation và báo cáo được chia sẻ

**T030 đã duyệt phương án Lịch sử.** Mockup dùng dữ liệu fixture và minh họa hai vai trò. Evaluation là mục cấp cao của sidebar Platform Admin, ngay sau Request Traces theo wireframe G1. AI Engineer mở báo cáo đã chia sẻ từ ứng dụng được cấp quyền.

| Phương án | Evaluation · Platform Admin | Báo cáo được chia sẻ · AI Engineer |
| --- | --- | --- |
| **So sánh** | Hiện cấu hình và bảng Fixed Model / Intelligent Routing ngay đầu. Nhóm tác vụ và case làm rõ các số đo bên dưới. | Mở thẳng bảng so sánh của app, rồi xem nhóm và chi tiết case. |
| **Điều tra** | Đặt bảng case cạnh chi tiết lượt gọi và model trả lời, theo mẫu Request Traces của F04. Bảng so sánh ở dưới. | Giữ bảng/chi tiết cùng bố cục, giới hạn case và tổng hợp theo app. |
| **Lịch sử** | Chọn lượt chạy ở cột trái và đọc kết quả ở cột phải. MVP dùng các run ID đã biết trong phiên vì API hiện có chưa liệt kê lịch sử run. | Cột trái giữ ngữ cảnh của báo cáo đang mở. Chi tiết và số đo của app nằm bên phải. |

**Đề xuất Điều tra** để nối cách đọc case với Request Traces trong F04. Với nhu cầu đọc chênh lệch tổng hợp trước, chọn So sánh.

## Cách xem

- Chuyển phương án bằng bộ chọn ngay dưới preview. Dùng **Màn hình mẫu** để xem Admin hoặc Engineer. Đây là bộ chọn của mockup, quyền thật lấy từ định danh phía server.
- Ở màn Admin, thử trạng thái xếp hàng, đang chạy, hoàn tất, lượt chạy lỗi và gate thiếu dữ liệu. Gate fixture hiển thị p95 đo được trong 3/4 cặp, chưa đủ coverage cho kết luận đạt.
- Trong bảng case, chọn `dev_1` để xem `model_strong` timeout trước khi `model_balanced` trả lời. `dev_2` có latency **0 ms**. `dev_4` có latency **N/A**. Engineer của `app_001` chỉ có `dev_1` và `dev_2`.
- Chọn **Đã thu hồi** ở màn Engineer để kiểm tra thông báo 404 dùng chung. Màn báo cáo cấp app có quyền đọc và export trong đúng phạm vi app.

## Quy ước dùng lại từ F04

Sidebar SmartRoute, nền sáng, tông xanh, header, panel và bảng theo giao diện đã duyệt. Bố cục bảng/chi tiết xếp dọc khi màn hình hẹp. Các phương án giữ nguyên dữ liệu, đơn vị, nguồn và coverage. Chi phí đo được một phần vẫn có mẫu số. Màn Admin giữ vai trò quản lý, còn màn Engineer giới hạn thao tác theo quyền được chia sẻ.

- [Bố cục F04 đã duyệt](../005-f04-observability-monitoring/ui-preview.md)
- [Wireframe S6](../../docs/g1/Wireframe_UI_Flow.md#s6--evaluation--benchmark-f05--admin-only)
- [Hợp đồng API F05](contracts/evaluation-api.md)
