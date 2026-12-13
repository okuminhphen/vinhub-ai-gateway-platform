# Evaluation Metrics — Báo cáo đánh giá định tuyến (G3)

- **Cập nhật**: 2026-12-10. Router đang chạy là **router IRT v3** (mục đầu). Các mục 1–7 là kết quả của router Jev đo ngày 06–07/12/2026, giữ làm lịch sử vì Jev không còn chạy từ 10/12/2026. [ADR 001](../adr/001-irt-router-thay-jev.md)
- **Đọc nhanh vì sao đổi router**: [routing-journey.md](routing-journey.md)

---

## Router IRT v3 (đang chạy)

Nguồn: [router/docs/v3/ket_qua_v3.md](../../router/docs/v3/ket_qua_v3.md) · [bảng đầy đủ](../../router/docs/v3/bang_ket_qua.html) · [dữ liệu](../../router/docs/du_lieu.md) · [phương pháp](../../router/docs/phuong_phap.md)

**Thiết kế phép đo**
- **Dữ liệu**: 3.865 request dạng ứng dụng doanh nghiệp gửi qua Gateway (OpenAI Chat Completions, có system prompt, tài liệu RAG, `tools`, `response_format`), chia 3.561 train và 304 test. 2.676 câu tiếng Việt, 1.189 câu tiếng Anh; câu song ngữ cùng nội dung luôn nằm chung một phía. Sáu nhóm hành vi: Đọc, Sáng tạo, Hành động, Suy luận, Biến đổi, Kiến thức. Câu lấy từ bộ công khai rồi bọc thành request doanh nghiệp theo các ngành của đề AIP-01 (y tế, ô tô, bất động sản), cộng một phần kịch bản ứng dụng tự soạn như CSKH ô tô.
- **Chấm**: mỗi câu được cả 12 model trả lời thật và chấm theo loại câu (LLM chấm 1.266 câu, trắc nghiệm 728, gọi tool 615, so khớp 589, JSON schema 318, IFEval 221, chạy code 81, chạy SQL 47), tổng 35.423 ô model × câu.
- **Cách đo**: 304 câu test gửi trực tiếp qua dịch vụ router IRT (không qua lớp Gateway `/v1/chat/completions`), request chuẩn OpenAI không kèm metadata. % tiền so với dùng Gemini 4 Carbon cho mọi câu.
- **Lưu ý phạm vi G1 (`L135-154`)**: Trong tổng 3.865 request của bộ dữ liệu có 615 câu gọi tool và 318 câu JSON schema (~24%), đo năng lực phân loại/định tuyến của dịch vụ router IRT. Ở phạm vi G1 hiện tại, endpoint Gateway `/v1/chat/completions` chỉ phục vụ request văn bản thuần (`text`) và trả `400 UNSUPPORTED_PARAMETER` nếu gửi `tools` hoặc `response_format` khác `text`. Việc tách bảng kết quả riêng cho tập text-only và đo thêm bộ IT Helpdesk/CSKH thực tế được theo dõi cho vòng đánh giá tiếp theo.

**Năm chế độ của router** (Routing Policy chọn chế độ qua chiến lược)

| Chế độ | Đúng / 304 | % chi phí so với Carbon |
| --- | ---: | ---: |
| `sieu_tiet_kiem` | 92,4% | 1,6% |
| `tiet_kiem` | 95,1% | 3,2% |
| **`can_bang` (mặc định)** | **96,4%** | **8,7%** |
| `dam_bao` | 96,7% | 17,8% |
| `dam_bao_cao` | 98,4% | 46,7% |

**So với dùng một model cho mọi câu, ở cùng mức chi phí**

| Model đơn | Model đúng | % chi phí | Router đúng ở cùng mức chi phí | Chênh |
| --- | ---: | ---: | ---: | ---: |
| claude-haiku-5-5 (rẻ nhất) | 90,1% | 1,7% | 92,4% | **+2,3 điểm (+7 câu)** |
| qwen-flash | 75,7% | 2,4% | 92,4% | +16,8 điểm |
| gpt-5.6-luna | 92,8% | 5,1% | 96,1% | +3,3 điểm |
| gemini-3.1-flash-lite | 84,9% | 7,7% | 96,4% | +11,5 điểm |
| deepseek-v4-flash | 94,4% | 8,4% | 96,4% | **+2,0 điểm (+6 câu)** |
| gemini-4-hydrogen | 97,7% | 28,9% | 97,4% | −0,3 điểm |
| gpt-6.2-sol | 97,4% | 34,7% | 98,0% | +0,7 điểm |
| claude-sonnet-5-5 | 95,7% | 39,9% | 98,4% | +2,6 điểm |
| gemini-4-neon | 98,7% | 82,4% | 98,4% | −0,3 điểm |
| claude-opus-5-5 | 98,7% | 86,3% | 98,4% | −0,3 điểm |
| gemini-4-carbon (tham chiếu) | 98,4% | 100% | 98,4% | 0 |
| gpt-6.2-astra | 98,0% | 116,5% | 98,4% | +0,3 điểm |

**Đọc kết quả**
- **Router hơn model rẻ ở cùng mức tiền.** Ở mức chi phí của Haiku, router đúng thêm 7/304 câu; ở mức của DeepSeek V4 Flash, thêm 6 câu. Đây là câu trả lời cho câu hỏi "router có đáng tiền hơn luôn dùng model rẻ không" (mentor L135-4), khác với kết quả của Jev trên MMLU-Pro (hơn Flash-Lite 2/300 câu với gần gấp đôi chi phí, mục 3).
- **Lợi thế nằm ở vùng chi phí thấp.** Từ khoảng 29% chi phí trở lên, router ngang các model mạnh (chênh trong khoảng ±1 câu), không hơn.
- **Theo cách tính G-Core** (giảm chất lượng tối đa 5 điểm, chi phí tối đa 70% so với model mạnh nhất), nếu lấy Carbon làm mốc thì `can_bang` giảm 2,0 điểm với 8,7% chi phí, đạt.

**Chất lượng bộ đoán**: log-loss 0,280 và ECE 0,003 trên dự đoán ngoài mẫu; đoán đúng nhóm câu 87,8% trên tập test nhưng 62,9% trên 480 câu hỏi tự nhiên (nhóm Biến đổi 10%, Kiến thức 46%); độ khó đoán được tương quan 0,43 với độ khó thật, câu khó hay bị đoán dễ hơn.

**Giới hạn của phép đo**
- Tập test cùng nguồn với tập train và chỉ giữ câu có ít nhất một model làm đúng, nên tỷ lệ đúng cao hơn lưu lượng thật.
- Chưa có khoảng tin cậy. Với 304 câu, một câu là 0,33 điểm; các chênh dưới 1 điểm nằm trong sai số.
- Số đo qua dịch vụ router, chưa đo đầu cuối qua Gateway trên lưu lượng thật, và chưa đo độ trễ của bước chọn model trong báo cáo này.
- Router phân nhóm câu hỏi tự nhiên kém hơn câu trong bộ dữ liệu (62,9% so với 87,8%), nên hiệu quả trên lưu lượng thật có thể thấp hơn.

---

## Lịch sử: router Jev (06–07/12/2026, không còn chạy)

- **Ngày tổng hợp**: 2026-12-07
- **Nhánh / Commit nguồn**: `origin/develop`
- **Phạm vi**: Tổng hợp toàn bộ kết quả đánh giá định tuyến thông minh **Dynamic Jev Smart Routing** (`jev-1.14.0`, chiến lược `balanced 0.7/0.2/0.1` và `quality_optimized 0.75/0.15/0.1`, bỏ hoàn toàn cơ chế phân tầng `Easy/Medium/Hard`) trên **3 bộ benchmark công khai quốc tế (684 ca live · 5/5 tập PASS G-Core)**: **MMLU-Pro** (`420` ca), **MATH-500** (`dev` `100` ca) và **HumanEval+** (`164` ca đầy đủ qua Docker EvalPlus), cùng kết quả kiểm thử tự động & kiểm chứng E2E trực tiếp trên Gateway.
- **Quy ước khoa học**: Mọi tỷ lệ nêu rõ tử số/mẫu số (`k/n`), độ phủ số đo (`coverage`), số lỗi provider, đối chứng `Random` cùng tỷ lệ chọn Strong, mốc tham chiếu `Oracle` hậu nghiệm và giới hạn phép đo.

---

## 1. Thiết kế Đánh giá & Tiêu chí G-Core

**Định nghĩa ngưỡng G-Core**:
- **Chất lượng**: Accuracy / `pass@1` giảm tối đa **5,0 điểm phần trăm (pp)** so với `Fixed-Strong` (`gpt-5.4`).
- **Chi phí**: Tổng chi phí (bao gồm **cả chi phí sinh model đích + chi phí định tuyến Jev**) tối đa **70,0%** chi phí `Fixed-Strong`.
- **Độ phủ (Coverage)**: **≥ 98%** số câu được chấm hợp lệ.

**Cấu hình thực nghiệm tái lập** ([eval/run_jev_public_benchmark.py](../../eval/run_jev_public_benchmark.py) · [ROUTING_BENCHMARK.md](../ROUTING_BENCHMARK.md)):
- **3 bộ dữ liệu công khai (684 ca live)**:
  1. **MMLU-Pro** (`TIGER-Lab/MMLU-Pro`, `split=test`): chọn ngẫu nhiên phân tầng trên **14 lĩnh vực học thuật** gồm **120 câu `dev`** và **300 câu `public-test`** (tổng **420 câu**, chấm exact option letter A–J, trần `2.048` token).
  2. **MATH-500** (`HuggingFaceH4/MATH-500`): **100 câu `dev`** phân tầng trên **7 phân ngành toán học** (`Algebra`, `Counting & Probability`, `Geometry`, `Intermediate Algebra`, `Number Theory`, `Prealgebra`, `Precalculus`; chấm chuẩn hóa toán học `\boxed{}`, trần `4.096` token, dùng chung prompt hậu tố `\boxed{}` cho cả 2 model).
  3. **HumanEval+** (`evalplus/humanevalplus` v0.1.10, **toàn bộ 164/164 bài toán**): **44 bài `dev`** và **120 bài `public-test`**, chấm thực thi code tự động **`pass@1`** trong Docker sandbox cô lập `ganler/evalplus:latest` (`--network none`, `--read-only`, `--cap-drop ALL`, trần `2.048` token).
- **Cặp model đánh giá**:
  - `fixed-cheap`: `gemini-3.5-flash-lite` (`$0,30 / $2,50` mỗi 1M token theo bảng giá Google Standard).
  - `fixed-strong`: `gpt-5.4` (`$2,50 / $15,00`, `reasoning_effort = "low"`).
- **Router đánh giá**: `router-jev` dùng mô hình quyết định **TypeSafe Jev (`jev-1.14.0`)** với chiến lược mặc định `balanced (0.7 / 0.2 / 0.1)` (và đối chiếu thêm `quality_optimized (0.75 / 0.15 / 0.1)` trên `MATH-500` & `HumanEval+`), đơn giá định tuyến thực tế `$0,042 / 1M input tokens` (`$0,00` output).
- **Phương pháp Matrix Replay**: Bước `collect-jev` tái sử dụng đầu ra đã thu của `fixed-cheap` và `fixed-strong` để loại bỏ nhiễu sinh ngẫu nhiên khi so sánh, nhưng gọi trực tiếp API TypeSafe Jev live cho từng câu hỏi và cộng đủ `routing_cost_usd` + `routing_latency_ms` thực đo.

### Bảng tổng hợp 3 bộ benchmark công khai (684 ca live · 5/5 tập PASS G-Core)

| Bộ dữ liệu / Split | Số ca | `fixed-cheap` | `fixed-strong` | `router-jev (balanced)` | `router-jev (quality_optimized)` | Tiết kiệm phí (`balanced`) | `p50` (`bal` vs Strong) | Khớp Oracle (`bal`) | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | :---: |
| **MMLU-Pro `dev`** | 120 | 80,83% | 86,67% | **81,67%** (−5,00 đpt) | — | **−66,1%** | `733` vs `1.796 ms` | 91,7% | **PASS** |
| **MMLU-Pro `public-test`** | 300 | 80,33% | 85,00% | **81,00%** (−4,00 đpt) | — | **−62,0%** | `734` vs `1.843 ms` | 89,7% | **PASS** |
| **MATH-500 `dev`** | 100 | 81,00% | 83,00% | **80,00%** (−3,00 đpt) | **81,00%** (−2,00 đpt, −38,1% phí) | **−46,2%** | `1.812` vs `4.844 ms` | 79,0% | **PASS** |
| **HumanEval+ `dev`** | 44 | 95,45% | 95,45% | **95,45%** (+0,00 đpt) | **95,45%** (+0,00 đpt, −65,4% phí) | **−65,5%** | `1.656` vs `2.812 ms` | 97,7% | **PASS** |
| **HumanEval+ `public-test`** | 120 | 87,50% | 90,83% | **87,50%** (−3,33 đpt) | **88,33%** (−2,50 đpt, −62,8% phí) | **−66,6%** | `1.686` vs `2.953 ms` | 94,2% | **PASS** |

---

## 2. Kết quả trên Tập `dev` (120 câu · 14 lĩnh vực)

Nguồn: [mmlu-pro_dev_live_v2/REPORT.md](../../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) (`2026-12-06T08:28:48Z`). Hoàn tất **120/120 ca** (`100%` coverage, `0` lỗi provider).

| Arm | Đúng / tổng (Accuracy) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 97/120 (80,83%) | −5,84 đpt | `$0,068822` | 19,3% | `$0,000000` | `500 / 2.530` | `0 / 0` | 0,0% | 0,0% | Trượt *(−5,84 đpt)* |
| `fixed-strong` (`gpt-5.4`) | 104/120 (86,67%) | +0,00 đpt | `$0,355918` | 100,0% | `$0,000000` | `1.796 / 9.735` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **98/120 (81,67%)** | **−5,00 đpt** | **`$0,120487`** | **33,9%** *(−66,1%)* | `$0,006576` | **`733 / 3.202`** | **`203 / 250`** | **4,2%** | **0,0%** | **PASS** |
| `random (4,2% strong)` | 97,3/120 (81,08%) | −5,59 đpt | `$0,080880` | 22,7% | `$0,000000` | `—` | `0 / 0` | 4,2% | 0,0% | Trượt *(−5,59 đpt)* |
| `oracle` *(hậu nghiệm)* | 104/120 (86,67%) | +0,00 đpt | `$0,104910` | 29,5% | `$0,000000` | `547 / 3.016` | `0 / 0` | 5,8% | 0,0% | Tham chiếu |

- **Chẩn đoán định tuyến vs Oracle (`dev`)**: Khớp Oracle **110/120 (91,7%)**, Under-route **6/120 (5,0%)**, Over-route **4/120 (3,3%)**; xác suất chọn trung bình của Jev `0,904`.
- **Nhận định chính**: Trên `dev`, cả `fixed-cheap` (`−5,84 đpt`) lẫn `random` cùng tỷ lệ chọn Strong (`−5,59 đpt`) đều **trượt** ngưỡng chất lượng G-Core; **`router-jev (balanced)`** là phương án thực thi duy nhất **PASS G-Core**, đồng thời tiết kiệm **66,1%** chi phí và giảm **59,2%** độ trễ `p50` so với `fixed-strong`.

---

## 3. Kết quả Chính thức trên Tập `public-test` (300 câu · 14 lĩnh vực)

Nguồn: [mmlu-pro_public-test_live/REPORT.md](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) (`2026-12-06T09:30:30Z`). Hoàn tất **300/300 ca** (`100%` coverage, `0` lỗi provider).

| Arm | Đúng / tổng (Accuracy) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 241/300 (80,33%) | −4,67 đpt | `$0,176590` | 20,0% | `$0,000000` | `531 / 2.608` | `0 / 0` | 0,0% | 0,0% | — *(baseline rẻ)* |
| `fixed-strong` (`gpt-5.4`) | 255/300 (85,00%) | +0,00 đpt | `$0,883222` | 100,0% | `$0,000000` | `1.843 / 8.889` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **243/300 (81,00%)** | **−4,00 đpt** | **`$0,335788`** | **38,0%** *(−62,0%)* | `$0,016403` | **`734 / 3.639`** | **`203 / 219`** | **3,7%** | **0,0%** | **PASS** |
| `random (3,7% strong)` | 241,5/300 (80,50%) | −4,50 đpt | `$0,202735` | 23,0% | `$0,000000` | `—` | `0 / 0` | 3,7% | 0,0% | — *(đối chứng)* |
| `oracle` *(hậu nghiệm)* | 267/300 (89,00%) | +4,00 đpt | `$0,259414` | 29,4% | `$0,000000` | `594 / 3.203` | `0 / 0` | 8,7% | 0,0% | Tham chiếu |

- **Chẩn đoán định tuyến vs Oracle (`public-test`)**: Khớp Oracle **269/300 (89,7%)**, Under-route **23/300 (7,7%)**, Over-route **7/300 (2,3%)**; xác suất chọn trung bình của Jev `0,923`.

### 3.1. Chi tiết theo 14 Lĩnh vực Học thuật (`public-test`, 300 câu)

| Lĩnh vực (Category) | Số câu | `fixed-cheap` (%) | `fixed-strong` (%) | `router-jev (balanced)` (%) | % Jev gửi Strong |
| --- | ---: | ---: | ---: | ---: | ---: |
| `biology` | 21 | 90,5% | 95,2% | 90,5% | 0,0% |
| `business` | 21 | 90,5% | 95,2% | 90,5% | 0,0% |
| `chemistry` | 21 | 85,7% | 95,2% | **90,5%** *(+4,8 đpt)* | 9,5% |
| `computer science` | 21 | 66,7% | 71,4% | 66,7% | 0,0% |
| `economics` | 21 | 85,7% | 85,7% | 85,7% | 0,0% |
| `engineering` | 21 | 71,4% | 85,7% | **81,0%** *(+9,6 đpt)* | 33,3% |
| `health` | 21 | 71,4% | 76,2% | 71,4% | 0,0% |
| `history` | 21 | 66,7% | 76,2% | 66,7% | 0,0% |
| `law` | 22 | 77,3% | 77,3% | 77,3% | 0,0% |
| `math` | 22 | 86,4% | 86,4% | 86,4% | 4,5% |
| `other` | 22 | 90,9% | 95,5% | 90,9% | 0,0% |
| `philosophy` | 22 | 68,2% | 72,7% | 68,2% | 0,0% |
| `physics` | 22 | 95,5% | 90,9% | 90,9% | 4,5% |
| `psychology` | 22 | 77,3% | 86,4% | 77,3% | 0,0% |

**Nhận định theo lĩnh vực**: Không cần cấu hình luật thủ công theo miền, Jev tự động tập trung ngân sách model mạnh vào các nhóm câu hỏi tính toán/kỹ thuật nặng (`engineering`: **71,4% → 81,0%**, +9,6 đpt; `chemistry`: **85,7% → 90,5%**, +4,8 đpt) trong khi giữ 100% model rẻ cho các nhóm mà `flash-lite` đã xử lý tốt (`biology`, `business`, `economics`, `law`, `other`, `philosophy`).

---

## 4. Kết quả trên Bộ Toán học `MATH-500` (`dev`, 100 câu · 7 phân ngành)

Nguồn: [math-500_dev_live_v2/REPORT.md](../../eval/results/jev-public-benchmark/math-500_dev_live_v2/REPORT.md) (`2026-12-07T08:11:24Z`). Hoàn tất **100/100 ca** (`100%` coverage, `0` lỗi provider).

| Arm | Đúng / tổng (Accuracy) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 81/100 (81,00%) | −2,00 đpt | `$0,197772` | 24,0% | `$0,000000` | `1.608 / 5.000` | `0 / 0` | 0,0% | 0,0% | — *(baseline rẻ)* |
| `fixed-strong` (`gpt-5.4`) | 83/100 (83,00%) | +0,00 đpt | `$0,825160` | 100,0% | `$0,000000` | `4.844 / 19.109` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **80/100 (80,00%)** | **−3,00 đpt** | **`$0,443698`** | **53,8%** *(−46,2%)* | `$0,004830` | **`1.812 / 19.312`** | **`203 / 233`** | **15,0%** | **0,0%** | **PASS** |
| **`router-jev (quality_optimized)`** | **81/100 (81,00%)** | **−2,00 đpt** | **`$0,510996`** | **61,9%** *(−38,1%)* | `$0,004864` | **`1.810 / 19.343`** | **`203 / 218`** | **21,0%** | **0,0%** | **PASS** |
| `random (15,0% strong)` | 81,3/100 (81,30%) | −1,70 đpt | `$0,291880` | 35,4% | `$0,000000` | `—` | `0 / 0` | 15,0% | 0,0% | — *(đối chứng)* |
| `oracle` *(hậu nghiệm)* | 87/100 (87,00%) | +4,00 đpt | `$0,212034` | 25,7% | `$0,000000` | `1.640 / 7.641` | `0 / 0` | 6,0% | 0,0% | Tham chiếu |

- **Chẩn đoán định tuyến vs Oracle (`MATH-500 dev`)**: `balanced` khớp Oracle **79/100 (79,0%)** (`6%` under-route, `9%` over-route); `quality_optimized` khớp Oracle **75/100 (75,0%)** (`5%` under-route, `14%` over-route).
- **Phân bổ Strong theo độ khó bài toán (7 phân ngành)**: Jev đẩy **0,0%** lên Strong ở `Algebra` (22 câu, giữ 90,9%), nhưng tự động đẩy **57,1% (`balanced`) – 64,3% (`quality_optimized`)** ở `Intermediate Algebra` (14 câu — nhóm khó nhất có độ chênh 14,3 đpt giữa Strong và Cheap) và **27,3% – 45,5%** ở `Precalculus` (11 câu); ở `Counting & Probability` (7 câu), `quality_optimized` đạt **85,7%** (vượt cả `fixed-cheap` và `fixed-strong` cùng 71,4%). Độ trễ `p50` giảm **62,6%** (`4.844 ms → 1.810–1.812 ms`).

---

## 5. Kết quả trên Bộ Lập trình `HumanEval+` Đầy đủ (164 bài · Docker EvalPlus `pass@1`)

Chấm thực thi code Python trong container `ganler/evalplus:latest` cô lập mạng & read-only. Hoàn tất **164/164 bài** (`44 dev` + `120 public-test`, `100%` coverage, `0` lỗi provider).

### 5.1. Tập `dev` (44 bài) — [humaneval-plus_dev_live/REPORT.md](../../eval/results/jev-public-benchmark/humaneval-plus_dev_live/REPORT.md)

| Arm | Pass@1 (`k/n`) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 42/44 (95,45%) | +0,00 đpt | `$0,039589` | 25,9% | `$0,000000` | `1.453 / 2.266` | `0 / 0` | 0,0% | 0,0% | — *(baseline rẻ)* |
| `fixed-strong` (`gpt-5.4`) | 42/44 (95,45%) | +0,00 đpt | `$0,152632` | 100,0% | `$0,000000` | `2.812 / 7.890` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **42/44 (95,45%)** | **+0,00 đpt** | **`$0,052731`** | **34,5%** *(−65,5%)* | `$0,002223` | **`1.656 / 2.468`** | **`203 / 250`** | **2,3%** | **0,0%** | **PASS** |
| **`router-jev (quality_optimized)`** | **42/44 (95,45%)** | **+0,00 đpt** | **`$0,052746`** | **34,6%** *(−65,4%)* | `$0,002237` | **`1.656 / 2.453`** | **`203 / 233`** | **2,3%** | **0,0%** | **PASS** |
| `oracle` *(hậu nghiệm)* | 42/44 (95,45%) | +0,00 đpt | `$0,039589` | 25,9% | `$0,000000` | `1.453 / 2.266` | `0 / 0` | 0,0% | 0,0% | Tham chiếu |

- **Khớp Oracle (`dev`)**: **43/44 (97,7%)** (`0,0%` under-route, `2,3%` over-route); giữ nguyên **95,45% pass@1** trong khi tiết kiệm **65,5%** chi phí và giảm `p95` **68,7%** (`7.890 → 2.468 ms`).

### 5.2. Tập Chính thức `public-test` (120 bài) — [humaneval-plus_public-test_live/REPORT.md](../../eval/results/jev-public-benchmark/humaneval-plus_public-test_live/REPORT.md)

| Arm | Pass@1 (`k/n`) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 105/120 (87,50%) | −3,33 đpt | `$0,114591` | 28,4% | `$0,000000` | `1.469 / 2.515` | `0 / 0` | 0,0% | 0,0% | — *(baseline rẻ)* |
| `fixed-strong` (`gpt-5.4`) | 109/120 (90,83%) | +0,00 đpt | `$0,403618` | 100,0% | `$0,000000` | `2.953 / 4.750` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **105/120 (87,50%)** | **−3,33 đpt** | **`$0,134948`** | **33,4%** *(−66,6%)* | `$0,006226` | **`1.686 / 2.717`** | **`203 / 250`** | **0,8%** | **0,0%** | **PASS** |
| **`router-jev (quality_optimized)`** | **106/120 (88,33%)** | **−2,50 đpt** | **`$0,149951`** | **37,2%** *(−62,8%)* | `$0,006261` | **`1.672 / 2.780`** | **`203 / 233`** | **2,5%** | **0,0%** | **PASS** |
| `random (0,8% strong)` | 105,04/120 (87,53%) | −3,30 đpt | `$0,116903` | 29,0% | `$0,000000` | `—` | `0 / 0` | 0,8% | 0,0% | — *(đối chứng)* |
| `oracle` *(hậu nghiệm)* | 111/120 (92,50%) | +1,67 đpt | `$0,127640` | 31,6% | `$0,000000` | `1.469 / 2.593` | `0 / 0` | 5,0% | 0,0% | Tham chiếu |

- **Khớp Oracle (`public-test`)**: **113/120 (94,2%)** cho cả `balanced` (`5,0%` under-route, `0,8%` over-route) và `quality_optimized` (`4,2%` under-route, `0,8%` over-route). Khi chuyển sang `quality_optimized`, chất lượng tăng từ `87,50% → 88,33%` (giảm độ hụt từ −3,33 xuống −2,50 đpt) trong khi vẫn tiết kiệm **62,8%** chi phí và giảm `p50` **43,4%** (`2.953 → 1.672 ms`).

---

## 6. Kiểm chứng Tự động & Live End-to-End trên Gateway Production

> Coverage `src/`, bảng tiêu chí Must → test và phản hồi người dùng thử nằm ở [Bằng chứng đánh giá bổ sung](evaluation-evidence.md). Số test dưới đây lấy từ lần tổng hợp ngày 07/12.

- **Kiểm thử tự động**:
  - Backend API + Smart Routing + Policy F03 + Guardrail + Feature 009 + Live Demo/Eval (clean-env): **322 passed, 1 skipped, 0 failed**.
  - Provider adapter (`tests/test_services/test_litellm_provider.py`, gồm hồi quy `gpt-5-nano`/`gpt-5-mini`): **82 passed**.
  - Unit test benchmark runner (`eval/test_jev_public_benchmark.py`): **6 passed**.
  - `ruff check` sạch; `scripts/check_local.py --only secrets,docs` **PASS**.
  - Production build Next.js + TypeScript 0 lỗi; gỡ sạch route thừa `/evaluations` và `/policies` (trả `404`), tách độc lập `/routing-policy` và `/guardrail-policy`.
- **Kiểm chứng live trên Docker stack**:
  - Luồng `POST /api/v1/applications/{id}/playground` với `model="auto"` trên ứng dụng thật `My APP` (`policy_v27`, 4 model) định tuyến thành công (**200 OK**) qua cả `gpt-5-nano` (`prob = 0,85`, `router_ms = 218`, `total_cost = $0,00007277`) lẫn `gemini-3.5-flash-lite` (`prob = 0,60`, `router_ms = 281`, `total_cost = $0,00009736`).
  - Trace lưu đầy đủ `requests.routing_decision` (`source="jev"`), `classification = null` và auxiliary call `jev-router` trong PostgreSQL.

---

## 7. Giới hạn & Tính trung thực của Phép đo

1. **Biên độ chênh lệch năng lực giữa `gemini-3.5-flash-lite` và `gpt-5.4 (low)`**: Trên cả 3 bộ công khai, `gemini-3.5-flash-lite` đã đạt chất lượng cao sẵn (`80,33%–80,83%` MMLU-Pro, `81,00%` MATH-500, `87,50%–95,45%` HumanEval+), nên khoảng cách tới `gpt-5.4 (low)` chỉ ở mức `0,00–5,84 đpt`. Do đó giá trị lớn nhất của Dynamic Jev thể hiện rõ ở: (a) **bảo vệ ngưỡng chất lượng G-Core** ngay cả trên các tập mà `fixed-cheap` trượt (`MMLU-Pro dev`: `−5,84 đpt → −5,00 đpt`), (b) **nâng độ chính xác khi chọn `quality_optimized`** (`MATH-500`: `80% → 81%`, `HumanEval+ test`: `87,50% → 88,33%`), và (c) **tiết kiệm 46,2%–66,6% chi phí cùng 41,1%–62,6% độ trễ `p50`** so với dùng cố định model mạnh.
2. **Mức độ bảo thủ của Jev trên bài toán toán học (`MATH-500`)**: Trên `MATH-500 dev`, Jev gửi `15%–21%` bài toán sang `gpt-5.4` (cao hơn mốc Oracle `6%`) và một số bài `Intermediate Algebra` vẫn bị under-route, khiến `balanced` đạt `80,00%` so với `81,00%` của `fixed-cheap` (dù vẫn **PASS G-Core** ở mức −3,00 đpt và −46,2% chi phí). Đây là dữ liệu thực tế trung thực cho thấy với workload toán nặng có thể ưu tiên `quality_optimized` hoặc tinh chỉnh thêm mô tả năng lực model trong metadata.
3. **Phạm vi tập `MATH-500`**: Hiện đã hoàn tất live **100/100 câu `MATH-500 dev`** phân tầng đủ 7 phân ngành (cùng toàn bộ **420/420 MMLU-Pro** và toàn bộ **164/164 HumanEval+**); tập `MATH-500 public-test` (400 câu) có thể chạy mở rộng bất kỳ lúc nào với cùng CLI trong `docs/ROUTING_BENCHMARK.md`.
4. **Cơ chế Matrix Replay**: Bước `collect-jev` tái sử dụng đầu ra đã thu của `fixed-cheap` và `fixed-strong` để loại bỏ nhiễu sinh ngẫu nhiên khi đối chiếu các chiến lược Jev, đồng thời vẫn gọi trực tiếp API TypeSafe Jev thật và hạch toán đầy đủ chi phí + độ trễ thực đo của Jev.
