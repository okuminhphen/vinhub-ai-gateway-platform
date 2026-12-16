---
description: "Đầu việc triển khai FR-011 theo từng user story"
---

# Tasks: Agent tối ưu routing policy theo ứng dụng

**Input** [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [hợp đồng](contracts/api-and-tools.md) và [quickstart](quickstart.md).

**Cách đọc** `[P]` đánh dấu các task có thể làm song song sau khi đủ phụ thuộc. `[USn]` trỏ tới story trong spec. Test viết trước triển khai của từng story. Các đường dẫn tệp nằm tương đối từ gốc repo.

## Phase 1 · Setup

- [x] T001 Đối chiếu `0b4c15b` với `develop` hiện hành, giữ đường đọc không ghi state và ghi chênh lệch tái sử dụng trong `specs/010-app-policy-optimization/validation.md`
- [x] T002 Chuẩn bị hai app fixture, hai vai trò, catalog và provider stub có bộ đếm gọi LLM/Gateway trong `tests/fixtures/policy_optimization.py`

## Phase 2 · Foundational

- [x] T003 [P] Viết ca nền tảng cho lookup theo app/actor, Admin/Engineer và stale version trong `tests/postgres/test_policy_optimization.py`
- [x] T004 Tạo migration bảng preference, chat, analysis, proposal và decision theo [bất biến dữ liệu](data-model.md), gồm khóa app/kỳ UTC, unique proposal đang mở và quyết định cuối, trong `migrations/017_f05_policy_optimization.sql`
- [x] T005 [P] Khai báo kiểu request/response, lỗi và phép serialize USD theo [hợp đồng](contracts/api-and-tools.md) trong `src/models/policy_optimization.py`
- [x] T006 Thêm kho truy vấn theo app/actor và giao dịch có kiểm expected version trong `src/evaluation/adapters/postgres_advisor.py`
- [x] T007 Đăng ký route Admin scoped, response no-store và error envelope hiện có trong `src/evaluation/advisor/api.py` và `src/main.py`
- [x] T008 [P] Định nghĩa client contract có kiểu và truyền idempotency key từ Admin UI trong `client/src/lib/policy-optimization.ts`

**Checkpoint** Role, scope, trạng thái lỗi và cấu trúc DB được kiểm tra trước khi thêm luồng nghiệp vụ.

## Phase 3 · US1 — Hỏi chatbot cách tối ưu policy đang chạy (P1)

**Independent Test** — Fixture v20 trả đề xuất hard fallback sang GPT-OSS 120B. Chat tiếp giữ ngữ cảnh và phân biệt số đo với reservation.

- [x] T009 [P] [US1] Viết unit test cho timeout thật, không có ứng viên, thiếu usage và dữ liệu sai app/version trong `tests/test_api/test_app_policy_recommendations.py` và `tests/postgres/test_policy_advisor_acceptance.py`
- [x] T010 [P] [US1] Viết ca ASGI tối ưu, hỏi tiếp, timeout LLM, tool ngoài scope và message quá 4.000 ký tự trong `tests/test_services/test_policy_chat.py` và `tests/postgres/test_policy_advisor_acceptance.py`
- [x] T011 [US1] Dùng lại bộ phân tích một app với mặc định 7 ngày, tối đa 1.000 trace, cờ truncated và loại cache hit/explicit/simulated timeout trong `src/evaluation/advisor/recommendations.py`
- [x] T012 [US1] Lưu candidate và diff bất biến kèm evidence, hai nhóm tối đa 5 trace ID mỗi nhóm và fingerprint chống trùng trong `src/evaluation/advisor/service.py` và `src/evaluation/adapters/postgres_advisor.py`
- [x] T013 [US1] Thực thi tool allowlist theo app với tối đa 3 vòng/lượt, lọc PII, kiểm nguồn LLM và ghi session có TTL giới hạn trong `src/evaluation/advisor/chat.py`
- [x] T014 [US1] Nối chat POST, đọc/xóa phiên và proposal GET với idempotency theo lượt trong `src/evaluation/advisor/api.py`
- [x] T015 [US1] Dựng panel chat, thẻ trước/sau lấy từ backend, links trace và preview Admin trong `client/src/app/(dashboard)/policies/policy-advisor.tsx`

## Phase 4 · US2 — Duyệt proposal để tạo draft và quyết định kích hoạt (P1)

**Independent Test** — Tạo draft đúng một lần. Proposal cũ, bỏ qua và evidence chưa đạt không đổi active.

- [x] T016 [P] [US2] Viết test ASGI và PostgreSQL cho hai Admin, stale base/catalog/preference, retry cùng key và xung đột khác body trong `tests/postgres/test_policy_optimization.py` và `tests/postgres/test_policy_advisor_acceptance.py`
- [x] T017 [US2] Tái kiểm app, base, catalog, preference và expected version, ghi quyết định và draft F03 cùng giao dịch với lý do 10–500 ký tự trong `src/evaluation/advisor/service.py` và `src/evaluation/adapters/postgres_advisor.py`
- [x] T018 [US2] Nối endpoint decision và kết quả audit/idempotency trong `src/evaluation/advisor/api.py`. Kiểm cả create_draft và dismiss
- [x] T019 [US2] Nối tạo draft hoặc bỏ qua, trạng thái stale và link kiểm thử/kích hoạt F03 hiện có trong `client/src/app/(dashboard)/policies/policy-advisor.tsx`

**Checkpoint MVP** Hai story đầu chạy được bằng fixture từ câu hỏi tối ưu đến draft có audit và vào cổng F05 hiện có.

## Phase 5 · US3 — Tạo policy đầu tiên và nhớ preference của app (P2)

**Independent Test** — App chưa có policy và app kế thừa global nhận thẻ đúng bối cảnh. Chat hai app cách ly. Chỉ xác nhận lưu mới đổi preference.

- [x] T020 [P] [US3] Viết test tạo mới, global kế thừa, app không có lịch sử, model disabled, preference cũ và cách ly session trong `tests/postgres/test_policy_optimization.py`
- [x] T021 [US3] Tạo phiên preference version tăng, validate trần USD/p95 dương, quality floor trong [0, 1] và objective reliability/cost/latency. Khóa scope không mở rộng quyền F01/F03 trong `src/evaluation/advisor/service.py` và `src/evaluation/advisor/api.py`
- [x] T022 [US3] Tạo candidate bootstrap từ mẫu được duyệt và nguồn benchmark phù hợp, ghi giả định và diễn giải thiếu dữ liệu trong `src/policy/bootstrap.py` và nối tool trong `src/evaluation/advisor/chat.py`
- [x] T023 [US3] Hiện flow tạo mới, badge global/chưa có policy và thao tác lưu preference có xác nhận trong `client/src/app/(dashboard)/policies/policy-advisor.tsx`

## Phase 6 · US4 — Tự phân tích lịch sử theo lịch (P2)

**Independent Test** — Hai worker cùng kỳ chỉ ghi một kết quả, 0 lần gọi LLM, và kỳ sau đọc dữ liệu của version đã kích hoạt.

- [x] T024 [P] [US4] Viết test fake clock, timed lease, owner fencing, no-op, lịch retry và 0 gọi LLM trong `tests/postgres/test_policy_optimization.py` và `tests/postgres/test_policy_advisor_acceptance.py`
- [x] T025 [US4] Cài claim/finalize theo app và kỳ UTC 24 giờ, đọc cửa sổ mặc định 7 ngày, ghi lý do bỏ qua và chạy CLI analyze trong `src/evaluation/adapters/postgres_advisor.py` và `src/manage_policy_optimization.py`
- [x] T026 [US4] Tách metrics trước/sau activation, giữ scope/version và đưa kết quả thử nghiệm hợp lệ sẵn có vào lần phân tích trong `src/evaluation/advisor/recommendations.py`. Nếu chưa có US5 thì trường tham chiếu thử nghiệm rỗng
- [x] T027 [US4] Gắn job theo lịch ngoài web, opt-in pilot và lệnh vận hành vào `docker-compose.yml` và `specs/010-app-policy-optimization/quickstart.md`

## Phase 7 · US5 — Thử A/B định tuyến và xem bằng chứng (P2)

**Independent Test** — Hai snapshot đã ghim. Cùng một đơn vị giữ nhánh, một request thực thi một policy, trace ghi lỗi, dừng B khi cap/gate chạm và báo chưa kết luận khi thiếu mẫu hoặc SRM.

- [x] T028 [P] [US5] Viết test withheld gate, live opt-in, assignment/session, cap concurrent, SRM, router fallback và trạng thái thiếu mẫu trong `tests/postgres/test_routing_experiments.py` và `tests/test_services/test_routing_experiment_metrics.py`
- [x] T029 [US5] Tạo mô hình và lưu experiment, assignment, reservation với một thử chạy/app, share B 1–9.999 basis points và cap dương trong `src/models/routing_experiments.py` và `migrations/018_f05_routing_experiments.sql`
- [x] T030 [US5] Thêm API tạo/start/stop/report và kiểm held-out theo scope, version, hash, fingerprint, thời hạn và quyền thử trong `src/evaluation/experiments/api.py` và `src/evaluation/experiments/service.py`
- [x] T031 [US5] Tính assignment fixture hoặc đơn vị live đã duyệt, cấp reserve trước dispatch B bằng atomic ledger và xử lý không có usage trong `src/evaluation/adapters/postgres_experiments.py` và `src/gateway/active_gateway.py`
- [x] T032 [US5] Ghi assigned/served riêng cho các kết quả, bypass cache cả hai nhánh và giữ khả năng đọc trace cũ trong `src/gateway/service.py`, `src/models/observability.py` và `src/observability/adapters/postgres_store.py`
- [x] T033 [US5] Đọc kết quả A/B theo đơn vị gán, SRM, sample/coverage và diff kết quả. Ghi lý do dừng, chưa kết luận và nối nguồn kết quả cho US4 trong `src/evaluation/experiments/service.py` và `src/evaluation/advisor/recommendations.py`
- [x] T034 [US5] Hiện manifest, trạng thái, metrics và đường dẫn về cổng kích hoạt F03 trong `client/src/app/(dashboard)/policies/routing-experiments.tsx`

## Phase 8 · US6 — Nhận cảnh báo vượt ngân sách qua email hoặc Slack (P2)

**Independent Test** — Lặp cùng sự kiện tạo một hàng gửi mỗi kênh, retry có giới hạn, lỗi cuối hoặc gửi bất định hiện rõ và message chỉ có metadata.

- [x] T035 [P] [US6] Viết test closed window, missing coverage, hai kênh, crash trước/sau enqueue, 429 và timeout bất định trong `tests/postgres/test_alert_delivery.py` và `tests/test_services/test_alert_delivery.py`
- [x] T036 [US6] Tạo hàng đợi với unique alert/kênh/đích, claim theo lease và enqueue cùng giao dịch F04 trong `migrations/019_f04_alert_delivery.sql` và `src/observability/adapters/postgres_store.py`
- [x] T037 [US6] Tạo adapter Slack/email, metadata allowlist, retry có giới hạn, tôn trọng Retry-After và giữ trạng thái ambiguous trong `src/observability/alert_delivery.py`
- [x] T038 [US6] Chạy worker gửi trên nhịp F04 đã có trong `scripts/run_f04_jobs.py`, nối lịch `render.yaml` và trả trạng thái từng kênh cho Admin qua `src/observability/api.py`
- [x] T039 [US6] Hiện trạng thái gửi, thiếu cost và lỗi đã lọc trên dashboard trong `client/src/app/overview/alerts-panel.tsx`

## Phase 9 · Polish & Cross-Cutting

- [x] T040 [P] Cập nhật hợp đồng liên tầng và tài liệu chạy thật dựa trên các route đã triển khai trong `docs/Contracts.md` và `specs/010-app-policy-optimization/quickstart.md`
- [x] T041 Đo p50/p95 đường Gateway bật/tắt A/B, chạy bộ test backend/frontend và ghi các ca live/fixture/skip trong `specs/010-app-policy-optimization/validation.md`
- [x] T042 Kiểm thử browser cho chat, draft, A/B và thông báo, đính kèm preview để duyệt theo `client/AGENTS.md` và ghi kết quả trong `specs/010-app-policy-optimization/validation.md`

## Dependencies & Execution Order

- Setup → Foundation → US1. US2 cần proposal đã lưu từ US1. US3 cần schema nền và chat US1, sau đó dùng cùng flow duyệt US2.
- US4 cần bộ tính và kho proposal US1. US5 cần draft/approval US2 và F05 hiện có. T033 đưa kết quả thử nghiệm về US4 sau khi US5 có tích hợp. US6 chỉ cần setup/foundation và giao diện F04 hiện có.
- Test đứng trước code tương ứng. Migration và phần chạm chung `src/observability/adapters/postgres_store.py` phối hợp theo thứ tự. Các dấu `[P]` có thể chạy độc lập khi điều kiện của phase đã đủ.

### Truy vết yêu cầu và kiểm thử

| Story | Yêu cầu trọng tâm | Tiêu chí thành công | Task kiểm |
| --- | --- | --- | --- |
| US1 · Chat tối ưu | FR-001, FR-002, FR-003, FR-004, FR-014 | SC-001, SC-006 | T009, T010 |
| US2 · HITL | FR-008, FR-009, FR-015 | SC-002, SC-003 | T016 |
| US3 · Bootstrap và preference | FR-001, FR-002, FR-006, FR-007 | SC-001, SC-006 | T020 |
| US4 · Phân tích mỗi 24 giờ | FR-004, FR-005, FR-012 | SC-002, SC-007 | T024, T041 |
| US5 · A/B | FR-009, FR-010, FR-011, FR-012, FR-015 | SC-003, SC-004, SC-007 | T028, T041 |
| US6 · Cảnh báo | FR-001, FR-013, FR-014 | SC-005, SC-006 | T035 |

## Parallel Example: User Story 1

- T009 chuẩn bị tập tín hiệu fixture trong service tests. T010 kiểm schema, xác thực và fake LLM trong ASGI tests. Sau khi có cả hai, triển khai T011–T014 và hoàn thiện panel T015.

## Implementation Strategy

1. Giao US1 + US2 trên fixture để chứng minh proposal hữu ích và quyền Admin. Sau đó bổ sung US3 cho intent tạo mới và US4 cho lịch 24 giờ.
2. Giao US5 trên fixture rồi dùng gate live như spec. US6 có thể làm song song khi không tranh phần transaction F04.
3. Tổng hợp bằng chứng ở Phase 9, dùng checkpoints và lệnh [quickstart](quickstart.md) để bàn giao. Phạm vi live được bật sau khi thỏa điều kiện trong spec.
