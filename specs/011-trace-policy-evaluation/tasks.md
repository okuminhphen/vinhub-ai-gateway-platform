# Công việc — Đánh giá và khoanh vùng lỗi từ trace Gateway

**Đầu vào** [Đặc tả](spec.md) · [Kế hoạch](plan.md) · [Căn cứ](research.md) · [Mô hình dữ liệu](data-model.md) · [Contract](contracts/trace-analysis.md) · [Quickstart](quickstart.md)

`[P]` đánh dấu các task có thể thực hiện đồng thời trong cùng nhóm sau khi điều kiện chung đã xong. Các task bên dưới thuộc giai đoạn triển khai sau khi review thiết kế.

## Giai đoạn 1 · Chuẩn bị

- [x] T001 Chốt ngưỡng pilot, vị trí hiển thị trên Overview và cách ghi nhận quyền dùng tập ca production trong `specs/011-trace-policy-evaluation/research.md`. Nếu quyền dữ liệu chưa rõ, giữ US3 ở fixture.
- [x] T002 Nạp fixture cùng hai app và dữ liệu hai cửa sổ trong `tests/fixtures/trace_analysis.py`. Ghim đồng hồ UTC, gồm 8/20 Gemini 429 có fallback, mẫu 0/20, cache, guardrail, mô phỏng và trace thiếu trường.

## Giai đoạn 2 · Nền dùng chung

- [x] T003 Kiểm lại đường đọc `TraceStore.snapshot`, `recorded_before`, chỉ mục và cách resolve retention trong `src/services/observability.py` và `src/services/postgres_observability.py`. Chuẩn hóa lọc một app, cửa sổ UTC nửa mở và đọc thêm một dòng để báo cắt. Giữ hành vi caller hiện có.
- [x] T004 Gắn kiểm scope trước truy vấn và tra trace mẫu qua `src/services/observability_access.py` cùng `src/services/observability.py`. Dùng kết quả tra theo app và quyền hiện hành cho US1–US3.

## Giai đoạn 3 · US1 — Tự động khoanh vùng lỗi (P1, MVP)

**Nghiệm thu độc lập** — Fixture Gemini cho ra 8/20 so với 0/20, tăng 40 điểm phần trăm, tám request ảnh hưởng và tám được cứu. Mở được trace đúng app. Số thấp, mô phỏng hoặc thiếu dữ liệu có nhãn đúng.

- [x] T005 [P] [US1] Viết unit test nhóm lỗi, số đếm request duy nhất, 0 ở baseline, mức ngưỡng, kết quả không đủ mẫu, cache, hủy và mô phỏng trong `tests/test_services/test_trace_diagnostics.py`.
- [x] T006 [P] [US1] Viết ít nhất ba test API trong `tests/test_api/test_trace_diagnostics.py` cho báo cáo được cấp quyền, app ngoài quyền và tham số sai. Thêm tích hợp PostgreSQL trong `tests/postgres/test_trace_diagnostics.py` cho ranh giới cửa sổ, trace cũ và giới hạn truy vấn.
- [x] T007 [US1] Định nghĩa báo cáo và enum trong `src/models/observability.py`. Giới hạn 5 trace, `rate` có thể trống, tách các trạng thái `increased`, `below_threshold`, `insufficient_sample`, `incomplete_data`.
- [x] T008 [US1] Gom bằng chứng theo stage, provider/model và mã lỗi trong `src/services/trace_diagnostics.py`. Dùng mẫu số theo lượt hoặc request. Áp quy tắc 20/20, ít nhất 3 lỗi, tăng 5 điểm phần trăm và gấp đôi khi nền khác 0. Kiểm fallback đã phục hồi, không suy nguyên nhân từ trường thiếu.
- [x] T009 [US1] Nối đường đọc báo cáo vào `src/api/observability.py` và cập nhật `docs/Contracts.md`. Cho Admin hoặc engineer có quyền đọc app. Hỗ trợ 1 hoặc 24 giờ và tối đa 5.000 trace mỗi cửa sổ.
- [x] T010 [US1] Nối kiểu dữ liệu và panel từ `client/src/lib/observability.ts` vào `client/src/app/overview/overview-page.tsx`. Hiển thị mẫu số, độ phủ, lỗi và liên kết `client/src/app/(dashboard)/requests/page.tsx`.
- [x] T011 [US1] Kiểm hai vai trò, mobile, liên kết trace, không có dữ liệu và mục tiêu p95 báo cáo với PostgreSQL fixture. Ghi kết quả vào `specs/011-trace-policy-evaluation/validation.md` theo `specs/011-trace-policy-evaluation/quickstart.md`.

## Giai đoạn 4 · US2 — Mô phỏng từ metadata (P2)

**Nghiệm thu độc lập** — Fixture hai policy có kết quả tính tay với đổi giá và cắt tiền tố fallback. Policy chọn model chưa quan sát trả không đủ bằng chứng. Không có gọi provider.

- [ ] T012 [P] [US2] Viết test đơn vị về giá, usage thiếu, zero đã đo, p95, prefix fallback, mẫu ghép và tuyến chưa quan sát trong `tests/test_services/test_trace_policy_simulation.py`.
- [ ] T013 [P] [US2] Viết ít nhất ba test API trong `tests/test_api/test_trace_policy_simulation.py` cho so hợp lệ, sai scope hoặc role và snapshot sai hoặc khoảng quá lớn. Thêm test tích hợp DB cho 500 trace và bảo toàn dấu thời gian trong `tests/postgres/test_trace_policy_simulation.py`.
- [ ] T014 [US2] Định nghĩa request/response trong `src/models/evaluation.py`. Tối đa 24 giờ, 500 trace, hai policy version khác nhau thuộc cùng app, kịch bản `reprice` hoặc `stop_after_primary_failure`, quality `null`.
- [ ] T015 [US2] Làm hai phép tính trong `src/services/trace_policy_simulation.py`. Áp giá và input/output usage theo contract, dùng nearest-rank trên cùng giao ca và giữ classifier. Kiểm thay đổi policy được hỗ trợ và báo lý do loại.
- [ ] T016 [US2] Nối endpoint chỉ tính toán vào `src/api/evaluations.py`, cập nhật `docs/Contracts.md` và caller trong `client/src/lib/evaluations.ts`. Hiển thị kết quả, nhãn nguồn và mẫu số trong `client/src/app/evaluations/evaluation-page.tsx`.
- [ ] T017 [US2] Xác minh không gọi provider và không đổi policy. Kiểm fixture theo mục US2 trong `specs/011-trace-policy-evaluation/quickstart.md` và ghi kết quả vào `specs/011-trace-policy-evaluation/validation.md`.

## Giai đoạn 5 · US3 — Đánh giá đủ ba chỉ số (P3)

**Nghiệm thu độc lập** — Hai báo cáo F05 có cùng manifest, dataset, rubric và điều kiện đo. Có ba chỉ số và Pareto khi đủ độ phủ. Từ ca suy thoái vào được trace còn quyền. Thu hồi quyền cho kết quả đúng.

- [ ] T018 [P] [US3] Viết test đơn vị so hai báo cáo trong `tests/test_services/test_evaluation_trace_comparison.py`. Kiểm snapshot khác nhau, sai rubric hoặc case ID, thiếu metric và lineage sai.
- [ ] T019 [P] [US3] Viết ít nhất ba test API trong `tests/test_api/test_evaluation_trace_comparison.py` cho kết quả đủ chỉ số, báo cáo không tương thích và sai scope. Kiểm manifest hết hạn/thu hồi, retention và linkage khác app trong `tests/postgres/test_evaluation_trace_evidence.py`.
- [ ] T020 [US3] Định nghĩa manifest và so sánh trong `src/models/evaluation.py` và thêm migration mới `migrations/022_f05_approved_trace_cohorts.sql` nếu số thứ tự này còn trống. Lưu một app, dataset/version/hash, tối đa một trace nguồn trên mỗi case, người duyệt, mục đích, thời điểm, hạn và dấu thu hồi.
- [ ] T021 [US3] Nối đăng ký, thu hồi và tra manifest với dataset F05 trong `src/services/evaluation_trace_evidence.py`, `src/services/postgres_evaluation_repository.py` và `src/api/evaluations.py`. Xác minh scope và quyền trước khi ghi hoặc đọc. Kiểm quyền dữ liệu trước mọi lượt đánh giá live qua `src/services/evaluation_runner.py`.
- [ ] T022 [US3] Đối chiếu hai F05 benchmark cho strategy router, cặp `case_id`/repetition và điều kiện Pareto trong `src/services/evaluation_reports.py`. Chỉ hiển thị điểm đủ dữ liệu. Gắn bằng chứng suy thoái/an toàn theo quyền và retention F04.
- [ ] T023 [US3] Nối API so sánh vào `src/api/evaluations.py`, cập nhật `docs/Contracts.md`, caller `client/src/lib/evaluations.ts` và màn `client/src/app/evaluations/pareto-panel.tsx`. Hiện số đo, độ phủ, lý do loại và liên kết trace.
- [ ] T024 [US3] Xác nhận bộ fixture end-to-end, hai vai trò, không trả trace khi mất quyền và kiểm chặn mọi đường dùng quyền đã hết hạn. Ghi kết quả ở `specs/011-trace-policy-evaluation/validation.md`. Chỉ chạy bộ ca thật khi chủ dữ liệu đã duyệt và có ngân sách.

## Giai đoạn 6 · Hoàn thiện

- [ ] T025 Kiểm lint, backend/DB test, frontend build/test và kiểm bảo mật theo `scripts/check_local.py`. Cập nhật `specs/011-trace-policy-evaluation/validation.md` với lệnh, kết quả, độ phủ, ca chưa kiểm và các nguồn bằng chứng.

## Phụ thuộc và cách chia việc

- T001–T004 là nền chung. US1 có thể bàn giao một mình sau T011. US2 và US3 cùng dùng F04/F05 hiện có, mỗi story có fixture độc lập và US3 không phụ thuộc vào số ước tính của US2.
- Viết test unit/API ở mỗi story có thể đồng thời sau T004. Ghép lần lượt các phần sửa chung `src/api/evaluations.py`, `src/models/evaluation.py`, `docs/Contracts.md` và `client/src/lib/evaluations.ts`.
- MVP gồm T001–T011. Nghiệm thu US1 trước khi đưa US2 vào pilot. Phép thử thật của US3 cần manifest được duyệt. Kích hoạt production vẫn theo luồng riêng.
