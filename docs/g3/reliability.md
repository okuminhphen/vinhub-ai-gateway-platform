# Reliability — Báo cáo Độ tin cậy & Khả năng Chịu lỗi (G3)

> **Mục 1 mô tả cơ chế đang chạy (cập nhật 14/12/2026 với DB Hardening & 2-server Scale Max). Các số đo nói về Jev là lịch sử (06–07/12/2026).** Từ 10/12/2026 Gateway dùng router IRT v3 tự host; số liệu benchmark production 2 server & DB 500k dòng xem tại [system-benchmark-2026-12-14.md](system-benchmark-2026-12-14.md) và [evaluation-metrics.md](evaluation-metrics.md#router-irt-v3-đang-chạy). [ADR 001](../adr/001-irt-router-thay-jev.md)

- **Ngày tổng hợp**: 2026-12-07
- **Nhánh / Commit nguồn**: `origin/develop`
- **Tài liệu & dữ liệu gốc**: [validation.md (mục 3)](../../specs/009-router-safety-global-policy/validation.md#3-benchmark-độ-tin-cậy-reliability--fallback-circuit-breaker-deadline-chi-phí) · [reliability_report.json](../../eval/results/router-security-safety4/reliability_report.json) · [MMLU-Pro public-test REPORT.md](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) · [MATH-500 dev REPORT.md](../../eval/results/jev-public-benchmark/math-500_dev_live_v2/REPORT.md) · [HumanEval+ public-test REPORT.md](../../eval/results/jev-public-benchmark/humaneval-plus_public-test_live/REPORT.md)

---

## 1. Các cơ chế Đảm bảo Độ tin cậy trên Gateway (Production)

| Cơ chế | Cấu hình mặc định production | Hành vi vận hành |
| --- | --- | --- |
| **Router IRT chọn model và chuỗi dự phòng** (`F01` / `F03`, từ 10/12/2026) | `fallback_on` của policy (mặc định cả 5 loại: timeout, `429`, `5xx`, lỗi kết nối, lỗi xác thực provider) | Trên `model="auto"`, Gateway lọc cứng ứng viên (quyền, guardrail, circuit, tools, context, ngân sách) rồi gửi router IRT. Router trả model chính và chuỗi dự phòng; lỗi thuộc `fallback_on` thì Gateway thử model kế tiếp. Phản hồi rỗng (`OUTPUT_TOKEN_LIMIT`, `EMPTY_COMPLETION`) luôn thử model kế tiếp. Router không trả lời trong `ROUTER_TIMEOUT_MS` hoặc chọn model ngoài danh sách thì Gateway dùng `ROUTER_DEFAULT_MODEL`, rồi các model còn lại theo giá và độ trễ, không chặn request. |
| **Circuit Breaker ở bước lọc ứng viên** | `F01_CIRCUIT_FAILURES=5`, `F01_CIRCUIT_OPEN_SECONDS=30` | Mở mạch theo `provider_id` sau 5 lỗi liên tiếp thuộc nhóm hạ tầng (`timeout`, `5xx`, `connection`). Trong 30 giây, `ProviderCircuitBreaker.open_providers()` được truyền vào bước lọc cứng trước khi gọi router để **loại ứng viên của provider đang mở mạch ngay từ bước lọc** (`provider_circuit_open`), không tốn lượt gọi hay độ trễ, rồi cho 1 lượt thăm dò half-open. Không cắt mạch ở `429`/`401` theo thiết kế. |
| **Lọc ứng viên khả dụng & Tương thích tham số Provider** | `available_model_ids` + `normalize_openai_reasoning_effort()` | `CandidateFilter` loại mọi model chưa bind runtime (`model_not_bound`) hoặc bị Guardrail Egress chặn (`blocked_model_ids`). Tại `LiteLLMProvider`, tham số `reasoning_effort="none"` tự động được chuẩn hóa về `"minimal"` cho dòng `gpt-5` / `gpt-5-mini` / `gpt-5-nano` (tránh `UnsupportedParamsError 400` khi cấu hình override toàn cục `F01_GENERATOR_REASONING_EFFORT=none`). |
| **Timeout phân tầng & Không retry ẩn** | `max_retries=0` ở SDK; tách riêng `attempt_timeout_ms` (25 s), `request_timeout_ms` (60 s) và `ROUTER_TIMEOUT_MS` (2 s) | Đảm bảo không bị chồng retry ẩn làm treo request quá deadline; hết deadline trả `504 GATEWAY_TIMEOUT` (kể cả khi đã gọi model mà model còn lại bị bỏ vì hết giờ), kết quả muộn không ghi đè kết quả đã chốt. |
| **Giới hạn lưu lượng (Rate Limit)** | `GATEWAY_RATE_LIMIT_PER_MINUTE=60`, cửa sổ trượt 60 giây theo app | Dùng chung bộ đếm Redis khi có `REDIS_URL`; nếu Redis không phản hồi trong 250 ms, tự chuyển sang đếm tạm trong bộ nhớ (fail-open cho rate limiter, thử lại Redis sau 5 giây) để không làm gián đoạn dịch vụ. |
| **Kiểm soát ngân sách từng request** | `F01_MAX_COST_USD` & `smart_routing.max_estimated_cost_usd` | Đặt trước ngân sách cho từng lượt gọi; bỏ qua ứng viên vượt ngân sách thời gian hoặc chi phí còn lại (`deadline_exhausted`, `insufficient_time`, `insufficient_cost`). |
| **Health check & Fail-closed** | `GET /health` trả `200 {"status":"ok","env":...}` | Thiếu Gateway hoặc thiếu quyền egress trả `503 NO_ROUTE`; thao tác ghi Admin (F02/F03) luôn chạy ACID fail-closed; lỗi tra DB egress xử lý fail-closed và ghi cảnh báo. |
| **DB Hardening & Đường ghi trace 3 tầng** (`F04`, từ 14/12/2026) | `TRACE_ASYNC_ENABLED=true`, `TRACE_FLUSH_INTERVAL_S=5`, `TRACE_FLUSH_BATCH_SIZE=500`, `OBSERVABILITY_METRICS_CACHE_TTL_S=15`, `POLICY_CACHE_TTL_S=5`, `POLICY_STALE_MAX_S=30` | Báo cáo F04 gom SQL trực tiếp trong PostgreSQL (`statement_timeout=10s`) + Redis cache `15s` (triệt tiêu OOM trên 500k dòng). Trace ghi bất đồng bộ qua Redis Stream (`AOF everysec`) → fallback ghi thẳng PostgreSQL → fallback Local Disk Spool (`fsync`), đạt **0 mất trace** khi tắt Redis 30s hoặc PostgreSQL 25s. Policy cache ký HMAC có cửa sổ stale `30s` giữ luồng chat 100% xuyên suốt sự cố DB. |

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
- Trên các lỗi hạ tầng (`timeout`, `503`, `connection`), **Circuit Breaker (`5 lỗi / 30 giây`)** cắt **83,3% lượt gọi vô ích vào provider lỗi** (`30 → 5`) và giảm độ trễ trung vị `p50` từ `1.140 ms → 140 ms` (**−87,7%** ở `timeout`), `740 → 140 ms` (**−81,1%** ở `connection`), `290 → 140 ms` (**−51,7%** ở `503`). Ở kịch bản worst-case (timeout vẫn tính phí), CB đồng thời kéo chi phí phát sinh từ `+180%` xuống `+96,7%`.

---

## 3. Benchmark Chịu tải Đồng thời (Concurrency Load Test & Atomic Rate Limit)

Đo trực tiếp trên toàn bộ pipeline HTTP `POST /v1/chat/completions` (Uvicorn ASGI + FastAPI + Auth Bearer + Redis 7.4 Lua Rate Limiter + `safety-4` Guardrail + `ResponseCache` + `SmartRouter` + `ProviderCircuitBreaker`, 1 worker đơn, tái lập từ [run_gateway_infra_benchmark.py](../../eval/run_gateway_infra_benchmark.py) · [REPORT.md](../../eval/results/gateway-infra-benchmark/REPORT.md)):

| Bài kiểm tra chịu tải | Quy mô / Mức đồng thời | Thành công (`200 OK`) | Tỷ lệ lỗi | Thông lượng (RPS) | `p50 / p95` (ms) | Ghi chú kỹ thuật |
| --- | --- | ---: | ---: | ---: | :---: | --- |
| **Pure Gateway Overhead** (`upstream=0ms`, `cache=off`) | `c = 10` (150 req) | `150/150` (**100%**) | 0,0% | **119,0 RPS** | `66,9 / 145,4` | Ổn định trên 1 worker đơn |
| | `c = 50 / 100 / 200` (1.100 req) | `1.100/1.100` (**100%**) | 0,0% | **86,4 – 105,3 RPS** | `344–1.310 / 1.562–3.369` | 0 lỗi, 0 drop kết nối |
| **Tải I/O-bound LLM** (`upstream=500ms` + `30%` Cache Hit) | `c = 50` đồng thời | `50/50` (**100%**) | 0,0% | **56,8 RPS** | Hit `89,1` · Miss `803,8` | Wall `0,88 s`, `35` in-flight |
| | `c = 100` đồng thời | `100/100` (**100%**) | 0,0% | **59,0 RPS** | Hit `325,8` · Miss `1.239,5` | Wall `1,70 s`, `43` in-flight |
| | `c = 200 / 500` đồng thời | `700/700` (**100%**) | 0,0% | **34,7 – 38,2 RPS** | Miss `3.770–6.159` | **500 kết nối đồng thời: 0 lỗi, 0 timeout** |
| **Atomic Redis Rate Limit Burst** (`limit=60/phút`) | Bắn đồng thời `100` req (`1,09 s`) | **Đúng `60` `200 OK` + `40` `429`** | `0` lỗi khác | — | — | **PASS 100% atomic Lua** (`40/40` có `Retry-After`) |

- **Khuyến nghị kiến trúc scale-up từ số đo thực tế**: Trên 1 tiến trình Uvicorn đơn, toàn bộ **2.200 request** ở các mức tải tới **500 kết nối song song** đều đạt **100% thành công (0% 5xx / 0 timeout)**, nhưng sau mốc `c = 100` bắt đầu xếp hàng tại threadpool đồng bộ mặc định (`~40` thread của `gateway_caller`). Để phục vụ tải doanh nghiệp `> 100` user đồng thời với độ trễ phẳng, triển khai nhiều Uvicorn worker (`4–8` worker) hoặc auto-scale nhiều replica stateless phía sau Load Balancer.

---

## 4. Bằng chứng Độ ổn định & Chịu lỗi Thực tế trên Provider Live (`2026-12-06 – 2026-12-07`)

1. **Độ ổn định Dynamic Jev trên 948 lượt gọi live xuyên 3 bộ benchmark công khai (684 ca)**:
   - Trên toàn bộ **5 split** gồm `MMLU-Pro dev` (120) + `public-test` (300), `MATH-500 dev` (100 × 2 chiến lược), `HumanEval+ dev` (44 × 2) và `public-test` (120 × 2), API TypeSafe Jev (`jev-1.14.0`) đạt **948/948 (100%) thành công**, **0 lỗi provider**, **0,0% fallback sang heuristic**, với độ trễ ổn định `p50 = 203 ms`, `p95 = 218–250 ms` trên cả 3 miền bài toán (kiến thức đa ngành, toán học, lập trình Python).
2. **Phát hiện & vá lỗi tương thích tham số `gpt-5-nano` khi test E2E Playground**:
   - Trong đợt test full luồng trên `My APP` (`policy_v27`), khi biến môi trường `F01_GENERATOR_REASONING_EFFORT=none` được bật, Jev chọn `gpt-5-nano` gặp `UnsupportedParamsError` (HTTP 400 từ LiteLLM vì `gpt-5-nano` chỉ nhận `minimal`).
   - Đã thêm `normalize_openai_reasoning_effort()` trong `src/gateway/adapters/litellm_provider.py` kèm unit test hồi quy (`82 passed` trong `test_litellm_provider.py`) và xác minh lại trực tiếp trên Playground `My APP` đạt **200 OK** ở cả `gpt-5-nano` và `gemini-3.5-flash-lite`.
3. **Kiểm chứng E2E trọn luồng Policy + Guardrail + Traces**:
   - Đã xác minh trên Docker stack local các kịch bản fail-closed egress (`503 NO_ROUTE`), chặn Guardrail trước provider (`400 SAFETY_BLOCKED` / `400 GUARDRAIL_BLOCKED`), và định tuyến Dynamic Jev live (`200 OK`) kèm lưu đầy đủ trace + auxiliary call `jev-router` trong PostgreSQL.

---

## 5. Giới hạn hiện tại

- **Trạng thái theo tiến trình (in-memory)**: Circuit Breaker và bộ đếm rate limit dự phòng (khi Redis lỗi) nằm trong bộ nhớ riêng của từng worker tiến trình. Khi scale nhiều worker cần đồng bộ trạng thái Circuit Breaker lên Redis ở phiên bản sau.
- **Health check mức tiến trình**: `GET /health` hiện xác nhận API FastAPI đang phản hồi, chưa probe trực tiếp trạng thái PostgreSQL, Redis, router IRT hay provider ngoài.
