# Pair 2 · Gemini 3.5 Flash-Lite và GPT-5.4

Dev Clean v2 · 278/278 ca đối chiếu · fold sizes [68, 66, 48, 48, 48] · `reference-v2` · judge tắt.

## M1–M2 · Usage Flash-Lite và độ phủ dev

| Loại chấm | Ghi nhận / dự kiến | Có văn bản | Kết thúc length | Lỗi provider cuối | Đúng / chấm được |
| --- | ---: | ---: | ---: | ---: | ---: |
| reference | 85/85 | 85 | 0 | 0 | 53/85 |
| json | 133/133 | 133 | 0 | 0 | 92/133 |
| tool | 60/60 | 60 | 0 | 0 | 12/60 |

Sổ mới dùng chung trần 0,10 USD · quyết toán `$0.01403540` · chờ đối soát `$0` · tổng cam kết `$0.01403540` qua 108 lượt gọi. Flash-Lite và embedding chạy ở hai tiến trình riêng. GPT-5.4 và nhãn H2 dùng lại.

| Ma trận dev | Dự phòng USD (lượt) | Phí lỗi/retry đã quyết toán USD |
| --- | ---: | ---: |
| `gemini_flash_lite` | 0.01589400 (3) | 0.00000000 |
| `gpt54` | 0.00000000 (0) | 0.00000000 |
| `gpt6_luna` | 0.00000000 (0) | 0.00000000 |
| `gpt54_nano` | 0.00260200 (4) | 0.00000000 |

SDK ghi nhận **0 thinking token** và 5,215 output token trong 88 phản hồi M2 có usage. 0 phản hồi có thinking token dương. Thinking token thuộc tổng output của SDK, tương đương `$0.00000000` ở giá 2,50 USD/1M token. Các bản ghi trước M2 lưu tổng output token, thiếu trường tách riêng thinking. Cấu hình reasoning giữ nguyên.

| Flash-Lite · USD trung bình trên cùng ID thành công | Số ca | 01/12 giá sổ | 01/12 tính giá Pair 2 | Pair 2 |
| --- | ---: | ---: | ---: | ---: |
| json | 133 | 0.00002782 | 0.00015274 | 0.00015131 |
| reference | 85 | 0.00002799 | 0.00016356 | 0.00016668 |
| tool | 59 | 0.00003737 | 0.00015797 | 0.00015059 |

Giá ma trận 01/12 là 0,10/0,40 USD mỗi triệu input/output token. Cột quy đổi dùng giá Pair 2 0,30/2,50 USD trên cùng usage để đối chiếu lượng token.

## M3 · So sánh trên dev

| Strategy | Đúng / tổng (%) | USD (% strong) | Chi phí cũ (sổ) USD | Phí router USD | p50 / p95 ms | % strong | G-Core | CI 95% vs strong (điểm %) | CI 95% vs random cùng tỷ lệ (điểm %) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| `fixed_cheap` | 157/278 (56.47%) | 0.043324 (18.89%) | 0.059218 | 0.000000 | 562 / 1329 | 0.00 | FAIL | [-34.18, -21.58] | N/A |
| `fixed_strong` | 234/278 (84.17%) | 0.229352 (100.00%) | 0.229352 | 0.000000 | 1672 / 5906 | 100.00 | FAIL | [+0.00, +0.00] | N/A |
| `rules_only` | 225/278 (80.94%) | 0.202684 (88.37%) | 0.207858 | 0.000000 | 1531 / 5906 | 71.94 | FAIL | [-6.12, -0.35] | [+1.75, +7.25] |
| `classifier_prod` | 218/278 (78.42%) | 0.229855 (100.22%) | 0.237632 | 0.039568 | 2453 / 7203 | 60.43 | FAIL | [-9.72, -2.15] | [+1.91, +8.54] |
| `rules_best` | 234/278 (84.17%) | 0.218586 (95.31%) | 0.218586 | 0.000000 | 1672 / 5906 | 92.09 | FAIL | [+0.00, +0.00] | [+1.70, +2.71] |
| `llm_luna` | 200/278 (71.94%) | 0.178492 (77.82%) | 0.183666 | 0.019195 | 1938 / 7000 | 35.25 | FAIL | [-17.63, -6.83] | [+2.27, +9.24] |
| `embedding_best` | 232/278 (83.45%) | 0.199641 (87.05%) | 0.199641 | 0.000425 | 1860 / 6094 | 69.42 | FAIL | [-3.24, +1.80] | [+5.26, +10.26] |
| `random_50` | 195.5/278 (70.32%) | 0.136338 (59.44%) | 0.144285 | 0.000000 | 1000 / 5453 | 50.00 | FAIL | [-17.09, -10.79] | N/A |
| `oracle` | 247/278 (88.85%) | 0.140819 (61.40%) | 0.145993 | 0.000000 | 672 / 5641 | 32.37 | PASS | [+2.15, +7.20] | N/A |
| `random_same_share/rules_only` | 212.39568/278 (76.40%) | 0.177158 (77.24%) | 0.181617 | 0.000000 | 1453 / 5703 | 71.94 | FAIL | [-9.59, -6.05] | N/A |
| `random_same_share/classifier_prod` | 203.53237/278 (73.21%) | 0.155744 (67.91%) | 0.162033 | 0.000000 | 1188 / 5657 | 60.43 | FAIL | [-13.53, -8.53] | N/A |
| `random_same_share/rules_best` | 227.90647/278 (81.98%) | 0.214631 (93.58%) | 0.215889 | 0.000000 | 1625 / 5844 | 92.09 | FAIL | [-2.71, -1.70] | N/A |
| `random_same_share/llm_luna` | 184.14388/278 (66.24%) | 0.108903 (47.48%) | 0.119194 | 0.000000 | 704 / 5203 | 35.25 | FAIL | [-22.13, -13.97] | N/A |
| `random_same_share/embedding_best` | 210.45683/278 (75.70%) | 0.172473 (75.20%) | 0.177333 | 0.000000 | 1406 / 5687 | 69.42 | FAIL | [-10.45, -6.59] | N/A |

Cận dưới CI lớn hơn 0 so với random cùng tỷ lệ strong ở `rules_only`, `classifier_prod`, `rules_best`, `llm_luna`, `embedding_best`.

CI là bootstrap theo ca ghép cặp. Random dùng kỳ vọng đúng và phí trên hai kết quả fixed từng ca, với tỷ lệ strong cố định. Phân vị latency random lấy từ phân phối hỗn hợp có trọng số. Lỗi provider đã gửi tính là sai. Ca thiếu một lượt fixed bị loại khỏi cohort.

G-Core yêu cầu chênh điểm với strong ≥ −5 điểm phần trăm và chi phí ≤ 70% strong trên đủ ca. Ba bản best dùng biên chọn dev −3 điểm phần trăm, loại tỷ lệ strong 0% và phá hòa bằng phí.

Chi phí tính theo usage của lượt thành công được dùng cho kết quả mỗi ca. Chi phí cũ dùng công thức sổ trên cùng ca và cùng lựa chọn tuyến. Dự phòng và phí lỗi/retry đã quyết toán được ghi ở bảng riêng. Latency replay cộng lượt sinh đã đo với classifier H2. Hai router cục bộ không có lượt API riêng.

- `rules_best` · τ=0.95 · trong biên dev · SHA‑256 `6fc0115dc4cd6d707ed64acf454f930bb06063c465c3100509f763e95b8aeaa3`.
- `llm_luna` · T=0.60, medium → gemini_flash_lite · ngoài biên dev · SHA‑256 `cefe1235d08d0551b294256f13f3c83cb6312d3d85d7343aabc2e8ccade8ab2d`.
- `embedding_best` · τ=0.85, k=5 · trong biên dev · SHA‑256 `693bbf3c012546fbe9669d4ad1baf77b83406dc5214da5c759c087db99bed22e`.

Embedding dùng 20/20 lượt mẫu có latency, p50/p95 qua client và sổ **281 / 657 ms**. Latency đầu-cuối trong bảng là ước tính bằng cách ghép latency sinh từng ca với phân phối latency đo được theo loại chấm.

### Accuracy theo loại chấm

| Strategy | JSON | Reference | Tool |
| --- | ---: | ---: | ---: |
| `fixed_cheap` | 92/133 (69.17%) | 53/85 (62.35%) | 12/60 (20.00%) |
| `fixed_strong` | 115/133 (86.47%) | 59/85 (69.41%) | 60/60 (100.00%) |
| `rules_only` | 106/133 (79.70%) | 59/85 (69.41%) | 60/60 (100.00%) |
| `classifier_prod` | 103/133 (77.44%) | 55/85 (64.71%) | 60/60 (100.00%) |
| `rules_best` | 115/133 (86.47%) | 59/85 (69.41%) | 60/60 (100.00%) |
| `llm_luna` | 93/133 (69.92%) | 53/85 (62.35%) | 54/60 (90.00%) |
| `embedding_best` | 113/133 (84.96%) | 59/85 (69.41%) | 60/60 (100.00%) |

## M4 · Ước phí 100 ca × 7 chiến lược

| Strategy | USD theo usage |
| --- | ---: |
| `fixed_cheap` | 0.015584 |
| `fixed_strong` | 0.082501 |
| `rules_only` | 0.072908 |
| `classifier_prod` | 0.082682 |
| `rules_best` | 0.078628 |
| `llm_luna` | 0.064206 |
| `embedding_best` | 0.071813 |
| **Tổng** | **0.468322** |

Ước lượng bằng chi phí trung bình từng ca đo được cho mỗi chiến lược nhân 100. Các baseline dùng hai kết quả fixed. Thành phần tool, độ dài câu trả lời và lỗi provider có thể làm tổng theo sổ của lượt thật thay đổi.

- SHA‑256 lock · `458da781608e7271c58ca75df945db932e408e42598504655f96af5be3018ef6`.
- Preflight · PASS trên lock thật với đường dẫn và SHA giả cho tập test.
- Chạy held-out · chưa thực hiện.
