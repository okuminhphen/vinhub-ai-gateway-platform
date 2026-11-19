# AIP-01 — AI Agent Gateway

**Product Brief · P-135**

## Bài toán

Ứng dụng nội bộ thường gắn cứng một model, tự quản lý API key và xử lý lỗi. Tác vụ đơn giản dễ tốn chi phí, còn tác vụ khó có thể dùng model thiếu khả năng. Team cần một điểm kiểm soát chung và số liệu để so sánh lựa chọn.

## Giải pháp

Ứng dụng gọi một Gateway API. LLM nhỏ xác định loại tác vụ, độ khó và độ tin cậy. Gateway dùng policy để chọn trong ít nhất ba model qua nhiều nhà cung cấp, fallback có giới hạn và ghi trace. AI Engineer quản lý app được cấp quyền. Platform Admin quản lý toàn hệ thống.

## Năm tính năng

- **F01 · Auto Routing.** Chọn model theo policy chi phí, độ trễ và chất lượng kỳ vọng. Che PII trước mỗi lượt gọi ra ngoài.
- **F02 · Application Integration.** Tạo app, cấp và thu hồi Gateway key, thử prompt trong Playground. Provider key lưu ở server.
- **F03 · Models & Policy.** Quản lý catalog, giá, fallback và phiên bản. Đổi hoặc khôi phục policy production cần regression PASS đúng cấu hình và Admin xác nhận.
- **F04 · Observability.** Tra request, model, fallback, token, chi phí, độ trễ và chất lượng có nguồn. Cảnh báo khi vượt ngưỡng.
- **F05 · Evaluation.** So sánh Fixed Model và Intelligent Router trên cùng tập test, theo chất lượng, chi phí và độ trễ. Dùng tập held-out để kiểm định thay đổi policy.

## Nghiệm thu

Demo hai vai trò, một app gọi Gateway thật, một ca timeout dẫn tới fallback và một trace đọc được theo quyền app. Báo cáo benchmark kiểm chứng giả thuyết giảm chi phí ở mức chất lượng chấp nhận được. Minh họa chặn thay đổi khi regression FAIL và áp dụng khi PASS có Admin xác nhận.

[PRD chi tiết](PRD.md) · [Wireframe](Wireframe_UI_Flow.md) · [Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md)
