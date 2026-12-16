# Tasks — F02 Application, API Key & Playground

[Spec](spec.md) · [Plan](plan.md) · [Contracts 3.1](../../docs/Contracts.md)

Quy ước: mỗi task xong → chạy kiểm tra → **1 commit** → push lên `feature/f02-app-apikey-playground`. `[P]` = làm song song được.

## Phase 1 — Chuẩn bị

- [x] T001 Chạy baseline `pytest tests/` và `npm.cmd --prefix client run lint`, ghi kết quả. Thêm `AUTH_SECRET` placeholder vào `.env.example`.

## Phase 2 — Nền tảng

- [x] T002 Tạo `src/models/f02.py`: `User`, `Application`, `ApplicationMember`, `ApiKey`, `CallerContext` và schema request/response theo Contracts 3.1.
- [x] T003 [P] Tạo `src/core/errors.py`: envelope lỗi mục 2.1 (`UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `CONFLICT`, `SCHEMA_VALIDATION_ERROR`...) và `x-request-id`.
- [x] T004 [P] Tạo `src/applications/auth.py`: hash mật khẩu scrypt, ký/xác thực token HMAC có hạn.
- [x] T005 Tạo `src/applications/service.py`: repository in-memory + seed (Admin, Engineer A, Engineer B, app mẫu) và hàm kiểm tra quyền read/manage/playground.

## Phase 3 — US1 Đăng nhập và quản lý application

**Kiểm thử độc lập**: hai Engineer + một Admin; A truy cập app B bằng ID đều nhận `404`.

- [x] T006 [P] [US1] Viết test login đúng/sai, `auth/me`, chưa đăng nhập, token hết hạn trong `tests/test_f02/test_auth.py`.
- [x] T007 [P] [US1] Viết test CRUD app và ngoài phạm vi trong `tests/test_f02/test_applications.py`.
- [x] T008 [US1] Implement `POST /auth/login`, `GET /auth/me`, dependency `get_current_user` trong `src/applications/deps.py` và `src/applications/api.py`, gắn router vào `src/main.py`.
- [x] T009 [US1] Implement `GET/POST /applications`, `GET/PATCH /applications/{id}` theo quyền (người tạo tự nhận quyền, Admin thấy tất cả).

## Phase 4 — US2 Cấp key và tích hợp Gateway

**Kiểm thử độc lập**: tạo key → reload chỉ thấy metadata → thu hồi → `resolve_key` từ chối, provider 0 lượt.

- [x] T010 [P] [US2] Viết test key: plaintext một lần, list không có `key`, thu hồi 204, thu hồi ngoài phạm vi, app disabled, log không chứa key trong `tests/test_f02/test_keys.py`.
- [x] T011 [US2] Implement tạo key (hash + prefix) và `GET /applications/{id}/keys`.
- [x] T012 [US2] Implement `DELETE /keys/{id}` (tra app của key trước khi kiểm quyền) và `resolve_key(raw_key) -> CallerContext` cho Gateway, từ chối key sai/thu hồi/app tắt.
- [x] T013 [US2] Thêm trang hướng dẫn tích hợp: endpoint Gateway + ví dụ curl với key mẫu (F02-05) trong response chi tiết app hoặc FE.

## Phase 5 — US3 Playground

**Kiểm thử độc lập**: routing adapter giả lập; ngoài phạm vi → `404` và adapter 0 lượt.

- [x] T014 [P] [US3] Viết test Playground (thành công, fallback, app tắt `409`, ngoài phạm vi, lỗi provider giữ envelope) trong `tests/test_f02/test_playground.py`.
- [x] T015 [US3] Tạo `src/applications/playground.py` với `RoutingPort` + adapter giả lập từ fixture F01.
- [x] T016 [US3] Implement `POST /applications/{app_id}/playground`: validate body, dựng `CallerContext`, gọi `RoutingPort`, trả schema completion + `gateway_metadata`.

## Phase 6 — Frontend

- [x] T017 [P] Dựng `AppShell`, `SidebarNav`, `Topbar`, `StatusBadge`, `DataTable`, `ConfirmDialog` theo phong cách LiteLLM trong `client/src/components/`.
- [x] T018 Tạo `client/src/lib/f02Api.ts` (API client + fixture mock) và trang `/login` (states: default, invalid, loading).
- [x] T019 Trang `/applications`: danh sách, Create App, Generate Key (modal hiện key một lần + Copy), Revoke (xác nhận), endpoint + sample curl.
- [x] T020 Trang `/playground`: chọn app, prompt, Send, `RoutingDecisionPanel` (task, difficulty, model, lý do, fallback initial → fallback, cost, latency), nút View Trace, giữ prompt khi lỗi.
- [x] T021 Nối FE với API thật, bỏ mock khi backend chạy; kiểm tra desktop + mobile cơ bản.

## Phase cuối — Nghiệm thu

- [x] T022 Chạy `ruff check .`, `pytest`, `npm run lint`, `npm run build`; đối chiếu Success Criteria trong spec; cập nhật README/quickstart F02 và (PR vào `develop` chưa mở, chờ trưởng nhóm).

## Tích hợp PostgreSQL và Gateway thật

- [x] T023 Hướng dẫn khởi tạo Admin và Engineer local trong `quickstart.md`. Dùng `PostgresApplicationStore.add_user` để hash mật khẩu, đọc `AUTH_SECRET` từ cấu hình server và nhập mật khẩu ngoài Git. Kiểm tra login hai vai trò, Engineer tạo app và quyền được giữ sau khi khởi động lại backend. Dùng `tests/postgres/test_f02_persistence.py` cho ca lưu bền vững.
- [x] T024 Kiểm thử cấp, dùng và thu hồi key trên PostgreSQL trong `tests/test_api/test_gateway.py` và `tests/test_f02/test_playground.py`. Xác nhận key chỉ hiện đầy đủ khi tạo, key đã thu hồi hoặc app tắt bị từ chối trước dispatch. Tạo app thử và chạy Playground tại mốc F01 T022, đối chiếu request ID với F04. Bộ test tự động dùng adapter giả lập, còn ca nghiệm thu local chạy provider đã cấu hình.

## Thứ tự

Phase 1 → 2 → (3 → 4 → 5) → 6 (T017–T018 có thể bắt đầu sớm với fixture) → cuối.
