# Script tạo bộ đoán v2 (tham chiếu)

Các script này tạo ra `artifacts/predictor/v2/`. Chúng được giữ **nguyên văn** từ dự án nghiên cứu (`router-benchmark`, thư mục `scripts/router/v2/`) và **không chạy trực tiếp** trong repo này: đường dẫn trỏ tới dự án gốc và cần ma trận câu trả lời đầy đủ (`data/gateway/v1/matrix.jsonl`). Mã suy luận nằm ở `src/irt_router/`. Kiểm parity bằng `scripts/check_parity_v2.py`.

Thứ tự chạy:

| # | Script | Việc | Đầu ra (trong repo này) |
|---|---|---|---|
| 1 | `score_code_tests.py`, `score_json_schema.py`, `score_tool_call.py`, `score_other.py` | Điểm 0–10 cho từng ô (model, câu) từ câu trả lời có sẵn. Không chấm lại và không gọi API: code, JSON, tool tính theo tỉ lệ đúng, còn lại lấy điểm giám khảo hoặc đúng/sai | `reports/v2/part_*.md` |
| 2 | `merge_cell_scores.py` | Gộp 4 phần, đối chiếu với đạt/trượt cũ, đổi điểm ra bậc 0/1/2 | `data/benchmark/cell_scores.jsonl`, `reports/v2/gop_diem_o.md` |
| 3 | `fit_grm.py` | Fit IRT theo điểm (GRM 3 bậc) một lần trên 3.560 câu train, `a` theo câu, B = 0 | `artifacts/predictor/v2/irt_grm_params.json`, `reports/v2/fit_grm.md` |
| 4 | `prepare_rewrite_batches.py`, `rewrite_ingest.py` | Chia lô cho agent viết lại câu bỏ dấu vân tay benchmark ("Chỉ trả lời…", A/B/C/D, khung HumanEval, assert…), sau đó kiểm và gộp | `data/benchmark/requests_rewritten.jsonl` |
| 5 | `step3_prepare.py` | Đặc trưng của câu gốc và bản viết lại (hai bản cùng fold), nhãn b/a theo fold | |
| 6 | `step3_embed.py` | Embedding e5-small B1 cho bản viết lại; embedding câu gốc dùng lại của v1 | |
| 7 | `step3_experiments.py` | 4 cấu hình C0–C3 trên 5 fold cũ, chọn theo log-loss nhóm OOF trên bản viết lại | `reports/v2/ablation_4configs.json` |
| 8 | `retrain_chosen_only.py`, `step3_export_model.py` | Train cấu hình đã chọn (C1) trên toàn bộ train rồi xuất gói | `artifacts/predictor/v2/` |
| 9 | `report_train_v2.py` | Báo cáo so với v1_retrain | `reports/v2/train_v2.md`, `reports/v2/comparison_v1_vs_v2.json` |
| – | `build_eval_natural.py` | Dựng bộ phụ 480 câu request tự nhiên | `data/bo_phu/` |

`reports/v2/fit_grm_4bac.md` và `gop_diem_o_4bac.md` là bản fit 4 bậc đầu tiên. Bản này bị bỏ vì mốc ≥ 9 điểm phụ thuộc giám khảo, và điểm tỉ lệ 9/10 được tính là "tốt". Hai file được giữ lại để ghi nhận lỗi.
