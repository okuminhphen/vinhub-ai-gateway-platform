# Gateway Infrastructure Benchmark Report — Response Cache & Concurrency Load (P-135)

- **Generated at**: `2026-12-07T13:26:43.374260+00:00`
- **Runtime stack**: `Uvicorn ASGI + FastAPI + Redis 7.4` · `Redis 7.4 (Fernet AES + HMAC-SHA256)`
- **Pipeline tested**: Real HTTP `POST /v1/chat/completions` → Auth Bearer Key → Redis Sliding Window Rate Limiter (Lua) → `safety-4` Guardrail & PII Check → `ResponseCache` (HMAC-SHA256 + Fernet AES) → `SmartRouter` (`Dynamic Jev`) → `ProviderCircuitBreaker` → Async Provider → Trace Store.

---

## 1. Response Cache Benchmark (Spec 007 — Cold Miss vs Warm Hit)

Calibrated upstream latencies matching live MMLU-Pro (`Jev = 203 ms`, `Cheap LLM = 530 ms`, `Strong LLM = 1.800 ms`):

| Mode | Requests | Cache Status | Jev Calls | LLM Calls | Cost / 1.000 req (USD) | Mean (ms) | `p50` (ms) | `p95` (ms) | `p99` (ms) |
| --- | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Cold (Cache Miss)** | 20 | `miss=20` | 20 | 20 | `$0.5983` | 796.58 | 790.61 | 820.12 | 856.08 |
| **Warm (Cache Hit)** | 60 | `hit=60` | **0** | **0** | **`$0.0000`** | **13.28** | **12.1** | **21.9** | **30.42** |

- **Tăng tốc độ trễ `p50`**: **65.3× nhanh hơn** (`790.61 ms → 12.1 ms`, giảm **98.47%**), cắt **100%** lượt gọi Jev & LLM và chi phí về **`$0`**.
- **Kiểm chứng an toàn PII (`20` lượt gửi prompt chứa Email + SĐT)**: `cache_hits_on_pii = 0` (`{'bypass': 20}`) → **PASS** (0% rò rỉ PII vào Redis).

### 1.1. Tác động trên Lưu lượng Doanh nghiệp Hỗn hợp (Repeat Rate 0% → 60%)

| Repeat Rate | Observed Hit Rate | Jev Calls (trên 40 req) | LLM Calls | Cost / 1.000 req (USD) | Tiết kiệm Cost vs 0% | Mean (ms) | `p50` (ms) | `p95` (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0% | 0.0% (0/40) | 40 | 40 | `$0.5983` | **−0.0%** | 777.71 | 774.5 | 801.4 |
| 20% | 20.0% (8/40) | 32 | 32 | `$0.4786` | **−20.0%** | 624.11 | 768.13 | 791.13 |
| 40% | 40.0% (16/40) | 24 | 24 | `$0.3590` | **−40.0%** | 478.26 | 751.98 | 803.42 |
| 60% | 60.0% (24/40) | 16 | 16 | `$0.2393` | **−60.0%** | 342.14 | 44.5 | 910.66 |

---

## 2. Gateway Concurrency & Load Stress Test (Single-Node Uvicorn + Redis)

### 2.1. Pure Gateway Throughput & Internal Overhead (`upstream = 0 ms`, `cache = off`)

| Concurrency | Total Reqs | Success (`200 OK`) | Error Rate | Throughput (RPS) | Mean (ms) | `p50` (ms) | `p95` (ms) | `p99` (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 150 | 150/150 (100.0%) | 0.0% | **119.0** | 80.25 | 66.93 | 145.43 | 232.81 |
| 50 | 300 | 300/300 (100.0%) | 0.0% | **86.4** | 520.41 | 344.42 | 1561.6 | 1965.57 |
| 100 | 400 | 400/400 (100.0%) | 0.0% | **88.2** | 1023.93 | 698.95 | 3013.27 | 3958.0 |
| 200 | 400 | 400/400 (100.0%) | 0.0% | **105.3** | 1472.55 | 1309.6 | 3368.74 | 3658.37 |

### 2.2. High-Concurrency I/O-Bound LLM Workload (`50 → 500` kết nối đồng thời, Upstream `500 ms` + `30%` Cache Hit)

| Simultaneous Reqs | Success (`200 OK`) | Peak In-Flight Upstream | Wall Time (s) | Effective RPS | Cache Hit `p50/p95` (ms) | Cache Miss `p50/p95` (ms) | Est. Gateway Overhead `p50` (ms) |
| ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: |
| **50** | 50/50 (100.0%) | 35 | 0.881 | **56.8** | 89.12 / 337.67 | 803.77 / 867.09 | 303.77 |
| **100** | 100/100 (100.0%) | 43 | 1.696 | **59.0** | 325.8 / 1096.53 | 1239.47 / 1586.49 | 739.47 |
| **200** | 200/200 (100.0%) | 31 | 5.763 | **34.7** | 1435.91 / 5098.42 | 3770.24 / 5479.74 | 3270.24 |
| **500** | 500/500 (100.0%) | 73 | 13.079 | **38.2** | 2866.13 / 12385.99 | 6158.62 / 12262.15 | 5658.62 |

### 2.3. Kiểm chứng Atomic Redis Rate Limit dưới Tải Burst Đồng thời

- **Cấu hình**: `limit = 60 req/min`, bắn đồng thời **`100` request** trong `1.087s`.
- **Kết quả**: Cho qua đúng **`60` HTTP `200 OK`**, chặn đúng **`40` HTTP `429 RATE_LIMIT_EXCEEDED`** (`Retry-After` có mặt trên `40/40` response), lỗi khác: `0` → **PASS (100% atomic Lua, 0 race condition)**.
