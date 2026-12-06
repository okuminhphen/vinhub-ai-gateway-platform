# Tài liệu Nghiệm thu G3 — P-135 AI Agent Gateway (AIP-01)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phạm vi**: Tổng hợp toàn bộ bằng chứng định lượng cho mốc **G3 (Demo Day & Production Release)** theo đúng kiến trúc vận hành hiện tại của P-135: **Dynamic Jev Smart Routing** (`jev-1.14.0`, bỏ hoàn toàn phân tầng tĩnh `Easy/Medium/Hard`), **Enterprise Guardrail Policy** (tách độc lập `/guardrail-policy`), **Reliability** và **Cost & Performance**. Mọi con số đều được trích xuất trực tiếp từ tệp báo cáo và JSON gốc trong `eval/results/` và `specs/009-router-safety-global-policy/`.

## Danh mục tài liệu G3

| Tài liệu | Nội dung chính | Nguồn dữ liệu gốc |
| --- | --- | --- |
| [Evaluation Metrics](evaluation-metrics.md) | Benchmark công khai live **Dynamic Jev Smart Routing** trên **MMLU-Pro 420 ca** (`dev` 120 ca + `public-test` 300 ca — cả 2 tập **PASS G-Core**), chẩn đoán khớp Oracle, phân tích chi tiết 14 lĩnh vực học thuật, kiểm thử tự động & kiểm chứng E2E live | `eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md`, `eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md` |
| [Guardrails & Safety](guardrails-safety.md) | Kiến trúc phòng vệ đa tầng gồm **Enterprise Guardrail Policy** (`/guardrail-policy`, Shared Policy, gán nhiều policy/app, Content Filter, Egress chặn model, Simulator `/test`) + lớp lõi `safety-4`, kiểm chứng E2E live chặn Injection/Keyword & che PII, đo báo nhầm trên dữ liệu sạch & độ trễ guardrail | `specs/009-router-safety-global-policy/validation.md`, `eval/results/router-security-safety4/*.json`, `eval/results/safety-bipia/baseline-safety-4/REPORT.md` |
| [Reliability](reliability.md) | Kiến trúc chịu lỗi production (Dynamic Jev tự xếp hạng fallback `#1 → #2 → #3…`, Circuit Breaker truyền `open_providers` vào SmartRouter, Timeout phân tầng không retry ẩn, Rate Limit Redis/in-memory, Budget, chuẩn hóa `reasoning_effort` dòng `gpt-5`), benchmark 5 kịch bản lỗi × 3 cấu hình & bằng chứng live | `specs/009-router-safety-global-policy/validation.md`, `eval/results/router-security-safety4/reliability_report.json`, `eval/results/jev-public-benchmark/*/report.json` |
| [Cost & Performance Report](cost-performance-report.md) | Phân tích chi phí & độ trễ (`p50`/`p95`) của **Dynamic Jev Smart Routing** trên MMLU-Pro 420 ca (tiết kiệm **62,0% – 66,1%** tổng chi phí, giảm `p50` **59,2% – 60,2%**), phân tách chi phí/độ trễ tầng phụ trợ (Jev & Guardrail) và tổng chi phí chạy benchmark | `eval/results/jev-public-benchmark/*/report.json`, `eval/results/router-security-safety4/report.json` |

## Tóm tắt số liệu nổi bật cho Demo Day & Production

| Nhóm chỉ số | Chỉ số chính | Kết quả thực đo | Trạng thái / Ghi chú |
| --- | --- | --- | --- |
| **Evaluation (Dynamic Jev)** | Benchmark live MMLU-Pro (`gemini-3.5-flash-lite` vs `gpt-5.4`, `balanced 0.7/0.2/0.1`, `jev-1.14.0`) | **`dev` (120 ca)**: `98/120` (**81,67%**, −5,00 đpt), phí **33,9%** Strong (−66,1%), khớp Oracle `91,7%`<br>**`public-test` (300 ca)**: `243/300` (**81,00%**, −4,00 đpt), phí **38,0%** Strong (−62,0%), khớp Oracle `89,7%` | **PASS G-Core cả 2 tập** (`100%` coverage, `0` lỗi, `0%` fallback; vượt `Random` cùng tỷ lệ chọn Strong) |
| **Safety & Guardrails** | Enterprise Guardrail Policy + lớp lõi `safety-4` | Báo nhầm dữ liệu sạch `0 / 1.907` (**0,00%**); che PII/Secret `19/19` (**100%**); E2E live chặn `SAFETY_BLOCKED` (injection), `GUARDRAIL_BLOCKED` (keyword) & che PII trước khi gọi Jev | Hỗ trợ Shared Guardrail Policy, gán nhiều policy/app và Simulator kiểm thử trực tiếp tại `/guardrail-policy` |
| **Safety & Router Overhead** | Độ trễ cộng thêm của Guardrail cục bộ (1.000 mẫu) & Dynamic Jev (420 mẫu) | Guardrail: **`p50 = 0,19 ms` · `p95 = 0,39 ms`** (`max = 0,62 ms`)<br>Dynamic Jev: **`p50 = 203 ms` · `p95 = 219–250 ms`** | Vượt xa ngưỡng `SC-005`; chi phí định tuyến Jev chỉ **`~$0,0547 / 1.000 req`** (`$0,042 / 1M input tok`) |
| **Reliability** | Benchmark 5 kịch bản lỗi × 3 cấu hình (`failures=5, open_seconds=30`) + bằng chứng live | Thành công trong deadline tăng từ `0/30 → 30/30` (**100%**); CB cắt **83,3%** lượt gọi provider chết & giảm `p50` **87,7%** ở `timeout` (`1.140 → 140 ms`); `420/420` lượt MMLU-Pro + live Playground `My APP` (`gpt-5-nano` & `gemini-3.5-flash-lite`) đạt 100% | SmartRouter loại trước provider đang mở mạch CB; tự xếp hạng chuỗi fallback `#1 → #2 → #3…`; đã vá tương thích `reasoning_effort` trên `gpt-5-nano`/`gpt-5-mini` |
| **Cost & Performance** | Tiết kiệm chi phí & độ trễ end-to-end vs Fixed GPT-5.4 (MMLU-Pro 420 ca) | Tiết kiệm **62,0% – 66,1%** tổng chi phí (đã gồm phí Jev); giảm `p50` **−59,2% đến −60,2%** (`1.796–1.843 ms → 733–734 ms`) và `p95` **−59,1% đến −67,1%** | Quản trị 1 danh sách model duy nhất tại `/routing-policy`; lưu đầy đủ `requests.routing_decision` & auxiliary call `jev-router` trong PostgreSQL |

## Liên kết tài liệu kiến trúc & các mốc trước

- **Dynamic Jev Smart Routing**: [Architecture](../SMART_ROUTING_ARCHITECTURE.md) · [Contract](../SMART_ROUTING_CONTRACT.md) · [Benchmark Guide](../ROUTING_BENCHMARK.md) · [Migration Guide](../ROUTING_MIGRATION.md)
- **G1**: [Brief](../g1/Brief.md) · [PRD](../g1/PRD.md) · [Wireframe & UI Flow](../g1/Wireframe_UI_Flow.md) · [Acceptance](../g1/acceptance.md)
- **G2**: [G2 README](../g2/README.md) · [Kiến trúc hệ thống](../g2/architecture_diagram.md) · [Bằng chứng thủ công](../g2/manual-evidence.md)
- **Đặc tả & Hợp đồng**: [AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Contracts](../Contracts.md) · [Database Design](../Database_Design.md) · [Feature 009 Spec](../../specs/009-router-safety-global-policy/spec.md)
