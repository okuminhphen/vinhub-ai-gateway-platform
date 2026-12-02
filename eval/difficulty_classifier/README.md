# Bộ phân loại độ khó: embedding + classifier nhỏ (RouterBench)

Công cụ ngoại tuyến để chuẩn bị dữ liệu huấn luyện cho bộ phân loại easy/medium/hard thay cho LLM lớn. Chưa nối vào gateway.

## Quy trình

1. `label_difficulty_demo.py <pkl> [n] [seed]` — xem thử nhãn trên vài prompt.
2. `preprocess_routerbench.py <pkl> <thư_mục_ra>` — gán nhãn, lấy 10.000 prompt, chia 8000/1000/1000 (phân tầng theo nhãn, seed 20261202). Ghi `routerbench_10k_labeled.csv` và `summary.json`.
3. `embed_prompts.py <csv> <thư_mục_ra> <file_env> [model]` — embedding bằng OpenAI (mặc định `text-embedding-3-small`), lưu `.npy`.

Chạy Python với `-I`, đặt file pickle trong một thư mục riêng. Pickle được đọc bằng unpickler có allowlist (chỉ pandas/numpy).

## Nhãn

`difficulty_score = 1 − trung bình điểm của 11 model` (0 là dễ, 1 là khó). `easy` ≤ 0,30, `medium` ≤ 0,70, còn lại `hard`. Câu không model nào đúng có score 1,0 nên là `hard`.

## Trường dữ liệu sau preprocessing

`sample_id`, `eval_name`, `prompt_text`, `difficulty_score`, `difficulty`, `n_models_correct`, `cheapest_correct_model`, `cheapest_correct_cost_usd`, `gpt4_cost_usd`, `n_tokens`, `split`.

Không đưa `eval_name` vào đầu vào của classifier (dễ làm lệch); chỉ dùng để kiểm tra lỗi theo bộ.

## Kết quả đã chạy

`summary.json`, `embedding_meta.json`: 10.000 prompt, 1.938.702 token, `text-embedding-3-small` (1536 chiều), chi phí khoảng 0,039 USD. Dữ liệu CSV và vector (`.npy`, khoảng 61 MB) không commit vào repo.

## Chưa làm

So sánh `small` với `large`, thử classifier mạnh hơn (MLP), nối vào `classify_prompt`.

## Kết quả thử classifier (text-embedding-3-small, test 1000 prompt)

Phân bố test: easy 268, medium 518, hard 214; đoán theo lớp đa số đạt acc 0,518.

| Phương pháp | acc | macro-F1 |
| --- | --- | --- |
| Logistic regression (`train_logreg.py`, numpy) | 0,513 | 0,507 |
| kNN trên pgvector (`pgvector_knn.py`, k=61, cosine) | 0,574 | 0,500 |

Chưa đủ để thay LLM: tín hiệu yếu, logistic regression không hơn lớp đa số về acc. Nhãn là "model nào trả lời đúng", không hoàn toàn là độ khó nội dung. Kết quả nằm trong `logreg_result.json` và `pgvector_knn_result.json`.

pgvector: dùng database riêng `routerbench_difficulty` trong container Postgres của repo (`pgvector/pgvector:0.8.7-pg17`), bảng `prompt_embeddings`, chỉ mục HNSW cosine.

## Báo cáo

Xem `REPORT.md` (nhãn "model rẻ có đúng không", đánh giá validation và test).
