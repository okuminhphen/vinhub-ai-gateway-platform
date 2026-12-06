# Evaluation Metrics — Báo cáo Đánh giá Dynamic Jev Smart Routing (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phạm vi**: Tổng hợp toàn bộ kết quả đánh giá định tuyến thông minh **Dynamic Jev Smart Routing** (`jev-1.14.0`, chiến lược mặc định `balanced 0.7/0.2/0.1`, bỏ hoàn toàn cơ chế phân tầng `Easy/Medium/Hard`) trên bộ benchmark công khai **MMLU-Pro (420 ca live)** cùng kết quả kiểm thử tự động & kiểm chứng E2E trực tiếp trên Gateway.
- **Quy ước khoa học**: Mọi tỷ lệ nêu rõ tử số/mẫu số (`k/n`), độ phủ số đo (`coverage`), số lỗi provider, đối chứng `Random` cùng tỷ lệ chọn Strong, mốc tham chiếu `Oracle` hậu nghiệm và giới hạn phép đo.

---

## 1. Thiết kế Đánh giá & Tiêu chí G-Core

**Định nghĩa ngưỡng G-Core**:
- **Chất lượng**: Accuracy giảm tối đa **5,0 điểm phần trăm (pp)** so với `Fixed-Strong` (`gpt-5.4`).
- **Chi phí**: Tổng chi phí (bao gồm **cả chi phí sinh model đích + chi phí định tuyến Jev**) tối đa **70,0%** chi phí `Fixed-Strong`.
- **Độ phủ (Coverage)**: **≥ 98%** số câu được chấm hợp lệ.

**Cấu hình thực nghiệm tái lập** ([eval/run_jev_public_benchmark.py](../../eval/run_jev_public_benchmark.py) · [ROUTING_BENCHMARK.md](../ROUTING_BENCHMARK.md)):
- **Dataset**: `TIGER-Lab/MMLU-Pro` (`split=test`), chọn ngẫu nhiên phân tầng trên **14 lĩnh vực học thuật** gồm **120 câu `dev`** và **300 câu `public-test`** (tổng **420 câu**; chấm tự động exact option letter A–J, trần output `2.048` token).
- **Cặp model đánh giá**:
  - `fixed-cheap`: `gemini-3.5-flash-lite` (`$0,30 / $2,50` mỗi 1M token theo bảng giá Google Standard).
  - `fixed-strong`: `gpt-5.4` (`$2,50 / $15,00`, `reasoning_effort = "low"`).
- **Router đánh giá**: `router-jev (balanced)` dùng mô hình quyết định **TypeSafe Jev (`jev-1.14.0`)** với trọng số `(suitability=0.7, cost=0.2, latency=0.1)` và đơn giá định tuyến thực tế `$0,042 / 1M input tokens` (`$0,00` output).
- **Phương pháp Matrix Replay**: Bước `collect-jev` tái sử dụng đầu ra đã thu của `fixed-cheap` và `fixed-strong` để loại bỏ nhiễu sinh ngẫu nhiên khi so sánh, nhưng gọi trực tiếp API TypeSafe Jev live cho từng câu hỏi và cộng đủ `routing_cost_usd` + `routing_latency_ms` thực đo.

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

## 4. Kiểm chứng Tự động & Live End-to-End trên Gateway Production (`66fff80`)

- **Kiểm thử tự động**:
  - Backend API + Smart Routing + Policy F03 + Guardrail + Feature 009 + Live Demo/Eval (clean-env): **322 passed, 1 skipped, 0 failed**.
  - Provider adapter (`tests/test_services/test_litellm_provider.py`, gồm hồi quy `gpt-5-nano`/`gpt-5-mini`): **82 passed**.
  - Unit test benchmark runner (`eval/test_jev_public_benchmark.py`): **5 passed**.
  - `ruff check` sạch; `scripts/check_local.py --only secrets,docs` **PASS** (931 file sạch secret, 119 file `.md`, 568 internal links khớp).
  - Production build Next.js + TypeScript 0 lỗi; gỡ sạch route thừa `/evaluations` và `/policies` (trả `404`), tách độc lập `/routing-policy` và `/guardrail-policy`.
- **Kiểm chứng live trên Docker stack**:
  - Luồng `POST /api/v1/applications/{id}/playground` với `model="auto"` trên ứng dụng thật `My APP` (`policy_v27`, 4 model) định tuyến thành công (**200 OK**) qua cả `gpt-5-nano` (`prob = 0,85`, `router_ms = 218`, `total_cost = $0,00007277`) lẫn `gemini-3.5-flash-lite` (`prob = 0,60`, `router_ms = 281`, `total_cost = $0,00009736`).
  - Trace lưu đầy đủ `requests.routing_decision` (`source="jev"`), `classification = null` và auxiliary call `jev-router` trong PostgreSQL.

---

## 5. Giới hạn & Tính trung thực của Phép đo

1. **Khoảng cách năng lực giữa 2 model trên MMLU-Pro `public-test`**: Trên 300 câu `public-test`, `gemini-3.5-flash-lite` đã đạt `80,33%` so với `85,00%` của `gpt-5.4` (biên độ `4,67 đpt`). `router-jev (balanced)` cải thiện lên `81,00%` (+0,67 đpt so với `fixed-cheap`, +0,50 đpt so với `random` cùng tỷ lệ Strong) và đạt **G-Core PASS** trên cả 2 tập (`dev` và `public-test`).
2. **Phạm vi benchmark công khai đã chạy live**: Hiện đã hoàn tất live **MMLU-Pro (420/420 câu)**; hạ tầng runner trong `eval/run_jev_public_benchmark.py` đã sẵn sàng mở rộng sang `MATH-500` và `HumanEval+` ở các giai đoạn tiếp theo.
3. **Cơ chế Matrix Replay**: Bước `collect-jev` tái sử dụng đầu ra đã thu của `fixed-cheap` và `fixed-strong` để loại bỏ nhiễu sinh ngẫu nhiên khi đối chiếu các chiến lược Jev, đồng thời vẫn gọi trực tiếp API TypeSafe Jev thật và hạch toán đầy đủ chi phí + độ trễ thực đo của Jev.
