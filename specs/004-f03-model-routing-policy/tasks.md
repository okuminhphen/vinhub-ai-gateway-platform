# Tasks — F03 Model & Routing Policy Management

[Spec](spec.md) · [Plan](plan.md) · [Hợp đồng](contracts/integration.md) · [Quickstart](quickstart.md)

## Phase 1 — Chuẩn bị

- [ ] T001 Rà API, UI S5 và các ca có sẵn trong `src/api/admin_policy.py`, `client/AGENTS.md` và `tests/test_api/test_admin_policy.py`. Ghi vào `quickstart.md` cách chạy fixture và DB thử.
- [ ] T002 Chốt định danh và quyền sở hữu phần dùng chung với F01/F02/F04/F05 trong `contracts/integration.md`. Phối hợp thứ tự file mới trong `migrations/` với lead.

## Phase 2 — Nền chung

- [ ] T003 Tách giao diện kho trong `src/services/policy_store.py`, giữ kho test hiện có và thêm khung adapter PostgreSQL tại `src/services/postgres_policy_store.py` dùng `src/db.py`. Kiểm tra cùng hành vi đọc/ghi và kết nối DB thử qua `tests/fixtures/postgres.py`.

## Phase 3 — US1 Quản lý provider và model (P1)

**Kiểm tra độc lập.** Admin tạo model và giá, khởi động lại vẫn đọc được. Engineer chỉ thấy trường công khai và model trong scope đã xác nhận.

- [ ] T004 [US1] Viết test PostgreSQL trong `tests/postgres/test_f03_catalog.py` và bổ sung các ca API về quyền, DTO đã lọc và model tắt trong `tests/test_api/test_admin_policy.py`.
- [ ] T005 [US1] Nối provider/model/price vào `src/services/postgres_policy_store.py` và `src/services/catalog.py`. Giữ tên provider duy nhất, `kind` là `internal` hoặc `external`, trạng thái `active` hoặc `disabled`, `UNIQUE(provider_id, model_name)` và `context_limit` nullable, lớn hơn 0 khi có giá trị. Chỉ lưu `secret_ref`.
- [ ] T006 [US1] Expose nguồn giá theo `dispatched_at` UTC từ `src/services/catalog.py` cho F04/F05. Giữ `UNIQUE(model_id, effective_from)`, định danh bản giá và Decimal hữu hạn không âm theo USD/triệu token. Đúng mốc dùng giá mới, giá/usage thiếu là `null`. Kiểm thử F04 T027 với `tests/test_services/test_observability_metrics.py`.
- [ ] T007 [US1] Nối API catalog với kho PostgreSQL trong `src/api/admin_policy.py`. Phối hợp F02 để resolve scope trước khi trả dữ liệu Engineer. Đề xuất và duyệt UI S5 theo `client/AGENTS.md`, rồi triển khai phần Catalog tại `client/src/app/(dashboard)/models-policy/page.tsx`.

## Phase 4 — US2 Tạo và kiểm tra policy (P1)

**Kiểm tra độc lập.** Tạo draft ba mức độ khó, báo lỗi với model tắt, sửa draft sinh version mới. Đọc candidate giữ nguyên active. App ngoài quyền bị chặn trước dispatch.

- [ ] T008 [US2] Kiểm thử lưu và đọc version, validate model/fallback và draft không đổi active trong `tests/test_api/test_admin_policy.py` và `tests/postgres/test_f03_policy.py`.
- [ ] T009 [US2] Nối lưu policy draft ở `src/services/policy.py` và `src/services/postgres_policy_store.py`. Giữ `routing_policy_versions.version` là PK và `seq` duy nhất, > 0. Validate đủ `easy`, `medium`, `hard` theo task type, fallback không trùng và ứng viên còn khả dụng.
- [x] T010 [US2] Sau khi có app từ F02 T023, dùng các bảng từ `migrations/001_f02_f03.sql` để nạp provider, model, bản giá và policy version cho đúng một app IT Helpdesk. Chạy lại thao tác nạp với cùng cấu hình giữ nguyên định danh. Cấp snapshot local cho F01 theo [plan T022](../002-f01-prompt-routing/plan.md#demo-local-với-một-model-thật), với ba nhãn trỏ cùng model và tối đa một lượt dispatch. Kiểm tra ID model và policy version khớp FK trace trong `migrations/002_f04_traces.sql`, từ chối app khác và ghi cách nạp trong `quickstart.md`. Chỉ dùng snapshot này ở chế độ thử local. Luồng activate/rollback production tiếp tục theo US3.
- [ ] T011 [US2] Chốt scope active, baseline, fingerprint, revisions và định danh lịch sử giá đã ghim trong `contracts/integration.md` cùng F01/F05. Sau đó nối adapter snapshot ở `src/services/policy.py` và kiểm chứng bất biến của candidate trong `tests/test_services/test_evaluation_consumers.py`. Đổi prompt/model/safety làm evidence cũ không khớp.
- [ ] T012 [US2] Thêm phần draft, validation và fallback vào màn S5 tại `client/src/app/(dashboard)/models-policy/page.tsx`. Hiển thị lỗi đủ để sửa và tách trạng thái draft khỏi active hiện hành.

## Phase 5 — US3 Kích hoạt và rollback (P1)

**Kiểm tra độc lập.** PASS đúng binding và Admin confirm mới đổi active. Các ca sai hoặc thiếu evidence giữ nguyên trạng thái. Hai Admin đồng thời chỉ để lại một active trên mỗi scope, audit khớp với version thật.

- [ ] T013 [US3] Sau khi chốt scope ở T011, tạo migration mới trong `migrations/` cho active/lịch sử/audit. Ghi thiết kế ràng buộc một active theo scope trong `docs/Database_Design.md`. Giữ FK tới snapshot và dùng metadata audit đã lọc.
- [ ] T014 [P] [US3] Thêm ca đồng thời, restart và rollback nếu audit lỗi trong `tests/postgres/test_f03_activation.py`. Mở rộng `tests/test_api/test_evaluation_activation.py` với evidence thiếu/sai/hết hạn/thu hồi, thiếu confirm và runtime revision thay đổi.
- [ ] T015 [US3] Nối cổng F05 T040 vào `src/services/activation.py`. Khóa scope, dựng và kiểm lại expected binding bằng nguồn trusted, rồi ghi active/lịch sử/audit trong một transaction. Dùng cùng điều kiện cho activate và rollback. Kiểm tra request đang chạy giữ snapshot và request mới nhận version mới trong `tests/test_api/test_gateway.py`.
- [ ] T016 [US3] Nối run regression, trạng thái PASS/FAIL, xác nhận và lịch sử vào màn S5 tại `client/src/app/(dashboard)/models-policy/page.tsx`. Thử luồng Admin và xác nhận Engineer chỉ có đường đọc theo quyền.

## Phase cuối — Nghiệm thu

- [ ] T017 Chạy `quickstart.md` với đủ ba story. Ghi nghiệm thu, bao gồm kết quả F05 T043–T044, local Playground/trace, PostgreSQL restart/concurrency và ca UI hai vai trò. Chạy `python -m pytest tests/ -v`, `npm run lint` và `npm run build`.

## Thứ tự và chia việc

T001–T003 mở đường cho US1, rồi US2 dùng catalog. Bàn giao T010 để F01 thử một model local; US3 dùng hợp đồng T011 và evidence F05. Sau khi chốt scope và contract, T013 có thể đi cùng T014 vì migration và test ở các file riêng. F04 có thể chuẩn bị consumer giá ở T006 và F05 chuẩn bị adapter snapshot ở T011. Các task cùng sửa API, AppShell hoặc migration cần thống nhất trước khi merge.
