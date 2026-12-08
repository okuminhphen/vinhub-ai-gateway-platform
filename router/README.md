# Router IRT (bộ đoán v2)

Dịch vụ HTTP chọn model cho request `model="auto"` của gateway P-135. Backend gọi `ROUTER_URL` (mặc định `http://127.0.0.1:8090`). Mã lấy từ irt-router v2.0.0. Trong thư mục này chỉ có bộ đoán **v2**, không có bản cũ.

Bộ đoán v2 được train trên **câu gốc + bản viết lại đã bỏ dấu vân tay benchmark**, nhãn lấy từ IRT theo điểm (GRM 3 bậc). Chi tiết: [docs/v2.md](docs/v2.md).

## 1. Mã và bộ đoán

| Thư mục | Nội dung |
|---|---|
| `src/irt_router/` | Mã dịch vụ: phân tích request, đặc trưng, bộ đoán, chính sách chọn model, API, công cụ thêm model |
| `configs/` | Cấu hình ngưỡng τ, 5 chế độ |
| `artifacts/predictor/v2/` | Bộ đoán v2: PCA-64 + LightGBM (`lgbm_bundle.pkl`), hiệu chỉnh isotonic (`calibrator.json`), chuẩn hóa đặc trưng, tham số IRT |
| `artifacts/registry/models.json` | Năng lực (θ) của 12 model theo 6 nhóm |
| `artifacts/cost_latency/` | Giá và độ trễ từng model |
| `tests/` | Kiểm tra mã (pytest) |
| `training/v2/` | Script đã dùng để tạo bộ đoán v2 (để tham khảo, chạy lại được) |
| `docs/` | Tài liệu: kiến trúc, dữ liệu, phương pháp, triển khai, cấu hình, bộ chấm, thêm model, v2 |

## 2. Model embedding

Encoder `intfloat/multilingual-e5-small`: đọc tối đa 512 token, trả 384 số mỗi câu. File nặng ~470 MB nên **không nằm trong git** (GitHub chặn file > 100 MB). Router **tự tải** từ Hugging Face ở lần chạy đầu:

- Chạy bằng Docker: tải lúc `docker build`, đóng vào ảnh, sau đó chạy không cần mạng.
- Chạy thẳng bằng Python: tải vào `router/.cache/` lần đầu, các lần sau dùng lại.

## 3. Dữ liệu (`data/`)

Train và test **tách riêng thư mục**. Không dùng gì trong `data/test/` để train hay chỉnh tham số.

### `data/train/`: 3.560 câu train

| File | Nội dung |
|---|---|
| `requests.jsonl` | 3.560 câu **gốc**, kèm đáp án, test, cách chấm |
| `requests_rewritten.jsonl` | 3.560 **bản viết lại** (bỏ dấu vân tay benchmark), cùng id với câu gốc |
| `cell_scores.jsonl` | 31.763 ô (model × câu): điểm 0–10 và bậc GRM 0/1/2 |
| `responses.jsonl.gz` | Câu trả lời nguyên văn của 12 model cho 31.763 ô đó, kèm token, tiền |
| `folds_x.json` | Chia fold dùng lúc fit IRT |
| `embeddings/e5_small_goc.*` | Embedding e5-small (384 số) của câu gốc, thứ tự theo `.ids.json` |
| `embeddings/e5_small_viet_lai.*` | Embedding e5-small của bản viết lại |
| `v2/` | Đầu vào train bộ đoán v2: bảng 45 đặc trưng (`features_v2.parquet`), chia fold (`folds.json`, `folds_base.json`), danh sách id |

### `data/test/`: 305 câu test

| File | Nội dung |
|---|---|
| `requests.jsonl` | 305 câu gốc, kèm đáp án |
| `requests_rewritten.jsonl` | 305 bản viết lại, để đo bộ đoán khi câu không mang khuôn benchmark |
| `cell_scores.jsonl` | 3.660 ô (12 model × 305 câu) |
| `responses.jsonl.gz` | Câu trả lời nguyên văn của 12 model trên 305 câu |
| `embeddings/e5_small_goc.*` | Embedding câu gốc test |
| `test_item_params.npz` | Bộ đoán v2 đoán cho từng câu test (nhóm, a, b), dùng cho cổng kiểm hồi quy khi thêm model |
| `test_P_12.npz` | Xác suất đúng của 12 model trên 305 câu |
| `cell_cost_latency.npz` | Đúng/sai, tiền, độ trễ thật của 12 model trên 305 câu |

### `data/bo_phu/`: bộ phụ 480 request tự nhiên

Chỉ để đánh giá, không train. `requests_natural_v2.jsonl` là bản dùng hiện tại (6 nhóm × 80). Xem `data/bo_phu/README.md`.

### `data/anchors/`: để thêm model mới

| File | Nội dung |
|---|---|
| `anchor_pool.jsonl` | **Bảng độ khó** (a, b) của 3.560 câu train. Không phải bộ câu model mới phải làm |
| `anchor_tokens.npz` | Số token tham khảo, để ước tính chi phí |

### Không có trong repo

6 file SQLite của BIRD (608 MB) cho các câu `sql_exec`. Tải bộ dev BIRD-bench, đặt vào `data/sql_dbs/<tên_db>.sqlite`. Thiếu thì các câu SQL bị bỏ qua khi chấm.

## 4. Thêm model mới

Không train lại bộ đoán. Công cụ **rút** một ít câu từ 3.560 câu train, cho model mới trả lời **câu gốc**, ước lượng θ rồi ghi vào `artifacts/registry/models.json`:

| Chế độ | Số câu model mới phải làm |
|---|---:|
| quick | 120 (20 mỗi nhóm) |
| full (mặc định) | 330 (55 mỗi nhóm) |
| precise | 600 (100 mỗi nhóm) |

Hướng dẫn đầy đủ: [docs/them_model_moi.md](docs/them_model_moi.md).

## 5. Chạy

| Cách | Làm gì |
|---|---|
| Docker | `make infra` ở thư mục gốc P-135: dựng Postgres, Redis và router (cổng 8090) |
| Không Docker | `pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt`, `pip install --no-deps -e .`, rồi `irt-router serve` |

Backend P-135 chỉ bật router khi `DATABASE_URL` là Postgres. Router lỗi thì gateway dùng `ROUTER_DEFAULT_MODEL`.

API: `GET /health`, `GET /models`, `POST /route` (nhận hội thoại, trả model rẻ nhất có xác suất đúng ≥ τ). Cần ~1 GB RAM, CPU là đủ.

## 6. Lưu ý về tài liệu trong `docs/`

Tài liệu viết cho repo irt-router, nên nhắc đường dẫn `data/benchmark/...`. Ở đây đã tách: câu train ở `data/train/`, câu test ở `data/test/`, SQLite ở `data/sql_dbs/`.
