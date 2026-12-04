# Checklist chất lượng đặc tả tối ưu routing policy theo app

**Purpose** Xác nhận đặc tả đủ rõ để lập plan và tasks.  
**Created** 2026-12-04  
**Feature** [spec.md](../spec.md)

## Content Quality

- [x] Đặc tả mô tả hành vi và phạm vi nghiệp vụ. Thiết kế lưu trữ, API và thư viện nằm trong plan.
- [x] Giá trị của từng lượt thao tác cho Admin được nêu rõ.
- [x] Người đọc có thể theo dõi sáu luồng mà không cần đọc mã nguồn.
- [x] Các mục bắt buộc được điền.

## Requirement Completeness

- [x] Các quyết định rollout chưa chốt có mặc định live tắt và không chặn nghiệm thu bằng fixture.
- [x] Yêu cầu có hành vi kiểm thử được và gắn với scope một app.
- [x] Tiêu chí thành công có kết quả quan sát hoặc số đo.
- [x] Mỗi story có bài kiểm tra độc lập, kể cả khi dùng fixture làm đầu vào.
- [x] Có tình huống thiếu dữ liệu, proposal cũ, quyền sai, chạy trùng, gate hết hạn và lỗi vận chuyển thông báo.
- [x] Phạm vi là FR-011 sau G1. Policy toàn hệ thống và tự kích hoạt nằm ngoài pilot.
- [x] Ghi rõ phụ thuộc F01, F03, F04, F05 và điều kiện thử thật.

## Feature Readiness

- [x] Chat, HITL, preference, worker, A/B và cảnh báo được truy vết từ story tới yêu cầu và tiêu chí thành công.
- [x] Có thứ tự MVP đề xuất và duyệt trước, đủ đường để triển khai toàn bộ feature.
- [x] Chỉ số sample, latency và cost có yêu cầu kiểm và cách báo khi thiếu.

## Notes

- Bật thử thật là quyết định vận hành cần Admin duyệt trên app, giới hạn và đúng snapshot. Cấu hình mặc định nghiệm thu dùng fixture.
