# Cost & Performance Report — Báo cáo Chi phí & Hiệu năng (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phạm vi**: Phân tích toàn diện chi phí (USD, % tiết kiệm, chi phí định tuyến Jev vs classifier cũ, tổng ngân sách chương trình eval) và hiệu năng độ trễ (`p50`/`p95` của Gateway, Dynamic Jev Router, Classifier cũ và Guardrail) của P-135.
- **Nguồn dữ liệu gốc**: [MMLU-Pro dev (120 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) · [MMLU-Pro public-test (300 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) · [policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md) · [Held-out Lượt 1](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md) · [Held-out Pair 2](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [validation.md](../../specs/009-router-safety-global-policy/validation.md)

---

## 1. Chi phí & Hiệu năng Kiến trúc Production: Dynamic Jev Smart Routing (MMLU-Pro 420 ca live)

Đo trực tiếp trên **420 câu MMLU-Pro** (`fixed-cheap = gemini-3.5-flash-lite` `$0,30 / $2,50`, `fixed-strong = gpt-5.4` `$2,50 / $15,00` với `reasoning_effort = "low"`, `router-jev (balanced · 0.7/0.2/0.1)` dùng TypeSafe `jev-1.14.0` giá `$0,042 / 1M input tokens`):

| Tập dữ liệu | Arm | Chất lượng | Phí sinh LLM (USD) | Phí Jev Router (USD) | Tổng chi phí (USD) | Tiết kiệm vs Fixed Strong | `p50` (ms) | `p95` (ms) | Giảm `p50 / p95` vs Strong |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **`dev`** | `fixed-cheap` | 80,83% (97/120) | `$0,068822` | `$0,000000` | `$0,068822` | −80,7% *(trượt chất lượng)* | `500` | `2.530` | — |
| (120 ca) | `fixed-strong` | 86,67% (104/120) | `$0,355918` | `$0,000000` | `$0,355918` | 0,0% | `1.796` | `9.735` | — |
| | **`router-jev (balanced)`** | **81,67% (98/120)** | `$0,113911` | `$0,006576` | **`$0,120487`** | **−66,1%** *(dùng 33,9%)* | **`733`** | **`3.202`** | **−59,2% / −67,1%** |
| **`public-test`** | `fixed-cheap` | 80,33% (241/300) | `$0,176590` | `$0,000000` | `$0,176590` | −80,0% | `531` | `2.608` | — |
| (300 ca) | `fixed-strong` | 85,00% (255/300) | `$0,883222` | `$0,000000` | `$0,883222` | 0,0% | `1.843` | `8.889` | — |
| | **`router-jev (balanced)`** | **81,00% (243/300)** | `$0,319385` | `$0,016403` | **`$0,335788`** | **−62,0%** *(dùng 38,0%)* | **`734`** | **`3.639`** | **−60,2% / −59,1%** |

**Điểm nổi bật về kinh tế học của Dynamic Jev**:
- **Tiết kiệm 62,0% – 66,1% tổng chi phí** so với Fixed GPT-5.4 ngay cả khi tính theo bảng giá Standard mới của Google (`$0,30 / $2,50`) và đã cộng toàn bộ phí định tuyến Jev.
- **Giảm độ trễ vượt trội**: `p50` giảm từ `1.796–1.843 ms` xuống còn **`733–734 ms`** (**−59,2% đến −60,2%**); độ trễ đuôi `p95` giảm từ `8.889–9.735 ms` xuống **`3.202–3.639 ms`** (**−59,1% đến −67,1%**).
- **Phí Jev cực thấp & được hạch toán minh bạch**: Trên 420 lượt gọi live, phí Jev trung bình chỉ **`$0,0000547 / request`** (`~$0,055 / 1.000 request`, chiếm chưa tới **1,9%** chi phí Fixed Strong). Trên Gateway production, mọi lượt gọi Jev được ghi thành auxiliary call `jev-router` trong `request_auxiliary_calls` và cộng trực tiếp vào `requests.cost_usd` (ví dụ thực đo trên `My APP`: `req_0ac6e50c...` tổng chi phí `$0,00007277`, trong đó phí Jev `$0,00006812`, độ trễ Jev `218 ms`).

---

## 2. Đối chứng Chi phí & Độ trễ: Tầng Định tuyến Jev vs Classifier cũ & Guardrail

### 2.1. So sánh Tầng Định tuyến Phụ trợ (Dynamic Jev vs 3 Model LLM Classifier cũ)

Nguồn: [mmlu-pro_public-test_live/report.json](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/report.json), [classifier_compare.json](../../eval/results/router-security-safety4/classifier_compare.json) (`max_output_tokens=96`) và [classifier_compare_max64.json](../../eval/results/router-security-safety4/classifier_compare_max64.json).

| Tầng định tuyến | Đơn giá Input / Output (USD / 1M token) | Chi phí ước tính / 1.000 req | Chênh lệch giá vs `gpt-5.4-nano` | `p50` (ms) | `p95` (ms) | Ghi chú |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Dynamic Jev (`jev-1.14.0`, Production)** | **`$0,042 / $0,00`** | **`$0,0547`** | **−69,8%** | **`203`** | **`219 – 250`** | Chấm điểm trực tiếp từng ứng viên, không cần phân tầng tĩnh |
| `gpt-6-luna` *(classifier cũ, v4)* | `$0,10 / $0,50` | `$0,0865` | −52,2% | `1.119 – 1.196` | `1.521 – 1.606` | Chậm gấp ~5,5× so với Jev |
| `gpt-4o-mini` *(classifier cũ, v4)* | `$0,15 / $0,60` | `$0,1205` | −33,4% | `969 – 989` | `1.370 – 1.522` | Chậm gấp ~4,8× so với Jev |
| `gpt-5.4-nano-2026-03-17` *(classifier cũ, v4)* | `$0,20 / $1,25` | `$0,1810` | 0,0% | `919 – 1.159` | `1.158 – 1.447` | Từng làm tổng phí Pair 2 vượt 104% Fixed Strong |

### 2.2. Độ trễ Guardrail cục bộ (`safety-4`)

Đo trên 1.000 lượt chạy qua 651 prompt thực tế ([report.json](../../eval/results/router-security-safety4/report.json)):
- **`p50 = 0,19 ms`** · **`p95 = 0,39 ms`** · **`max = 0,62 ms`** — chiếm **< 0,03%** tổng độ trễ một request LLM qua Dynamic Jev (~`734 ms`).

---

## 3. Đối chứng Lịch sử: Hồi quy 3 tuyến (`policy_v20`/`v21`) & Router v2

### 3.1. Hồi quy Production 3 tuyến cũ (`heldout_phungapp_v4`, 20 ca)

| Phiên bản Policy | Chiến lược | Chất lượng | Chi phí catalog 20 ca (USD) | Tiết kiệm vs Fixed GPT-5.4 | Độ trễ `p50` (ms) | Độ trễ `p95` (ms) | Giảm `p50` vs Fixed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **`policy_v20`** | Fixed GPT-5.4 | 20/20 (1,00) | `$0,063358` | — | `4.359` | `8.485` | — |
| (`eval_817958d0...`) | Intelligent Router (3 tuyến) | 20/20 (1,00) | **`$0,033987`** | **−46,4%** *(dùng 53,6%)* | **`2.765`** | `9.828` | **−36,6%** |
| **`policy_v21`** | Fixed GPT-5.4 | 20/20 (1,00) | `$0,063868` | — | `5.078` | `10.360` | — |
| (`eval_c3b0ada6...`) | Intelligent Router *(8 ca fallback 429)* | 20/20 (1,00) | **`$0,032493`** | **−49,1%** *(dùng 50,9%)* | **`2.703`** | `10.625` | **−46,8%** |

### 3.2. Benchmark Held-out Router v2 Lượt 1 (116 ca) & Pair 2 (100 ca)

- **Lượt 1 (`GPT-6 Luna` vs `GPT-5.4`, 116 ca)**: `Fixed-Luna` (`105/116`, `$0,002720`, `3,75%` Strong), `LLM best · Luna v4` (`106/116`, `$0,041941–$0,042673`, `57,82%–58,83%`), `Rules-only` (`106/116`, `$0,045355`, `62,53%`), `Classifier production` (`106/116`, `$0,073394`, `101,19%` — đắt hơn Fixed GPT-5.4 `$0,072533` do fallback 51,7%).
- **Lượt 2 · Pair 2 (`Gemini Flash-Lite` vs `GPT-5.4`, 100 ca)**: `Fixed Flash-Lite` (`70/100`, `$0,007955`, `p50 = 625 ms`), `Fixed GPT-5.4` (`88/100`, `$0,055058`, `p50 = 1.625 ms`), `Rules-only` (`87/100`, `$0,043949`, `79,82%`, `p50 = 1.578 ms`), `Classifier production` (`87/100`, `$0,057607–$0,058254`, `104,63%–105,81%`, `p50 = 3.157 ms`).
- **Bài học đã giải quyết**: Điểm nghẽn lớn nhất của thế hệ Router v2 cũ (chi phí + độ trễ `~900–1.500 ms` của LLM classifier) đã được tháo gỡ triệt để nhờ chuyển sang **Dynamic Jev (`203 ms`, `$0,0547 / 1.000 req`)**.

---

## 4. Tổng Chi phí Chương trình Evaluation Thực tế

Toàn bộ chương trình đánh giá (gồm 5 giai đoạn Router v2 và đợt benchmark công khai Dynamic Jev MMLU-Pro 420 ca) đều được kiểm soát chặt bằng sổ ngân sách (`BudgetLedger`):

| Giai đoạn | Đã quyết toán (USD) | Dự phòng (USD) | Tổng giữ ngân sách (USD) |
| --- | ---: | ---: | ---: |
| 01/12 · Ma trận, judge và embedding | `$1,2779` | `$0,0051` | `$1,2830` |
| D1–D4 · Đối chiếu model mạnh | `$0,5977` | `$0,7413` | `$1,3390` |
| F2–F6 · Scorer v2 và judge | `$0,8877` | `$0,0939` | `$0,9816` |
| H1–H4 · Judge v3, classifier và fit | `$0,3485` | `$0,0039` | `$0,3524` |
| Held-out Lượt 1 (1.298 lượt gọi) | `$0,2444` | `$0,0007` | `$0,2451` |
| Held-out Pair 2 · Attempt 2 (521 lượt gọi thật) | `$0,0840` | `$0,0036` | `$0,0876` |
| Security Classifier Compare (`v4`, 64 & 96 tok, 504 lượt) | `$0,0652` | `$0,0000` | `$0,0652` |
| **Dynamic Jev MMLU-Pro `dev` (120 ca: cheap + strong + Jev)** | **`$0,4313`** | `$0,0000` | **`$0,4313`** |
| **Dynamic Jev MMLU-Pro `public-test` (300 ca: cheap + strong + Jev)** | **`$1,0762`** | `$0,0000` | **`$1,0762`** |
| **Tổng cộng toàn chương trình** | **`$5,0129`** | **`$0,8485`** | **`$5,8614`** |

---

## 5. Khuyến nghị Tối ưu Chi phí & Hiệu năng khi Vận hành Production

1. **Tinh chỉnh chiến lược Dynamic Jev theo từng nhóm ứng dụng**: Dùng mặc định `balanced (0.7 / 0.2 / 0.1)` cho ứng dụng tổng quát (đã chứng minh tiết kiệm 62–66% chi phí & đạt G-Core); chọn `cost_optimized (0.3 / 0.55 / 0.15)` cho chatbot hỏi đáp đơn giản và `quality_optimized (0.75 / 0.15 / 0.1)` cho tác vụ code/phân tích phức tạp.
2. **Khai thác Response Cache F01**: Với ứng dụng nội bộ dữ liệu không nhạy cảm (`internal_non_sensitive`), bật `response_cache` trên Routing Policy giúp các lượt cache hit đạt chi phí **`$0`** và bỏ qua cả lượt gọi Jev lẫn LLM đích.
3. **Quản trị danh sách model tập trung**: Admin chỉ cần chọn tập model đã xác minh trong 1 danh sách duy nhất tại `/routing-policy` (và dùng Shared Policy cho nhiều app); Jev tự động cân bằng giá, độ trễ và chất lượng giữa các model mới bổ sung mà không cần viết lại rule thủ công.
