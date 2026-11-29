# Plan triển khai F03 — Model & Routing Policy Management

**Mốc lập plan** 2026-11-19 · `develop` tại `373ae08` · **Phụ trách** Hoàng

[Spec F03](spec.md) · [PRD G1](../../docs/g1/PRD.md#f03-model--routing-policy-management) · [Tích hợp G1](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật)

## Tóm tắt

F03 có hai màn Admin Models và Policies. FastAPI lưu catalog, giá, policy version, active, lịch sử và audit vào PostgreSQL. F03 cung cấp snapshot active cho F01 và snapshot đúng ứng viên cho F05. Chờ nguồn evidence production để mở cổng kích hoạt. [Hợp đồng bàn giao](contracts/integration.md)

## Bối cảnh kỹ thuật

| Hạng mục | Phương án |
| --- | --- |
| Backend, lưu trữ | Python 3.11, FastAPI, psycopg, PostgreSQL và startup migration trong `src/db.py`. Giữ kho in-memory cho test. |
| Client | Next.js tại `client/`, dùng AppShell và phiên F02, theo [wireframe S5](../../docs/g1/Wireframe_UI_Flow.md#s5--models--routing-policy-f03--admin-only). |
| Phân quyền | Admin quản lý catalog/policy và xác nhận đổi active. Engineer chỉ đọc dữ liệu được phép theo app. Server giải tham chiếu secret khi gọi provider. |
| Kiểm thử | pytest với fixture, PostgreSQL schema thử riêng cho persistence/concurrency. Lint, build và kiểm tra UI bằng hai vai trò. |
| Phạm vi | F03-01–10. Kiểm tra snapshot ổn định cho request đang chạy và lấy lịch sử giá đúng UTC. Ngưỡng hiệu năng và profile theo quyết định team. |

## Kiểm tra nguyên tắc

- **I và II.** Giữ ba story của spec, dùng API FastAPI và kiểu dữ liệu thống nhất với client. Các bên review snapshot, giá và evidence trước khi nối consumer.
- **III.** Kích hoạt hoặc khôi phục production cần evidence held-out đúng cấu hình và xác nhận của Admin. Ghi active, lịch sử và audit trong cùng giao dịch.
- **IV.** Mỗi story có test độc lập. Fixture chạy không gọi provider. Test PostgreSQL giữ ca từ chối quyền, bằng chứng sai, lỗi commit và race.
- **V.** Lưu tham chiếu secret, giới hạn dữ liệu theo app và giữ trường nhạy cảm ngoài snapshot, response và audit. F01 kiểm tra egress/PII trước mỗi dispatch.

Các nguyên tắc tiếp tục áp dụng sau thiết kế chi tiết. Quyết định chưa chốt được ghi ở [research](research.md) và có task theo dõi.

## Thiết kế và thứ tự

1. **Nền dùng chung.** Dùng hợp đồng hiện có và [thiết kế DB](../../docs/Database_Design.md). Review định danh, scope và thứ tự migration với F01/F02/F04/F05. Lưu dữ liệu qua adapter PostgreSQL và dùng service hiện có làm điểm vào.
2. **US1 — Catalog.** Dùng `src/api/admin_policy.py`, `src/services/catalog.py` và kho `src/services/postgres_policy_store.py`. Bàn giao giá theo thời điểm dispatch và màn catalog cho Admin.
3. **US2 — Policy.** Dùng `src/services/policy.py` và `src/models/policy.py` cho validate và immutable version. Cấu hình thử local gắn một app cho F01 T022. Xuất reader active theo phạm vi và candidate theo cặp ID/version. F01 và F05 nối các reader theo hợp đồng bàn giao.
4. **US3 — Activation.** Dùng `src/services/activation.py`, cổng F05 và migration 003 cho một active theo scope. Thử đồng thời, rollback khi audit lỗi, đổi active và xem lịch sử ở S5. Evidence thật được nghiệm thu cùng F05 T043–T044.

Tệp dự kiến bổ sung nằm trong `src/services/`, `migrations/`, `client/src/` và `tests/`. Phối hợp với F01/F02 trước khi sửa startup và AppShell.

## F03-11 — Xác minh provider và model

1. Giữ các endpoint ghi catalog của F03. Thêm adapter probe với danh sách endpoint/tham chiếu cố định, TLS, thời gian chờ và không theo chuyển hướng. Dùng probe danh sách model cho provider và gọi sinh văn bản giới hạn token với prompt tổng hợp cho model. Chuyển lỗi upstream thành mã nội bộ và lỗi theo trường.
2. Migration bổ sung `verified_at` nullable cho provider/model. Catalog ghi lần xác minh thành công cùng thao tác lưu và audit. Lấy endpoint/tham chiếu từ provider đã lưu khi gọi model. Thay đổi binding đặt lại trạng thái model. Metadata xác minh không tham gia fingerprint snapshot hoặc kiểm tra catalog runtime. Validate thêm điều kiện cho các bản chưa từng áp dụng. Khi khôi phục bản lịch sử vẫn chạy đủ regression gate và Admin confirmation.
3. Duyệt preview Models theo `client/AGENTS.md`, tái sử dụng form/bảng hiện có, thêm trạng thái xác minh và cho Admin thử lại lỗi tạm thời. Giữ hai màn Models và Policies.
4. Nghiệm thu qua pytest với PostgreSQL, HTTP fixture cho OpenAI/Gemini, browser preview, Ruff, frontend lint và build. Ghi riêng kết quả fixture và provider thật.

### F03-11 · Chọn model từ provider

Dùng lại adapter List Models của probe để tải lựa chọn sau khi Admin chọn provider đang bật và đã xác minh. Chỉ chiếu ID hợp lệ, giữ khóa và payload lỗi ở backend. Lựa chọn từ danh sách đi qua cùng luồng xác minh, giá và giới hạn token như nhập ID thủ công.

## Cổng hồi quy cho cấu hình runtime

Thêm `safety_rules.py` vào fingerprint của `ActiveRoutingSettings`. `runtime_drift.py` đọc policy active, lần kích hoạt và bằng chứng F05 trong cùng giao dịch, không ghi dữ liệu và không nằm trên đường xử lý request. Gọi lúc khởi động trong `src/main.py` và ở hai API đọc trạng thái trong `src/api/admin_policy.py`. Không cần migration. [Yêu cầu](spec.md#f03-09-f03-10--cổng-hồi-quy-cho-cấu-hình-runtime)

## Hồ sơ thiết kế

[Nghiên cứu](research.md) · [Mô hình dữ liệu](data-model.md) · [Hợp đồng tích hợp](contracts/integration.md) · [Quickstart](quickstart.md) · [Danh sách task](tasks.md)
