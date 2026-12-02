# Pair 2 · Gemini 3.5 Flash-Lite và GPT-5.4

Dev Clean v2 · 192/278 ca đối chiếu · fold sizes [68, 66, 20, 19, 19] · `reference-v2` · judge tắt.

## L1 · Flash-Lite

| Loại chấm | Ghi nhận / dự kiến | Có văn bản | Kết thúc length | Đúng / chấm được |
| --- | ---: | ---: | ---: | ---: |
| reference | 53/85 | 53 | 0 | 30/53 |
| json | 79/133 | 79 | 0 | 68/79 |
| tool | 60/60 | 58 | 0 | 12/58 |

Sổ lượt này · quyết toán `$0.0293181` · chờ đối soát `$0.0158940` · tổng cam kết `$0.0452121` qua 212 lượt gọi. Tái dùng bản ghi GPT-5.4, Luna, Nano và embedding.

Flash-Lite dừng khi phần còn lại của trần L1 0,05 USD không đủ đặt trước cho lượt gọi tiếp theo.

## L2 · So sánh trên dev

| Strategy | Đúng / tổng (%) | USD (% strong) | Phí router USD | p50 / p95 ms | % strong | G-Core | CI 95% vs strong (điểm %) | CI 95% vs random cùng tỷ lệ (điểm %) |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `fixed_cheap` | 110/192 (57.29%) | 0.045212 (22.81%) | 0.000000 | 547 / 1500 | 0.00 | FAIL* | [-35.42, -20.31] | N/A |
| `fixed_strong` | 163/192 (84.90%) | 0.198212 (100.00%) | 0.000000 | 1688 / 5938 | 100.00 | FAIL* | [+0.00, +0.00] | N/A |
| `rules_only` | 163/192 (84.90%) | 0.177746 (89.67%) | 0.000000 | 1250 / 5938 | 67.19 | FAIL* | [-2.61, +2.61] | [+6.13, +11.98] |
| `classifier_prod` | 154/192 (80.21%) | 0.204326 (103.08%) | 0.029110 | 2625 / 7609 | 70.83 | FAIL* | [-8.34, -1.04] | [-0.09, +6.67] |
| `rules_best` | 164/192 (85.42%) | 0.147099 (74.21%) | 0.000000 | 781 / 5922 | 41.67 | FAIL* | [-2.61, +4.17] | [+12.58, +20.71] |
| `llm_luna` | 152/192 (79.17%) | 0.163635 (82.56%) | 0.013430 | 2156 / 7125 | 50.00 | FAIL* | [-10.94, -0.52] | [+4.16, +11.98] |
| `embedding_best` | 162/192 (84.38%) | 0.158229 (79.83%) | 0.000349 | N/A / N/A | 51.56 | FAIL* | [-4.17, +3.13] | [+9.20, +16.52] |
| `random_50` | 136.5/192 (71.09%) | 0.121712 (61.40%) | 0.000000 | 969 / 5687 | 50.00 | FAIL* | [-17.71, -10.15] | N/A |
| `oracle` | 170/192 (88.54%) | 0.124893 (63.01%) | 0.000000 | 688 / 5687 | 31.77 | PASS* | [+1.04, +6.78] | N/A |
| `random_same_share/rules_only` | 145.60938/192 (75.84%) | 0.148009 (74.67%) | 0.000000 | 1156 / 5844 | 67.19 | FAIL* | [-11.63, -6.66] | N/A |
| `random_same_share/classifier_prod` | 147.54167/192 (76.84%) | 0.153587 (77.49%) | 0.000000 | 1219 / 5844 | 70.83 | FAIL* | [-10.33, -5.92] | N/A |
| `random_same_share/rules_best` | 132.08333/192 (68.79%) | 0.108962 (54.97%) | 0.000000 | 813 / 5641 | 41.67 | FAIL* | [-20.66, -11.84] | N/A |
| `random_same_share/llm_luna` | 136.5/192 (71.09%) | 0.121712 (61.40%) | 0.000000 | 969 / 5687 | 50.00 | FAIL* | [-17.71, -10.15] | N/A |
| `random_same_share/embedding_best` | 137.32812/192 (71.53%) | 0.124103 (62.61%) | 0.000000 | 985 / 5703 | 51.56 | FAIL* | [-17.16, -9.83] | N/A |

Cận dưới CI lớn hơn 0 so với random cùng tỷ lệ strong ở `rules_only`, `rules_best`, `llm_luna`, `embedding_best`.

CI là bootstrap theo ca ghép cặp. Random dùng kỳ vọng đúng và phí trên hai kết quả fixed từng ca, với tỷ lệ strong cố định. Phân vị latency random lấy từ phân phối hỗn hợp có trọng số. Lỗi provider đã gửi tính là sai. Ca thiếu một lượt fixed bị loại khỏi cohort.

G-Core yêu cầu chênh điểm với strong ≥ −5 điểm phần trăm và chi phí ≤ 70% strong trên đủ ca. Ba bản best dùng biên chọn dev −3 điểm phần trăm, loại tỷ lệ strong 0% và phá hòa bằng phí.

Chi phí gồm usage theo giá Standard và dự phòng với lượt thiếu usage. Latency replay cộng lượt sinh đã đo với classifier H2. Hai router cục bộ không có lượt API riêng, thời gian xử lý cục bộ không được đo trong replay. Embedding cũ thiếu latency API, vì vậy latency đầu-cuối là N/A. Riêng phần sinh của embedding_best có p50/p95 969 / 5922 ms.

G-Core có dấu * chỉ áp công thức cho phần có đủ cặp, chưa đủ dữ liệu để kết luận cho 278 ca. Do thứ tự chạy, phần có kết quả có tỷ trọng tool cao hơn toàn tập.

- `rules_best` · τ=0.65 · đạt biên dev · SHA‑256 `2423c05f7806065b15a3e9178318043cc28697c6df75ab208174f3d3f0e89f27`.
- `llm_luna` · T=0.60, medium → gemini_flash_lite · không đạt biên dev · SHA‑256 `cefe1235d08d0551b294256f13f3c83cb6312d3d85d7343aabc2e8ccade8ab2d`.
- `embedding_best` · τ=0.70, k=3 · đạt biên dev · SHA‑256 `2cfecbae035db2613d9ac87b74a9f7c2735e4c79eff9ba644fcb80e423be44f3`.

## L3 · Ước phí 100 ca × 7 chiến lược

| Strategy | USD từ usage đã quyết toán | USD gồm dự phòng |
| --- | ---: | ---: |
| `fixed_cheap` | 0.015270 | 0.023548 |
| `fixed_strong` | 0.103236 | 0.103236 |
| `rules_only` | 0.089881 | 0.092576 |
| `classifier_prod` | 0.103033 | 0.106420 |
| `rules_best` | 0.076614 | 0.076614 |
| `llm_luna` | 0.082531 | 0.085227 |
| `embedding_best` | 0.082411 | 0.082411 |
| **Tổng** | **0.552975** | **0.570031** |

Ước lượng bằng chi phí trung bình từng ca đo được cho mỗi chiến lược nhân 100. Các baseline tính từ kết quả fixed có sẵn nên không làm tăng phí. Cột usage là mức theo phần đã quyết toán và cột dự phòng tính thêm cận trên của các lượt chưa có usage trên dev. Thành phần tool và độ dài câu trả lời có thể làm phí lượt thật thay đổi.

- Chưa có lock đạt điều kiện.
- Preflight · PASS trên lock thử, đường dẫn giả và SHA giả.
- Chạy held-out · chưa thực hiện.
