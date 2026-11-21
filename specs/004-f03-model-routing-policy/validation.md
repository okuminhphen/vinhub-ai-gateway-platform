# Nghiệm thu F03 Models & Policies

Nhánh `codex/f03-models-policies` bắt đầu từ `develop` tại `a8674e7`. Hai màn Admin dùng lại bố cục đã duyệt ở `codex/f03-admin-gateway`. Các entry point Gateway, classifier, prompt router, Playground và adapter demo nằm ở phiên bản `develop` đã xác minh.

## Nghiệm thu độc lập

- **Models và Policies.** Edge chạy frontend production build, FastAPI và PostgreSQL 17. Admin tạo một provider, hai model có giá và một draft qua UI. Sau khi khởi động lại tiến trình backend, UI đọc lại provider, hai model, lịch sử giá và draft. Validate trên UI hiển thị lỗi theo trường khi thiếu tuyến mặc định hoặc nguồn chất lượng. AI Engineer bị chặn khi mở trực tiếp hai màn Admin.
- **Catalog và version.** Test PostgreSQL xác minh lưu nhiều bản giá và chọn đúng bản ở mốc UTC, giá giữ đúng ID trong snapshot, chỉnh draft sinh version mới và đọc lại được lịch sử sau restart. API bác khóa nhập trực tiếp, gồm Gemini `AQ.`. Audit lưu metadata và bỏ `secret_ref`.
- **Validation và phân quyền.** Test PostgreSQL xác minh các lỗi về model tắt, thiếu giá và fallback không tồn tại, thiếu ba tuyến mặc định và `constraints.quality_floor`. Admin quản lý toàn hệ thống. Engineer xem dữ liệu trong app được cấp và nhận HTTP 403 khi gọi API quản trị.
- **Activate và rollback.** Fixture kiểm tra PASS, FAIL, thiếu evidence, sai version/hash, hết hạn, sai tập dữ liệu và thiếu xác nhận. Các ca từ chối giữ nguyên active và audit. Hai lần activate đồng thời để lại một active và lịch sử nối tiếp. Khi ghi audit thất bại, PostgreSQL hủy cả cập nhật active lẫn ghi lịch sử.

## Lệnh kiểm tra

- `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` · 518 đạt.
- `uvx ruff check src/ tests/` · đạt.
- `npm run lint` và `npm run build` trong `client/` · đạt.

## Còn chờ tích hợp production

Policies hiển thị cổng đóng khi chưa có nguồn F05 production. Fixture PASS bị từ chối bởi resolver production. F05 cần cung cấp profile đã duyệt, kho evidence có thể kiểm tra revoke trong giao dịch và nguồn chất lượng có provenance. Mục thử kết nối trên Models chờ tích hợp provider. [Hợp đồng bàn giao cho F01 và F05](contracts/integration.md)
