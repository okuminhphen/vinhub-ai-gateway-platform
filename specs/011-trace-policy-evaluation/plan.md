# Kế hoạch triển khai — Đánh giá và khoanh vùng lỗi từ trace Gateway

**Nhánh** `codex/011-trace-policy-evaluation` · **Ngày** 05/12/2026 · [Đặc tả](spec.md) · [Căn cứ thiết kế](research.md)

## Tóm tắt

F04 bổ sung báo cáo khoanh vùng lỗi theo app, tận dụng trace và quyền đọc đang có. F05 bổ sung mô phỏng chỉ đọc trên metadata, rồi đối chiếu các báo cáo benchmark trên cùng tập ca có nguồn gốc production đã duyệt. Mỗi lát cắt có nghiệm thu độc lập. Điểm bắt đầu để review là US1.

## Bối cảnh kỹ thuật

- **Stack** — Backend Python 3.11, FastAPI/Pydantic, PostgreSQL. Dashboard Next.js/TypeScript. Dùng pytest, fixture provider, test PostgreSQL và lệnh kiểm frontend của repo.
- **Tích hợp** — Dùng [TraceStore và metrics F04](../../src/services/observability.py), [scope F04](../../src/services/observability_access.py), [báo cáo F05](../../src/services/evaluation_reports.py) và [Pareto hiện có](../008-routing-pareto/spec.md). Dataset production dùng quy trình F05, thêm manifest liên kết trace có cấp quyền.
- **Lưu trữ** — US1/US2 đọc trace hiện có, xử lý dữ liệu trong một lần báo cáo. US3 lưu manifest và quyền sử dụng để gắn vào dataset F05. Dùng migration mới nếu cần bảng. Giữ retention của F04, bỏ liên kết khi trace không còn hoặc quyền hết hiệu lực.
- **Giới hạn pilot đề xuất** — Mỗi báo cáo một app. US1 cửa sổ 1 giờ hoặc 24 giờ, tối đa 5.000 trace mỗi cửa sổ. US2 tối đa 500 trace và hai policy. Khi chạm trần, chỉ xuất trạng thái thiếu độ phủ và số đếm phần đã đọc. Mục tiêu phản hồi p95 ≤ 2 giây cho US1 trên PostgreSQL test với hai cửa sổ đủ 5.000 trace mỗi cửa sổ. Xác minh bằng fixture gần tải pilot trước khi bàn giao.

## Kiểm hiến pháp

| Nguyên tắc | Thiết kế |
| --- | --- |
| I · Spec dẫn dắt | Liên kết FR-010 và SC-006. Gắn scope và nghiệm thu riêng với US1–US3. |
| II · Ranh giới tầng | F04/F05 kiểm quyền và tính kết quả ở backend. Dashboard hiển thị. Cập nhật contract và caller cùng thay đổi. |
| III · Duyệt hành động rủi ro | US1/US2 chỉ đọc. US3 dùng quy trình F05 đã có, giới hạn chi phí và duyệt trước khi gọi provider. Kích hoạt tiếp tục qua hồi quy và xác nhận Admin. |
| IV · Có dữ liệu thử | Fixture có số liệu tính tay, test API và tích hợp PostgreSQL, kiểm giao diện hai vai trò. |
| V · Dữ liệu vận hành | Trace tiếp tục chứa metadata. Tập benchmark tách quyền và retention. Áp dụng che PII, egress và kiểm scope trên mọi đường đọc có liên kết. |

Kết quả sau thiết kế · Cả năm điều kiện được đáp ứng trong thiết kế. Dữ liệu production đã duyệt là điều kiện vận hành US3. Fixture dùng để nghiệm thu hành vi trước khi có dữ liệu đó.

## Cấu trúc dự kiến

| Phần | Vị trí |
| --- | --- |
| US1 · Khoanh vùng | `src/services/trace_diagnostics.py`, `src/api/observability.py`, `src/models/observability.py`, màn Overview và liên kết Request Traces |
| US2 · Mô phỏng | `src/services/trace_policy_simulation.py`, `src/api/evaluations.py`, `src/models/evaluation.py`, màn Evaluations |
| US3 · Bằng chứng đo | `src/services/evaluation_trace_evidence.py`, dataset PostgreSQL F05, `src/services/evaluation_reports.py`, màn báo cáo và Pareto hiện tại |
| Kiểm thử | `tests/test_services/`, `tests/test_api/`, `tests/postgres/`, `client/tests/` và [quickstart](quickstart.md) |
| Thiết kế chi tiết | [Mô hình dữ liệu](data-model.md) · [Contract](contracts/trace-analysis.md) · [Danh sách task](tasks.md) |

## Trình tự phát hành

1. **US1** — Báo cáo lỗi trên Overview. So cùng độ dài cửa sổ, mẫu số theo bước và model, gắn timestamp và trace mẫu. Có nhãn dữ liệu mỏng, lỗi mô phỏng, cờ an toàn và vị trí chưa xác định.
2. **US2** — Pilot so policy hiện hành và ứng viên bằng hai kịch bản có thể kiểm chứng từ trace. Kịch bản đổi giá giữ các lượt đã gọi. Kịch bản bỏ fallback chỉ rút tiền tố các lượt gọi đã quan sát, giữ classifier và phần thời gian còn lại theo giả định công bố. Đổi model hoặc gọi khác thứ tự chỉ hiện chưa đủ dữ liệu.
3. **US3** — Gắn manifest vào dataset benchmark F05 và so hai báo cáo strategy router từ hai snapshot. Kiểm dataset, rubric, profile, giá, độ phủ và quyền. Tái sử dụng logic biên Pareto, phân tích suy thoái trên ca chung và dẫn về metadata trace còn đọc được. Benchmark có nguồn gốc production dùng lane đánh giá. Đường duyệt policy vẫn dùng hồi quy held-out hiện hành.

## Điểm cần duyệt trước triển khai

- Chốt mặc định ngưỡng, cửa sổ, giới hạn mẫu và UI của US1. Các giá trị trong [research](research.md) là đề xuất cho pilot.
- Trước US3, chốt người có quyền duyệt mẫu, thời hạn lưu và cơ chế ghi nhận sự cho phép. Nếu chưa có mặc định nghiệp vụ, phạm vi production chỉ gồm US1/US2 và US3 dùng fixture.
