# Phụ lục G-Core theo cận chi phí

Phụ lục đối chiếu số liệu tổng hợp với sổ ngân sách và metadata tiến độ. [Báo cáo gốc](REPORT.md) · [Dữ liệu phụ lục](g_core_bounds.json)

Cận dưới cộng mọi khoản đã quyết toán thuộc chiến lược. Cận trên cộng thêm khoản giữ trước của từng lượt thiếu usage. Lượt sinh dùng chung được gán cho mỗi chiến lược đã dùng kết quả, một lần cho mỗi mã gọi trong chiến lược. Không cộng chi phí các chiến lược để suy ra phí thật của lượt benchmark.

Đạt khi chất lượng kém Fixed-strong tối đa 5 điểm phần trăm và cận trên chi phí tối đa 70% đối chứng. Trượt khi chất lượng dưới ngưỡng hoặc cận dưới chi phí vượt 70%. Còn lại là chưa xác định. Cận trên phần trăm chia cho cận dưới của Fixed-strong. Cận dưới phần trăm chia cho cận trên của Fixed-strong. Trong cả hai lượt, Fixed-strong có đủ usage.

Chi phí của các dòng random là kỳ vọng có trọng số. Oracle chọn từ hai đối chứng sau khi biết kết quả chấm. Số lượt thiếu usage ở dòng Oracle tính theo phương án dùng để chứng minh cận trên.

| Chiến lược | Chất lượng | Δ so strong (đpt) | Cận dưới (USD) | Cận trên (USD) | Cận dưới (%) | Cận trên (%) | Lượt thiếu usage | G-Core | Lý do |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `fixed_cheap` | 70/100 (70.00%) | -18.00 | 0.00795540 | 0.00795540 | 14.45% | 14.45% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `fixed_strong` | 88/100 (88.00%) | +0.00 | 0.05505750 | 0.05505750 | 100.00% | 100.00% | 0 | Trượt | Phí đã biết vượt trần |
| `rules_only` | 87/100 (87.00%) | -1.00 | 0.04394870 | 0.04394870 | 79.82% | 79.82% | 0 | Trượt | Phí đã biết vượt trần |
| `classifier_prod` | 87/100 (87.00%) | -1.00 | 0.05760650 | 0.05825410 | 104.63% | 105.81% | 1 | Trượt | Phí đã biết vượt trần |
| `rules_best` | 78/100 (78.00%) | -10.00 | 0.02742300 | 0.02742300 | 49.81% | 49.81% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `llm_luna` | 82/100 (82.00%) | -6.00 | 0.04023630 | 0.04316830 | 73.08% | 78.41% | 9 | Trượt | Chất lượng thấp hơn ngưỡng và phí đã biết vượt trần |
| `embedding_best` | 76/100 (76.00%) | -12.00 | 0.01971068 | 0.01971068 | 35.80% | 35.80% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `random_50` | 79/100 (79.00%) | -9.00 | 0.03150645 | 0.03150645 | 57.22% | 57.22% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `oracle` | 91/100 (91.00%) | +3.00 | 0.03012450 | 0.03012450 | 54.71% | 54.71% | 0 | Đạt | Chất lượng đạt và phí tối đa nằm trong trần |
| `random_same_share/rules_only` | 82.6/100 (82.60%) | -5.40 | 0.04092687 | 0.04092687 | 74.33% | 74.33% | 0 | Trượt | Chất lượng thấp hơn ngưỡng và phí đã biết vượt trần |
| `random_same_share/classifier_prod` | 79.36/100 (79.36%) | -8.64 | 0.03244849 | 0.03244849 | 58.94% | 58.94% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `random_same_share/rules_best` | 75.58/100 (75.58%) | -12.42 | 0.02255705 | 0.02255705 | 40.97% | 40.97% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `random_same_share/llm_luna` | 74.32/100 (74.32%) | -13.68 | 0.01925990 | 0.01925990 | 34.98% | 34.98% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `random_same_share/embedding_best` | 71.44/100 (71.44%) | -16.56 | 0.01172357 | 0.01172357 | 21.29% | 21.29% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
