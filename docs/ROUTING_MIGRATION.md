# Routing Migration Guide

## 10/12/2026: Jev → router IRT v3

1. **Bộ chọn model.** `IrtRouter` (`src/services/smart_routing/irt_router.py`) thay `SmartRouter` + `JevClient` trong Gateway. Gateway gọi dịch vụ router trong thư mục `router/` qua `ROUTER_URL` (mặc định `http://127.0.0.1:8090`, service `router` trong `infrastructure.yml` và `deploy/ec2/compose.yml`). Router chạy trong hạ tầng của nhóm, không gọi dịch vụ ngoài. Biến `JEV_*` và `TYPESAFE_API_KEY` không còn tác dụng.
2. **Catalog.** Migration 027 thêm 5 provider `irt_openai`, `irt_google`, `irt_anthropic`, `irt_deepseek`, `irt_alibaba` và 12 model của router. Migration 028 **xóa hẳn** provider và model không thuộc `irt_*`, kèm các request có lượt gọi model cũ. Chạy `pg_dump` trước khi áp lên server có dữ liệu cần giữ.
3. **Routing Policy.** Giữ lược đồ `smart_routing`. Chiến lược quyết định chế độ router: `cost_optimized` → `tiet_kiem`, `quality_optimized` → `dam_bao`, còn lại → `can_bang`. `min_selection_probability` chuyển thành ngưỡng P của router, `max_estimated_cost_usd` thành trần giá mỗi request. Trọng số `suitability/cost/latency` chỉ còn dùng khi router không trả lời. Sau khi deploy, Admin tạo và kích hoạt phiên bản policy mới cho từng app vì catalog đã đổi.
4. **Trace.** Request mới có `decision.source = "irt_router"` (hoặc `deterministic_fallback` khi router lỗi), `strategy = "irt_router_v3:<chế độ>"`, `candidate_probabilities` là xác suất trả lời đúng. Router không tính phí nên `routing_cost_usd` rỗng.
5. **Lý do và bằng chứng.** [ADR 001](adr/001-irt-router-thay-jev.md) · [Kết quả router v3](../router/docs/v3/ket_qua_v3.md)

Các mục dưới đây ghi lần chuyển trước (06/12/2026) từ định tuyến theo độ khó sang Jev.

## 06/12/2026: định tuyến theo độ khó → Dynamic Jev

### What Changed

1. **Routing Policy Model**:
   - Previously required static `rules` mapping `easy` / `medium` / `hard` difficulty tiers to fixed primary/fallback models.
   - Now supports `smart_routing` (`SmartRoutingObjective`) with strategy (`balanced`, `cost_optimized`, `quality_optimized`, `latency_optimized`, `custom`), dynamic model discovery, optional allowlists, estimated cost ceiling, and minimum Jev selection probability.
   - Legacy policies containing `rules` remain readable and functional for backward compatibility.

2. **Policy Screens Split (1 App = 1 Policy)**:
   - `/policies` now redirects to `/routing-policy`.
   - `/routing-policy` manages per-application Dynamic Jev Smart Routing with direct Admin activation/rollback (no held-out regression gate prerequisite).
   - `/guardrail-policy` manages per-application enterprise guardrails (PII, Prompt Injection, Data Egress, Content/Topic/Regex DLP, Output Guardrail, Presets, Simulator).

3. **Database Migrations**:
   - `migrations/022_guardrail_policies.sql`: Adds guardrail tables and makes `f03_activations.evaluation_run_id` nullable.
   - `migrations/023_smart_routing_capabilities.sql`: Adds `display_name`, `description`, `metadata_source`, `metadata_updated_at` to `models`, and `routing_decision jsonb` to `requests`.
   - `migrations/026_jev_only_routing.sql`: Converts any remaining legacy tier policies into Dynamic Jev `balanced (0.7/0.2/0.1)`, clears legacy `rules`, and backfills verified model metadata (`display_name`, `description`, `metadata_source`).

4. **Frontend Updates**:
   - `/routing-policy`: Single unified model pool selector (Jev auto-ranks `#1` primary and `#2 → #3…` fallbacks), strategy & model badges across Active/List/Versions/Activate views, and an expandable Policy Detail card.
   - `/models`: Displays dynamic capability badges and adds a **Refresh Metadata** action.
   - `/requests` & `RoutingDecisionPanel`: Displays Jev strategy, selection distribution, eligible/excluded candidates, routing latency, and `jev-router` cost instead of legacy `Easy/Medium/Hard` difficulty labels.
   - `/evaluations`: Removed from Dashboard navigation and routes; public benchmarking is now handled by the standalone Jev benchmark runner.

5. **Public Benchmark & Live Reports**:
   - Standalone Jev public benchmark harness documented in [ROUTING_BENCHMARK.md](ROUTING_BENCHMARK.md) (`eval/run_jev_public_benchmark.py`).
   - Verified live reports on MMLU-Pro (420 cases total, `gemini-3.5-flash-lite` vs `gpt-5.4` low vs `router-jev (balanced)`):
     - `dev` (120 cases): **G-Core PASS** ([REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md))
     - `public-test` (300 cases): **G-Core PASS** ([REPORT.md](../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md))
