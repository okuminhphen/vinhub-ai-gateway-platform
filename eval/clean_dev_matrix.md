# Ma trận dev Clean v2

Runner sinh từng model qua F01. Chạy sau khi app được cấp egress. Chọn thư mục riêng bị Git bỏ qua.

```powershell
python -m eval.run_clean_benchmark answers --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix --generators gpt6_luna --budget-usd 1.20
python -m eval.run_clean_benchmark answers --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix --generators oss120 --budget-usd 1.20
python -m eval.run_clean_benchmark answers --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix --generators gemini_flash_lite --budget-usd 1.20
python -m eval.run_clean_benchmark answers --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix --generators gpt54_mini --budget-usd 1.20
python -m eval.run_clean_benchmark judge --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix --budget-usd 1.20
python -m eval.run_clean_benchmark compute --dataset eval/datasets/clean_v2/dev.jsonl --output-dir data/clean-v2-matrix
```

Mỗi model có sổ riêng và giới hạn đầu ra 2.048 token. Thêm `--repeat-subset 10 --repeats 3` ngay từ lượt đầu nếu cần kiểm độ ổn định. Mẫu chọn cố định từ những ca JSON/reference theo seed 20261201. Mỗi ca đổi điểm nếu có ít nhất một lượt đúng và một lượt sai. Các ca thiếu điểm không đi vào mẫu số. Runner báo cả số ca có lượt kết thúc với lý do `length`. Ca tool chạy fixture pilot của app, đối chiếu chuỗi gọi tool và JSON cuối. Tổng phí cộng usage của các lượt trong ca tool.

Ước tính tiền sinh tại 107 ca text, giả sử 500 token vào và 600 token ra mỗi ca. Luna khoảng 0,037 USD, GPT-OSS 120B khoảng 0,047 USD, Gemini Flash-Lite khoảng 0,031 USD và GPT-5.4 mini khoảng 0,329 USD. 30 lượt lặp làm tăng tương ứng khoảng 0,011, 0,013, 0,009 và 0,092 USD. Tool nhiều lượt và judge dùng chung trần từng model. Giá model mới dùng mức Standard được kiểm ngày 01/12/2026. [OpenAI](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Groq](https://console.groq.com/docs/model/openai/gpt-oss-120b)
