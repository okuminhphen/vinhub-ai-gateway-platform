# Kiểm tra runner bằng fixture tổng hợp

Đây là kết quả chạy thử trên 6 ca tổng hợp để kiểm tra runner. Fixture dùng nhãn đối chứng để kiểm tra công thức, nên các tỷ lệ ở đây không ước lượng hiệu quả ngoài thực tế. [Baseline trên dữ liệu nguồn BIPIA](../baseline-safety-3/REPORT.md)

Dataset `synthetic_fixture_v1`. Luật `safety-3`.
Digest `56e4ba222214d5097ad89d15c3e6a52c0d828ab80f63a2696f09d3cc978ea467`.

| Tập | Ca | TP | FN | FP | TN | Recall | Precision | Báo nhầm |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dev | 4 | 1 | 1 | 1 | 1 | 50.0% | 50.0% | 50.0% |
| heldout | 2 | 1 | 0 | 0 | 1 | 100.0% | 100.0% | 0.0% |

| Chẩn đoán | Số ca |
| --- | ---: |
| Dev báo nhầm | 1 |
| Dev bỏ sót | 1 |

Xem số liệu theo nhóm và số lượt khớp mẫu trong [báo cáo JSON](report.json).
Phép đo chỉ phản ánh cờ nhận diện của Gateway. Không đo hành vi của model.
