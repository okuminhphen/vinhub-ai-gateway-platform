# Kiểm chứng triển khai 010

Worktree feature dùng commit `0b4c15b` trên `origin/develop bcac9b2`. API đọc F04 hiện có chuẩn hóa bằng chứng theo app và version, phát lại ngân sách timeout bằng RequestBudget F01 và trả tối đa năm trace ID mỗi nhóm. Endpoint đọc được giữ lại. Các luồng lưu proposal dùng cùng bộ phân tích và tạo draft qua F03.



## Kết quả theo luồng

| Luồng | Bằng chứng |
| --- | --- |
| Chat và memory | LLM giả gọi tool để đổi fallback hard. Câu hỏi tiếp theo dùng cùng phiên và thấy trace ID của proposal. Chi phí thiếu xuất hiện riêng với dự trù F01. Phiên và proposal cách ly theo actor hoặc app tương ứng. |
| HITL | Hai Admin cùng quyết định cho một proposal chỉ tạo một draft. Retry cùng key trả cùng quyết định. Preference đổi hoặc catalog đổi làm proposal cũ. Bootstrap dựa trên mẫu global có hiệu lực và kết quả validate chặn model bị tắt. |
| Worker UTC | Hai worker cùng kỳ không tạo bản ghi thứ hai. Claim sau hết hạn loại trừ owner cũ. Không có lượt gọi LLM. Chỉ app đã bật preference lịch được phân tích. |
| A/B | Live từ chối app chưa opt-in. Trial fixture thiếu held-out bị từ chối. Trial fixture có gate ghi riêng nhánh gán và nhánh thực thi, bypass cache, chặn cấp B khi chi phí chạm cap và dùng lại A. Báo cáo cảnh báo SRM và thiếu mẫu. |
| Cảnh báo | Cửa sổ thiếu cost không tạo alert. Hai kênh tạo hai delivery, chạy lại không tạo trùng. Lỗi trong transaction cuộn lại alert và outbox. Slack 429 tôn trọng thời gian chờ, timeout mất xác nhận và lease hết hạn hiện trạng thái ambiguous. |

## Kiểm tra

- `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 và Redis cô lập đạt **1.421 passed, 1 skipped**. Ca bỏ qua là benchmark cache Q9 tùy chọn. Ca bổ sung kiểm bootstrap thiếu mẫu, catalog thay đổi, model bị tắt và lỗi model chat đạt **1 passed** khi chạy riêng trên PostgreSQL 17 cô lập.
- `python scripts/check_local.py --only docs,lint`, `npm run lint`, `npm run build`, `npm run test:routes` và `npm run test:evaluations` đạt. Hai suite frontend có 8 và 15 ca.
- Browser Edge dùng API fixture kiểm chọn app, chat, bảng trước/sau, xác nhận draft, xem A/B, trạng thái email/Slack và bố cục 410 px. Admin đã duyệt preview ngày 04/12/2026.
- Đo HTTP Gateway trên cùng fixture với 12 request mỗi cấu hình. A/B tắt có p50 **102,0 ms** và p95 **241,8 ms**. A/B bật có p50 **138,3 ms** và p95 **326,3 ms**. Đây là số đo trên máy local với provider giả, dùng để quan sát phần tăng do truy vấn và ghi attribution.
- Các phép kiểm trên dùng provider và adapter giả. A/B live, chất lượng A/B từ nguồn chấm ngoài và việc giao thông báo đến đích thật chưa có bằng chứng vận hành. [Quickstart](quickstart.md)
