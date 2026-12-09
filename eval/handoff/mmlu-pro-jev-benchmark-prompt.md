# Prompt bàn giao benchmark Jev trên MMLU‑Pro

Bạn đang làm trong repo P-135. Hãy triển khai và chạy một benchmark riêng cho router Jev ba tuyến trên 500 câu MMLU‑Pro. Bàn giao bảng sáu chiến lược, kết quả từng câu và đủ thông tin để chạy lại.

## Checkout đúng nền

Nhánh local của người bàn giao là `feature/f04-classifier-cost`, commit `87e7b061b75a19eff5b01c3cd5b41dde2fb3e8c8`. Ref cùng tên đã mất trên `origin`. Commit điều kiện `25484550606b4a3a75193648f3a474ddb6e08c0c` có trong lịch sử `origin/develop`.

Nếu làm trên checkout khác, giải nén `mmlu-pro-jev-handoff.zip` vào một thư mục riêng. Từ repo sạch, chạy các lệnh PowerShell sau, thay đường dẫn bằng thư mục đã giải nén. Nếu checkout nông và Git thiếu commit điều kiện, lấy thêm lịch sử của `origin/develop` trước khi import bundle.

```powershell
$handoff = 'C:\path\to\unpacked-handoff'
git fetch origin develop
git fetch "$handoff\base.bundle" refs/heads/feature/f04-classifier-cost:refs/heads/codex/jev-mmlu-pro-benchmark
git switch codex/jev-mmlu-pro-benchmark
git rev-parse HEAD
Copy-Item -Path "$handoff\overlay\*" -Destination . -Recurse
```

Các file trong overlay:

- `eval/run_jev_three_tier.py` chứa luồng F01 + Jev + LiteLLM đã chạy live. CLI hiện dùng sáu câu smoke cố định. Tái sử dụng adapter, policy và cơ chế budget cho runner MMLU‑Pro riêng.
- `eval/datasets/jev_classifier_v1/questions_v3.json` chứa rubric đã khóa. SHA‑256 `9099d37efa87b8acff6ea2a1d00dd603ea75f118207283d54f602b34bda1992a`.
- `tests/test_jev_three_tier_eval.py` kiểm tra ba tuyến, confidence thấp, nhãn lỗi, fixed model và che PII.

Đọc `AGENTS.md`, spec F01/F05 và các yêu cầu egress trước khi sửa code. Bản thử dùng policy cô lập cho eval.

## Dataset và chấm điểm

1. Dùng [TIGER-Lab/MMLU-Pro](https://huggingface.co/datasets/TIGER-Lab/MMLU-Pro) với revision `b189ec765aa7ed75c8acfea42df31fdae71f97be`. Lấy 500 câu từ split `test`, phân tầng theo `category` theo tỷ lệ gốc. Dùng seed `42`, thứ tự đầu vào ổn định theo `question_id` và chia phần dư theo phần lẻ lớn nhất, hòa thì theo tên category. Nếu người giao việc đưa một danh sách 500 ID, dùng đúng danh sách đó và ghi nguồn trong manifest.
2. Kiểm tra ID duy nhất, nội dung và phương án hợp lệ, `answer_index` nằm trong phạm vi phương án và khớp với chữ cái trong `answer`. Lưu manifest gồm revision, split, seed, danh sách ID, số ca từng category và SHA‑256. Dùng split `validation` cho smoke, giữ riêng 500 câu test trong lúc chốt cấu hình.
3. Giữ nguyên câu hỏi tiếng Anh và thứ tự phương án. Tạo một prompt zero-shot chung với yêu cầu trả đúng một JSON object như `{"answer":"A"}`, trong đó chữ cái phải tương ứng với một phương án trong câu. Chấm khớp chính xác với đáp án chuẩn. Lượt đo mang tên **MMLU‑Pro 500 zero-shot**.
4. Jev và ba model sinh đáp án nhận câu hỏi cùng toàn bộ phương án. Đáp án, `answer_index` và `cot_content` chỉ nằm ở phía chấm. Che PII trước mỗi lượt ra provider, lưu trạng thái nếu việc che làm prompt mất nghĩa. Ghi riêng output sai format, lỗi provider, timeout và ca chưa chạy. Giữ mẫu số test là 500 trong bảng tổng và ghi thêm độ phủ chấm.

## Sáu chiến lược trên cùng 500 câu

| Hàng | Cấu hình |
| --- | --- |
| Only‑Cheap | `gemini-3.5-flash-lite`, reasoning `minimal` |
| Only‑Medium | `gpt-5.4-mini`, reasoning `none` |
| Only‑Strong | `gpt-5.4`, reasoning `low` |
| Random | Xáo danh sách ID đã sắp xếp bằng seed 42, gán 167 ca Cheap, 167 ca Medium và 166 ca Strong. Tra đáp án trong ma trận Fixed. |
| Router | `jev-1.14.0` + rubric V3. `easy → Cheap`, `medium → Medium`, `hard → Strong`. Confidence độ khó dưới `0.60` hoặc lỗi classifier đi Strong. Giữ fallback provider theo policy thử hiện tại. |
| Oracle | Trên mỗi câu, chọn model có chi phí đã đo thấp nhất trong số trả lời đúng. Nếu cả ba đều sai, tính ca đó sai và dùng chi phí thấp nhất của ba lượt. Nếu một lượt trong nhóm đang xét thiếu usage, ghi chi phí Oracle của ca đó là chưa xác định. |

Chạy ba Fixed để tạo ma trận 1.500 lượt sinh câu trả lời, rồi tính Random và Oracle từ cùng ma trận. Mỗi Fixed chỉ gọi model của chính hàng đó. Chạy Router live qua `PromptRouter` và `LiteLLMProvider` để đo model thực sự được gọi, tổng phí và latency của request. Nếu ngân sách chỉ đủ replay Router, ghi rõ đây là replay từ ma trận. Báo latency của replay là ước tính và để latency end-to-end của Oracle là `N/A`.

## Chạy và bàn giao

- Đọc `TYPESAFE_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` từ cấu hình cục bộ. Kiểm tra quyền egress, xác thực và giá API hiện hành. Giữ giá theo model, provider và ngày trong manifest. Chạy smoke trên validation trước. Dùng budget ledger và trần USD được cấp cho lượt live. Hỗ trợ resume cùng manifest, dùng lại ca đã hoàn tất và ghi rõ lỗi hoặc usage còn thiếu.
- Bảng chính có sáu hàng và các cột **đúng/500**, **accuracy**, **tổng phí USD ước tính theo usage**, **tiết kiệm so với Only‑Strong**, **p50/p95**, **lỗi/timeout** và **độ phủ chấm/usage**. Phí Router gồm Jev, mọi lượt generator, retry và fallback có usage. Phân biệt tổng phí theo chiến lược với tiền thực chi để xây cả benchmark.
- Phần chẩn đoán Router ghi số ca đi từng model, ca dưới ngưỡng, classifier lỗi, fallback provider, model được chọn đầu tiên và model trả kết quả. Đếm **strong-only missed** trên những câu mà Cheap và Medium đều đã được chấm sai, Strong được chấm đúng, còn câu trả lời cuối của Router sai. Ghi accuracy theo category. MMLU‑Pro có đáp án trắc nghiệm, nên báo cáo nhãn Jev như dữ liệu định tuyến.
- Báo cáo mức chất lượng Router giữ được và phần trăm tiết kiệm so với Only‑Strong. Đối chiếu với Random và Oracle. Diễn giải kết quả trong phạm vi MMLU‑Pro; kết quả IT Helpdesk/CSKH là phép đo riêng.
- Lưu kết quả vào thư mục run riêng dưới `eval/results/jev-mmlu-pro/`. Bàn giao `manifest.json`, kết quả từng câu JSONL, bảng tổng hợp JSON/CSV, budget ledger và `REPORT.md`. Ghi commit code, lệnh chạy, model & tham số, rubric SHA‑256 và phạm vi đã xác minh. Chạy kiểm thử scorer và routing bằng provider giả, rồi kiểm tra số ca của mọi chiến lược khớp manifest.
