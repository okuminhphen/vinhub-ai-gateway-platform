# Router Pair 2

Pair 2 dùng Gemini 3.5 Flash-Lite và GPT-5.4 làm hai model trả lời cố định. GPT-6 Luna v4 chỉ phân loại. Tập Clean v2 dev dùng 278 ca JSON, reference và tool. Scorer là `reference-v2`. Ca rubric nằm ngoài báo cáo, không gọi judge.

## Dev

Chuẩn bị trong worktree được quyền đọc artifact dev. Đặt ma trận GPT-5.4 đã có và ledger tương ứng trong `data/clean-v2-matrix-v2/gpt54/`. H2 cung cấp `labels_gpt6_luna.jsonl` và `labels_gpt54_nano.jsonl`. Embedding dev gồm vector, token và hash prompt. Chỉ dùng file embedding đã có.

```powershell
$env:F01_EXTERNAL_EGRESS_APP_IDS = 'pilot_it_helpdesk,pilot_cskh'
python -m eval.router_pair2 answers --save-dev-responses --dotenv <repo-goc>/.env
python -m eval.run_router_pair2_dev gemini --save-dev-responses --dotenv <repo-goc>/.env
python -m eval.run_router_pair2_dev embedding --dotenv <repo-goc>/.env
python -m eval.router_pair2 fit --embeddings <dev-embeddings.json> --h2 <thu-muc-nhan-H2> --historical-flash-lite <ma-tran-01-12-answers.jsonl>
python -m eval.router_pair2 lock
```

Lệnh `answers` nối tiếp sổ hiện có với trần 0,05 USD, không chạy lượt lặp. Phản hồi đính kèm chỉ lưu dưới `data/`. Giá Standard Flash-Lite đã xác minh ngày 02/12/2026 là 0,30 USD input và 2,50 USD output mỗi triệu token. [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) · [GPT-5.4](https://developers.openai.com/api/docs/models/gpt-5.4)

Hai lệnh `run_router_pair2_dev` dùng sổ mới với trần chung 0,10 USD, mỗi provider một tiến trình. Gemini chỉ chạy ca thiếu và thử lại tối đa một lần ở ca lỗi provider. Embedding đo 20 lượt dev theo loại chấm. Số token thinking quan sát được đã nằm trong tổng output token và được tính theo giá output.

Lệnh `fit` chạy offline trên ma trận dev, dùng năm fold theo nhóm của `fit_router_v2` và số đo H2. Một cấu hình hợp lệ khi cách strong tối đa 3 điểm phần trăm, tổng chi phí theo usage gồm router tối đa 65% strong và có gửi strong. Chọn số đúng cao nhất, hòa thì chọn chi phí thấp hơn. Nếu không có cấu hình hợp lệ, chọn số đúng cao nhất trong phần còn dưới trần và ghi “không đạt biên chất lượng”. Nếu cả họ vượt trần, cờ “không đạt chi phí” đi cùng cấu hình đúng nhiều nhất để đối chiếu. Báo cáo giữ G-Core (−5 điểm và 70%) riêng với biên an toàn này.

Lệnh `python -m eval.report_router_pair2` nhận thêm `--curve-csv eval/results/router-pair2/QUALITY_COST_CURVE.csv` để xuất các điểm quét theo họ, baseline và Pareto mà không gọi provider.

## Bàn giao vận hành

Lệnh `lock` kiểm tra độ phủ dev và ghi cấu hình cùng SHA‑256 của ba artifact bộ định tuyến. Artifact estimator giữ cùng worktree, cạnh `data/heldout-candidate-pair2.json`. Runner ghi kết quả trong `eval/results/heldout-final/<SHA-256 test>/`, một lần cho mỗi SHA. Chiến lược random và Oracle tính từ hai lượt fixed; lượt đánh giá chỉ chạy bảy chiến lược thật.

```powershell
./eval/run_heldout_operator.ps1 -CandidateLock ./data/heldout-candidate-pair2.json -SealedPath <duong-dan-ngoai-repo> -ExpectedSha256 <sha> -BudgetUsd <tran-da-duyet> -PreflightOnly
```

Preflight kiểm khóa, quyền egress, cấu hình provider và tính hợp lệ của đường dẫn/SHA. Bước này chưa mở tập test. Người giữ tập test chạy lệnh thật sau khi duyệt, với SHA và trần phí đã chốt. Mỗi ca chạy một tuyến đã chọn, giữ cùng lựa chọn trong chuỗi tool và ghi latency đầu-cuối cùng thời gian classifier hoặc embedding riêng.
