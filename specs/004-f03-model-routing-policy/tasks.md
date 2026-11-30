# Tasks — F03 Model & Routing Policy Management

[Spec](spec.md) · [Plan](plan.md) · [Hợp đồng](contracts/integration.md) · [Quickstart](quickstart.md)

## Phase 1 — Chuẩn bị

- [x] T001 Rà API, UI S5 và các ca có sẵn trong `src/api/admin_policy.py`, `client/AGENTS.md` và `tests/test_api/test_admin_policy.py`. Ghi vào `quickstart.md` cách chạy fixture và DB thử.
- [ ] T002 Chốt định danh và quyền sở hữu phần dùng chung với F01/F02/F04/F05 trong `contracts/integration.md`. Phối hợp thứ tự file mới trong `migrations/` với lead.

## Phase 2 — Nền chung

- [x] T003 Tách giao diện kho trong `src/services/policy_store.py`, giữ kho test hiện có và thêm khung adapter PostgreSQL tại `src/services/postgres_policy_store.py` dùng `src/db.py`. Kiểm tra cùng hành vi đọc/ghi và kết nối DB thử qua `tests/fixtures/postgres.py`.

## Phase 3 — US1 Quản lý provider và model (P1)

**Kiểm tra độc lập.** Admin tạo model và giá, khởi động lại vẫn đọc được. Engineer chỉ thấy trường công khai và model trong scope đã xác nhận.

- [x] T004 [US1] Viết test PostgreSQL trong `tests/postgres/test_f03_catalog.py` và bổ sung các ca API về quyền, DTO đã lọc và model tắt trong `tests/test_api/test_admin_policy.py`.
- [x] T005 [US1] Nối provider/model/price vào `src/services/postgres_policy_store.py` và `src/services/catalog.py`. Giữ tên provider duy nhất, `kind` là `internal` hoặc `external`, trạng thái `active` hoặc `disabled`, `UNIQUE(provider_id, model_name)` và `context_limit` nullable, lớn hơn 0 khi có giá trị. Chỉ lưu `secret_ref`.
- [x] T006 [US1] Bàn giao giá theo `dispatched_at` UTC qua `ModelSnapshot.price_at()`. Test PostgreSQL kiểm tra đổi giá đúng mốc và giữ ID bản giá cho F04/F05.
- [x] T007 [US1] Nối catalog PostgreSQL vào trang `/models` đã duyệt. Xác minh tạo provider/model từ UI và đọc lại sau khi khởi động lại backend.

## Phase 4 — US2 Tạo và kiểm tra policy (P1)

**Kiểm tra độc lập.** Tạo draft ba mức độ khó, báo lỗi với model tắt, sửa draft sinh version mới. Đọc candidate giữ nguyên active. Đọc active qua API yêu cầu quyền trên app.

- [x] T008 [US2] Kiểm thử lưu phiên bản, validate model/fallback và draft giữ nguyên active trong `tests/test_api/test_admin_policy.py` và `tests/postgres/test_f03_catalog.py`.
- [x] T009 [US2] Nối lưu policy draft ở `src/services/policy.py` và `src/services/postgres_policy_store.py`. Giữ `routing_policy_versions.version` là PK và `seq` duy nhất, > 0. Validate đủ `easy`, `medium`, `hard` theo task type, fallback không trùng và ứng viên còn khả dụng.
- [x] T010 [US2] Sau khi có app từ F02 T023, dùng các bảng từ `migrations/001_f02_f03.sql` để nạp provider, model, bản giá và policy version cho đúng một app IT Helpdesk. Chạy lại thao tác nạp với cùng cấu hình giữ nguyên định danh. Cấp snapshot local cho F01 theo [plan T022](../002-f01-prompt-routing/plan.md#demo-local-với-một-model-thật), với ba nhãn trỏ cùng model và tối đa một lượt dispatch. Kiểm tra ID model và policy version khớp FK trace trong `migrations/002_f04_traces.sql`, từ chối app khác và ghi cách nạp trong `quickstart.md`. Chỉ dùng snapshot này ở chế độ thử local. Luồng activate/rollback production tiếp tục theo US3.
- [x] T011 [US2] Cấp reader active một lần mỗi request cho F01 và reader ứng viên theo cặp policy ID/version cho F05. Ghim catalog revision và lịch sử giá. Ghi scope, fingerprint và baseline trong hợp đồng bàn giao.
- [x] T012 [US2] Giữ trang `/policies` đã duyệt, validate theo trường và hiển thị active riêng với draft.

## Phase 5 — US3 Kích hoạt và rollback (P1)

**Kiểm tra độc lập.** PASS đúng binding và Admin confirm mới đổi active. Các ca sai hoặc thiếu evidence giữ nguyên trạng thái. Hai Admin đồng thời chỉ để lại một active trên mỗi scope, audit khớp với version thật.

- [x] T013 [US3] Sau khi chốt scope ở T011, tạo migration mới trong `migrations/` cho active/lịch sử/audit. Ghi thiết kế ràng buộc một active theo scope trong `docs/Database_Design.md`. Giữ FK tới snapshot và dùng metadata audit đã lọc.
- [x] T014 [P] [US3] Kiểm tra restart, đồng thời, giữ active khi evidence sai và rollback giao dịch khi audit lỗi qua PostgreSQL. Kiểm tra report đã thu hồi và từ chối fixture trong resolver production qua test tích hợp F05.
- [x] T015 [US3] Nối kho evidence production và profile PhungAPP vào `F05GateProvider`. Test PostgreSQL kiểm expected binding, tính hợp lệ của evidence và thay đổi active trong giao dịch. Bằng chứng v18 live đã đọc lại bằng `GateResolver` trên PostgreSQL development với đúng fingerprint. [Test F03](../../tests/postgres/test_f03_catalog.py) · [Kết quả v2](../006-f05-evaluation-optimization/validation.md) · [PR #36](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/36)
- [ ] T016 [US3] **Một phần đã kiểm chứng.** Màn Policies nối Run Regression sang Evaluation, API có đường production gate và hiển thị được evidence lưu ngoài API. Lượt v18 live hoàn tất qua `src.manage_regression`. Còn chờ biên bản thao tác Run Regression từ Policies qua API trên profile live. [Test API và PostgreSQL](../../tests/postgres/test_evaluation_postgres.py) · [Hồ sơ nghiệm thu](../../docs/g1/acceptance.md)

## Phase cuối — Nghiệm thu

- [ ] T017 Hoàn tất nghiệm thu live với F05 T044 và F01 T023. T043 đã có v18 PASS. Admin xác nhận v18 trên màn Policies và kiểm điều kiện quay về v15 theo [runbook](../../docs/g1/acceptance.md).
- [x] T018 Nghiệm thu độc lập F03 bằng UI, migration mới/nâng cấp, snapshot consumer và toàn bộ suite. Ghi lệnh, kết quả và phụ thuộc production trong `validation.md` và `contracts/integration.md`.

## Phase bổ sung — F03-11 Xác minh catalog

- [x] T019 Cập nhật tiêu chí nghiệm thu F03, spec, plan, API contract và luồng Models trước khi sửa code.
- [x] T020 Thêm probe chính thức OpenAI/Gemini, phân loại lỗi an toàn, xác minh provider trước khi lưu và kiểm tra quyền Admin.
- [x] T021 Gọi thử model, lưu metadata PostgreSQL, kiểm tra cấu hình/verification trong draft và giữ nguyên tuyến active, fingerprint và cổng F05.
- [x] T022 Duyệt preview và nối luồng xác minh trong Models, gồm các bản ghi cũ và retry.
- [x] T023 Kiểm thử qua PostgreSQL, trình duyệt, Ruff, frontend lint/build và ghi nghiệm thu fixture/provider thật.

- [x] T024 Nối danh sách model của provider đã xác minh vào form Models. Kiểm tra OpenAI/Gemini, lỗi tạm thời và quyền Admin, đồng thời giữ bước gọi thử và lưu.

## Thứ tự và chia việc

T001–T003 mở đường cho US1, rồi US2 dùng catalog. Bàn giao T010 để F01 thử một model local; US3 dùng hợp đồng T011 và evidence F05. Sau khi chốt scope và contract, T013 có thể đi cùng T014 vì migration và test ở các file riêng. F04 có thể chuẩn bị consumer giá ở T006 và F05 chuẩn bị adapter snapshot ở T011. Các task cùng sửa API, AppShell hoặc migration cần thống nhất trước khi merge.
