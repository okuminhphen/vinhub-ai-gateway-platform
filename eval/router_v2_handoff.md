# Router v2 · Bàn giao Người 1

Điểm nối là `src.services.learned_router.LearnedRouterClassifier.from_file(path, client=client, expected_sha256=sha256)`. Lớp tuân giao diện `PromptClassifier`. Nạp một lần khi khởi động. Adapter nhận prompt đã che từ F01, trả `easy` nếu P ≥ τ, nếu không trả `hard`. Confidence luôn là 1,0 nên F01 không áp một ngưỡng thứ hai. `task_type` lấy từ quy tắc văn bản của lớp. F01 giữ trách nhiệm egress, ngân sách theo request, ghi usage và chọn tuyến khi classifier lỗi.

- Logistic chạy tại chỗ, không cần client hoặc khóa provider. kNN cần client OpenAI async trỏ endpoint chính thức, timeout hữu hạn và tắt retry. Model embedding là `text-embedding-3-small`, adapter trả usage đầu vào để tính phí.
- Đề xuất hai biến do Người 1 nối khi tích hợp là `F01_LEARNED_ROUTER_PATH` và `F01_LEARNED_ROUTER_SHA256`. Cấu hình OpenAI hiện có tiếp tục cấp credentials cho nhánh kNN. Ghim SHA mô hình, loại embedding và phiên bản adapter vào fingerprint trước khi tạo bằng chứng production. Không thay cấu hình hoặc policy đang chạy.
- Policy hai tuyến cần ánh xạ `easy` đến cặp cheap và `hard` đến đúng strong đã ghi trong artifact. Rà các route theo task để chúng không đổi lựa chọn này. Khi embedding lỗi, policy quyết định tuyến dự phòng. Định mức kNN là 0,02 USD/triệu token đầu vào. [Giá embedding](https://developers.openai.com/api/docs/models/text-embedding-3-small)

## Lệnh cho người vận hành

Từ thư mục gốc sau khi có ma trận dev đã chấm. App cung cấp cho lệnh embedding cần hoạt động trong PostgreSQL và có quyền egress F01 cho dữ liệu tổng hợp đã duyệt.

```powershell
python -m eval.fit_router_v2 embed --dataset eval/datasets/clean_v2/dev.jsonl --app-id <app-research> --budget-usd 0.05
python -m eval.fit_router_v2 fit --dataset eval/datasets/clean_v2/dev.jsonl --matrix data/clean-v2-matrix --cheap gemini_flash_lite --strong gpt54_mini --embeddings eval/results/router-v2/embeddings.json
```

Lệnh embedding có phí, tối đa 0,05 USD theo ledger. Ví dụ 350 ca × 500 token đầu vào khoảng 0,0035 USD. Lệnh fit offline. `--logistic-only` dùng để kiểm offline khi thiếu embedding. Năm fold gom lineage, prompt đã chuẩn hóa và khuôn pilot để tránh học từ ca cùng nhóm. Lọc cấu hình theo G-Core, biên an toàn 3 điểm phần trăm ngoài fold và tỷ lệ danh định gọi strong lớn hơn 0. Sau đó chọn theo số câu đúng cao nhất, chi phí thấp nhất rồi k nhỏ nhất. Khi Fixed-cheap đạt G-Core, `fit.json` ghi kết quả và CLI báo app có thể không cần router. Nếu mọi phương án trượt, chỉ ghi `fit.json` và trả 1. `model.json` chỉ có sau khi tìm được ứng viên.
