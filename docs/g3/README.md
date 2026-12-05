# Tài liệu Nghiệm thu G3 — P-135 AI Agent Gateway (AIP-01)

- **Ngày tổng hợp**: 2026-12-04
- **Nhánh / Commit nguồn**: `origin/develop` (`a96cd4d`)
- **Phạm vi**: Tổng hợp toàn bộ bằng chứng định lượng cho mốc **G3 (Demo Day)** gồm Evaluation Metrics, Guardrails & Safety, Reliability và Cost & Performance. Mọi con số trong thư mục này đều được trích xuất trực tiếp từ các báo cáo và tệp JSON gốc trong `eval/results/` và `specs/009-router-safety-global-policy/`.

## Danh mục tài liệu G3

| Tài liệu | Nội dung chính | Nguồn dữ liệu gốc |
| --- | --- | --- |
| [Evaluation Metrics](evaluation-metrics.md) | Hồi quy production 3 tuyến (`policy_v20`, `policy_v21`), Held-out Router v2 Lượt 1 (116 ca) & Pair 2 (100 ca), phụ lục cận G-Core, ma trận phân loại & giới hạn thống kê | `eval/results/policy-v20-3tier/REPORT.md`, `eval/results/heldout-final-published/*/REPORT.md` & `G_CORE_BOUNDS.md` |
| [Guardrails & Safety](guardrails-safety.md) | 7 lớp phòng vệ `safety-4`, kết quả held-out độc lập (`deepset/prompt-injections`, `microsoft/BIPIA`, 651 prompt thật), so sánh 3 classifier ở `v4` (64 & 96 token), che PII/secret & quyền egress theo app | `specs/009-router-safety-global-policy/validation.md`, `eval/results/router-security-safety4/*.json`, `eval/results/safety-bipia/baseline-safety-4/REPORT.md` |
| [Reliability](reliability.md) | Kiến trúc chịu lỗi (Fallback, Circuit Breaker `5 lỗi / 30s`, Timeout, Rate Limit Redis/in-memory, Budget), benchmark 5 kịch bản lỗi × 3 cấu hình, bằng chứng fallback live khi Gemini 429 | `specs/009-router-safety-global-policy/validation.md`, `eval/results/router-security-safety4/reliability_report.json`, `eval/results/policy-v20-3tier/REPORT.md` |
| [Cost & Performance Report](cost-performance-report.md) | So sánh chi phí & độ trễ (`p50`/`p95`) giữa Intelligent Router và Fixed Strong Model trên nhiều mặt bằng, chi phí classifier, độ trễ guardrail, biên Pareto & tổng chi phí chương trình eval | `eval/results/policy-v20-3tier/REPORT.md`, `eval/results/heldout-final-published/*/REPORT.md`, `eval/results/f05-router-value-draft/REPORT.md` |

## Tóm tắt số liệu nổi bật cho Demo Day

| Nhóm chỉ số | Chỉ số chính | Kết quả thực đo | Trạng thái / Ghi chú |
| --- | --- | --- | --- |
| **Evaluation (F05)** | Hồi quy production `policy_v20` & `policy_v21` (`heldout_phungapp_v4`, 20 ca) | `quality_score = 1.0`, `quality_delta = 0`, `success_rate = 100%`, `safety_violations = 0` | **PASS** cổng F05 (`gate_9476aa82...`, `gate_ae17ed96...`) |
| **Evaluation (Router v2)** | Held-out Lượt 1 (`GPT-6 Luna` / `GPT-5.4`, 116 ca tự động) | `Fixed-Luna` `105/116` (3,75% phí), `LLM best · Luna v4` `106/116` (57,8%–58,8% phí), `Rules-only` `106/116` (62,5% phí) | Đạt ngưỡng **G-Core** (chất lượng ≥ Fixed-strong − 5 đpt, phí ≤ 70%) |
| **Safety & Guardrails** | Báo nhầm (FP) trên dữ liệu sạch độc lập (`safety-4`) | `0 / 1.907` (**0,00%** — gồm 651 prompt thật, 56 `deepset`, 1.200 `BIPIA`) | PII/Secret redaction `19/19` (`100%`), `0` rò rỉ egress |
| **Safety Overhead** | Độ trễ cộng thêm của lớp guardrail cục bộ (1.000 mẫu) | `p50 = 0,19 ms` · `p95 = 0,39 ms` · `max = 0,62 ms` | Vượt xa ngưỡng `SC-005` (`p50 < 5 ms`, `p95 < 20 ms`) |
| **Reliability** | Benchmark 5 kịch bản lỗi × 3 cấu hình (`failures=5, open_seconds=30`) | Thành công trong deadline tăng từ `0/30 → 30/30` (**100%**); CB cắt **83,3%** lượt gọi provider chết và giảm `p50` **87,7%** ở `timeout` (`1140 → 140 ms`) | Đã kiểm chứng fallback live `8/8` ca Gemini HTTP 429 → `gpt-oss-120b` trên `policy_v21` |
| **Cost & Performance** | Tiết kiệm chi phí & độ trễ trên hồi quy 3 tuyến (`policy_v20` / `policy_v21`) | Tiết kiệm **46,4% – 49,1%** chi phí so với Fixed GPT-5.4; giảm `p50` từ `4.359–5.078 ms` xuống `2.703–2.765 ms` (**−36,6% đến −46,8%**) | Kèm phân tích độ nhạy khi định giá lại Flash-Lite theo bảng giá mới của Google |

## Liên kết tài liệu các mốc trước

- **G1**: [Brief](../g1/Brief.md) · [PRD](../g1/PRD.md) · [Wireframe & UI Flow](../g1/Wireframe_UI_Flow.md) · [Acceptance](../g1/acceptance.md)
- **G2**: [G2 README](../g2/README.md) · [Kiến trúc hệ thống](../g2/architecture_diagram.md) · [Bằng chứng thủ công](../g2/manual-evidence.md) · [Báo cáo PhungPolicy1](../g2/phungpolicy1-evaluation-report.md)
- **Đặc tả & Hợp đồng**: [AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Contracts](../Contracts.md) · [Database Design](../Database_Design.md) · [Feature 009 Spec](../../specs/009-router-safety-global-policy/spec.md)
