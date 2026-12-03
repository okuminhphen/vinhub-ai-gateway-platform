# Phụ lục G-Core theo cận chi phí

Phụ lục đối chiếu số liệu tổng hợp với sổ ngân sách và metadata tiến độ. [Báo cáo gốc](REPORT.md) · [Dữ liệu phụ lục](g_core_bounds.json)

Cận dưới cộng mọi khoản đã quyết toán thuộc chiến lược. Cận trên cộng thêm khoản giữ trước của từng lượt thiếu usage. Lượt sinh dùng chung được gán cho mỗi chiến lược đã dùng kết quả, một lần cho mỗi mã gọi trong chiến lược. Không cộng chi phí các chiến lược để suy ra phí thật của lượt benchmark.

Đạt khi chất lượng kém Fixed-strong tối đa 5 điểm phần trăm và cận trên chi phí tối đa 70% đối chứng. Trượt khi chất lượng dưới ngưỡng hoặc cận dưới chi phí vượt 70%. Còn lại là chưa xác định. Cận trên phần trăm chia cho cận dưới của Fixed-strong. Cận dưới phần trăm chia cho cận trên của Fixed-strong. Trong cả hai lượt, Fixed-strong có đủ usage.

Chi phí của các dòng random là kỳ vọng có trọng số. Oracle chọn từ hai đối chứng sau khi biết kết quả chấm. Số lượt thiếu usage ở dòng Oracle tính theo phương án dùng để chứng minh cận trên.

| Chiến lược | Chất lượng | Δ so strong (đpt) | Cận dưới (USD) | Cận trên (USD) | Cận dưới (%) | Cận trên (%) | Lượt thiếu usage | G-Core | Lý do |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| `fixed_cheap` | 105/116 (90.52%) | -3.45 | 0.00272030 | 0.00272030 | 3.75% | 3.75% | 0 | Đạt | Chất lượng đạt và phí tối đa nằm trong trần |
| `fixed_strong` | 109/116 (93.97%) | +0.00 | 0.07253250 | 0.07253250 | 100.00% | 100.00% | 0 | Trượt | Phí đã biết vượt trần |
| `rules_only` | 106/116 (91.38%) | -2.59 | 0.04535490 | 0.04535490 | 62.53% | 62.53% | 0 | Đạt | Chất lượng đạt và phí tối đa nằm trong trần |
| `classifier_prod` | 106/116 (91.38%) | -2.59 | 0.07339445 | 0.07339445 | 101.19% | 101.19% | 0 | Trượt | Phí đã biết vượt trần |
| `rules_best` | 103/116 (88.79%) | -5.17 | 0.00274800 | 0.00274800 | 3.79% | 3.79% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `llm_best` | 106/116 (91.38%) | -2.59 | 0.04194110 | 0.04267260 | 57.82% | 58.83% | 2 | Đạt | Chất lượng đạt và phí tối đa nằm trong trần |
| `embedding_best` | 103/116 (88.79%) | -5.17 | 0.00568736 | 0.00568736 | 7.84% | 7.84% | 0 | Trượt | Chất lượng thấp hơn ngưỡng |
| `oracle_pair` | 113/116 (97.41%) | +3.45 | 0.00779420 | 0.00779420 | 10.75% | 10.75% | 0 | Đạt | Chất lượng đạt và phí tối đa nằm trong trần |
