# Nguyên tắc phát triển P-135

Bản đề xuất để team duyệt. Các ví dụ về hành vi hiện tại nằm trong spec chung. [Spec chung của team](../../docs/team-spec.md)

## I. Spec dẫn dắt thay đổi

Mỗi tính năng có mục tiêu người dùng, đầu vào, kết quả và tiêu chí nghiệm thu kiểm tra được. Với Spec Kit, lưu yêu cầu ở `specs/<feature>/spec.md`. Nếu nhiệm vụ chưa có đủ dữ kiện, ghi câu hỏi còn mở và chỉ triển khai phần đã rõ. Dùng code và test để đối chiếu hành vi đang chạy.

## II. Trách nhiệm rõ giữa FE, BE và AI

Frontend gọi API FastAPI. Backend chịu trách nhiệm validation, HTTP và mã phiên. Agent LangGraph xử lý state, quyết định của model và thực thi tool. Khi thay đổi contract giữa các tầng, cập nhật kiểu dữ liệu, spec và test liên quan cùng thay đổi đó.

## III. Người dùng duyệt hành động rủi ro

Đưa tool rủi ro qua bước human review của graph. Chỉ thực thi nếu người dùng chọn `approve` trong cùng phiên. Kiểm tra cả nhánh `approve` lẫn `reject` bằng tool thử. Áp dụng giới hạn số vòng xử lý hiện có cho luồng agent.

Với AIP-01, thay đổi policy production cần phê duyệt của người có quyền trên đúng phiên bản ứng viên và kết quả hồi quy đạt. Kết quả hồi quy được đo trên dữ liệu held-out cho cả thay đổi routing, prompt/model và quy tắc chặn an toàn trước khi áp dụng.

## IV. Kiểm tra được bằng dữ liệu thử

Dùng pytest và LLM giả lập để kiểm tra API và LangGraph. Với thay đổi ở client, chạy lint và production build. Khi thay đổi tương tác xuyên các tầng, kiểm tra cả luồng ở trình duyệt. Ghi lại kết quả và điều kiện chưa xác minh.

## V. Cấu hình và dữ liệu vận hành

Giữ API key của model và AI logging trong cấu hình cục bộ của backend. Giữ tệp log trong thư mục đã được Git bỏ qua và dùng luồng AI logging của repo khi nộp bài.

Che PII trước mỗi lần gọi nhà cung cấp ngoài, kể cả fallback. Áp dụng quyền theo ứng dụng hoặc toàn hệ thống khi hiển thị số liệu, trace và kết quả eval.

## Cách cập nhật

Cập nhật nguyên tắc khi team chốt một thay đổi dùng chung. Giữ yêu cầu nghiệp vụ và tiêu chí nghiệm thu của từng tính năng trong spec tính năng tương ứng.

**Phiên bản** 0.2.0 · **Trạng thái** Bản đề xuất · **Cập nhật** 2026-11-15
