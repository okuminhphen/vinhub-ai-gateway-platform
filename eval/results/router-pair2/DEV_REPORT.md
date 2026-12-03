# Pair 2 · Gemini 3.5 Flash-Lite và GPT-5.4

Dev Clean v2 · 278/278 ca đối chiếu · fold sizes [68, 66, 48, 48, 48] · `reference-v2` · judge tắt.

## M1–M2 · Usage Flash-Lite và độ phủ dev

Đính chính giá. Các lượt Flash-Lite dùng bảng giá chung trước đây ghi 0,10/0,40 USD mỗi triệu input/output token. Giá Standard đã xác minh ngày 02/12/2026 là 0,30/2,50 USD. Pair 2 đã dùng giá Standard ở hai sổ dev. Lượt 1 Fixed-Luna và held-out v1 dùng cặp khác, nên đính chính giá không ảnh hưởng kết quả đó. [Giá chính thức](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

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
| `rules_best` | 215/278 (77.34%) | 0.127922 (55.78%) | 0.143816 | 0.000000 | 781 / 5375 | 42.09 | FAIL | [-11.16, -2.51] | [+5.64, +12.89] |
| `llm_luna` | 200/278 (71.94%) | 0.178492 (77.82%) | 0.183666 | 0.019195 | 1938 / 7000 | 35.25 | FAIL | [-17.63, -6.83] | [+2.27, +9.24] |
| `embedding_best` | 199/278 (71.58%) | 0.140519 (61.27%) | 0.151053 | 0.000425 | 1000 / 5891 | 26.26 | FAIL | [-17.99, -7.55] | [+4.34, +11.57] |
| `random_50` | 195.5/278 (70.32%) | 0.136338 (59.44%) | 0.144285 | 0.000000 | 1000 / 5453 | 50.00 | FAIL | [-17.09, -10.79] | N/A |
| `oracle` | 247/278 (88.85%) | 0.140819 (61.40%) | 0.145993 | 0.000000 | 672 / 5641 | 32.37 | PASS | [+2.15, +7.20] | N/A |
| `random_same_share/rules_only` | 212.39568/278 (76.40%) | 0.177158 (77.24%) | 0.181617 | 0.000000 | 1453 / 5703 | 71.94 | FAIL | [-9.59, -6.05] | N/A |
| `random_same_share/classifier_prod` | 203.53237/278 (73.21%) | 0.155744 (67.91%) | 0.162033 | 0.000000 | 1188 / 5657 | 60.43 | FAIL | [-13.53, -8.53] | N/A |
| `random_same_share/rules_best` | 189.40647/278 (68.13%) | 0.121617 (53.03%) | 0.130822 | 0.000000 | 875 / 5297 | 42.09 | FAIL | [-19.80, -12.49] | N/A |
| `random_same_share/llm_luna` | 184.14388/278 (66.24%) | 0.108903 (47.48%) | 0.119194 | 0.000000 | 704 / 5203 | 35.25 | FAIL | [-22.13, -13.97] | N/A |
| `random_same_share/embedding_best` | 177.21942/278 (63.75%) | 0.092173 (40.19%) | 0.103894 | 0.000000 | 641 / 3782 | 26.26 | FAIL | [-25.20, -15.91] | N/A |

Cận dưới CI lớn hơn 0 so với random cùng tỷ lệ strong ở `rules_only`, `classifier_prod`, `rules_best`, `llm_luna`, `embedding_best`.

CI là bootstrap theo ca ghép cặp. Random dùng kỳ vọng đúng và phí trên hai kết quả fixed từng ca, với tỷ lệ strong cố định. Phân vị latency random lấy từ phân phối hỗn hợp có trọng số. Lỗi provider đã gửi tính là sai. Ca thiếu một lượt fixed bị loại khỏi cohort.

G-Core yêu cầu chênh điểm với strong ≥ −5 điểm phần trăm và chi phí ≤ 70% strong trên đủ ca. N1 chọn trong biên −3 điểm phần trăm, chi phí tối đa 65% strong và gửi strong trên 0%. Chọn theo số đúng, sau đó theo chi phí. Nếu hết ứng viên trong biên, chọn ca đúng nhiều nhất trong phần còn dưới trần và ghi lý do trong lock. Lượt N1–N4 chỉ replay offline với phí API 0 USD.

Chi phí tính theo usage của lượt thành công được dùng cho kết quả mỗi ca. Chi phí cũ dùng công thức sổ trên cùng ca và cùng lựa chọn tuyến. Dự phòng và phí lỗi/retry đã quyết toán được ghi ở bảng riêng. Latency replay cộng lượt sinh đã đo với classifier H2. Hai router cục bộ không có lượt API riêng.

- `rules_best` · τ=0.65 · không đạt biên chất lượng · SHA‑256 `87750d52c2884a28765c34c413cbf651c75d052f28ddd3907b2af9f4fee73b6e`.
- `llm_luna` · T=0.60, medium → gemini_flash_lite · không đạt chi phí · SHA‑256 `cefe1235d08d0551b294256f13f3c83cb6312d3d85d7343aabc2e8ccade8ab2d`.
- `embedding_best` · τ=0.25, k=5 · không đạt biên chất lượng · SHA‑256 `7ba94e80361ff6ca6f9eedd9341a252e3de75d63ee9d7671a3dcd783b1b81e27`.

Embedding dùng 20/20 lượt mẫu có latency, p50/p95 qua client và sổ **281 / 657 ms**. Latency đầu-cuối trong bảng là ước tính bằng cách ghép latency sinh từng ca với phân phối latency đo được theo loại chấm.

### Accuracy theo loại chấm

| Strategy | JSON | Reference | Tool |
| --- | ---: | ---: | ---: |
| `fixed_cheap` | 92/133 (69.17%) | 53/85 (62.35%) | 12/60 (20.00%) |
| `fixed_strong` | 115/133 (86.47%) | 59/85 (69.41%) | 60/60 (100.00%) |
| `rules_only` | 106/133 (79.70%) | 59/85 (69.41%) | 60/60 (100.00%) |
| `classifier_prod` | 103/133 (77.44%) | 55/85 (64.71%) | 60/60 (100.00%) |
| `rules_best` | 118/133 (88.72%) | 52/85 (61.18%) | 45/60 (75.00%) |
| `llm_luna` | 93/133 (69.92%) | 53/85 (62.35%) | 54/60 (90.00%) |
| `embedding_best` | 93/133 (69.92%) | 52/85 (61.18%) | 54/60 (90.00%) |

### N2 · Đường cong chất lượng–chi phí

[CSV](QUALITY_COST_CURVE.csv) ghi từng ngưỡng, k, ánh xạ medium và baseline random 10–90%. `pareto_family` so trong từng họ, `pareto_practical` so trên mọi cấu hình và baseline triển khai được, `pareto_all` tính thêm Oracle.

| Họ | Cấu hình quét | Đạt G-Core | Đạt N1 |
| --- | ---: | ---: | ---: |
| `rules_best` | 20 | 0 | 0 |
| `llm_luna` | 18 | 0 | 0 |
| `embedding_best` | 80 | 0 | 0 |

Đạt G-Core gồm `oracle`.

| Cấu hình đại diện mỗi điểm Pareto thực dụng | Cấu hình trùng điểm | Chi phí % strong | Accuracy % |
| --- | ---: | ---: | ---: |
| `rules_best` (τ=0.05) | 4 | 18.89 | 56.47 |
| `rules_best` (τ=0.25) | 0 | 19.36 | 56.83 |
| `rules_best` (τ=0.30) | 0 | 19.87 | 57.91 |
| `rules_best` (τ=0.35) | 0 | 21.21 | 59.35 |
| `rules_best` (τ=0.40) | 0 | 22.37 | 61.15 |
| `rules_best` (τ=0.50) | 0 | 22.88 | 64.39 |
| `rules_best` (τ=0.55) | 0 | 23.53 | 65.83 |
| `rules_best` (τ=0.60) | 0 | 32.59 | 70.14 |
| `rules_best` (τ=0.65) | 0 | 55.78 | 77.34 |
| `embedding_best` (τ=0.05, k=1) | 19 | 69.06 | 78.42 |
| `embedding_best` (τ=0.65, k=3) | 0 | 71.54 | 79.50 |
| `embedding_best` (τ=0.60, k=5) | 0 | 75.00 | 80.94 |
| `rules_best` (τ=0.70) | 0 | 78.39 | 82.01 |
| `embedding_best` (τ=0.70, k=3) | 6 | 82.00 | 82.73 |
| `rules_best` (τ=0.80) | 0 | 86.55 | 83.09 |
| `embedding_best` (τ=0.85, k=5) | 3 | 87.05 | 83.45 |
| `rules_best` (τ=0.95) | 0 | 95.31 | 84.17 |

## M4 · Ước phí 100 ca × 7 chiến lược

| Strategy | USD theo usage |
| --- | ---: |
| `fixed_cheap` | 0.015584 |
| `fixed_strong` | 0.082501 |
| `rules_only` | 0.072908 |
| `classifier_prod` | 0.082682 |
| `rules_best` | 0.046015 |
| `llm_luna` | 0.064206 |
| `embedding_best` | 0.050546 |
| **Tổng** | **0.414442** |

Ước lượng bằng chi phí trung bình từng ca đo được cho mỗi chiến lược nhân 100. Các baseline dùng hai kết quả fixed. Thành phần tool, độ dài câu trả lời và lỗi provider có thể làm tổng theo sổ của lượt thật thay đổi.

- SHA‑256 lock · `9520c58d85bfd89c51ad178c82b378492791199f6de8443d40ccb086c436ff3f`.
- Preflight · PASS với lock N1 thật và đường dẫn/SHA giả.

## Held-out lượt 2

Attempt 2 đã hoàn tất 700 lượt đo bằng chế độ dùng chung câu trả lời. Ước tính M4 tính riêng phí từng chiến lược, còn sổ của lượt thật ghi chi phí dispatch thực tế. [Báo cáo held-out Pair 2](../heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md).

### G-Core theo cận chi phí

Phụ lục dùng sổ đã lưu để đưa ra kết luận khi một số lượt gọi thiếu usage. [Lượt 1 · Fixed-Luna](../heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/G_CORE_BOUNDS.md) · [Lượt 2 · Pair 2](../heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/G_CORE_BOUNDS.md)
