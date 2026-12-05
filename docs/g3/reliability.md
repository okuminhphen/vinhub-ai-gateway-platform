# Reliability — Báo cáo Độ tin cậy & Khả năng Chịu lỗi (G3)

- **Ngày tổng hợp**: 2026-12-04
- **Tài liệu & dữ liệu gốc**: [validation.md (mục 3)](../../specs/009-router-safety-global-policy/validation.md#3-benchmark-độ-tin-cậy-reliability--fallback-circuit-breaker-deadline-chi-phí) · [reliability_report.json](../../eval/results/router-security-safety4/reliability_report.json) · [policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md)

---

## 1. Các cơ chế Đảm bảo Độ tin cậy trên Gateway

| Cơ chế | Cấu hình mặc định production | Hành vi vận hành |
| --- | --- | --- |
| **Fallback theo loại lỗi (`F01-07`)** | `fallback_on = [timeout, rate_limited, server_error, connection, auth]` | Tuyến `model="auto"` chỉ chuyển model dự phòng khi lỗi nằm trong `fallback_on` và còn đủ ngân sách thời gian/chi phí. Lỗi `400`, lỗi nội dung, phản hồi rỗng kết thúc request ngay. |
| **Circuit Breaker theo Provider** | `F01_CIRCUIT_FAILURES=5`, `F01_CIRCUIT_OPEN_SECONDS=30` | Mở mạch theo `provider_id` sau 5 lỗi liên tiếp thuộc nhóm hạ tầng (`timeout`, `5xx`, `connection`). Trong 30 giây, router bỏ qua provider đó (`provider_circuit_open`) mà không tốn lượt gọi hay độ trễ, rồi cho 1 lượt thăm dò half-open. Không cắt mạch ở `429`/`401` theo thiết kế. |
| **Timeout phân tầng & Không retry ẩn** | `max_retries=0` ở SDK; tách riêng `classifier_timeout_ms`, `attempt_timeout_ms`, `request_timeout_ms` | Đảm bảo không bị chồng retry ẩn làm treo request quá deadline; hết deadline trả `504 GATEWAY_TIMEOUT`, kết quả muộn không ghi đè kết quả đã chốt. |
| **Giới hạn lưu lượng (Rate Limit)** | `GATEWAY_RATE_LIMIT_PER_MINUTE=60`, cửa sổ trượt 60 giây theo app | Dùng chung bộ đếm Redis khi có `REDIS_URL`; nếu Redis không phản hồi trong 250 ms, tự chuyển sang đếm tạm trong bộ nhớ (fail-open cho rate limiter, thử lại Redis sau 5 giây) để không làm gián đoạn dịch vụ. |
| **Kiểm soát ngân sách từng request** | `F01_MAX_COST_USD` & `constraints.max_cost_per_request_usd` | Đặt trước ngân sách cho từng lượt gọi; bỏ qua ứng viên vượt ngân sách thời gian hoặc chi phí còn lại (`deadline_exhausted`, `insufficient_time`, `insufficient_cost`). |
| **Health check & Fail-closed** | `GET /health` trả `200 {"status":"ok","env":...}` | Thiếu Gateway trả `503 NO_ROUTE`; không commit được trace trả `503 SERVICE_UNAVAILABLE` kèm `request_id`; lỗi tra DB egress xử lý fail-closed và ghi cảnh báo. |

---

## 2. Benchmark Độ tin cậy (5 Kịch bản Lỗi × 3 Cấu hình)

Chạy offline tái lập 100% từ [run_reliability_benchmark.py](../../eval/safety/run_reliability_benchmark.py): `30` request tuần tự mỗi ô, `deadline = 2.500 ms`, cấu hình production `ProviderCircuitBreaker(failures=5, open_seconds=30)`, chi phí tương đối `primary=10`, `secondary=18` (`+80%` khi fallback), tính song song mô hình billing thực tế (`failed_call_cost_ratio=0.0`) và worst-case (`1.0` khi timeout vẫn bị tính phí token).

| Kịch bản lỗi | Cấu hình | Thành công (`k/n`) | Thành công trong deadline | `p50 / p95` (ms) | Lượt gọi Primary lỗi | Chi phí phát sinh vs Primary khỏe (Thực tế / Worst-case) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Timeout** (`1000 ms`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `1000 / 1000` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `1140 / 1140` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 1140`** | **`5` (−83,3%)** | **`+80%` / `+96,7%`** |
| **HTTP 503** (`server_error`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `150 / 150` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `290 / 290` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 290`** | **`5` (−83,3%)** | **`+80%` / `+96,7%`** |
| **Provider chết** (`connection`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `600 / 600` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `740 / 740` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 740`** | **`5` (−83,3%)** | **`+80%` / `+96,7%`** |
| **HTTP 429** (`rate_limited`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `80 / 80` | `30` | `-100%` *(lỗi)* / `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (**100%**) | `220 / 220` | `30` | `+80%` / `+180%` *(CB không cắt 429)* |
| **HTTP 401** (`auth_error`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `50 / 50` | `30` | `-100%` *(lỗi)* / `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (**100%**) | `190 / 190` | `30` | `+80%` / `+180%` *(CB không cắt 401)* |

**Kết luận định lượng**:
- Fallback nâng tỷ lệ **thành công trong deadline** từ **0% → 100%** trên cả 5 kịch bản lỗi.
- Trên các lỗi hạ tầng (`timeout`, `503`, `connection`), **Circuit Breaker (`5 lỗi / 30 giây`)** cắt **83,3% lượt gọi vô ích vào provider lỗi** (`30 → 5`) và giảm độ trễ trung vị `p50` từ `1140 ms → 140 ms` (**−87,7%** ở `timeout`), `740 → 140 ms` (**−81,1%** ở `connection`), `290 → 140 ms` (**−51,7%** ở `503`). Ở kịch bản worst-case (timeout vẫn tính phí), CB đồng thời kéo chi phí phát sinh từ `+180%` xuống `+96,7%`.

---

## 3. Bằng chứng Chịu lỗi Thực tế trên Provider Live

1. **Chống nghẽn HTTP 429 thực tế trên `policy_v21`** ([policy-v20-3tier/REPORT.md](../../eval/results/policy-v20-3tier/REPORT.md#hồi-quy-đợt-a)):
   - Trong lượt hồi quy live `eval_c3b0ada6991b472292da48fd44e684be` (20 ca), Gemini (`gemini-3.5-flash-lite`) trả `PROVIDER_RATE_LIMITED` (HTTP 429) trên **8/8 ca `easy`**.
   - Gateway tự động fallback cả **8/8 ca** sang `openai/gpt-oss-120b` (Groq), đạt **20/20 (100%) thành công**, `quality_score = 1,0`, `p95 = 10.625 ms` (≤ ngưỡng `20.000 ms`) và 0 lỗi Groq 429.
2. **Tối ưu tuyến fallback theo ngân sách thực chiến (`policy_v20` → `policy_v21`)**:
   - Khi kiểm thử dev trên `policy_v20`, một ca `hard` gặp `ATTEMPT_TIMEOUT` (14.999 ms) ở `gpt-5.4` đã bị bỏ qua model fallback `gpt-5.4-mini` do `insufficient_cost` (ngân sách còn lại `$0,0053` < mức đặt trước `$0,0072` của `gpt-5.4-mini`).
   - Nhóm đã tạo `policy_v21` chuyển fallback tuyến `hard` sang `openai/gpt-oss-120b` (chỉ cần `$0,00067` đặt trước và khác nhà cung cấp OpenAI) để vừa khớp ngân sách còn lại sau timeout vừa tăng tính độc lập đa nhà cung cấp.

---

## 4. Giới hạn hiện tại

- **Trạng thái theo tiến trình (in-memory)**: Circuit Breaker và bộ đếm rate limit dự phòng (khi Redis lỗi) nằm trong bộ nhớ riêng của từng worker tiến trình. Khi scale nhiều worker cần theo dõi hoặc chuyển trạng thái Circuit Breaker lên Redis ở phiên bản sau.
- **Health check mức tiến trình**: `GET /health` hiện xác nhận API FastAPI đang phản hồi, chưa probe trực tiếp trạng thái PostgreSQL, Redis hay provider ngoài.
