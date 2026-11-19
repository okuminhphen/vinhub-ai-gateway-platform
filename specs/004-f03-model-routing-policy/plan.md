# Plan triển khai F03 — Model & Routing Policy Management

**Mốc lập plan** 2026-11-19 · `develop` tại `373ae08` · **Phụ trách** Hoàng

[Spec F03](spec.md) · [PRD G1](../../docs/g1/PRD.md#f03-model--routing-policy-management) · [Tích hợp G1](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật)

## Tóm tắt

F03 có FastAPI cho catalog, policy version, validate và activation/rollback. API dùng kho theo tiến trình và cổng gate mặc định chưa cấu hình. Dùng các bảng hiện có để lưu catalog và phiên bản. Sau đó nối nguồn snapshot và giá cho F01/F04/F05, thêm màn Admin S5 và triển khai kích hoạt có gate và audit.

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
2. **US1 — Catalog.** Dùng `src/api/admin_policy.py`, `src/services/catalog.py` và kho dự kiến `src/services/postgres_policy_store.py`. Bàn giao giá theo thời điểm dispatch và màn catalog cho Admin.
3. **US2 — Policy.** Dùng `src/services/policy.py` và `src/models/policy.py` cho validate và immutable version. Cấu hình thử local gắn một app cho F01 T022. Sau khi chốt scope và fingerprint, nối active, candidate và baseline cho F01 T023, F05 T036.
4. **US3 — Activation.** Dùng `src/services/activation.py`, cổng evidence thật F05 và bảng bổ sung sau khi chốt scope. Thử đồng thời, rollback khi audit lỗi, đổi active và xem lịch sử ở S5. Evidence thật được nghiệm thu cùng F05 T043–T044.

Tệp dự kiến bổ sung nằm trong `src/services/`, `migrations/`, `client/src/` và `tests/`. Phối hợp với F01/F02 trước khi sửa startup và AppShell.

## Hồ sơ thiết kế

[Nghiên cứu](research.md) · [Mô hình dữ liệu](data-model.md) · [Hợp đồng tích hợp](contracts/integration.md) · [Quickstart](quickstart.md) · [Danh sách task](tasks.md)
