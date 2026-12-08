# Router IRT (bộ đoán v2)

Dịch vụ HTTP chọn model cho request `model="auto"` của gateway P-135. Mã chép từ irt-router v2.0.0 (commit ebf2976), chỉ giữ phần chạy dịch vụ.

## Thành phần

| Thư mục | Nội dung |
|---|---|
| `src/irt_router/` | Mã dịch vụ: phân tích request, đặc trưng, bộ đoán, chính sách chọn model, API |
| `configs/` | Cấu hình ngưỡng, chế độ |
| `artifacts/predictor/v2/` | Bộ đoán v2 (LightGBM + isotonic, ~4 MB) |
| `artifacts/registry/models.json` | Năng lực từng model theo 6 nhóm (θ của IRT) |
| `artifacts/cost_latency/` | Giá và độ trễ từng model |

## Model embedding

Encoder `intfloat/multilingual-e5-small` (~470 MB) **không nằm trong git**. Lúc `docker build`, Dockerfile tải nó từ Hugging Face một lần và đóng vào ảnh. Ảnh build xong chạy không cần mạng (`HF_HUB_OFFLINE=1`).

- Máy dev: `make infra` build ảnh lần đầu (cần mạng, ~2,5 GB ảnh), các lần sau dùng lại.
- Server: build ảnh ở máy có mạng, đẩy lên registry (GHCR/ECR), server chỉ kéo ảnh về (`EC2_ROUTER_IMAGE`). Không có registry thì `docker save irt-router:v2 | gzip > router.tar.gz`, chép sang server, `docker load < router.tar.gz`.

## API

| Đường dẫn | Việc |
|---|---|
| `GET /health` | Trạng thái, phiên bản bộ đoán |
| `GET /models` | Danh sách model router biết |
| `POST /route` | Nhận hội thoại, trả model rẻ nhất có xác suất làm đúng ≥ τ |

Cần ~1 GB RAM, CPU là đủ.

## Thêm model mới

Hướng dẫn đầy đủ: [docs/them_model_moi.md](docs/them_model_moi.md). Không cần train lại bộ đoán: cho model mới làm các câu mốc, ước lượng θ, ghi vào `artifacts/registry/models.json`.

| File | Dùng để |
|---|---|
| `data/anchors/anchor_pool.jsonl` | Kho 3.560 câu train có sẵn độ khó (a, b). Công cụ rút câu mốc từ đây: quick 20 câu/nhóm (120), full 55 (330), precise 100 (600) |
| `data/anchors/anchor_tokens.npz` | Số token tham khảo của câu mốc (ước lượng chi phí) |
| `data/benchmark/requests.jsonl` | Nội dung câu hỏi, đáp án, test để chấm |
| `data/benchmark/test_item_params.npz`, `test_P_12.npz`, `cell_cost_latency.npz` | Cổng kiểm hồi quy và so router với từng model |
| `data/benchmark/cell_scores.jsonl`, `folds_x.json` | Điểm 35.423 ô của 12 model, chia fold |

Thiếu: 6 file SQLite của BIRD (581 MB) cho 46 câu mốc `sql_exec`. Tải bộ dev BIRD-bench, đặt vào `data/benchmark/sql_dbs/<tên_db>.sqlite`. Không có thì các câu đó bị bỏ qua khi chấm.
