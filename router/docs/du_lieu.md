# Dữ liệu

## 1. Tổng quan

| | |
|---|---|
| Số request | 3.865 (train 3.561, test 304; câu test nào cũng có ít nhất một model làm đúng) |
| Ngôn ngữ | tiếng Việt 2.676, tiếng Anh 1.189; nhiều nội dung có cả hai bản, chung `group_id` và luôn cùng split |
| Số model | 12 |
| Số ô (model × câu) có câu trả lời thật, đã chấm | 35.423 |
| Nhóm hành vi | Đọc 906, Sáng tạo 724, Hành động 615, Suy luận 586, Biến đổi 543, Kiến thức 491 |
| Cách chấm | llm_judge 1.266, mcq 728, tool_call 615, exact_match 589, json_schema 318, ifeval 221, code_tests 81, sql_exec 47 |
| File | `data/benchmark/requests.jsonl` (16 MB): bộ viết lại đã sửa, bộ dữ liệu duy nhất |

Dữ liệu được xây cho bài toán gateway doanh nghiệp (đề AIP-01: y tế, ô tô, bất động sản): request giữ **đúng dạng ứng dụng gửi qua dây** (OpenAI Chat Completions, có `tools`, `response_format`, tài liệu RAG nằm trong `messages`), kèm `meta` (domain, use_case, ngôn ngữ, số token…) và `eval` (đáp án, cách chấm) mà router không được thấy.

**Chỉ còn một bộ câu hỏi** (chốt 10/12/2026): bản viết lại đã sửa. Lịch sử: bản 1 là câu benchmark gốc; bản 2 viết lại để bỏ dấu vân tay benchmark nhưng làm mất nhiều thông tin (648 câu mất lựa chọn, ví dụ hoặc tài liệu; 58 câu còn dòng nhãn); bản 3 sửa lại các câu đó. Bản 1 và bản 2 đã xóa khỏi repo. Câu trả lời của 12 model (`matrix.jsonl.gz`, `cell_scores.jsonl`) là trả lời trên câu gốc lúc thi; chúng là nhãn đạt/trượt của từng câu, còn văn bản câu hỏi dùng cho bộ đoán là bản 3.

## 2. Định dạng một bản ghi

```json
{
  "id": "doc_0656", "split": "train",
  "request": {"model": "auto", "messages": [{"role": "system", "content": "..."}, {"role": "user", "content": "Tài liệu: ... Câu hỏi: ..."}],
              "tools": null, "response_format": null},
  "meta": {"language": "vi", "n_tools": 0, "has_schema": false, "prompt_tokens": 1720, "...": "..."},  // chú thích dữ liệu, router không dùng
  "eval": {"grading": "llm_judge", "answer": "...", "choices": null, "tests": null, "expected_tool_calls": null, "output_schema": null},
  "provenance": {"source": "...", "source_id": "...", "group_id": "...", "lang_origin": "vi", "irt_operation": "Đọc", "irt_subtype": "rag", "batch": "old_v1"}
}
```

Trong mã nguồn, `graders.flatten_record` chuyển bản ghi này về dạng phẳng cho bộ chấm.

## 3. Nguồn

Câu hỏi lấy từ bộ công khai rồi bọc thành request doanh nghiệp (thêm system prompt, tài liệu, tool), dịch sang ngôn ngữ còn lại bằng LLM mạnh và rà soát lại; một phần là dữ liệu soạn theo kịch bản ứng dụng (CSKH ô tô, trích xuất bất động sản, đọc báo cáo tài chính, luật Việt Nam). Mỗi bản ghi ghi `provenance.source`. Các nguồn chính theo nhóm:

| Nhóm | Nguồn tiêu biểu |
|---|---|
| Biến đổi | bộ trích xuất JSON theo schema tự soạn, PhoMT / FLORES (dịch), Dolly, SAMSum, VietNews (tóm tắt) |
| Hành động | Berkeley Function-Calling Leaderboard (BFCL live, parallel, nested, no_call), ComplexFuncBench |
| Kiến thức | VMLU, ViLLM-Eval, ALQAC (luật), SimpleQA, câu hỏi sản phẩm ngân hàng |
| Suy luận | GSM8K/MATH/AIME, GPQA, JEEBench, FinQA/DocFinQA, MBPP, HumanEval, BIRD mini-dev (SQL) |
| Sáng tạo | IFEval (ràng buộc), WritingPrompts, Arena-Hard, WildChat tiếng Việt, kịch bản role-play |
| Đọc | RAGBench, TechQA, CUAD (hợp đồng), PubMedQA, Banking77 (phân loại), báo cáo tài chính và luật Việt Nam |

## 4. Ma trận câu × model

- 5 model rẻ (Haiku, Qwen, Flash-Lite, Luna, DeepSeek) trả lời **mọi** câu.
- 7 model mạnh chỉ trả lời các câu train mà có model rẻ trượt, cộng toàn bộ câu test. Câu mà cả 5 model rẻ đều đúng thì model mạnh đúng 99,7 %.
- **Khi fit IRT**, ô "câu dễ × model mạnh" còn thiếu được điền là đạt, chỉ trong bộ nhớ. **Khi đánh giá** chỉ dùng ô thật; 304 câu test có đủ 12 ô thật.
- Đánh giá OOF: 1.988 câu train đủ 12 ô thật, chia 5 fold (`data/v3/folds.json`, gốc ở `data/v3/folds_base.json`), giữ `group_id` cùng fold.

## 5. Chấm

Xem [`bo_cham.md`](bo_cham.md).

## 6. File dữ liệu

| File | Nội dung |
|---|---|
| `data/benchmark/requests.jsonl` | 3.865 câu (bản 3): request, đáp án, cách chấm |
| `data/benchmark/matrix.jsonl.gz` | Câu trả lời nguyên văn của 35.423 ô (model, câu), kèm điểm, giám khảo, token, tiền |
| `data/benchmark/cell_scores.jsonl` | Điểm 0–10 của từng ô |
| `data/benchmark/cell_cost_latency.npz` | Đúng/sai và tiền thật của các ô, độ trễ **ước tính** (thời gian tới token đầu tiên + token ra / tốc độ, theo số công bố trong `artifacts/cost_latency/latency_public.json`, không phải đo); ô test đủ 12 × 304 |
| `data/benchmark/test_item_params.npz` | (a, b, p_group) của 304 câu test theo bộ đoán đang dùng, cho regression gate (`scripts/export_test_item_params.py`) |
| `data/bo_phu/requests_natural.jsonl` | 480 câu tự nhiên (6 nhóm × 80), **chỉ để đo phân nhóm**, không train |
| `data/anchors/anchor_pool.jsonl`, `anchor_tokens.npz` | Kho câu mốc (a, b, nhóm) và token, để thêm model mới |
| `data/v3/` | Embedding, đặc trưng, fold, IRT theo fold và OOF dùng để train bộ đoán v3 |

Không có trong repo: 6 file SQLite của BIRD (581 MB) cho `sql_exec`. Tải từ trang BIRD-bench (bộ dev), đặt vào `data/benchmark/sql_dbs/<tên_db>.sqlite`.

## 8. Giấy phép

Mỗi nguồn giữ giấy phép riêng (MIT, Apache-2.0, CC BY, CC BY-SA, một số chỉ cho nghiên cứu như ViGEText, HLE cần đồng ý điều khoản). Dữ liệu trong repo dùng cho nghiên cứu và đánh giá; kiểm tra giấy phép từng nguồn trước khi dùng thương mại.
