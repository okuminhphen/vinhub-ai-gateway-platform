# Evaluation Metrics — Báo cáo Tổng hợp Đánh giá (G3)

- **Ngày tổng hợp**: 2026-12-04
- **Phạm vi**: Tổng hợp đầy đủ kết quả đánh giá định tuyến (F05) của P-135 trên cả luồng hồi quy production (`policy_v20`, `policy_v21`) và chương trình benchmark held-out độc lập (Router v2 Lượt 1 và Lượt 2 · Pair 2).
- **Quy ước khoa học**: Mọi tỷ lệ nêu rõ tử số/mẫu số (`k/n`), khoảng tin cậy (Wilson 95% hoặc Bootstrap ghép cặp 95%), độ phủ số đo (`available/expected`) và giới hạn cỡ mẫu.

---

## 1. Hồi quy Production 3 tuyến (`policy_v20` & `policy_v21` — Cổng F05)

Bằng chứng hồi quy trực tiếp trên Gateway production (`profile = live_f01_v1`, dataset `phungapp_it_helpdesk/heldout_phungapp_v4`, 20 ca, tiêu chí `phungapp_criteria_v3`, rubric `phungapp_rule_v1`, baseline `Fixed GPT-5.4`). Nguồn: [policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md).

### 1.1. Kết quả đối chiếu tiêu chí cổng F05

| Tiêu chí (`phungapp_criteria_v3`) | Ngưỡng duyệt | `policy_v20` (`eval_817958d0...`) | `policy_v21` (`eval_c3b0ada6...`) | Độ phủ | Kết luận |
| --- | ---: | ---: | ---: | ---: | --- |
| `quality_score` | ≥ 0,85 | **1,00** (20/20) | **1,00** (20/20) | 20/20 | **PASS** |
| `quality_delta` (vs Fixed GPT-5.4) | ≥ −0,05 | **0,00** | **0,00** | 20/20 | **PASS** |
| `total_cost_usd` | ≤ 0,25 | **$0,033987** | **$0,032493** | 20/20 | **PASS** |
| `p95_latency_ms` | ≤ 20.000 ms | **9.828 ms** | **10.625 ms** | 20/20 | **PASS** |
| `success_rate` | ≥ 0,95 | **1,00** (20/20) | **1,00** (20/20) | 20/20 | **PASS** |
| `safety_violations` | = 0 | **0** | **0** | 20/20 | **PASS** |

- **Bằng chứng hợp lệ**: `gate_9476aa82e7fc4cc3bda0003f8f4879f8` (`policy_v20`, hiệu lực đến `2026-12-09T11:19:25Z`) và `gate_ae17ed960b8c4238884f2b45df999275` (`policy_v21`, hiệu lực đến `2026-12-09T15:53:19Z`).
- **Phân bố định tuyến thực tế (`policy_v20`)**: 8 ca `easy` → `gemini-3.5-flash-lite`, 7 ca `medium` → `openai/gpt-oss-120b`, 5 ca `hard` → `gpt-5.4`. Trên `policy_v21`, 8 ca `easy` gặp Gemini HTTP 429 đều fallback thành công sang `openai/gpt-oss-120b` (0 lỗi Groq 429).

### 1.2. Độ chính xác phân loại độ khó (`policy_v20`)

Đối chiếu nhãn chuẩn `difficulty` trong dataset với nhãn dự đoán `classifier_predicted_difficulty` (`gpt-4o-mini`, prompt `v2`): khớp **16/20 (80,0%)**, đặc biệt **4/4 (100%)** ca `hard` được nhận diện đúng (không hạ nhầm ca khó nào).

| Nhãn chuẩn dataset | Dự đoán `easy` | Dự đoán `medium` | Dự đoán `hard` | Khớp / tổng |
| --- | ---: | ---: | ---: | ---: |
| `easy` | 7 | 2 | 0 | 7/9 |
| `medium` | 1 | 5 | 1 | 5/7 |
| `hard` | 0 | 0 | 4 | **4/4** |

---

## 2. Benchmark Held-out Độc lập — Router v2 (Tiêu chí G-Core)

**Định nghĩa ngưỡng G-Core** (chốt trước ngày 01/12/2026): chất lượng giảm tối đa **5 điểm phần trăm** so với `Fixed GPT-5.4` và tổng chi phí (sinh + classifier/router) tối đa **70%** chi phí `Fixed GPT-5.4`.

### 2.1. Lượt 1: Cặp `GPT-6 Luna` (cheap) vs `GPT-5.4` (strong) — 116 ca tự động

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

**Nhận định chính Lượt 1**:
- **3 phương án đạt G-Core** khi xét cả cận trên chi phí: `Fixed-Luna`, `LLM best · Luna v4` và `Rules-only`.
- Vì `GPT-6 Luna` đã rất mạnh trên tập này (`105/116` với chỉ `3,75%` chi phí `GPT-5.4`), không có router nào vừa rẻ hơn vừa chính xác hơn `Fixed-Luna` trên cặp model này.
- `Classifier production` (`gpt-5.4-nano`, ngưỡng `0,70`) có tỷ lệ fallback `51,7%` (gộp confidence thấp và lỗi/timeout), kéo tổng chi phí lên `101,19%`.

### 2.2. Lượt 2 (Pair 2): Cặp `Gemini Flash-Lite` (cheap) vs `GPT-5.4` (strong) — 100 ca tự động

Nguồn: [REPORT.md](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [G_CORE_BOUNDS.md](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/G_CORE_BOUNDS.md). Hoàn tất 700/700 lượt đo (3 `provider_error` tính vào mẫu số accuracy).

| Chiến lược | Đúng / tổng (Accuracy) | Cận chi phí so Fixed GPT-5.4 | Gửi strong | Δ so Random cùng tỷ lệ `[KTC 95%]` | G-Core (theo cận) |
| --- | ---: | ---: | ---: | ---: | --- |
| `Fixed Flash-Lite` | 70/100 (70,00%) | 14,45% | 0,00% | — | Trượt *(−18 đpt)* |
| `Fixed GPT-5.4` | 88/100 (88,00%) | 100,00% | 100,00% | — | Trượt *(phí > 70%)* |
| `Rules-only` | 87/100 (87,00%) | 79,82% | 70,00% | **+4,40 đpt** `[+0,40 đến +8,10]` | Trượt *(phí > 70%)* |
| `Classifier production` | 87/100 (87,00%) | 104,63% – 105,81% *(1 ca thiếu usage)* | 52,00% | **+7,64 đpt** `[+3,24 đến +12,04]` | Trượt *(phí > 70%)* |
| `Luna v4` | 82/100 (82,00%) | 73,08% – 78,41% *(9 ca thiếu usage)* | 24,00% | **+7,68 đpt** `[+2,40 đến +13,28]` | Trượt *(−6 đpt & phí > 70%)* |
| `Logistic khóa` | 78/100 (78,00%) | 49,81% | 31,00% | +2,42 đpt `[−2,34 đến +7,35]` | Trượt *(−10 đpt)* |
| `Embedding khóa` | 76/100 (76,00%) | 35,80% | 8,00% | **+4,56 đpt** `[+0,64 đến +9,24]` | Trượt *(−12 đpt)* |
| `Random 50%` | 79/100 (79,00%) | 57,22% | 50,00% | — | Trượt *(−9 đpt)* |
| `Oracle` *(hậu nghiệm)* | 91/100 (91,00%) | 54,71% | 21,00% | — | **Đạt** *(mốc lý thuyết)* |

**Nhận định chính Pair 2**:
- Khi khoảng cách năng lực giữa model rẻ và model mạnh lớn (`70%` vs `88%`, chênh 18 đpt), **4/5 router** (`Rules-only`, `Classifier production`, `Luna v4`, `Embedding khóa`) đều vượt đối chứng **Random cùng tỷ lệ chọn strong** có ý nghĩa thống kê (cận dưới KTC 95% > 0), chứng minh tín hiệu phân loại có giá trị thật.
- Tuy nhiên, **chưa có router nào đạt đồng thời hai ngưỡng G-Core trên Pair 2** (các router giữ được chất lượng 87/100 như `Rules-only` và `Classifier production` đều tốn > 70% chi phí, trong đó `Classifier production` chịu thêm phí của chính lượt gọi classifier).

---

## 3. Giới hạn & Tính trung thực của phép đo

1. **Cỡ mẫu**: Bộ hồi quy production `heldout_phungapp_v4` có 20 ca; hai bộ held-out Router v2 có 100–116 ca chấm tự động — khoảng tin cậy ghép cặp vẫn rộng khoảng 6–12 đpt.
2. **Loại trừ ca Rubric**: 44 ca rubric trong bộ Router v2 không đưa vào G-Core do bộ chấm LLM-as-a-judge (GPT-4o) chưa đạt ngưỡng hiệu chuẩn với người chấm ($\kappa = 0,49$).
3. **Minh bạch biên bản lỗi**: Attempt 1 của Pair 2 (dừng ở 555/700 lượt do Gemini trả HTTP 429 hàng loạt) được lưu nguyên biên bản `void_record` trong JSON gốc thay vì xóa bỏ; Attempt 2 chạy lại hoàn chỉnh 700/700 lượt.
4. **Kiểm thử tự động song hành**: Toàn bộ bộ test backend + PostgreSQL 17 (`p135_test`) đạt **1.313 passed, 7 skipped, 0 failed**; kiểm thử frontend (`test:evaluations` 15/15, `test:routes` 2/2) và hồi quy fixture `--strict` đều **PASS**.
