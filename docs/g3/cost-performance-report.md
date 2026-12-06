# Cost & Performance Report — Báo cáo Chi phí & Hiệu năng (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phạm vi**: Phân tích toàn diện chi phí (USD, % tiết kiệm, chi phí tầng định tuyến Jev, chi phí chạy benchmark) và hiệu năng độ trễ (`p50`/`p95` của Gateway, Dynamic Jev Router và lớp Guardrail cục bộ) của P-135.
- **Nguồn dữ liệu gốc**: [MMLU-Pro dev (120 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) · [MMLU-Pro public-test (300 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) · [safety-4 latency report](../../eval/results/router-security-safety4/report.json)

---

## 1. Chi phí & Độ trễ End-to-End: Dynamic Jev Smart Routing (MMLU-Pro 420 ca live)

Đo trực tiếp trên **420 câu MMLU-Pro** (`fixed-cheap = gemini-3.5-flash-lite` `$0,30 / $2,50`, `fixed-strong = gpt-5.4` `$2,50 / $15,00` với `reasoning_effort = "low"`, `router-jev (balanced · 0.7/0.2/0.1)` dùng TypeSafe `jev-1.14.0` giá `$0,042 / 1M input tokens`):

| Tập dữ liệu | Arm | Chất lượng | Phí sinh LLM (USD) | Phí Jev Router (USD) | Tổng chi phí (USD) | Tiết kiệm vs Fixed Strong | `p50` (ms) | `p95` (ms) | Giảm `p50 / p95` vs Strong |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **`dev`** | `fixed-cheap` | 80,83% (97/120) | `$0,068822` | `$0,000000` | `$0,068822` | −80,7% *(trượt chất lượng)* | `500` | `2.530` | — |
| (120 ca) | `fixed-strong` | 86,67% (104/120) | `$0,355918` | `$0,000000` | `$0,355918` | 0,0% | `1.796` | `9.735` | — |
| | **`router-jev (balanced)`** | **81,67% (98/120)** | `$0,113911` | `$0,006576` | **`$0,120487`** | **−66,1%** *(dùng 33,9%)* | **`733`** | **`3.202`** | **−59,2% / −67,1%** |
| **`public-test`** | `fixed-cheap` | 80,33% (241/300) | `$0,176590` | `$0,000000` | `$0,176590` | −80,0% | `531` | `2.608` | — |
| (300 ca) | `fixed-strong` | 85,00% (255/300) | `$0,883222` | `$0,000000` | `$0,883222` | 0,0% | `1.843` | `8.889` | — |
| | **`router-jev (balanced)`** | **81,00% (243/300)** | `$0,319385` | `$0,016403` | **`$0,335788`** | **−62,0%** *(dùng 38,0%)* | **`734`** | **`3.639`** | **−60,2% / −59,1%** |

**Kết luận hiệu quả kinh tế & hiệu năng**:
- **Tiết kiệm 62,0% – 66,1% tổng chi phí** so với Fixed GPT-5.4 ngay cả khi áp dụng bảng giá Google Standard (`$0,30 / $2,50`) và đã tính đủ phí định tuyến Jev.
- **Giảm mạnh độ trễ cho người dùng cuối**: `p50` giảm từ `1.796–1.843 ms` xuống **`733–734 ms`** (**−59,2% đến −60,2%**); độ trễ đuôi `p95` giảm từ `8.889–9.735 ms` xuống **`3.202–3.639 ms`** (**−59,1% đến −67,1%**).

---

## 2. Phân tách Chi phí & Độ trễ Tầng Phụ trợ (Dynamic Jev & Guardrail)

| Thành phần phụ trợ | Quy mô đo | Đơn giá / Chi phí trung bình | Chi phí ước tính / 1.000 req | Độ trễ `p50` | Độ trễ `p95` | Tỷ trọng trên tổng request |
| --- | --- | --- | ---: | ---: | ---: | --- |
| **Dynamic Jev (`jev-1.14.0`)** | 420 lượt live MMLU-Pro | `$0,042 / 1M input tok` (`$0,00` output) · TB `$0,0000547 / req` | **`$0,0547`** | **`203 ms`** | **`219 – 250 ms`** | Chiếm `< 1,9%` chi phí Fixed Strong |
| **Guardrail cục bộ (`safety-4`)** | 1.000 lượt trên 651 prompt thật | `$0,00` (xử lý hoàn toàn cục bộ) | **`$0,0000`** | **`0,19 ms`** | **`0,39 ms`** *(max `0,62 ms`)* | Chiếm `< 0,03%` tổng độ trễ (~`734 ms`) |

- **Hạch toán minh bạch từng request trên Gateway**: Mọi lượt gọi Dynamic Jev được ghi thành auxiliary call `jev-router` trong bảng `request_auxiliary_calls` và cộng thẳng vào `requests.cost_usd` (ví dụ thực đo trên `My APP`: `req_0ac6e50c...` trên `gpt-5-nano` có tổng chi phí `$0,00007277`, gồm phí Jev `$0,00006812`, `router_ms = 218`; `req_ca18336b...` trên `gemini-3.5-flash-lite` có tổng chi phí `$0,00009736`, gồm phí Jev `$0,00006846`, `router_ms = 281`).

---

## 3. Chi phí Thực tế Chương trình Benchmark Dynamic Jev (MMLU-Pro 420 ca)

Toàn bộ đợt benchmark live đều kiểm soát trần ngân sách qua `BudgetLedger`:

| Hạng mục | `fixed-cheap` (USD) | `fixed-strong` (USD) | Dynamic Jev API (USD) | Tổng chi phí thực chi (USD) |
| --- | ---: | ---: | ---: | ---: |
| MMLU-Pro `dev` (120 ca) | `$0,068822` | `$0,355918` | `$0,006576` | **`$0,431316`** |
| MMLU-Pro `public-test` (300 ca) | `$0,176590` | `$0,883222` | `$0,016403` | **`$1,076215`** |
| **Tổng cộng (420 ca live)** | **`$0,245412`** | **`$1,239140`** | **`$0,022979`** | **`$1,507531`** |

---

## 4. Khuyến nghị Tối ưu Chi phí & Hiệu năng khi Vận hành Production

1. **Chọn chiến lược Dynamic Jev phù hợp mục tiêu ứng dụng**: Dùng mặc định `balanced (0.7 / 0.2 / 0.1)` cho tác vụ tổng quát (đã kiểm chứng tiết kiệm 62–66% chi phí & PASS G-Core); chọn `cost_optimized (0.3 / 0.55 / 0.15)` cho chatbot hỏi đáp đơn giản và `quality_optimized (0.75 / 0.15 / 0.1)` cho tác vụ phân tích/code nặng.
2. **Khai thác Response Cache F01**: Với ứng dụng nội bộ dữ liệu không nhạy cảm (`internal_non_sensitive`), bật `response_cache` trên Routing Policy giúp các lượt cache hit đạt chi phí **`$0`** và bỏ qua cả lượt gọi Jev lẫn LLM đích.
3. **Quản trị 1 danh sách model tập trung**: Admin chỉ cần chọn các model đã xác minh trong một danh sách duy nhất tại `/routing-policy` (và chia sẻ qua Shared Policy cho nhiều app); Jev tự động cân bằng chi phí, độ trễ và chất lượng khi thêm/bớt model mà không cần sửa rule thủ công.
