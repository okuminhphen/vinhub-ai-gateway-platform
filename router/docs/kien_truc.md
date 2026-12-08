# Kiến trúc và luồng dữ liệu

## 1. Luồng định tuyến một request

```
request JSON ──► features.request.parse_request_parts
                 │   tách system / user / tools / response_format / metadata
                 ├─► features.text.format_request_text      → một chuỗi văn bản (chế độ B1)
                 │     embedding.encoder.SentenceEncoder    → vector 384 chiều (e5-small, mean pool, L2)
                 ├─► features.request.extract_all_features  → 31 đặc trưng số (độ dài, mã, LaTeX, tiếng Việt, ...)
                 │                                          + 21 one-hot domain / use_case (C4) = 52 cột
                 └─► predictor.runtime.item_params
                       scaler → [emb ‖ feat] → PCA-64 → 3 LightGBM
                       → p_group (6 nhóm), b (độ khó), log a (clip ±2,5)
                 predictor.runtime.predict
                       P_raw[m] = Σ_g p_group[g] · σ(a·(θ[m,g] − b))     (θ từ sổ model)
                       P[m]     = isotonic(P_raw[m])                      (core.calibration)
                 policy.engine.PolicyEngine.decide
                       chế độ τ ← header / metadata / domain / use_case / mặc định
                       lọc cứng: hãng cho phép, model bị tắt, trần tiền, trần trễ
                       core.selection.select_cheapest_above_tau → model, fallback_chain, hitl_required
service.app ──► JSON trả về + một dòng log (băm nội dung, không lưu câu hỏi trừ khi bật)
```

Thời gian: nạp ~11 s (encoder + LightGBM), mỗi request p50 ≈ 125 ms, p95 ≈ 460 ms trên CPU 1 luồng (đo trên 305 câu test, Windows, Intel laptop).

## 2. Các gói

| Gói | Vai trò | Ghi chú |
|---|---|---|
| `paths` | Đường dẫn gốc, biến môi trường, số luồng | Trên Windows đẩy cache HF/torch về `.cache/` trong dự án; đặt `OMP_NUM_THREADS=1` **trước** khi import torch (torch dùng libiomp, LightGBM dùng vcomp; nhiều luồng OpenMP trong một tiến trình từng gây access violation) |
| `features` | Port nguyên văn bộ đặc trưng của bộ đoán đã train | Không sửa khi chưa train lại |
| `embedding` | Encoder e5-small, nạp bằng meta device + mmap để tiết kiệm RAM; tùy chọn ONNX cho 12 lớp Transformer | `backend: onnx` trong `configs/service.yaml` |
| `predictor` | `PredictorRuntime`: nạp gói `artifacts/predictor/v2/` (bản cũ `v1_retrain/` vẫn giữ), giữ sổ model trong RAM, `reload_registry()` không cần khởi động lại | Kiểm parity: v2 `scripts/check_parity_v2.py` (200 câu train, lệch 0); v1_retrain `scripts/check_parity.py` (ΔP ≤ 3e-8 trên 305 câu) |
| `core.irt` | `fit_irt` (toàn bộ), `fit_new_model` (θ model mới với a, b cố định; SD Laplace), `prob_correct`, `log_loss` | Prior θ_chung ~ N(0,1), δ ~ N(0, 0,5) |
| `core.calibration` | Isotonic PAV đã fit, nội suy tuyến tính | `calibrator.json` |
| `core.selection` | Rẻ nhất đạt τ; không ai đạt → P cao nhất; chuỗi dự phòng theo P giảm | Thuần hàm, có test |
| `registry` | Schema v2, kiểm tra 6 nhóm + chung, giá, độ trễ `{ttfat_s, tok_s, source: estimated\|measured}`, trùng `api_model`; ghi atomic; `registry_version` = 12 ký tự đầu của SHA-256 nội dung chuẩn hóa | `artifacts/registry/models.json` |
| `policy` | `configs/policies.yaml`: 5 chế độ, ánh xạ domain/use_case → chế độ, ngưỡng HITL; `SlidingLatencyTracker` nhận số đo thật từ `POST /latency` | Che PII (`policy.pii`) trước khi ghi log |
| `graders` | 8 loại chấm, xem `bo_cham.md` | Không tốn tiền trừ `llm_judge` |
| `providers` | `ChatClient(vendor).chat(...)`: điểm cuối tương thích OpenAI, stream SSE để đo TTFT, trả `ChatResult` (text, tool_calls, usage, ttfat_s, latency_s) | Khóa đọc từ `.env`; `GATEWAY_BASE_URL` ưu tiên nếu đặt |
| `pipelines.add_model` | Quy trình thêm model, xem `them_model_moi.md` | Mọi bước tốn tiền đều dry-run mặc định |
| `evaluation` | `router_vs_single` (bảng test), `pareto` (hình), `regression_gate` | Dùng `data/benchmark/test_P_12.npz`, `cell_cost_latency.npz`, `test_item_params.npz` |
| `service` | FastAPI; bộ đoán chạy trong 1 worker 1 luồng (RAM), các request xếp hàng | `IRT_ROUTER_*` ghi đè `configs/service.yaml` |

## 3. Dữ liệu đi kèm

| File | Nội dung | Dùng cho |
|---|---|---|
| `artifacts/predictor/v2/` (mặc định), `v1_retrain/` (cũ) | `config.json` (θ 12 model, nhóm, cấu hình), `feature_scaler.json`, `lgbm_bundle.pkl` (PCA + 3 LightGBM), `calibrator.json`, `irt_params.json` (a, b, nhóm của 3.560 câu train) | Bộ đoán; `fit_new_model` |
| `artifacts/registry/models.json` | Sổ 12 model | Router |
| `artifacts/cost_latency/` | Giá, token trung bình, độ trễ công bố | Chi phí/độ trễ ước tính |
| `data/anchors/anchor_pool.jsonl` | 3.560 câu train với nhóm, a, b, loại chấm | Chọn câu mốc khi thêm model |
| `data/anchors/anchor_tokens.npz` | Token vào/ra của 4 model API trên từng câu | Ước tính chi phí trước khi chạy |
| `data/benchmark/requests.jsonl` | 3.865 request gốc (3.560 train + 305 test), đáp án, loại chấm | Chạy model mới, chấm |
| `data/benchmark/test_P_12.npz` | P của 12 model trên 305 câu test | Parity, regression gate |
| `data/benchmark/cell_cost_latency.npz` | Đúng/sai, tiền, độ trễ thật của 12 model × 305 câu test | Bảng test, Pareto, gate |
| `data/benchmark/test_item_params.npz` | (a, b, p_group) của 305 câu test từ bộ đoán | Gate: P của model mới trên test không cần gọi API |

## 4. Quy ước

- Mọi lệnh gọi API đều yêu cầu `--i-have-approval`; không có thì chỉ in kế hoạch và ước tính chi phí.
- Sổ model chỉ sửa qua `registry.upsert_model` / `set_enabled` (ghi atomic, kiểm schema). Model mới `enabled=false` cho tới khi qua gate và được bật tay.
- Không ghi gì vào ổ hệ thống trên Windows: cache, model, temp đều trong `.cache/` của dự án (hoặc `HF_HOME` nếu bạn đặt).
- Log dịch vụ: mỗi ngày một file `logs/YYYY-MM-DD.jsonl`, chỉ băm câu hỏi (bật `log_text` nếu muốn lưu câu đã che PII).
