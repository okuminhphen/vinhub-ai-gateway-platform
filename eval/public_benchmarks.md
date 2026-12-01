# Benchmark công khai theo cặp model (F05)

Thứ tự đề xuất là MATH-500, MMLU-Pro, rồi HumanEval+. Các tệp nguồn, split và kết quả nằm trong `data/public/` đã được Git bỏ qua. Công cụ chuẩn bị chỉ đọc tệp do người vận hành tải. Nó ghi SHA-256 nguồn, seed `20261201`, SHA-256 từng split và trần output.

## Tải và chuẩn bị

Tự chạy các lệnh PowerShell sau từ gốc repo. MMLU-Pro dùng CLI `datasets` trong môi trường dữ liệu riêng để chuyển split upstream sang JSONL. Chọn revision upstream đã review nếu cần tái lập chính xác trên một máy khác.

```powershell
New-Item -ItemType Directory -Force data/public/math-500,data/public/mmlu-pro,data/public/humaneval-plus
curl.exe -fL https://huggingface.co/datasets/HuggingFaceH4/MATH-500/resolve/main/test.jsonl -o data/public/math-500/source.jsonl
python -c "from datasets import load_dataset; load_dataset('TIGER-Lab/MMLU-Pro', split='test').to_json('data/public/mmlu-pro/source.jsonl', force_ascii=False)"
curl.exe -fL https://github.com/evalplus/humanevalplus_release/releases/download/v0.1.10/HumanEvalPlus.jsonl.gz -o data/public/humaneval-plus/source.jsonl.gz
python -m eval.public_benchmark_data math-500 --source data/public/math-500/source.jsonl
python -m eval.public_benchmark_data mmlu-pro --source data/public/mmlu-pro/source.jsonl
python -m eval.public_benchmark_data humaneval-plus --source data/public/humaneval-plus/source.jsonl.gz
```

| Bộ | Dev | Test công khai | Token output tối đa |
| --- | ---: | ---: | ---: |
| MATH-500 | 100 | 400 | 4.096 |
| MMLU-Pro | 120 | 300 | 2.048 |
| HumanEval+ | 44 | 120 | 2.048 |

MMLU-Pro lấy 30 câu mỗi lĩnh vực. Tám lĩnh vực đầu theo thứ tự tên có 9 câu dev, sáu lĩnh vực sau có 8 câu dev. Split test công khai dành cho đối chiếu cuối của từng bộ. Router chỉ fit từ dev.

## Thu ma trận qua F01

Chuẩn bị app benchmark đã được phép egress, policy cho đúng hai model production, Gateway key có scope đúng app và sổ ngân sách đã duyệt. Dùng Gateway riêng cho benchmark, đặt cả `F01_DEFAULT_OUTPUT_TOKENS` và `F01_MAX_OUTPUT_TOKENS` theo bảng và xác minh catalog cho phép trần đó. Điền hai model ID nội bộ và URL HTTPS qua biến phiên shell. Đặt `P135_PUBLIC_EVAL_GATEWAY_KEY` qua môi trường và đặt `$budget`, `$maxPerRequest` theo giới hạn được duyệt của lượt. Runner không nhận khóa qua tham số và không tự nạp cấu hình môi trường từ tệp.

```powershell
python -m eval.run_public_router_benchmark collect math-500 --split dev --gateway $gateway --cheap-model $cheap --strong-model $strong --configured-output-cap 4096 --budget $budget --max-cost-per-request $maxPerRequest
python -m eval.run_public_router_benchmark collect math-500 --split public-test --gateway $gateway --cheap-model $cheap --strong-model $strong --configured-output-cap 4096 --budget $budget --max-cost-per-request $maxPerRequest
```

Lặp lại với `mmlu-pro` và `humaneval-plus`, dùng cap 2048. Với HumanEval+, thêm `--humaneval-source data/public/humaneval-plus/source.jsonl.gz`. Chuẩn bị image EvalPlus tương thích theo tài liệu upstream rồi dùng `--sandbox-image` để chọn image có sẵn. Runner ghim image ID local, chấm bằng Docker mỗi ca tối đa 10 giây, 1 CPU, RAM 512 MB, filesystem gốc chỉ đọc, mạng tắt và không gắn thư mục máy chủ.

Để đo Classifier v1, dùng một instance F01 cô lập đã ghim prompt v1 và cùng hai tuyến model. Đặt `P135_PUBLIC_EVAL_DASHBOARD_TOKEN` từ phiên có quyền Playground đúng app. Lệnh tạo nhãn từ model được chọn và phí classifier trong trace F01. Sổ ngân sách tính cả lượt sinh phát sinh khi lấy nhãn.

```powershell
python -m eval.run_public_router_benchmark collect-classifier math-500 --gateway $gateway --app-id $appId --cheap-model $cheap --strong-model $strong --budget $budget --max-cost-per-request $maxPerRequest
python -m eval.run_public_router_benchmark report
python -m pytest eval/test_public_router_benchmark.py -q
```

Báo cáo ghi đầy đủ các hàng so sánh vào `data/public/ROUTER_REPORT.md` và `data/public/router-report.json`. Chưa đo hoặc thiếu phí hiển thị độ phủ thiếu và G-Core chưa đủ số đo. Nếu fit ngoài fold không đạt G-Core, báo cáo vẫn đo cấu hình dev tốt nhất và ghi rõ đã trượt ở dev. Random dùng tỷ lệ sang model mạnh của Router v2 trong bộ, hoặc tỷ lệ Rules-only khi chưa fit được.

[Nguồn MATH-500](https://huggingface.co/datasets/HuggingFaceH4/MATH-500/tree/main) · [Nguồn MMLU-Pro](https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro) · [Nguồn HumanEval+](https://github.com/evalplus/humanevalplus_release/releases) · [Hướng dẫn EvalPlus](https://github.com/evalplus/evalplus/blob/master/docs/cli.md)
