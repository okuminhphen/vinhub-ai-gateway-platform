# AIP-01 — AI Agent Gateway

**Product Brief · P-135 · G1**

## Bài toán

Ứng dụng nội bộ thường gắn cứng model và tự tích hợp provider, quản lý key, xử lý lỗi. Tác vụ đơn giản có thể tốn chi phí cao, tác vụ khó có thể nhận kết quả kém. Team cần một Gateway dùng chung và số liệu để đánh giá cách chọn model.

## Giải pháp và người dùng

Ứng dụng gọi một Gateway API. Với `model=auto`, LLM nhỏ phân loại tác vụ và độ khó. Gateway chọn trong ít nhất ba model qua nhiều provider theo policy. **AI Engineer** tích hợp và theo dõi app được cấp quyền. **Platform Admin** quản trị model, policy và theo dõi toàn hệ thống.

## Phạm vi G1

- **F01 · Auto Routing.** Chọn model theo policy, fallback có giới hạn và che PII trước mỗi lượt gọi ra ngoài.
- **F02 · Application Integration.** Tạo app, cấp và thu hồi Gateway key, thử prompt trong Playground. Provider key lưu phía server.
- **F03 · Models & Policy.** Quản lý model, giá, fallback và phiên bản. Kích hoạt hoặc khôi phục policy production cần hồi quy đạt cho đúng phiên bản và Admin có quyền xác nhận.
- **F04 · Observability.** Tra request, model, fallback, chi phí, độ trễ và chất lượng có nguồn. Dashboard cảnh báo khi chi phí hoặc độ trễ vượt ngưỡng.
- **F05 · Evaluation.** So sánh Fixed Model và Intelligent Routing trên cùng tập test và cùng cách chấm. Kiểm định thay đổi trên tập held-out trước khi áp dụng.

## Nghiệm thu

Demo trực tuyến với hai vai trò, một app gọi Gateway, định tuyến tới ít nhất ba model và một ca timeout dẫn tới fallback có trace. Báo cáo benchmark kiểm chứng giả thuyết giảm chi phí trong mức chất lượng chấp nhận được. Demo chặn thay đổi khi hồi quy không đạt hoặc thiếu duyệt, và áp dụng khi đúng phiên bản đã đạt hồi quy và được Admin xác nhận.

[PRD chi tiết](PRD.md) · [Wireframe](Wireframe_UI_Flow.md) · [Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md)
