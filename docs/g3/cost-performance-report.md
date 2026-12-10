# Cost & Performance Report — Báo cáo Chi phí & Hiệu năng (G3)

> **Phần nói về Jev là lịch sử (06–07/12/2026).** Từ 10/12/2026 Gateway dùng router IRT v3 tự host; Jev không còn chạy. Số liệu router đang chạy ở [evaluation-metrics.md](evaluation-metrics.md#router-irt-v3-đang-chạy). [ADR 001](../adr/001-irt-router-thay-jev.md)

- **Ngày tổng hợp**: 2026-12-07
- **Nhánh / Commit nguồn**: `origin/develop` (đầy đủ 3 bộ benchmark công khai live: 684 ca · 948 lượt Jev)
- **Phạm vi**: Phân tích toàn diện chi phí (USD, % tiết kiệm, chi phí tầng định tuyến Jev, chi phí chạy benchmark) và hiệu năng độ trễ (`p50`/`p95` của Gateway, Dynamic Jev Router và lớp Guardrail cục bộ) của P-135.
- **Nguồn dữ liệu gốc**: [MMLU-Pro dev (120 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) · [MMLU-Pro public-test (300 ca)](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) · [MATH-500 dev (100 ca)](../../eval/results/jev-public-benchmark/math-500_dev_live_v2/REPORT.md) · [HumanEval+ dev (44 ca)](../../eval/results/jev-public-benchmark/humaneval-plus_dev_live/REPORT.md) · [HumanEval+ public-test (120 ca)](../../eval/results/jev-public-benchmark/humaneval-plus_public-test_live/REPORT.md) · [safety-4 latency report](../../eval/results/router-security-safety4/report.json)

---

## 1. Chi phí & Độ trễ End-to-End: Dynamic Jev Smart Routing (684 ca live · 3 bộ công khai)

Đo trực tiếp trên **684 câu thuộc 3 bộ benchmark công khai** (`fixed-cheap = gemini-3.5-flash-lite` `$0,30 / $2,50`, `fixed-strong = gpt-5.4` `$2,50 / $15,00` với `reasoning_effort = "low"`, router TypeSafe `jev-1.14.0` giá `$0,042 / 1M input tokens`):

| Tập dữ liệu | Arm | Chất lượng | Phí sinh LLM (USD) | Phí Jev Router (USD) | Tổng chi phí (USD) | Tiết kiệm vs Fixed Strong | `p50` (ms) | `p95` (ms) | Giảm `p50 / p95` vs Strong |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| **MMLU-Pro `dev`** | `fixed-cheap` | 80,83% (97/120) | `$0,068822` | `$0,000000` | `$0,068822` | −80,7% *(trượt chất lượng)* | `500` | `2.530` | — |
| (120 ca) | `fixed-strong` | 86,67% (104/120) | `$0,355918` | `$0,000000` | `$0,355918` | 0,0% | `1.796` | `9.735` | — |
| | **`router-jev (balanced)`** | **81,67% (98/120)** | `$0,113911` | `$0,006576` | **`$0,120487`** | **−66,1%** *(dùng 33,9%)* | **`733`** | **`3.202`** | **−59,2% / −67,1%** |
| **MMLU-Pro `public-test`** | `fixed-cheap` | 80,33% (241/300) | `$0,176590` | `$0,000000` | `$0,176590` | −80,0% | `531` | `2.608` | — |
| (300 ca) | `fixed-strong` | 85,00% (255/300) | `$0,883222` | `$0,000000` | `$0,883222` | 0,0% | `1.843` | `8.889` | — |
| | **`router-jev (balanced)`** | **81,00% (243/300)** | `$0,319385` | `$0,016403` | **`$0,335788`** | **−62,0%** *(dùng 38,0%)* | **`734`** | **`3.639`** | **−60,2% / −59,1%** |
| **MATH-500 `dev`** | `fixed-cheap` | 81,00% (81/100) | `$0,197772` | `$0,000000` | `$0,197772` | −76,0% | `1.608` | `5.000` | — |
| (100 ca) | `fixed-strong` | 83,00% (83/100) | `$0,825160` | `$0,000000` | `$0,825160` | 0,0% | `4.844` | `19.109` | — |
| | **`router-jev (balanced)`** | **80,00% (80/100)** | `$0,438868` | `$0,004830` | **`$0,443698`** | **−46,2%** *(dùng 53,8%)* | **`1.812`** | `19.312` | **−62,6%** / +1,1% |
| | **`router-jev (quality_opt)`** | **81,00% (81/100)** | `$0,506132` | `$0,004864` | **`$0,510996`** | **−38,1%** *(dùng 61,9%)* | **`1.810`** | `19.343` | **−62,6%** / +1,2% |
| **HumanEval+ `dev`** | `fixed-cheap` | 95,45% (42/44) | `$0,039589` | `$0,000000` | `$0,039589` | −74,1% | `1.453` | `2.266` | — |
| (44 ca) | `fixed-strong` | 95,45% (42/44) | `$0,152632` | `$0,000000` | `$0,152632` | 0,0% | `2.812` | `7.890` | — |
| | **`router-jev (balanced)`** | **95,45% (42/44)** | `$0,050508` | `$0,002223` | **`$0,052731`** | **−65,5%** *(dùng 34,5%)* | **`1.656`** | **`2.468`** | **−41,1% / −68,7%** |
| | **`router-jev (quality_opt)`** | **95,45% (42/44)** | `$0,050508` | `$0,002237` | **`$0,052746`** | **−65,4%** *(dùng 34,6%)* | **`1.656`** | **`2.453`** | **−41,1% / −68,9%** |
| **HumanEval+ `public-test`** | `fixed-cheap` | 87,50% (105/120) | `$0,114591` | `$0,000000` | `$0,114591` | −71,6% | `1.469` | `2.515` | — |
| (120 ca) | `fixed-strong` | 90,83% (109/120) | `$0,403618` | `$0,000000` | `$0,403618` | 0,0% | `2.953` | `4.750` | — |
| | **`router-jev (balanced)`** | **87,50% (105/120)** | `$0,128722` | `$0,006226` | **`$0,134948`** | **−66,6%** *(dùng 33,4%)* | **`1.686`** | **`2.717`** | **−42,9% / −42,8%** |
| | **`router-jev (quality_opt)`** | **88,33% (106/120)** | `$0,143689` | `$0,006261` | **`$0,149951`** | **−62,8%** *(dùng 37,2%)* | **`1.672`** | **`2.780`** | **−43,4% / −41,5%** |

**Kết luận hiệu quả kinh tế & hiệu năng**:
- **Tiết kiệm gộp 58,5% tổng chi phí trên 684 ca live (`$1,087652` vs `$2,620550`)**, dao động **46,2% – 66,6% (`balanced`)** so với Fixed GPT-5.4 trên cả 3 miền tác vụ (Kiến thức tổng quát: **−62,0% đến −66,1%**, Toán suy luận: **−46,2%**, Lập trình Python: **−65,5% đến −66,6%**) ngay cả khi áp dụng bảng giá Google Standard (`$0,30 / $2,50`) và đã tính đủ phí định tuyến Jev.
- **Giảm mạnh độ trễ trung vị `p50` trên cả 3 bộ**: giảm **−41,1% đến −62,6%** (`1.796–1.843 ms → 733–734 ms` trên MMLU-Pro; `4.844 ms → 1.810–1.812 ms` trên MATH-500; `2.812–2.953 ms → 1.656–1.686 ms` trên HumanEval+). Độ trễ đuôi `p95` giảm **−42,8% đến −68,9%** trên MMLU-Pro và HumanEval+; riêng `MATH-500` giữ `p95` tương đương Strong (`~19,3 s`) do 15%–21% bài toán rất khó được gửi lên `gpt-5.4` nằm trọn trong nhóm đuôi `p95`.

---

## 2. Phân tách Chi phí & Độ trễ Tầng Phụ trợ (Dynamic Jev & Guardrail)

| Thành phần phụ trợ | Quy mô đo | Đơn giá / Chi phí trung bình | Chi phí ước tính / 1.000 req | Độ trễ `p50` | Độ trễ `p95` | Tỷ trọng trên tổng request |
| --- | --- | --- | ---: | ---: | ---: | --- |
| **Dynamic Jev (`jev-1.14.0`)** | 948 lượt live trên 3 bộ benchmark | `$0,042 / 1M input tok` (`$0,00` output) · TB `$0,0000523 / req` | **`$0,0523`** | **`203 ms`** | **`218 – 250 ms`** | Chiếm `0,6% – 1,9%` chi phí Fixed Strong |
| **Guardrail cục bộ (`safety-4`)** | 1.000 lượt trên 651 prompt thật | `$0,00` (xử lý hoàn toàn cục bộ) | **`$0,0000`** | **`0,19 ms`** | **`0,39 ms`** *(max `0,62 ms`)* | Chiếm `< 0,03%` tổng độ trễ (~`734 ms`) |

- **Hạch toán minh bạch từng request trên Gateway**: Mọi lượt gọi Dynamic Jev được ghi thành auxiliary call `jev-router` trong bảng `request_auxiliary_calls` và cộng thẳng vào `requests.cost_usd` (ví dụ thực đo trên `My APP`: `req_0ac6e50c...` trên `gpt-5-nano` có tổng chi phí `$0,00007277`, gồm phí Jev `$0,00006812`, `router_ms = 218`; `req_ca18336b...` trên `gemini-3.5-flash-lite` có tổng chi phí `$0,00009736`, gồm phí Jev `$0,00006846`, `router_ms = 281`).

---

## 2.1. Benchmark Response Cache trên Redis 7.4 (Spec 007 — Fernet AES + HMAC-SHA256)

Đo trực tiếp qua HTTP `POST /v1/chat/completions` trên Uvicorn + FastAPI + **Redis 7.4.12** ([gateway-infra-benchmark/REPORT.md](../../eval/results/gateway-infra-benchmark/REPORT.md), độ trễ upstream hiệu chuẩn theo số đo live MMLU-Pro: `Jev = 203 ms`, `Cheap LLM = 530 ms`, `Strong LLM = 1.800 ms`):

| Chế độ / Kịch bản | Số req | Cache Status | Lượt gọi Jev | Lượt gọi LLM | Chi phí / 1.000 req | Mean (ms) | `p50` (ms) | `p95` (ms) | Tiết kiệm / Nhận xét |
| --- | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **Cold (Cache Miss)** | 20 | `miss=20` | 20 | 20 | `$0,5983` | 796,6 | 790,6 | 820,1 | Baseline không cache |
| **Warm (Cache Hit)** | 60 | `hit=60` | **0** | **0** | **`$0,0000`** | **13,3** | **12,1** | **21,9** | **Nhanh hơn 65,3× (`−98,47%` `p50`) · Tiết kiệm 100% phí** |
| **Lưu lượng lặp 20%** | 40 | `hit=8 / miss=32` | 32 | 32 | `$0,4786` | 624,1 | 768,1 | 791,1 | Tiết kiệm **−20,0%** chi phí |
| **Lưu lượng lặp 40%** | 40 | `hit=16 / miss=24` | 24 | 24 | `$0,3590` | 478,3 | 752,0 | 803,4 | Tiết kiệm **−40,0%** chi phí |
| **Lưu lượng lặp 60%** | 40 | `hit=24 / miss=16` | 16 | 16 | `$0,2393` | 342,1 | **44,5** | 910,7 | Tiết kiệm **−60,0%** chi phí (`p50` giảm `−94,3%`) |
| **Kiểm chứng PII (Email+SĐT)** | 20 | `bypass=20` (`0` hit) | 20 | 20 | — | — | — | — | **PASS (`0%` rò rỉ PII vào Redis)** |

- **Vá lỗi tương thích Dynamic Jev + Response Cache**: Trong quá trình đo, phát hiện `src/services/gateway.py` trước đó bỏ qua ghi cache với `model="auto"` dưới Dynamic Jev (do `trace.classification` là `None`) và `_available_models()` trả rỗng khi policy không có bảng `Easy/Medium/Hard`. Đã sửa trực tiếp kèm test hồi quy trong `tests/test_services/test_response_cache.py` (**7/7 passed** trên cả Redis 7.4 thật).

---

## 3. Chi phí Thực tế Toàn bộ Chương trình Benchmark Dynamic Jev (684 ca live · 3 bộ)

Toàn bộ đợt benchmark live đều kiểm soát trần ngân sách qua `BudgetLedger`:

| Hạng mục | Số ca / Lượt Jev | `fixed-cheap` (USD) | `fixed-strong` (USD) | Dynamic Jev API (USD) | Tổng chi phí thực chi (USD) |
| --- | :---: | ---: | ---: | ---: | ---: |
| MMLU-Pro `dev` | 120 / 120 | `$0,068822` | `$0,355918` | `$0,006576` | **`$0,431316`** |
| MMLU-Pro `public-test` | 300 / 300 | `$0,176590` | `$0,883222` | `$0,016403` | **`$1,076215`** |
| MATH-500 `dev` | 100 / 200 | `$0,197772` | `$0,825160` | `$0,009694` | **`$1,032626`** |
| HumanEval+ `dev` | 44 / 88 | `$0,039589` | `$0,152632` | `$0,004460` | **`$0,196681`** |
| HumanEval+ `public-test` | 120 / 240 | `$0,114591` | `$0,403618` | `$0,012487` | **`$0,530696`** |
| **Tổng cộng (3 bộ công khai)** | **684 / 948** | **`$0,597364`** | **`$2,620550`** | **`$0,049620`** | **`$3,267534`** |

---

## 4. Khuyến nghị Tối ưu Chi phí & Hiệu năng khi Vận hành Production

1. **Chọn chiến lược Dynamic Jev phù hợp mục tiêu ứng dụng**: Dùng mặc định `balanced (0.7 / 0.2 / 0.1)` cho tác vụ tổng quát (đã kiểm chứng tiết kiệm 46–67% chi phí & PASS G-Core trên cả 3 bộ); chọn `quality_optimized (0.75 / 0.15 / 0.1)` cho tác vụ toán/code cần nâng chất lượng tối đa (vẫn tiết kiệm 38–65% chi phí & PASS G-Core); chọn `cost_optimized (0.3 / 0.55 / 0.15)` cho chatbot hỏi đáp đơn giản.
2. **Khai thác Response Cache F01**: Với ứng dụng nội bộ dữ liệu không nhạy cảm (`internal_non_sensitive`), bật `response_cache` trên Routing Policy giúp các lượt cache hit đạt chi phí **`$0`** và bỏ qua cả lượt gọi Jev lẫn LLM đích.
3. **Quản trị 1 danh sách model tập trung**: Admin chỉ cần chọn các model đã xác minh trong một danh sách duy nhất tại `/routing-policy` (và chia sẻ qua Shared Policy cho nhiều app); Jev tự động cân bằng chi phí, độ trễ và chất lượng khi thêm/bớt model mà không cần sửa rule thủ công.
