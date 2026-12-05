# Cost & Performance Report — Báo cáo Chi phí & Hiệu năng (G3)

- **Ngày tổng hợp**: 2026-12-04
- **Phạm vi**: Phân tích toàn diện chi phí (USD, % tiết kiệm, chi phí classifier, ngân sách chương trình eval) và hiệu năng độ trễ (`p50`/`p95` của Gateway, Router, Classifier và Guardrail) của P-135.
- **Nguồn dữ liệu gốc**: [policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md) · [Held-out Lượt 1](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md) · [Held-out Pair 2](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [validation.md](../../specs/009-router-safety-global-policy/validation.md) · [f05-router-value-draft/REPORT.md](../../eval/results/f05-router-value-draft/REPORT.md)

---

## 1. Chi phí & Độ trễ trên Hồi quy Production 3 tuyến (`policy_v20` & `policy_v21`)

So sánh trực tiếp **Intelligent Router** (3 tuyến: `gemini-3.5-flash-lite` / `openai/gpt-oss-120b` / `gpt-5.4`) với **Fixed GPT-5.4** trên `heldout_phungapp_v4` (20 ca, cùng đạt `quality_score = 1,00` và `success_rate = 100%`):

| Phiên bản Policy | Chiến lược | Chất lượng | Chi phí catalog 20 ca (USD) | Tiết kiệm chi phí vs Fixed GPT-5.4 | Độ trễ `p50` (ms) | Độ trễ `p95` (ms) | Giảm `p50` vs Fixed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **`policy_v20`** | Fixed GPT-5.4 | 20/20 (1,00) | `$0,063358` | — | `4.359` | `8.485` | — |
| (`eval_817958d0...`) | **Intelligent Router** | 20/20 (1,00) | **`$0,033987`** | **−46,4%** *(dùng 53,6%)* | **`2.765`** | `9.828` | **−36,6%** |
| **`policy_v21`** | Fixed GPT-5.4 | 20/20 (1,00) | `$0,063868` | — | `5.078` | `10.360` | — |
| (`eval_c3b0ada6...`) | **Intelligent Router** *(kèm 8 ca fallback 429)* | 20/20 (1,00) | **`$0,032493`** | **−49,1%** *(dùng 50,9%)* | **`2.703`** | `10.625` | **−46,8%** |

- **Phân tích độ nhạy bảng giá**: Catalog `policy_v20` ghi giá `gemini-3.5-flash-lite` ở mức `$0,10 / $0,40` mỗi 1M token; nếu định giá lại theo bảng giá Standard ngày 02/12/2026 của Google (`$0,30 / $2,50`), chi phí router vẫn chỉ khoảng **57% – 62%** so với Fixed GPT-5.4 (tiết kiệm **38% – 43%**).

---

## 2. Chi phí & Độ trễ trên Benchmark Held-out Router v2

### 2.1. Lượt 1 (`GPT-6 Luna` vs `GPT-5.4`, 116 ca tự động)

| Chiến lược | Đúng / 116 | Cận chi phí 116 ca (USD) | % Chi phí so Fixed GPT-5.4 | Tiết kiệm vs Fixed GPT-5.4 | Biên Pareto |
| --- | ---: | ---: | ---: | ---: | --- |
| `Fixed-Luna` | 105/116 | `$0,002720` | **3,75%** | **−96,25%** | **Có** |
| `Rules best · logistic` | 103/116 | `$0,002748` | 3,79% | −96,21% | Không |
| `Embedding best · kNN` | 103/116 | `$0,005687` | 7,84% | −92,16% | Không |
| `LLM best · Luna v4` | 106/116 | `$0,041941 – $0,042673` | **57,82% – 58,83%** | **−41,17% đến −42,18%** | *(2 ca thiếu usage)* |
| `Rules-only` | 106/116 | `$0,045355` | **62,53%** | **−37,47%** | Không |
| `Fixed-GPT-5.4` | 109/116 | `$0,072533` | 100,00% | 0,00% | Không |
| `Classifier production` (`gpt-5.4-nano`, v4) | 106/116 | `$0,073394` | 101,19% | +1,19% *(đắt hơn do fallback 51,7%)* | Không |
| `Oracle` *(hậu nghiệm)* | 113/116 | `$0,007794` | 10,75% | −89,25% | **Có** *(mốc lý thuyết)* |

### 2.2. Lượt 2 · Pair 2 (`Gemini Flash-Lite` vs `GPT-5.4`, 100 ca tự động)

Độ trễ đã cộng thời gian phân loại của router với thời gian sinh model:

| Chiến lược | Đúng / 100 | Cận chi phí 100 ca (USD) | % Chi phí so Fixed GPT-5.4 | `p50` (ms) | `p95` (ms) | Gửi strong |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `Fixed Flash-Lite` | 70/100 | `$0,007955` | 14,45% | `625` | `1.719` | 0% |
| `Embedding khóa` | 76/100 | `$0,019711` | 35,80% | `1.733` | `4.984` | 8% |
| `Logistic khóa` | 78/100 | `$0,027423` | 49,81% | `875` | `3.843` | 31% |
| `Random 50%` | 79/100 | `$0,031506` | 57,22% | `1.390` | `3.796` | 50% |
| `Luna v4` | 82/100 | `$0,040236 – $0,043168` | 73,08% – 78,41% | `2.845` | `7.000` | 24% |
| `Rules-only` | 87/100 | `$0,043949` | 79,82% | `1.578` | `3.843` | 70% |
| `Fixed GPT-5.4` | 88/100 | `$0,055058` | 100,00% | `1.625` | `3.843` | 100% |
| `Classifier production` | 87/100 | `$0,057607 – $0,058254` | 104,63% – 105,81% | `3.157` | `6.062` | 52% |
| `Oracle` *(hậu nghiệm)* | 91/100 | `$0,030125` | 54,71% | `750` | `6.265` | 21% |

**Bài học hiệu năng quan trọng từ Pair 2**:
- **Chi phí và độ trễ của chính tầng LLM Classifier là điểm nghẽn lớn nhất**: `Classifier production` thêm khoảng `~900–1.500 ms` vào `p50` (đẩy `p50` từ `1.625 ms` lên `3.157 ms`) và cộng thêm chi phí phân loại khiến tổng phí vượt `100%` Fixed GPT-5.4.
- Ngược lại, các bộ định tuyến cục bộ (`Rules-only`: `p50 = 1.578 ms`, `Logistic khóa`: `p50 = 875 ms`) gần như **0 ms overhead** phân loại.

---

## 3. Phân tách Chi phí & Độ trễ Tầng Phụ trợ (Classifier & Guardrail)

### 3.1. So sánh 3 Model Classifier (`prompt_version=v4`, 84 calls/model)

Nguồn: [classifier_compare.json](../../eval/results/router-security-safety4/classifier_compare.json) (`max_output_tokens=96`) và [classifier_compare_max64.json](../../eval/results/router-security-safety4/classifier_compare_max64.json) (`max_output_tokens=64`).

| Model Classifier | Đơn giá Input / Output (USD / 1M token) | Chi phí thực 84 calls | Ước tính / 1.000 req | Chênh lệch giá vs `gpt-5.4-nano` | `p50 / p95` (ms, max 96) | `p50 / p95` (ms, max 64) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gpt-6-luna` | `$0,10 / $0,50` | `$0,0073` | **`$0,0865`** | **−52,2%** | `1.119 / 1.521` | `1.196 / 1.606` |
| `gpt-4o-mini` | `$0,15 / $0,60` | `$0,0101` | `$0,1205` | −33,4% | `969 / 1.370` | `989 / 1.522` |
| `gpt-5.4-nano-2026-03-17` | `$0,20 / $1,25` | `$0,0152` | `$0,1810` | 0,0% | **`919 / 1.158`** | `1.159 / 1.447` |

### 3.2. Độ trễ Guardrail cục bộ (`safety-4`)

Đo trên 1.000 lượt chạy qua 651 prompt thực tế ([report.json](../../eval/results/router-security-safety4/report.json)):
- **`p50 = 0,19 ms`** · **`p95 = 0,39 ms`** · **`max = 0,62 ms`** — chiếm **< 0,02%** tổng độ trễ một request LLM (~1.000–3.000 ms).

---

## 4. Tổng Chi phí Chương trình Evaluation Thực tế

Toàn bộ chương trình đánh giá Router v2 (5 giai đoạn) được kiểm soát chặt bằng sổ ngân sách (budget ledger) với cơ chế giữ dự phòng bảo thủ cho lượt thiếu usage:

| Giai đoạn | Đã quyết toán (USD) | Dự phòng (USD) | Tổng giữ ngân sách (USD) |
| --- | ---: | ---: | ---: |
| 01/12 · Ma trận, judge và embedding | `$1,2779` | `$0,0051` | `$1,2830` |
| D1–D4 · Đối chiếu model mạnh | `$0,5977` | `$0,7413` | `$1,3390` |
| F2–F6 · Scorer v2 và judge | `$0,8877` | `$0,0939` | `$0,9816` |
| H1–H4 · Judge v3, classifier và fit | `$0,3485` | `$0,0039` | `$0,3524` |
| Held-out Lượt 1 (1.298 lượt gọi) | `$0,2444` | `$0,0007` | `$0,2451` |
| Held-out Pair 2 · Attempt 2 (521 lượt gọi thật) | `$0,0840` | `$0,0036` | `$0,0876` |
| Security Classifier Compare (`v4`, 64 & 96 tok, 504 lượt) | `$0,0652` | `$0,0000` | `$0,0652` |
| **Tổng cộng** | **`$3,5054`** | **`$0,8485`** | **`$4,3539`** |

---

## 5. Khuyến nghị Tối ưu Chi phí & Hiệu năng sau Demo Day

1. **Giảm chi phí & độ trễ phân loại**: Kết hợp bộ lọc nhanh cục bộ (rules / logistic / embedding) làm tầng đầu (cascade) và chỉ gọi LLM classifier (`gpt-6-luna`, rẻ hơn 52,2% so với `gpt-5.4-nano`) cho các ca mơ hồ.
2. **Khai thác Response Cache F01**: Với các ứng dụng nội bộ dữ liệu không nhạy cảm (`internal_non_sensitive`), bật `response_cache` trên policy theo app giúp lượt cache hit đạt chi phí **$0** và độ trễ vài mili-giây.
3. **Chọn cặp model hợp lý theo miền bài toán**: Khi model rẻ đã đạt > 90% accuracy trên miền đó (như `GPT-6 Luna` trên Lượt 1), cân nhắc dùng trực tiếp model rẻ làm tuyến mặc định và chỉ định tuyến sang model mạnh cho nhóm tác vụ phức tạp rõ rệt.
