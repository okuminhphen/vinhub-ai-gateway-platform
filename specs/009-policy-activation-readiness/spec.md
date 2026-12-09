# Đặc tả F03-09 — Kiểm tra điều kiện kích hoạt policy

**Ngày** 2026-12-04 · **Phạm vi** G1 · [Đặc tả F03](../004-f03-model-routing-policy/spec.md)

## Kịch bản và kiểm thử

### US1 — Biết vì sao policy chưa thể kích hoạt (P1)

Platform Admin mở một phiên bản trên màn Policies và thấy tình trạng hiện tại cùng bước tiếp theo. Với cấu hình lỗi, Admin thấy các trường cần sửa. Với cấu hình hợp lệ, Admin biết cần chạy hồi quy hay nhập mã lượt chạy đã có. Khi mã được kiểm tra, màn hình phân biệt bằng chứng thiếu, không khớp, không đạt, hết hạn hoặc đã thu hồi.

**Nghiệm thu**

1. Mở một draft hợp lệ chưa chọn lượt hồi quy. Màn hình hướng dẫn chạy hồi quy hoặc nhập mã, và nút kích hoạt bị khóa.
2. Kiểm tra cấu hình lỗi hoặc bằng chứng bị chặn. Màn hình hiển thị lý do cụ thể và bước xử lý tương ứng.
3. Kiểm tra bằng chứng đủ điều kiện. Màn hình báo phiên bản có thể kích hoạt và bật ô xác nhận. Nút kích hoạt chỉ bật sau khi Admin xác nhận.
4. Sau khi kiểm tra thành công, bằng chứng hết hạn hoặc catalog thay đổi. Hệ thống yêu cầu kiểm tra hoặc chạy lại tùy nguyên nhân và không đổi phiên bản active.
5. AI Engineer không truy cập được chức năng kiểm tra điều kiện dành cho Admin.

### Trường hợp biên

- Phiên bản đã active hoặc mã lượt chạy đổi khi đang xem.
- Bằng chứng production chưa được cấu hình, lượt chạy chưa hoàn tất hoặc báo cáo dùng dữ liệu mẫu.
- Lượt kiểm tra lỗi mạng. Admin có thể thử lại và cần kết quả hợp lệ trước khi xác nhận.

## Yêu cầu

- **FR-01 (F03-08, F03-09)** Dùng các kiểm tra kích hoạt hiện hành cho đúng phiên bản và lượt hồi quy được chọn. Trả về lý do đầu tiên đang chặn thao tác.
- **FR-02 (F03-09)** Việc kiểm tra chỉ đọc. Phiên bản active, lịch sử kích hoạt và audit chỉ đổi khi Admin xác nhận và áp dụng thành công.
- **FR-03 (F03-09, F03-10)** Luồng ghi tiếp tục kiểm tra cấu hình và bằng chứng trong giao dịch kích hoạt hoặc khôi phục. Admin vẫn phải xác nhận.
- **FR-04 (F03-09)** Màn hình hiển thị trạng thái và hành động tiếp theo. Vô hiệu hóa kết quả cũ khi đổi phiên bản, đổi mã hồi quy hoặc bằng chứng hết hiệu lực.
- **FR-05 (F03-09)** Chỉ Platform Admin được kiểm tra điều kiện kích hoạt.

### Dữ liệu chính

Phiên bản policy, lượt hồi quy F05 và kết quả kiểm tra tại thời điểm yêu cầu. Kết quả đủ điều kiện có thời hạn theo bằng chứng. Kết quả bị chặn có lý do và chi tiết trường cấu hình khi có.

## Tiêu chí thành công

- Các tình huống trong kịch bản cho đúng trạng thái và nút thao tác trên màn hình.
- Mọi lượt kiểm tra giữ nguyên active và lịch sử. Thay đổi sau lượt kiểm tra vẫn bị phát hiện khi kích hoạt.
- Truy cập trái quyền bị từ chối.

## Giả định

Tính năng nằm trong phạm vi duyệt trực tiếp của G1. A/B, shadow và hàng chờ duyệt nằm ngoài phạm vi lần này.
