# Bộ phụ: 480 request tự nhiên để đo bộ đoán nhóm

Bộ phụ dùng để đo bộ đoán nhóm trên request giống request thật gửi tới gateway. Nó **không dùng để train hay chọn cấu hình**. Câu lấy nguyên văn từ các nguồn có sẵn, không trùng `data/benchmark/requests.jsonl`, chia 6 nhóm × 80 câu. Metadata chia đều 3 kiểu: đủ domain và use_case, chỉ domain, không có (mỗi kiểu 160 câu).

| File | Nội dung |
|---|---|
| `requests_natural_v2.jsonl` | **Bản dùng.** 480 câu sau khi soát |
| `requests_natural.jsonl` | Bản đầu, chưa soát: còn câu không phải request thật. Chỉ giữ để đối chiếu |
| `soat_part1..4.jsonl` | Soát từng câu: giữ/loại, lý do (a: không có yêu cầu rõ, b: còn khuôn benchmark, c: sai nhãn) |
| `can_thay.jsonl` | 117 câu phải thay (111 câu bị loại + 6 câu trùng nội dung) |
| `thay_partA..C.md` | Câu thay cho từng câu bị loại |
| `tong_quan_ban_cu.md` | Thống kê độ phủ của bản đầu |

Kết quả đúng nhóm: v1_retrain 53,1 %, v2 69,0 % (`reports/danh_gia_truoc_sau/`). Cách dựng: `training_reference/v2/build_eval_natural.py`.
