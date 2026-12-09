# Tasks F03-09 — Kiểm tra điều kiện kích hoạt policy

## Chuẩn bị

- [x] T001 Đối chiếu phạm vi với `docs/g1/PRD.md`, `docs/g1/Wireframe_UI_Flow.md` và ghi yêu cầu trong `specs/009-policy-activation-readiness/spec.md`.

## US1 — Biết vì sao policy chưa thể kích hoạt

- [x] T002 [US1] Viết ca API/quyền, ca hết hạn sau khi kiểm tra và ca PostgreSQL dùng gate F05 thật trong `tests/test_api/test_admin_policy.py` và `tests/postgres/test_evaluation_postgres.py`.
- [x] T003 [US1] Chia sẻ kiểm tra và triển khai kết quả chỉ đọc trong `src/services/activation.py`, `src/models/policy.py` và `src/api/admin_policy.py`. Ghi hợp đồng trong `docs/Contracts.md`.
- [x] T004 [US1] Nối API và hiển thị lý do, hành động cùng trạng thái nút ở `client/src/lib/f03Api.ts` và `client/src/app/(dashboard)/policies/policies-panel.tsx`.

## Xác minh

- [x] T005 Chạy bộ test backend và frontend lint/build. Kiểm tra các trạng thái chính của panel Policies trên trình duyệt.
- [x] T006 Gửi preview màn Policies theo `client/AGENTS.md` và ghi nhận duyệt. Người giao việc chọn **Duyệt, tiếp tục** ngày 2026-12-04.

T002 → T003 → T004 → T005 → T006.

## Kết quả xác minh

- `python -m pytest tests/ -v` với PostgreSQL 16 riêng cho test. 959 ca đạt, 6 ca bỏ qua.
- `npm run lint`, `npm run build` và `npm run test:evaluations` đều đạt. Bộ test hợp đồng frontend có 6 ca.
- Playwright trên Edge kiểm tra desktop và mobile, bao gồm thiếu bằng chứng, chặn báo cáo mẫu, bật nút sau xác nhận, đổi mã lượt chạy, ghi lịch sử kích hoạt và từ chối AI Engineer. Preview dùng API loopback và dữ liệu tổng hợp. Nhánh đủ điều kiện dùng báo cáo tổng hợp mô phỏng dạng live. Luồng PostgreSQL xác minh gate F05 với executor giả lập.
