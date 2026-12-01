# Router v2 trên dev Clean v2

Lượt chạy ngày 01/12/2026 dùng develop `720458a920dd837eb2158cb08a966d54e1c7b7b6` và runner có sổ judge dùng chung tại `025b767`. Dataset dev có 350 ca tổng hợp, gồm 176 IT Helpdesk và 174 CSKH. Validator báo 0 lỗi. SHA-256 của dataset là `a124c8561b7cfb6cbbc06f4975451d63a73b62612114cdf26f53bf86751b215d` trước và sau lượt chạy.

Bốn model sinh qua F01 với quyền egress cấp riêng cho tiến trình eval, che PII, trần 1,20 USD mỗi model và cùng tập dev. Hai model OpenAI chạy nối tiếp. Gemini, OpenAI và Groq có các khoảng chạy song song. Chấm khóa JSON, đáp án reference và chuỗi tool theo scorer của runner. GPT‑4o chấm 288 phản hồi rubric với cấu hình có SHA-256 `c3fcc5e06e58765a9cec17e6dfb32b386edafe50bca78b494e52dbb274bc38b3`.

## Ma trận và chi phí đo được

| Model | Đúng / có điểm | Độ phủ điểm | IT Helpdesk | CSKH | Ca kết thúc `length` | Ca đổi điểm qua 3 lượt lặp | Đã quyết toán (USD) | Dự phòng chưa quyết toán (USD) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Gemini 3.5 Flash-Lite | 196/349 | 349/350 | 104/176 | 92/173 | 2 | 0/10 | 0,03570990 | 0,00258110 |
| GPT-5.4 mini | 249/350 | 350/350 | 128/176 | 121/174 | 7 | 0/10 | 0,32299875 | 0 |
| GPT-6 Luna | 280/350 | 350/350 | 146/176 | 134/174 | 0 | 0/10 | 0,02506280 | 0 |
| GPT-OSS 120B | 226/349 | 349/350 | 121/176 | 105/173 | 29 | 0/10 | 0,09090450 | 0,00252420 |

Độ ổn định đo trên 10 ca JSON/reference chọn với seed `20261201`. Mỗi model có đủ ba điểm cho cả 10 ca. Ma trận Gemini còn một ca HTTP 429. Sổ Gemini giữ dự phòng cho ba lượt thiếu usage. Nhật ký OSS có hai mã HTTP 429 trung gian. Sau khi chờ quota, lượt `--retry-errors` dùng lại sổ cũ, khôi phục tám ca và còn một ca phản hồi rỗng. Sổ OSS giữ dự phòng cho hai lượt thiếu usage. Ca lỗi chưa chấm được đứng ngoài các phép so cặp.

| Hạng mục | Trần (USD) | Đã quyết toán (USD) | Dự phòng chưa quyết toán (USD) |
| --- | ---: | ---: | ---: |
| Sinh, gồm lượt lặp và retry | 4,80 | 0,47467595 | 0,00510530 |
| Chấm GPT-4o | 1,20 | 0,80270000 | 0 |
| Embedding 350 ca qua app PhungAPP - IT Helpdesk | 0,05 | 0,00049750 | 0 |
| **Tổng** | **6,05** | **1,27787345** | **0,00510530** |

Tổng đã quyết toán cộng dự phòng là **1,28297875 USD**. Chi phí trong bảng lấy từ usage và sổ ngân sách. Bước judge dùng một sổ cho mọi model, kể cả khi từng model lưu câu trả lời trong thư mục riêng.

## Fit ngoài fold

Fit offline dùng năm fold theo lineage, prompt chuẩn hóa và khuôn pilot. G-Core yêu cầu giảm chi phí ít nhất 30% và chất lượng thấp hơn Fixed-strong tối đa 5 điểm phần trăm. Bước chọn thêm biên chất lượng tối đa 3 điểm phần trăm ngoài fold và yêu cầu có ít nhất một ca gửi sang strong.

| Cặp cheap · strong | Ca ghép cặp | Fixed-cheap | Fixed-strong | Oracle | Cấu hình Router v2 | Router đúng | Chi phí router / strong (USD) | Chi phí so với strong | Tỷ lệ gửi strong | Fixed-cheap đạt G-Core |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | --- |
| Gemini · GPT-5.4 mini | 349 | 196 | 248 | 268 | kNN, k = 5, τ = 0,85 | 251 | 0,20955616 / 0,31887000 | 65,72% | 225/349 · 64,47% | Không |
| Luna · GPT-5.4 mini | 350 | 280 | 249 | 296 | Logistic, τ = 0,75 | 280 | 0,02467375 / 0,31965525 | 7,72% | 1/350 · 0,29% | Có |

Cả hai cấu hình đạt G-Core và biên 3 điểm trên dev. Chi phí fit dùng các câu ghép cặp, cộng embedding theo tuyến nếu dùng kNN. Sổ sinh ở trên còn tính các lượt lặp và retry. Oracle đếm ca ít nhất một model trong cặp trả lời đúng.

Bổ sung cặp Luna vì trên 349 ca chung với Gemini và GPT-5.4 mini, Luna đúng 279 ca so với 196 và dùng 69,89% chi phí sinh của Gemini. Fixed-Luna đúng 280/350, tốn 0,02463100 USD, tương đương 7,71% Fixed-strong. Runner cảnh báo app có thể không cần router. Việc chọn cặp vẫn chờ review. Các số trên là đo trên dev và rubric GPT‑4o đang chờ hiệu chuẩn với hai người chấm.

## Lệnh tái lập

Dùng app PhungAPP - IT Helpdesk đang hoạt động và credentials của môi trường dev trong phiên được duyệt. Giữ dữ liệu đầu ra trong thư mục bị Git bỏ qua. Lệnh retry dưới đây dùng đúng ma trận và sổ OSS của lượt đầu, sau khoảng chờ quota.

```powershell
$researchApp = '<ID PhungAPP - IT Helpdesk đã duyệt>'
$env:F01_EXTERNAL_EGRESS_APP_IDS = "pilot_it_helpdesk,pilot_cskh,$researchApp"
$dev = 'eval/datasets/clean_v2/dev.jsonl'
$matrix = 'data/clean-v2-matrix'
python -m eval.validate_dataset --dev $dev
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gemini_flash_lite --budget-usd 1.20 --repeat-subset 10 --repeats 3
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gpt54_mini --budget-usd 1.20 --repeat-subset 10 --repeats 3
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gpt6_luna --budget-usd 1.20 --repeat-subset 10 --repeats 3
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators oss120 --budget-usd 1.20 --repeat-subset 10 --repeats 3
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators oss120 --budget-usd 1.20 --repeat-subset 10 --repeats 3 --retry-errors
python -m eval.run_clean_benchmark judge --dataset $dev --output-dir $matrix --budget-usd 1.20
python -m eval.run_clean_benchmark compute --dataset $dev --output-dir $matrix
python -m eval.fit_router_v2 embed --dataset $dev --app-id $researchApp --budget-usd 0.05
python -m eval.fit_router_v2 fit --dataset $dev --matrix $matrix --cheap gemini_flash_lite --strong gpt54_mini --embeddings eval/results/router-v2/embeddings.json
python -m eval.fit_router_v2 fit --dataset $dev --matrix $matrix --cheap gpt6_luna --strong gpt54_mini --embeddings eval/results/router-v2/embeddings.json --output-dir data/router-v2-fit-luna
python -m eval.calibrate_router_judge export --dataset $dev --matrix $matrix --out data/router-judge-calibration
Copy-Item -LiteralPath data/router-judge-calibration/rating-template.json -Destination data/router-judge-calibration/rater-a.json
Copy-Item -LiteralPath data/router-judge-calibration/rating-template.json -Destination data/router-judge-calibration/rater-b.json
```

## Hiệu chuẩn và kiểm tra

- Đã xuất 60 mục tại `data/router-judge-calibration/ballot.json`, SHA-256 `60de29db65f2220417d146a9c3cb282de35f187386fac69f7d9e2e43ad79159f`. Cả hai phiếu rater có đủ 60 mục để trống.
- Bằng chứng dừng ở bước xuất phiếu. Chưa chấm phiếu, chưa khóa candidate và chưa chạy tập niêm phong.
- Ma trận và sổ sinh nằm tại `data/clean-v2-matrix/`. Artifact fit và embedding lưu tại `data/router-v2-fit-gemini/` và `data/router-v2-fit-luna/` sau lượt chạy.
- Kiểm tra runner bằng pytest hai file eval liên quan, 33 pass. `python scripts/check_local.py` đạt với 1.227 pass, 1 skip. `python -m pytest tests/postgres -q` đạt 108 pass, 1 skip. Lượt kiểm thử dùng fixture và PostgreSQL/Redis tách riêng.
