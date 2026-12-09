# Đặc tả 012 — Đánh giá & Mô phỏng Định lượng trên Trace Thực tế kèm Khoanh vùng Điểm lỗi

- **Nhánh làm việc** `feat/012-quantitative-trace-simulation`
- **Ngày lập** 07/12/2026
- **Trạng thái** Đang triển khai (FR-010 / SC-006 của AIP-01)
- **Liên kết** [Đặc tả AIP-01](../001-aip-01-gateway/spec.md#L83) · [Pareto F05](../008-routing-pareto/spec.md) · [System Contracts](../../docs/Contracts.md)

## Mục tiêu

Cung cấp cơ chế **đánh giá và mô phỏng định lượng trên dữ liệu trace thực tế** (tối ưu hóa 3 chiều **Chi phí – Chất lượng – Độ trễ**) và **tự động phát hiện, khoanh vùng điểm lỗi** trong pipeline Gateway/Smart Routing, không cần gọi LLM ngoài và giữ nguyên nguyên tắc *metadata-only* (không lưu prompt/output thô, không rò rỉ PII).

## Kịch bản người dùng & Nghiệm thu

### US1 — Mô phỏng Counterfactual & Biên Pareto trên Trace Thực tế (P1)
Platform Admin (toàn hệ thống hoặc theo app) và AI Engineer (chỉ trong phạm vi app được cấp) chạy mô phỏng nhiều phương án định tuyến (`balanced`, `cost_optimized`, `quality_optimized`, `latency_optimized`, `fixed_model` và kịch bản tùy chỉnh trọng số/model/ngân sách) trên cùng một tập trace thực tế.

1. Hệ thống tái xếp hạng trực tiếp từ `routing_decision.candidate_probabilities` (Jev) bằng `rank_candidates()` và tính lại chi phí theo `VersionedPricing`, phân phối độ trễ theo model thực đo, và chất lượng theo `QualityScore` (F05) tách biệt với `expected_suitability` (Jev).
2. Mỗi kịch bản báo cáo đủ `measured` (baseline) vs `estimated` (counterfactual), độ phủ `coverage`, `delta_vs_baseline`, và trạng thái Pareto (`frontier` / `dominated` kèm `dominated_by` / `excluded` kèm mã lý do).
3. Các trace `cache == "hit"`, `SIMULATED_TIMEOUT` và `cancelled` được loại khỏi ước tính counterfactual và thống kê minh bạch trong `excluded_trace_counts`.

### US2 — Tự động Phát hiện & Khoanh vùng Điểm lỗi theo 6 Tầng Pipeline (P1)
Hệ thống quét dữ liệu trace trong cửa sổ chính và đối chiếu cửa sổ baseline liền kề để phát hiện bất thường, suy thoái và khoanh vùng lỗi tới đúng tầng xử lý và lát cắt `(application_id, model_id, provider_id, policy_version, error_code)`:

1. `guardrail_safety`: `GUARDRAIL_BLOCKED`, `SAFETY_BLOCKED`, hoặc cờ `safety_flags`.
2. `router_jev`: `deterministic_fallback`, `selection_probability < 0.5`, hoặc `routing_latency_ms >= 2000`.
3. `candidate_filter`: `NO_ROUTE` kèm lý do loại từ `routing_decision.excluded_models`.
4. `provider_execution`: Lượt gọi thất bại/timeout theo `(provider_id, model_id, attempt.error_code)` kèm `wasted_cost_usd` và `wasted_latency_ms`.
5. `fallback_budget`: Primary lỗi/timeout nhưng fallback không cứu được hoặc bị cắt trước khi thử model dự phòng (tương thích Jev-only policy).
6. `degradation_drift`: Tăng đột biến `error_rate` (≥ +5pp), `p95_latency_ms` (≥ +35% & ≥ +500ms), `fallback_rate` (≥ +10pp) hoặc `average_cost_usd` (≥ +30%) so với cửa sổ baseline (yêu cầu ≥ 10 mẫu mỗi cửa sổ).

Mỗi **Failure Hotspot** đi kèm `evidence_trace_ids` (tối đa 10 ID thuộc phạm vi quyền) và `suggested_fix` có thể nạp thẳng vào Simulator để kiểm chứng định lượng.

### US3 — Chuyển Phương án Pareto thành Draft Policy F03 (P1, chỉ Platform Admin)
Platform Admin tạo phiên bản **Draft Policy (F03)** bất biến trực tiếp từ một phương án `smart_routing` đã mô phỏng cho một ứng dụng. Draft không tự kích hoạt production; Admin tiếp tục duyệt và kích hoạt theo quy trình xác nhận của F03. AI Engineer bị từ chối `403 FORBIDDEN`.

## Yêu cầu Chức năng & Bảo mật

- **RBAC**: `read_scope(caller, application_id)` áp dụng cho cả Simulation và Diagnostics; Engineer truy cập app ngoài phạm vi nhận `404 NOT_FOUND`; Engineer gọi `create-draft` nhận `403 FORBIDDEN`.
- **Metadata-only / Không rò rỉ PII**: Không đọc/lưu prompt hay output thô; không thực hiện cuộc gọi provider ngoài trong quá trình mô phỏng.
- **Tách bạch chỉ số**: `quality_score` (F05) luôn tách khỏi `expected_suitability` (Jev). Biên Pareto ghi rõ `pareto_quality_axis` đã dùng (`f05_quality_score` hoặc `expected_suitability`).

## Hợp đồng API

1. `POST /api/v1/observability/simulations/run` — Chạy mô phỏng định lượng & tính biên Pareto.
2. `GET /api/v1/observability/diagnostics` — Phát hiện và khoanh vùng điểm lỗi + suy thoái theo 6 tầng.
3. `POST /api/v1/admin/applications/{application_id}/simulations/create-draft` — Tạo Draft Policy F03 từ kịch bản đã mô phỏng (Platform Admin).

## Tiêu chí Thành công

- **SC-001**: Trên cùng tập trace, mô phỏng so sánh ≥ 2 phương án trên đủ 3 chiều (Cost, P95 Latency, Quality/Suitability) và tính đúng 100% quan hệ `frontier` / `dominated` / `excluded`.
- **SC-002**: Bộ chẩn đoán phát hiện và khoanh vùng đúng cả 6 tầng lỗi, trả về đúng `evidence_trace_ids` thuộc phạm vi quyền và sinh được `suggested_fix` tái nạp vào Simulator.
- **SC-003**: Phân quyền Admin / Engineer được xác minh bằng integration test; tạo Draft Policy không làm thay đổi policy active production.
