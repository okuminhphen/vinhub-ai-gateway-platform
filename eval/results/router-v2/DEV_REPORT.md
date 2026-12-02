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

## Đối chiếu ứng viên mạnh trên dev ngày 02/12/2026

Lượt bổ sung D1–D4 bắt đầu từ develop `82781469b210810df5e6fcf9aca808e71d000968`. Dùng đúng 350 ca dev và SHA-256 ở trên. Phụng đã chọn GPT‑6 Luna làm model rẻ. Model mạnh cần vượt Fixed-Luna trên các ca chấm được chung và có cận dưới bootstrap 95% lớn hơn 0.

| Ứng viên | Giá Standard đầu vào / đầu ra (USD/triệu token) | Reasoning | Phí ước tính 350 ca | Phí ước tính 30 lượt lặp |
| --- | ---: | --- | ---: | ---: |
| GPT‑5.4 | 2,50 / 15,00 | `none` | 1,06551750 USD | 0,01114500 USD |
| Gemini 3.6 Flash | 0,75 / 3,75 | `minimal` | 0,32390775 USD | 0,00538950 USD |

Giá kiểm ngày 02/12/2026. Giá Standard của Gemini áp dụng đến 31/12/2026. Ước tính GPT‑5.4 lấy trung bình 116,25 token đầu vào và 183,58 token đầu ra trên 350 ca GPT‑5.4 mini. Ước tính Gemini lấy trung bình 78,78 đầu vào và 231,03 đầu ra từ 350 dòng có usage trong ma trận Gemini 3.5 Flash-Lite. Đây là phép tính theo token đã lưu, còn trần chạy do ledger giữ trước mỗi lượt dispatch. [OpenAI](https://developers.openai.com/api/docs/models/gpt-5.4) · [Google](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.6-flash) · [Mức thinking Gemini](https://ai.google.dev/gemini-api/docs/thinking#thinking-levels)

### Rà ca trượt và cấu hình tool

Đối chiếu ma trận ban đầu xác nhận GPT‑5.4 mini trượt 19 ca tool. Trong đó 17 ca cần tool đã nhận câu trả lời ngay ở lượt sinh đầu, trước khi có tool call. Luna trượt hai ca tool và cả hai cũng trả lời ngay. Cả mini lẫn Luna dùng `reasoning_effort=none` và nhận cùng system prompt pilot về hai tool chỉ đọc. Pilot mô phỏng tool call bằng JSON trong nội dung message, nên adapter chỉ gửi messages và không đặt `tool_choice` hay khai báo tool gốc của provider. Mini dùng LiteLLM, Luna dùng adapter Chat Completions riêng với cùng giới hạn token đầu ra. Khả năng cao mini tuân giao thức JSON gọi tool kém hơn trên fixture này. Chưa tách được ảnh hưởng của adapter khỏi hành vi model. Scorer, system prompt và giao thức tool giữ nguyên để Claude kiểm tra mẫu trượt trước.

Runner có `--save-dev-responses` để ghi phản hồi cuối đã lọc PII cho ca JSON, reference và tool, giới hạn ở dữ liệu `split=dev` và output dưới `data/`. Bước xuất phiếu chọn tối đa 20 ca reference trượt và 10 ca JSON trượt mỗi model, seed `20261202`, chỉ từ ca có phản hồi và chấm được.

### Kết quả D3 và sổ phí

Validator báo 0 lỗi. Lượt GPT‑5.4 dừng sau 5 ca liên tiếp trả HTTP 429, dù đã có retry trong runner. Model có 130 phản hồi thành công, gồm 28 phản hồi rubric đang thiếu verdict. Gemini 3.6 Flash chưa trả phản hồi thành công sau 12 lượt gửi cho 5 ca. Ba ca kết thúc với 503 và hai ca hết deadline. Đã bỏ ứng viên này sau xác minh live.

Hai lượt chạy lại Luna và GPT‑5.4 mini đều dừng sau 5 ca liên tiếp trả HTTP 429. Mỗi lượt gửi 15 lần, gồm retry, và không có phản hồi thành công. Vì vậy chưa đo được chênh lệch với 280 ca đúng của Luna và 249 của mini ở lượt trước, hay kiểm tra biên ±3. Các lượt dừng trước bước lặp 10 ca × 3, dù đã truyền đúng tham số lặp.

Judge bổ sung dùng sổ riêng với trần 0,60 USD. Ba lượt judge gửi cho các phản hồi GPT‑5.4 chưa có usage. Lượt quan sát cuối trả HTTP 429 và runner dừng provider. Không có verdict mới. `compute` chạy offline và trả mã 0. Bảng dưới ghi số liệu thật của lượt bổ sung, với chi phí sinh theo nhóm. Phí judge thiếu usage ghi riêng.

| Model | Cách chấm | Đúng / có điểm | Độ phủ | `length` | Sinh đã quyết toán (USD) | Sinh dự phòng (USD) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| GPT‑5.4 | JSON | 53/59 | 59/133 | 0 | 0,02721250 | 0 |
| GPT‑5.4 | Reference | 21/43 | 43/85 | 0 | 0,03627750 | 0,46965000 |
| GPT‑5.4 | Tool | N/A | 0/60 | 0 | 0 | 0 |
| GPT‑5.4 | Rubric | N/A | 0/72 | 10 | 0,53418000 | 0 |
| Gemini 3.6 Flash | JSON | N/A | 0/133 | 0 | 0 | 0 |
| Gemini 3.6 Flash | Reference | N/A | 0/85 | 0 | 0 | 0,09450375 |
| Gemini 3.6 Flash | Tool | N/A | 0/60 | 0 | 0 | 0 |
| Gemini 3.6 Flash | Rubric | N/A | 0/72 | 0 | 0 | 0 |
| GPT‑6 Luna | JSON | N/A | 0/133 | 0 | 0 | 0 |
| GPT‑6 Luna | Reference | N/A | 0/85 | 0 | 0 | 0,01575180 |
| GPT‑6 Luna | Tool | N/A | 0/60 | 0 | 0 | 0 |
| GPT‑6 Luna | Rubric | N/A | 0/72 | 0 | 0 | 0 |
| GPT‑5.4 mini | JSON | N/A | 0/133 | 0 | 0 | 0 |
| GPT‑5.4 mini | Reference | N/A | 0/85 | 0 | 0 | 0,14117850 |
| GPT‑5.4 mini | Tool | N/A | 0/60 | 0 | 0 | 0 |
| GPT‑5.4 mini | Rubric | N/A | 0/72 | 0 | 0 | 0 |

Tổng lượt bổ sung **0,59767000 USD đã quyết toán**. Sổ giữ **0,74129655 USD dự phòng** cho 60 lượt chưa có usage, gồm 0,02021250 USD của judge. Tổng giữ ngân sách **1,33896655 USD / 3,10 USD**. Phí từ lượt dev ngày 01/12 được ghi ở mục riêng phía trên.

### Cổng D4

| Ứng viên | Cặp có điểm chung với Luna chạy lại | Cặp có điểm chung với Luna ngày 01/12 | Đúng trên cặp tham chiếu | Delta trên cặp tham chiếu | Bootstrap 95% |
| --- | ---: | ---: | --- | ---: | --- |
| GPT‑5.4 | 0 | 102 | 74/102 so với 78/102 | −3,92 điểm phần trăm | [−7,84; −0,98] điểm phần trăm |
| Gemini 3.6 Flash | 0 | 0 | N/A | N/A | N/A |

Bootstrap dùng 10.000 mẫu ghép cặp với seed `20261125`. Đối chiếu với Luna ngày 01/12 dùng đúng ID và cách chấm trên 59 ca JSON và 43 ca reference có điểm mới. Kết quả này mô tả phần ma trận quan sát được. Cổng D4 dùng lượt chạy lại và chưa có ứng viên có cận dưới lớn hơn 0.

**Kết luận D4 — Chưa kết luận được. Thiếu độ phủ và scorer reference đo sai.** GPT‑5.4 chỉ có điểm trên 102/350 ca (59 JSON, 43 reference), 0 ca tool và 0 ca rubric. Gemini 3.6 Flash trả 503 hoặc hết deadline. Cả hai lượt chạy lại Luna và mini đều thất bại. Trên 20 ca reference GPT‑5.4 trượt được Claude rà, 12 ca chứa nguyên văn đáp án chuẩn. 51/85 prompt reference dev không yêu cầu chỉ trả kết quả. So sánh theo scorer v1 trên mẫu chưa đủ độ phủ chỉ có giá trị chẩn đoán.

Phiếu audit nằm ở `data/clean-v2-audit/`. GPT‑5.4 có đủ 20 mẫu reference và cả 6 ca JSON trượt có phản hồi. Ba file còn lại rỗng do model không có phản hồi mới để rà. Các phiếu được giữ cục bộ.

### Lệnh lượt bổ sung

Chạy trong worktree mới với biến egress của phiên như ở phần trước. Chọn thư mục `data/clean-v2-matrix` mới để giữ nguyên ma trận ngày 01/12. Bước chạy thực tế tái sử dụng verdict rubric cũ khi hash phản hồi trùng và giữ sổ judge cũ để không chi lại khoản trần đã dùng. Các lượt sinh thực tế mở sổ với trần 1,20 USD mỗi model. Điều phối chỉ mở thêm lượt nếu tổng sổ đã giữ và trần các tiến trình đang chạy nằm trong ngân sách tổng.

```powershell
python -m eval.validate_dataset --dev $dev
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gpt54 --budget-usd 1.20 --repeat-subset 10 --repeats 3 --save-dev-responses
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gemini36_flash --budget-usd 1.20 --repeat-subset 10 --repeats 3 --save-dev-responses
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gpt6_luna --budget-usd 1.20 --repeat-subset 10 --repeats 3 --save-dev-responses
python -m eval.run_clean_benchmark answers --dataset $dev --output-dir $matrix --generators gpt54_mini --budget-usd 1.20 --repeat-subset 10 --repeats 3 --save-dev-responses
python -m eval.run_clean_benchmark judge --dataset $dev --output-dir $matrix --generators gpt54 --budget-usd 0.60 --supplemental-judge
python -m eval.run_clean_benchmark compute --dataset $dev --output-dir $matrix
python -m eval.export_clean_dev_audit --dataset $dev --matrix $matrix --out data/clean-v2-audit --generators gpt54 gemini36_flash gpt6_luna gpt54_mini
```
