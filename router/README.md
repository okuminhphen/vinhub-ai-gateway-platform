# Router IRT (bộ đoán v6)

Dịch vụ HTTP chọn model cho request `model="auto"` của gateway P-135. Backend gọi `ROUTER_URL` (mặc định `http://127.0.0.1:8090`). Mã lấy từ irt-router 3.0.0. Bộ đoán đang chạy là **v6** (từ 15/12/2026). Gói v3 còn trong `artifacts/predictor/v3/` để tra cứu; muốn quay lại v3 phải lấy lại cả `models.json` và `policies.yaml` cũ từ git.

## 1. Cách chọn model

- Bộ đoán dự đoán nhóm câu hỏi (5 nhóm), độ khó `b` và độ phân biệt `a` của câu hỏi. Năng lực `θ` của từng model theo nhóm lấy từ `artifacts/registry/models.json`.
- P(model làm đúng) = isotonic(Σ_nhóm p(nhóm) · σ(a(θ − b))). Bảng isotonic (`calibrator.json`) học từ dữ liệu train để kéo P về đúng tỉ lệ đúng thật (chốt 10/12/2026, thay cách dùng độ bất định σ_b).
- Quy tắc mặc định **lambda**: chọn model có `P − λ × giá ước tính / giá tham chiếu` lớn nhất. Chế độ `dam_bao_cao` có thêm sàn P 0,975.
- **Ngoài phạm vi:** câu tiếng Việt không giống câu train nào (độ giống < 0,85) đi thẳng DeepSeek ở `tiet_kiem` và `can_bang`. Luật này không phân biệt câu dễ với câu khó. Đặt ở khối `ngoai_pham_vi` của `configs/policies.yaml`.
- Quy tắc cũ **threshold** (model rẻ nhất có P ≥ τ) vẫn dùng được: gửi `selection_rule: "threshold"` hoặc `tau`.

| Chế độ | τ (threshold) | λ | % đúng / % tiền (139 request test) |
|---|---|---|---|
| sieu_tiet_kiem | 0,05 | 22,1151 | 94,2 / 2,1 |
| tiet_kiem | 0,656 | 1,2 | 96,4 / 3,6 |
| can_bang (mặc định) | 0,713 | 0,5388 | 96,4 / 3,7 |
| dam_bao | 0,9 | 0,0828 | 98,6 / 21,0 |
| dam_bao_cao | 0,988 | 0,0105 (sàn 0,975) | 99,3 / 68,9 |

Request chuẩn OpenAI, không metadata, đo qua dịch vụ. % tiền so với dùng Carbon cho mọi câu. Trên cùng 139 request, v3 ở `can_bang` là 95,7 / 4,8. Nhãn đúng/sai lấy từ lần chấm request dạng cũ, chưa chạy lại model thật. Dữ liệu train v6 không có viết SQL và không có request thuần tiếng Anh. Tài liệu trong `docs/v3/` là của bản v3.

Gateway gửi `candidates` (tên API các model đang bật và có key), router chỉ chọn trong danh sách đó.

## 2. API

| Đường dẫn | Việc |
|---|---|
| `GET /health` | Trạng thái, phiên bản bộ đoán, quy tắc chọn, thứ tự model theo giá |
| `GET /models` | 12 model: tên, tên API, hãng, giá |
| `POST /route` | `{messages, mode?, tau?, selection_rule?, candidates?, max_cost_usd?, tools?, response_format?}` → model được chọn và P của từng model |

Mọi đường dẫn trừ `GET /health` cần token nội bộ trong header `X-Internal-Token`. Thiếu hoặc sai token trả `401`.

| Biến | Ý nghĩa |
|---|---|
| `IRT_ROUTER_AUTH_PUBLIC_KEYS` | Khóa công khai của các bên gọi, dạng `kid:base64url`, cách nhau bằng dấu phẩy |
| `IRT_ROUTER_AUTH_MODE` | `enforce` (mặc định) từ chối request. `warn` chỉ ghi log, dùng khi bên gọi chưa ký hết |
| `APP_ENV` | Chỉ `development` được chạy không có khóa. Ảnh Docker đặt sẵn `production` |

## 3. Thư mục

| Thư mục | Nội dung |
|---|---|
| `src/irt_router/` | Mã dịch vụ |
| `configs/` | Chế độ, τ, λ (`policies.yaml`), dịch vụ, hãng, bộ chấm |
| `artifacts/predictor/v6/` | Bộ đoán v6: PCA-64 + LightGBM (`lgbm_bundle.pkl`), bảng isotonic (`calibrator.json`), chuẩn hóa đặc trưng, tham số IRT, vector câu train để nhận câu ngoài phạm vi (`pham_vi.npz`) |
| `artifacts/registry/models.json` | θ của 12 model theo 5 nhóm, giá, số token ra trung bình theo nhóm |
| `artifacts/cost_latency/` | Giá (đã soát lại cho v3, `price_audit_v3.json`) và độ trễ |
| `tests/` | pytest |
| `training/v3/` | Script đã dùng để train v3 (tham khảo) |
| `docs/` | Tài liệu; kết quả v3 ở `docs/v3/ket_qua_v3.md`, soát giá ở `docs/v3/soat_gia.md`, giải thích IRT từng bước ở `docs/irt_de_hieu.md` |

Thư mục này chỉ chứa phần chạy dịch vụ. Dữ liệu (v6: 1.624 request chuẩn OpenAI, 1.485 train + 139 test), train lại, đánh giá và `add-model` nằm ở repo irt-router.

## 4. Model embedding

`intfloat/multilingual-e5-small`, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, tiền tố `"query: "`, cắt 512 token, mean pooling, chuẩn hóa L2 (ghi trong `artifacts/predictor/v6/config.json`). Model không nằm trong git: Docker tải lúc build và đóng vào ảnh; chạy bằng Python thì tải vào `.cache/` lần đầu.

## 5. Chạy

```bash
docker compose -f ../infrastructure.yml up -d router     # từ gốc repo: make infra
# hoặc
pip install --extra-index-url https://download.pytorch.org/whl/cpu -r requirements.txt && pip install -e .
irt-router serve                                           # cổng 8090
pytest tests
```

Thêm model mới: [docs/them_model_moi.md](docs/them_model_moi.md), rồi thêm model cùng tên API vào catalog gateway dưới provider đúng hãng (`irt_openai`, `irt_google`, `irt_anthropic`, `irt_deepseek`, `irt_alibaba`).
