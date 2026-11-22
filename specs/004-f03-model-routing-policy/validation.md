# Nghiệm thu F03 Models & Policies

Ngày nghiệm thu 2026-11-21. Nhánh `codex/f03-models-policies` lấy `5bf58a3` làm mốc đối chiếu. Base `origin/develop` tại `a8674e7`.

## UI và quyền

- **Models.** Admin tạo provider và ba model bằng Edge trên frontend production build. Admin đổi tên, endpoint và tham chiếu secret của provider, sửa context limit của model và thêm giá có thời gian hiệu lực UTC. Sau khi khởi động lại tiến trình FastAPI, UI đọc lại đúng tên provider, model đã sửa và cả hai bản giá. Khóa tổng hợp trong môi trường backend không xuất hiện trong UI, phản hồi API quản trị hay audit. API từ chối nhập khóa thô dạng Gemini `AQ.` và không trả lại giá trị đã gửi.
- **Policies.** Admin tạo draft với ba mức độ khó và lưu đúng thứ tự fallback. Validate xác nhận cấu hình ban đầu hợp lệ. Test thiết lập bản active bằng fixture ngoài tiến trình backend. Admin sửa qua UI để tạo version mới, giữ bản active ở version cũ. Sau khi restart, UI còn hiển thị riêng cả hai version, lỗi `constraints.quality_floor` và trạng thái cổng F05 đóng.
- **AI Engineer.** Sidebar ẩn hai mục Admin. Mở trực tiếp cả hai màn bị chặn. API trả 403 khi Engineer sửa policy dù biết ID.

## PostgreSQL 17 và consumer

| Trạng thái trước khi chạy | Kết quả |
| --- | --- |
| Schema test mới | Startup áp dụng 001–003. Catalog, bảng giá, draft và audit còn sau restart. Lịch sử migration và checksum giữ nguyên khi startup lần hai. |
| Schema test từ `develop` với 001/002, user/app/key F02 và catalog demo đã seed | Startup thêm migration `003_f03_active_and_audit.sql`. Hai migration trước giữ nguyên checksum và thời điểm áp dụng. App/key, model, giá và snapshot demo còn nguyên. F03 đọc catalog hiện có và tạo draft tiếp nối sequence. Snapshot demo vẫn được đọc qua luồng demo hiện có. |

- **F01.** Reader active ưu tiên bản của app rồi dùng global. App chưa có policy, bị tắt hoặc không tồn tại trả `None`. Tuyến theo task được ưu tiên, task thiếu tuyến riêng dùng `default` cùng độ khó. Việc nối reader vào Gateway thuộc F01 T023.
- **F05.** Reader trả ứng viên theo cặp policy ID/version. Thay endpoint/tham chiếu, metadata model hay lịch giá tạo fingerprint khác khi lưu version mới. Bản ứng viên cũ giữ hash, revision và lịch sử giá cũ. Lịch sử giá ghim ID bản giá và đổi giá ngay tại mốc UTC. [Hợp đồng và ví dụ consumer](contracts/integration.md)
- **Gate.** Các ca PASS/FAIL, sai version/hash, hết hạn, thiếu xác nhận, rollback, ghi đồng thời và lỗi audit chạy qua PostgreSQL. Nguồn fixture chỉ dùng trong test. API mặc định và resolver production từ chối dùng fixture để kích hoạt.

## Lệnh kiểm tra

| Lệnh | Kết quả |
| --- | --- |
| `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm | 520 đạt |
| `uvx ruff check src/ tests/` | Đạt |
| `npm run lint` trong `client/` | Đạt |
| `npm run build` trong `client/`, với `NEXT_PUBLIC_API_BASE_URL` trỏ FastAPI thử nghiệm | Đạt |
| Kiểm thử Edge headless với production build, FastAPI và PostgreSQL | Đạt luồng UI, restart và phân quyền |

## Còn chờ tích hợp production

F01 T023 nối Gateway vào reader active. F05 cần profile production đã duyệt, evidence held-out có thể kiểm tra revoke trong giao dịch và nguồn chất lượng có provenance. Cổng activate/rollback đang đóng ở cấu hình mặc định. Nút thử kết nối trên Models chờ tích hợp provider. Nghiệm thu lần này dùng dữ liệu tổng hợp trên PostgreSQL 17 test.
