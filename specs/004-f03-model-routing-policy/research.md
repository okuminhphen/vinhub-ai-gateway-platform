# F03 — Quyết định thiết kế và điểm cần chốt

## Kho lưu

**Đề xuất.** Dùng psycopg và startup migration của G1. Tái sử dụng bảng 001 và khóa ngoại trace 002. Thêm migration khi cần metadata revision, active, lịch sử activation hoặc audit. Dùng domain validation ở service hiện có và giữ kho in-memory cho test. [Database Design](../../docs/Database_Design.md)

**Lý do.** API hiện dùng `PolicyStore` theo tiến trình. Lưu riêng ngoài FastAPI sẽ thêm công việc đồng bộ snapshot, model và giá với trace PostgreSQL.

## Snapshot, giá và bằng chứng

**Đề xuất.** Ghim snapshot cho app lúc bắt đầu request. Candidate lookup chỉ đọc. Chọn giá Decimal theo `dispatched_at` UTC và ghim ID bản giá theo attempt, lịch sử giá theo eval run. F03 dựng binding kỳ vọng từ dữ liệu có thẩm quyền. Khi Admin xác nhận, khóa scope, kiểm tra lại evidence và ghi active/lịch sử/audit trong một giao dịch.

**Lý do.** Đọc cấu hình mới nhất mỗi bước sẽ làm kết quả thay đổi khi có cập nhật đồng thời. F03 hiện dùng scope global và `config_hash` của policy. F01 nhận snapshot theo app, F05 cần revision và fingerprint của toàn cấu hình hiệu lực. [Đối chiếu T036/T040](../006-f05-evaluation-optimization/validation.md#hợp-đồng-f03-còn-thiếu-cho-t036t040)

## Điểm cần xác nhận

| Điểm | Người phối hợp | Chặn phần nào |
| --- | --- | --- |
| Model/provider thử, trần chi phí, app và cấu hình local được phép. | F01, F02, F03 và lead | Lượt gọi provider đầu tiên |
| Scope active global hay theo app, thứ tự resolve và nguồn revision model/provider, classifier/router, prompt/template, sampling/retry, safety/PII. | F01, F02, F03, F05 | Snapshot G1 và migration active production |
| Fixed Model baseline, app được phép, ánh xạ fingerprint và định danh lịch sử giá của cả run. | F03, F04, F05 | T036 |
| Held-out dataset, criteria, TTL, revoke và cách đọc bằng chứng trong giao dịch. | F03, F05 và lead | T040 và nghiệm thu activation thật |

Catalog và policy draft có thể triển khai theo các bảng đã có. Ghi các lựa chọn liên quan D01–D07 trong [plan F05](../006-f05-evaluation-optimization/plan.md#quyết-định-cần-xem-trước-triển-khai).
