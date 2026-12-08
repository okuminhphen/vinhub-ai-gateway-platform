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

## 2. Model embedding (bắt buộc đúng bản này)

Bộ đoán v2 được train trên vector của **đúng** model và cấu hình dưới đây. Dùng model khác, bản khác hoặc cấu hình khác thì kết quả chọn model sai.

| Mục | Giá trị |
|---|---|
| Model | `intfloat/multilingual-e5-small` (Hugging Face) |
| Bản (revision) | `614241f622f53c4eeff9890bdc4f31cfecc418b3` |
| File tải về | `config.json`, `model.safetensors` (~449 MB), `tokenizer.json`, `tokenizer_config.json`, `special_tokens_map.json`, `sentencepiece.bpe.model` |
| Đầu vào | Nối cả request thành một chuỗi (chế độ B1), thêm tiền tố `"query: "`, cắt ở **512 token** |
| Gộp | Mean pooling, chuẩn hóa L2 |
| Đầu ra | Vector **384** số |

Các giá trị này ghi trong `artifacts/predictor/v2/config.json`, mục `embedding`. Mã đọc từ đó, không cần sửa tay.

Model **không nằm trong git** (GitHub chặn file > 100 MB). Router tự tải đúng bản `614241f…`:

- Chạy bằng Docker: tải lúc `docker build` (dòng `load_hf_encoder` trong `Dockerfile`), đóng vào ảnh, sau đó chạy không cần mạng.
- Chạy thẳng bằng Python: tải vào `router/.cache/` lần đầu, các lần sau dùng lại.
- Máy không có mạng: tải trước ở máy có mạng rồi chép thư mục `.cache/hf/` sang.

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

## 5. Triển khai

### Bước 1. Lấy mã

Clone P-135, nhánh `feature/irt-router-v2`.

### Bước 2. Tạo `.env` ở thư mục gốc P-135

Chép `.env.example` thành `.env`, rồi điền các biến bắt buộc:

| Biến | Giá trị |
|---|---|
| `POSTGRES_PASSWORD` | Mật khẩu Postgres tự đặt |
| `DATABASE_URL` | Phải là Postgres (`postgresql://...`). Dùng SQLite thì backend **không bật router** |
| `ROUTER_URL` | `http://127.0.0.1:8090` (chạy trên máy) hoặc `http://router:8090` (trong compose EC2) |
| `LLM_GATEWAY_BASE_URL`, `LLM_GATEWAY_API_KEY` | Địa chỉ và khóa của gateway LLM, để gọi model được router chọn |
| `ROUTER_DEFAULT_MODEL` | Model dùng khi router không trả lời (mặc định `gemini-4-hydrogen`) |

### Bước 3. Dựng Postgres, Redis và router

```
docker compose -f infrastructure.yml up -d --build
```

Lần đầu build router tải torch CPU và model embed (~2,5 GB ảnh, mất vài phút). Router lên ở cổng 8090.

Không có Docker: cài Postgres riêng, rồi trong thư mục `router/`:

```
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt
pip install --no-deps -e .
irt-router serve
```

### Bước 4. Kiểm tra router chạy đúng

Gọi `GET http://127.0.0.1:8090/health`. Đúng khi thấy `"status": "ok"`, `"version": "2.0.0"`, `"predictor": "C1_no_form45_drop20"`. Lần đầu nạp mất khoảng 30 giây.

### Bước 5. Chạy backend P-135

Ở thư mục gốc P-135: `python -m uvicorn src.main:app --host 127.0.0.1 --port 8000`. Backend tự chạy migration (gồm 027, 028 thêm model của router) khi nối Postgres.

### Bước 6. Thử

Gửi request với `model="auto"` tới gateway. Router chọn model rẻ nhất có xác suất đúng ≥ τ (mặc định 0,85).

### Đưa lên server (EC2)

Xem `deploy/ec2/README.md`: build ảnh router ở máy có mạng (`docker build -t <registry>/irt-router:<tag> router/`), đẩy lên registry, đặt `EC2_ROUTER_IMAGE`.

### Yêu cầu máy

Router cần ~1 GB RAM, CPU là đủ, không cần GPU, không cần khóa API. API: `GET /health`, `GET /models`, `POST /route`.

## 6. Lưu ý về tài liệu trong `docs/`

Tài liệu viết cho repo irt-router, nên nhắc đường dẫn `data/benchmark/...`. Ở đây đã tách: câu train ở `data/train/`, câu test ở `data/test/`, SQLite ở `data/sql_dbs/`.
