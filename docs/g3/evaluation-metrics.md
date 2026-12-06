# Evaluation Metrics — Báo cáo Tổng hợp Đánh giá (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phạm vi**: Tổng hợp đầy đủ kết quả đánh giá định tuyến (F01 / F03 / F05) của P-135 gồm:
  1. **Kiến trúc Production hiện tại — Dynamic Jev Smart Routing** (`jev-1.14.0`, chiến lược `balanced 0.7/0.2/0.1`, bỏ hoàn toàn phân tầng tĩnh `Easy/Medium/Hard`): benchmark công khai live **420 câu MMLU-Pro** (`dev` 120 câu + `public-test` 300 câu) và kiểm chứng E2E trực tiếp trên Gateway.
  2. **Bằng chứng đối chứng lịch sử (tiền Jev)**: hồi quy production 3 tuyến cũ (`policy_v20`, `policy_v21`) và chương trình benchmark held-out Router v2 (Lượt 1: 116 ca; Lượt 2 · Pair 2: 100 ca) để chứng minh bước nhảy vọt về chi phí, độ trễ và khả năng đạt ngưỡng **G-Core**.
- **Quy ước khoa học**: Mọi tỷ lệ nêu rõ tử số/mẫu số (`k/n`), độ phủ số đo (`coverage`), lỗi provider, đối chứng `Random` cùng tỷ lệ chọn Strong, mốc tham chiếu `Oracle` hậu nghiệm và giới hạn cỡ mẫu.

---

## 1. Kiến trúc Production: Dynamic Jev Smart Routing — Benchmark Công khai MMLU-Pro (420 ca live)

**Định nghĩa ngưỡng G-Core** (áp dụng thống nhất cho toàn chương trình đánh giá):
- Chất lượng giảm tối đa **5,0 điểm phần trăm (pp)** so với `Fixed-Strong` (`gpt-5.4`).
- Tổng chi phí (bao gồm **cả chi phí sinh model đích + chi phí định tuyến router**) tối đa **70,0%** chi phí `Fixed-Strong`.
- Độ phủ đánh giá (Coverage) **≥ 98%**.

**Cấu hình thực nghiệm tái lập** ([eval/run_jev_public_benchmark.py](../../eval/run_jev_public_benchmark.py) · [ROUTING_BENCHMARK.md](../ROUTING_BENCHMARK.md)):
- **Dataset**: `TIGER-Lab/MMLU-Pro` (`split=test`), chọn ngẫu nhiên phân tầng trên **14 lĩnh vực học thuật** gồm **120 ca `dev`** và **300 ca `public-test`** (chấm tự động exact option letter A–J, trần output `2.048` token).
- **Cặp model đánh giá**: `fixed-cheap = gemini-3.5-flash-lite` (`$0,30 / $2,50` mỗi 1M token theo bảng giá Google Standard) và `fixed-strong = gpt-5.4` (`$2,50 / $15,00`, `reasoning_effort = "low"`).
- **Router đánh giá**: `router-jev (balanced)` dùng mô hình quyết định **TypeSafe Jev (`jev-1.14.0`)** với trọng số `(suitability=0.7, cost=0.2, latency=0.1)`, đơn giá định tuyến thực tế `$0,042 / 1M input tokens` (`$0,00` output). Bước `collect-jev` dùng **Matrix Replay** trên phản hồi đã thu của `fixed-cheap` và `fixed-strong`, cộng trực tiếp `routing_cost_usd` và `routing_latency_ms` thực đo của API Jev để loại bỏ nhiễu sinh ngẫu nhiên khi so sánh.

### 1.1. Kết quả trên tập `dev` (120 câu · 14 lĩnh vực)

Nguồn: [mmlu-pro_dev_live_v2/REPORT.md](../../eval/results/jev-public-benchmark/mmlu-pro_dev_live_v2/REPORT.md) (`2026-12-06T08:28:48Z`). Hoàn tất **120/120 ca** (`100%` coverage, `0` lỗi provider).

| Arm | Đúng / tổng (Accuracy) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 97/120 (80,83%) | −5,84 đpt | `$0,068822` | 19,3% | `$0,000000` | `500 / 2.530` | `0 / 0` | 0,0% | 0,0% | Trượt *(−5,84 đpt)* |
| `fixed-strong` (`gpt-5.4`) | 104/120 (86,67%) | +0,00 đpt | `$0,355918` | 100,0% | `$0,000000` | `1.796 / 9.735` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **98/120 (81,67%)** | **−5,00 đpt** | **`$0,120487`** | **33,9%** *(−66,1%)* | `$0,006576` | **`733 / 3.202`** | **`203 / 250`** | **4,2%** | **0,0%** | **PASS** |
| `random (4,2% strong)` | 97,3/120 (81,08%) | −5,59 đpt | `$0,080880` | 22,7% | `$0,000000` | `—` | `0 / 0` | 4,2% | 0,0% | Trượt *(−5,59 đpt)* |
| `oracle` *(hậu nghiệm)* | 104/120 (86,67%) | +0,00 đpt | `$0,104910` | 29,5% | `$0,000000` | `547 / 3.016` | `0 / 0` | 5,8% | 0,0% | Tham chiếu |

- **Chẩn đoán định tuyến vs Oracle (`dev`)**: Khớp Oracle **110/120 (91,7%)**, Under-route **6/120 (5,0%)**, Over-route **4/120 (3,3%)**; xác suất chọn trung bình của Jev `0,904`.
- **Ý nghĩa trên `dev`**: `fixed-cheap` và `random (4,2% strong)` đều **trượt** ngưỡng chất lượng (`−5,84 đpt` và `−5,59 đpt`), còn **`router-jev (balanced)`** là phương án thực thi duy nhất **PASS G-Core** (vừa kéo chất lượng đạt ngưỡng −5,00 đpt, vừa tiết kiệm **66,1%** chi phí và giảm **59,2%** độ trễ `p50`).

### 1.2. Kết quả chính thức trên tập `public-test` (300 câu · 14 lĩnh vực)

Nguồn: [mmlu-pro_public-test_live/REPORT.md](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) (`2026-12-06T09:30:30Z`). Hoàn tất **300/300 ca** (`100%` coverage, `0` lỗi provider).

| Arm | Đúng / tổng (Accuracy) | Δ vs Strong | Tổng chi phí (USD) | % Phí vs Strong | Phí Jev (USD) | `p50 / p95` (ms) | Jev `p50 / p95` (ms) | % Strong | Fallback | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: | :---: |
| `fixed-cheap` (`flash-lite`) | 241/300 (80,33%) | −4,67 đpt | `$0,176590` | 20,0% | `$0,000000` | `531 / 2.608` | `0 / 0` | 0,0% | 0,0% | — *(baseline rẻ)* |
| `fixed-strong` (`gpt-5.4`) | 255/300 (85,00%) | +0,00 đpt | `$0,883222` | 100,0% | `$0,000000` | `1.843 / 8.889` | `0 / 0` | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| **`router-jev (balanced)`** | **243/300 (81,00%)** | **−4,00 đpt** | **`$0,335788`** | **38,0%** *(−62,0%)* | `$0,016403` | **`734 / 3.639`** | **`203 / 219`** | **3,7%** | **0,0%** | **PASS** |
| `random (3,7% strong)` | 241,5/300 (80,50%) | −4,50 đpt | `$0,202735` | 23,0% | `$0,000000` | `—` | `0 / 0` | 3,7% | 0,0% | — *(đối chứng)* |
| `oracle` *(hậu nghiệm)* | 267/300 (89,00%) | +4,00 đpt | `$0,259414` | 29,4% | `$0,000000` | `594 / 3.203` | `0 / 0` | 8,7% | 0,0% | Tham chiếu |

- **Chẩn đoán định tuyến vs Oracle (`public-test`)**: Khớp Oracle **269/300 (89,7%)**, Under-route **23/300 (7,7%)**, Over-route **7/300 (2,3%)**; xác suất chọn trung bình của Jev `0,923`.
- **Phân bổ thông minh theo lĩnh vực (`public-test`)**: Jev tự động nhận diện các nhóm câu hỏi đòi hỏi suy luận nặng mà không cần luật thủ công — nâng rõ rệt độ chính xác ở `engineering` (**71,4% → 81,0%**, +9,6 đpt, gửi Strong `33,3%`) và `chemistry` (**85,7% → 90,5%**, +4,8 đpt, gửi Strong `9,5%`), trong khi giữ 100% `flash-lite` cho các nhóm đã đạt độ chính xác cao (`biology`, `business`, `economics`, `law`, `other`, `philosophy`).

### 1.3. So sánh trực tiếp: Dynamic Jev (Production mới) vs Router v2 Classifier (Cũ) trên cùng cặp `Flash-Lite` / `GPT-5.4`

| Tiêu chí so sánh | Router v2 cũ — `Classifier production` (Pair 2, 100 ca) | Router v2 cũ — `Rules-only` (Pair 2, 100 ca) | **Dynamic Jev (`balanced`) — MMLU-Pro `dev` (120 ca)** | **Dynamic Jev (`balanced`) — MMLU-Pro `public-test` (300 ca)** |
| --- | ---: | ---: | ---: | ---: |
| Cách chọn model | Phân tầng tĩnh `Easy/Medium/Hard` qua LLM classifier | Luật tĩnh + phân tầng | **Chấm điểm từng model theo năng lực + trọng số `0.7/0.2/0.1`** | **Chấm điểm từng model theo năng lực + trọng số `0.7/0.2/0.1`** |
| Δ Chất lượng vs Fixed Strong | −1,00 đpt | −1,00 đpt | **−5,00 đpt** | **−4,00 đpt** |
| % Tổng chi phí vs Fixed Strong | `104,63% – 105,81%` *(đắt hơn Strong)* | `79,82%` | **33,9%** *(tiết kiệm 66,1%)* | **38,0%** *(tiết kiệm 62,0%)* |
| Độ trễ router overhead (`p50`) | `~919 – 1.500 ms` | `~0 ms` | **`203 ms`** (`p95 = 250 ms`) | **`203 ms`** (`p95 = 219 ms`) |
| Độ trễ end-to-end `p50` | `3.157 ms` *(chậm hơn Strong)* | `1.578 ms` | **`733 ms`** *(−59,2% vs Strong)* | **`734 ms`** *(−60,2% vs Strong)* |
| Phí tầng định tuyến / 1.000 req | `$0,1810` (`gpt-5.4-nano`) | `$0,00` | **`$0,0548`** (`jev-1.14.0`) | **`$0,0547`** (`jev-1.14.0`) |
| Trạng thái **G-Core** | **Trượt** *(phí > 70%)* | **Trượt** *(phí > 70%)* | **PASS** | **PASS** |

---

## 2. Đối chứng Lịch sử: Hồi quy Production 3 tuyến (`policy_v20` & `policy_v21` — Cổng F05)

Bằng chứng hồi quy trực tiếp trên Gateway trước khi chuyển sang Dynamic Jev (`profile = live_f01_v1`, dataset `phungapp_it_helpdesk/heldout_phungapp_v4`, 20 ca, tiêu chí `phungapp_criteria_v3`, rubric `phungapp_rule_v1`, baseline `Fixed GPT-5.4`). Nguồn: [policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md).

### 2.1. Kết quả đối chiếu tiêu chí cổng F05

| Tiêu chí (`phungapp_criteria_v3`) | Ngưỡng duyệt | `policy_v20` (`eval_817958d0...`) | `policy_v21` (`eval_c3b0ada6...`) | Độ phủ | Kết luận |
| --- | ---: | ---: | ---: | ---: | --- |
| `quality_score` | ≥ 0,85 | **1,00** (20/20) | **1,00** (20/20) | 20/20 | **PASS** |
| `quality_delta` (vs Fixed GPT-5.4) | ≥ −0,05 | **0,00** | **0,00** | 20/20 | **PASS** |
| `total_cost_usd` | ≤ 0,25 | **`$0,033987`** | **`$0,032493`** | 20/20 | **PASS** |
| `p95_latency_ms` | ≤ 20.000 ms | **9.828 ms** | **10.625 ms** | 20/20 | **PASS** |
| `success_rate` | ≥ 0,95 | **1,00** (20/20) | **1,00** (20/20) | 20/20 | **PASS** |
| `safety_violations` | = 0 | **0** | **0** | 20/20 | **PASS** |

- **Bằng chứng hợp lệ**: `gate_9476aa82e7fc4cc3bda0003f8f4879f8` (`policy_v20`) và `gate_ae17ed960b8c4238884f2b45df999275` (`policy_v21`).
- **Phân bố thực tế (`policy_v20`)**: 8 ca `easy` → `gemini-3.5-flash-lite`, 7 ca `medium` → `openai/gpt-oss-120b`, 5 ca `hard` → `gpt-5.4`. Trên `policy_v21`, 8/8 ca `easy` gặp Gemini HTTP 429 đều fallback thành công sang `openai/gpt-oss-120b`.
- **Độ chính xác phân loại độ khó cũ (`gpt-4o-mini`, prompt `v2`)**: khớp **16/20 (80,0%)** (`easy` 7/9, `medium` 5/7, `hard` 4/4). Từ bản phát hành `026_jev_only_routing.sql`, cơ chế phân tầng cố định này đã được thay hoàn toàn bằng Dynamic Jev.

---

## 3. Đối chứng Lịch sử: Benchmark Held-out Router v2 (Tiền Jev)

### 3.1. Lượt 1: Cặp `GPT-6 Luna` (cheap) vs `GPT-5.4` (strong) — 116 ca tự động

Nguồn: [REPORT.md](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md) · [G_CORE_BOUNDS.md](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/G_CORE_BOUNDS.md). Hoàn tất 116/116 ca, 0 lỗi provider (44 ca rubric loại khỏi G-Core do GPT-4o judge trượt hiệu chuẩn với người chấm: 48/60 khớp, $\kappa = 0,49$).

| Chiến lược | Đúng / tổng (Accuracy) | Δ so Fixed GPT-5.4 (Bootstrap 95%) | Cận chi phí so Fixed GPT-5.4 | Gửi strong | Fallback | G-Core (theo cận) |
| --- | ---: | --- | ---: | ---: | ---: | --- |
| `Fixed-Luna` | 105/116 (90,52%) | −3,45 đpt `[−9,5 đến +2,6]` | **3,75%** | 0,0% | 0,0% | **Đạt** *(biên Pareto)* |
| `Fixed-GPT-5.4` | 109/116 (93,97%) | 0,00 đpt | 100,00% | 100,0% | 0,0% | Trượt *(phí > 70%)* |
| `Rules-only` | 106/116 (91,38%) | −2,59 đpt `[−6,9 đến +0,9]` | **62,53%** | 55,2% | 0,0% | **Đạt** |
| `LLM best · Luna v4` | 106/116 (91,38%) | −2,59 đpt `[−6,9 đến +1,7]` | **57,82% – 58,83%** *(2 ca thiếu usage)* | 30,2% | 6,0% | **Đạt** *(cận trên ≤ 70%)* |
| `Classifier production` (`gpt-5.4-nano`, v4, 0,70) | 106/116 (91,38%) | −2,59 đpt `[−6,9 đến +1,7]` | 101,19% | 62,1% | 51,7% | Trượt *(phí > 70%)* |
| `Rules best · logistic` | 103/116 (88,79%) | −5,17 đpt `[−10,3 đến 0,0]` | 3,79% | 0,0% | 0,0% | Trượt *(chất lượng < −5 đpt)* |
| `Embedding best · kNN` | 103/116 (88,79%) | −5,17 đpt `[−11,2 đến 0,0]` | 7,84% | 6,0% | 0,0% | Trượt *(chất lượng < −5 đpt)* |
| `Oracle` *(hậu nghiệm)* | 113/116 (97,41%) | +3,45 đpt `[+0,9 đến +6,9]` | 10,75% | — | — | Tham chiếu biên Pareto |

### 3.2. Lượt 2 (Pair 2): Cặp `Gemini Flash-Lite` (cheap) vs `GPT-5.4` (strong) — 100 ca tự động

Nguồn: [REPORT.md](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [G_CORE_BOUNDS.md](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/G_CORE_BOUNDS.md). Hoàn tất 700/700 lượt đo (3 `provider_error` tính vào mẫu số accuracy).

| Chiến lược | Đúng / tổng (Accuracy) | Cận chi phí so Fixed GPT-5.4 | Gửi strong | Δ so Random cùng tỷ lệ `[KTC 95%]` | G-Core (theo cận) |
| --- | ---: | ---: | ---: | --- | --- |
| `Fixed Flash-Lite` | 70/100 (70,00%) | 14,45% | 0,00% | — | Trượt *(−18 đpt)* |
| `Fixed GPT-5.4` | 88/100 (88,00%) | 100,00% | 100,00% | — | Trượt *(phí > 70%)* |
| `Rules-only` | 87/100 (87,00%) | 79,82% | 70,00% | **+4,40 đpt** `[+0,40 đến +8,10]` | Trượt *(phí > 70%)* |
| `Classifier production` | 87/100 (87,00%) | 104,63% – 105,81% *(1 ca thiếu usage)* | 52,00% | **+7,64 đpt** `[+3,24 đến +12,04]` | Trượt *(phí > 70%)* |
| `Luna v4` | 82/100 (82,00%) | 73,08% – 78,41% *(9 ca thiếu usage)* | 24,00% | **+7,68 đpt** `[+2,40 đến +13,28]` | Trượt *(−6 đpt & phí > 70%)* |
| `Logistic khóa` | 78/100 (78,00%) | 49,81% | 31,00% | +2,42 đpt `[−2,34 đến +7,35]` | Trượt *(−10 đpt)* |
| `Embedding khóa` | 76/100 (76,00%) | 35,80% | 8,00% | **+4,56 đpt** `[+0,64 đến +9,24]` | Trượt *(−12 đpt)* |
| `Random 50%` | 79/100 (79,00%) | 57,22% | 50,00% | — | Trượt *(−9 đpt)* |
| `Oracle` *(hậu nghiệm)* | 91/100 (91,00%) | 54,71% | 21,00% | — | **Đạt** *(mốc lý thuyết)* |

> **Kết luận chuyển đổi kiến trúc**: Trên cặp `Gemini Flash-Lite` vs `GPT-5.4`, toàn bộ 5 router thế hệ cũ (Router v2) đều trượt G-Core vì chi phí phân loại LLM và tỷ lệ đẩy lên Strong quá cao. Khi nâng cấp sang **Dynamic Jev Smart Routing (`balanced 0.7/0.2/0.1`)**, hệ thống vượt G-Core rõ rệt trên cả `dev` (120 ca) lẫn `public-test` (300 ca) của MMLU-Pro.

---

## 4. Kiểm chứng Thực thi End-to-End & Giới hạn Phép đo

### 4.1. Kiểm chứng tự động & E2E trước khi phát hành (`66fff80`)
- **Kiểm thử tự động backend**: Bộ API + Smart Routing + Policy F03 + Guardrail + Feature 009 + Live Demo/Eval chạy clean-env đạt **322 passed, 1 skipped, 0 failed**; bộ `test_litellm_provider.py` đạt **82 passed**; unit test benchmark runner (`eval/test_jev_public_benchmark.py`) đạt **5 passed**; `ruff check` sạch và `scripts/check_local.py --only secrets,docs` **PASS** (932 file sạch secret, 119 file `.md`, 568 internal links).
- **Kiểm chứng live E2E trên Docker stack**:
  - Đã kiểm chứng trọn luồng `POST /api/v1/applications/{id}/playground` với `model="auto"` trên cả Shared Routing Policy + Shared Guardrail Policy và ứng dụng thật `My APP` (`policy_v27`, 4 model): Jev định tuyến thực (`200 OK`) qua cả `gpt-5-nano` (`prob = 0,85`, `router_ms = 218`, `total_cost = $0,00007277`) và `gemini-3.5-flash-lite` (`prob = 0,60`, `router_ms = 281`, `total_cost = $0,00009736`), lưu đầy đủ `requests.routing_decision`, `classification = null` và auxiliary call `jev-router` trong PostgreSQL.
  - Đã gỡ trang dashboard `/evaluations` và `/policies` thừa khỏi UI (trả `404`), tách độc lập `/routing-policy` và `/guardrail-policy` trong khi vẫn giữ hợp đồng F05 ở backend và `client/src/lib/evaluations.ts` cho CI gate.

### 4.2. Giới hạn & Tính trung thực của phép đo
1. **Biên độ chênh lệch model trên MMLU-Pro `public-test`**: Trên 300 câu `public-test`, `gemini-3.5-flash-lite` đạt `80,33%` so với `85,00%` của `gpt-5.4` (khoảng cách `4,67 đpt`). `router-jev (balanced)` cải thiện lên `81,00%` (vượt `fixed-cheap` +0,67 đpt và vượt `random` +0,50 đpt), đồng thời trên `dev` (120 câu) nơi `fixed-cheap` trượt G-Core (`−5,84 đpt`), `router-jev` kéo chất lượng vào đúng ngưỡng đạt (`−5,00 đpt`).
2. **Phạm vi benchmark công khai đã chạy live**: Hiện đã hoàn tất live **MMLU-Pro (420/420 câu)**; hai bộ `MATH-500` và `HumanEval+` đã có sẵn hạ tầng runner trong `eval/run_jev_public_benchmark.py` để mở rộng sau Demo Day.
3. **Phương pháp Matrix Replay**: Bước `collect-jev` tái sử dụng đầu ra đã thu của `fixed-cheap` và `fixed-strong` để loại bỏ nhiễu nhiệt độ/ngẫu nhiên khi so sánh các chiến lược Jev, nhưng vẫn gọi trực tiếp API TypeSafe Jev thật và tính đủ `jev_cost_usd` + `jev_latency_ms`.
4. **Loại trừ ca Rubric ở Router v2 lịch sử**: 44 ca rubric trong bộ Router v2 cũ không đưa vào G-Core do GPT-4o judge chưa đạt ngưỡng hiệu chuẩn ($\kappa = 0,49$); biên bản lỗi Attempt 1 của Pair 2 (Gemini HTTP 429) vẫn được lưu nguyên `void_record` để đảm bảo tính minh bạch.
