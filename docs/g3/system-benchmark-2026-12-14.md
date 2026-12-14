# Báo cáo Benchmark Hệ thống & DB Hardening trên 2 Server Production (13–14/12/2026)

- **Ngày tổng hợp:** 14/12/2026
- **Hạ tầng thực đo (2 server thật tại Sydney):**
  - **Server 1 — AWS EC2 (`m7i-flex.large`, `ap-southeast-2`):** 2 vCPU · 7,6 GiB RAM · 30 GiB SSD · Nginx (`least_conn`, `keepalive 128`, pacing `80 r/s`) · 4 Gateway stateless (`pool = 10/node`) · PostgreSQL 17 tuned (`shared_buffers=512MB`, `max_connections=100`) · Redis 7.4 (`AOF everysec`) · Disk Spool.
  - **Server 2 — GCP VM (`n4-custom-6-12288`, `australia-southeast1-c`):** 6 vCPU · 12 GiB RAM · 30 GiB NVMe · 5 Router IRT v3 (`microbatch=4`, `batch_wait=5ms`, năng lực thuần `173,24 RPS`) · Grafana 13 / Prometheus 3 / Loki 3 / Alloy (chừa riêng 1 vCPU & 7,4 GiB RAM).
  - **Kết nối liên cloud:** WireGuard VPN (`wg0`, RTT `2,22 ms`, **0 packet drops** xuyên suốt >1 triệu gói tin).
- **Nguyên tắc chi phí & cô lập:** Toàn bộ bài đo tải/sự cố chạy trên stack cô lập với Mock LLM 2 giây (`external_llm_calls = 0`, chi phí LLM thực **$0,00**), đối chiếu SHA-256 100% giữa client ↔ mock ↔ DB tạm, và giữ nguyên dữ liệu production. Đánh giá chất lượng & tiết kiệm chi phí dùng bộ **Eval v3 trên 304 prompt LLM thật**.

---

## 1. Đối chứng A (Đơn sơ) vs B (Scale Max · `burst = 2.000`)

- **Cấu hình A:** 1 Gateway + 1 IRT cũ, nối thẳng PostgreSQL mặc định, không pool DB, không Nginx LB/pacing, timeout 30s.
- **Cấu hình B:** 4 Gateway (`pool 10`) + 5 IRT microbatch + Nginx `least_conn` & pacing `80 r/s` (`burst = 2.000`), PostgreSQL tuned, `0%` response cache.

| Mức CCU | A · HTTP 200 | A · IRT Auto | A · Req/s | A · p95 (s) | B · HTTP 200 | B · IRT Auto | B · Req/s | B · p95 (s) | B · Vượt 30s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **100** | 800/800 (100%) | 13,9% | 17,3 | 7,77 | 800/800 (100%) | 100% | 43,4 | 2,97 | 0 |
| **500** | 800/800 (100%) | 42,0% | 22,5 | 25,12 | 800/800 (100%) | 100% | 64,9 | 8,07 | 0 |
| **1.000** | 394/2.000 (19,7%) | 0% | 6,5 | 28,07 | 1.999/2.000 (99,95%) | 100% | 72,7 | 13,87 | 0 |
| **1.500** | 350/3.000 (11,7%) | 0% | 5,8 | 28,03 | 3.000/3.000 (100%) | 100% | 74,9 | 19,65 | 0 |
| **2.000** | — | — | — | — | **2.000/2.000 (100%)** | **100%** | **72,0** | **26,47** | **0** |
| **5.000** | 258/5.500 (4,7%) | 0% | 4,3 | 29,16 | **2.038/5.000 (40,8%)\*** | **100%** | **69,8** | **27,66** | **0** |

*\*Tại 5.000 CCU, B chủ động từ chối `2.962` lượt vượt ngưỡng bằng HTTP `429` (`0` lỗi `5xx`, `0` timeout, `0` OOM, lượt chậm nhất `29,06s`), đạt thông lượng thành công **gấp 16,3× A** — trong khi A để `5.242` lượt chờ đến timeout với `13.985` lỗi HTTPX PoolTimeout.*

---

## 2. Quét Burst (1.500 → 3.000), Vượt tải & Điểm gãy phần cứng

### 2.1. Burst Tuning Sweep trên `db-hardened-prod` (`rate = 80 r/s`, `100%` IRT Auto, `0` lỗi 5xx/OOM)

| Burst = CCU | HTTP 200 | RPS OK | p50 (s) | p95 (s) | p99 (s) | Vượt SLA 30s | CPU EC2 / GCP (TB) | Đánh giá SLA (<30s) |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1.500** | 1.500/1.500 | 70,13 | 12,56 | 20,38 | 21,15 | 0 | 62,7% / 68,6% | Đạt (dư ~10s) |
| **2.000** | **2.000/2.000** | **71,96** | **15,14** | **26,47** | **27,45** | **0** | **62,3% / 75,4%** | **Đạt (trần tối đa)** |
| **2.500** | 2.500/2.500 | 72,69 | 18,50 | 32,61 | 33,85 | 333 | 64,7% / 78,0% | Điểm gãy SLA đầu tiên |
| **3.000** | 3.000/3.000 | 73,69 | 21,71 | 38,64 | 40,18 | 863 | 65,8% / 76,6% | Vỡ SLA nặng |

### 2.2. Bậc thang vượt tải `burst = 2.000` & Kiểm thử ép bão hòa phần cứng (`100 RPS × 60s`)

| Kịch bản | Gửi | HTTP 200 | HTTP 429 | RPS OK | p95 (s) | Max (s) | Vượt 30s | Ghi chú |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `burst=2.000` @ 2.000 CCU | 2.000 | 2.000 | 0 | 71,96 | 26,47 | 27,69 | **0** | 100% IRT · 0 OOM |
| `burst=2.000` @ 2.500 CCU | 2.500 | 2.009 | 491 | 71,27 | 26,78 | 28,02 | **0** | Tự vệ 429 · 0 5xx |
| `burst=2.000` @ 3.500 CCU | 3.500 | 2.013 | 1.487 | ~70,4 | 27,07 | 28,48 | **0** | Tự vệ 429 · 0 5xx |
| `burst=2.000` @ 5.000 CCU | 5.000 | 2.038 | 2.962 | 69,82 | 27,66 | 29,06 | **0** | Tự vệ 429 · 0 5xx/OOM |
| **Tắt pacing · 100 RPS × 60s** | 6.000 | 6.000 | 0 | 68,71 | 41,43 | — | **759** | **EC2 CPU 99,6% TB / 100% đỉnh** (tồn `2.032` req); GCP mới dùng `64,5%` (dư `35,5%`); PG active tối đa `4/100` |

**Kết luận điểm nghẽn:** Nút cổ chai đầu tiên là **CPU tầng Gateway trên EC2 (2 vCPU)**. Hướng mở rộng ngang (Scale Out) là thêm node EC2 Gateway sau ALB + tách RDS/Redis để nâng trần lên `170+ RPS`, rồi mới thêm node IRT GCP khi vượt `173 RPS`.

---

## 3. Soak Test dài hạn & Redis Response Cache (B2)

- **Soak 60 phút @ 30 RPS:** `108.000/108.000` HTTP 200 (**100%**), E2E p95 `2,059s`, trôi độ trễ `+0,98 ms`, `0` memory leak, WireGuard `0` drops.
- **Soak 15 phút @ 65 RPS:** `58.499/58.500` HTTP 200 (**99,998%**), quy đổi **`~234.000 request/giờ`**, E2E p95 `2,25s`, IRT p95 `164 ms`.
- **Lặp 3 lượt `1.500 CCU`:** `9.000/9.000` HTTP 200 (`100%` IRT Auto).
- **Redis Response Cache (B2 · 30% prompt lặp):** tăng thông lượng `+33,1%` ở 100 CCU (`43,4 → 57,8 RPS`) và giảm `−17%` CPU GCP ở 500 CCU (`72,1% → 55,1%`).

---

## 4. Database Hardening trên 500.000 dòng lịch sử (0 OOM · 0 mất trace)

Đã triển khai đồng bộ lên production (`smartroute-backend:db-hardened-prod`):
1. **Tối ưu truy vấn báo cáo F04:** gom tổng hợp ngay trong PostgreSQL (`postgres_metrics.py`, `percentile_disc`, `statement_timeout = 10s`, `max_parallel_workers_per_gather = 0`) kết hợp Redis cache `15s` (`metrics_cache.py`).
2. **Đường ghi trace 3 tầng bền vững (`trace_pipeline.py`):** Redis Stream (`vinhub:f04:traces`, AOF `everysec`, batch flush `5s / 500` dòng, `XACK` sau `COMMIT`) → Fallback ghi trực tiếp PostgreSQL → Fallback Local Disk Spool (`/app/data/spool/trace_spool.jsonl`, khóa liên tiến trình, `fsync`, replay idempotent).
3. **Policy/Guardrail Cache (`policy_cache.py`):** cache ký HMAC (TTL `5s`, stale tối đa `30s` khi PostgreSQL gián đoạn, Pub/Sub invalidation); các thao tác ghi Admin vẫn chạy giao dịch ACID đồng bộ (fail-closed).

| Kịch bản (500.000 dòng lịch sử) | Chat HTTP 200 (trước → sau) | Chat p95 (trước → sau) | Dashboard F04 (trước → sau) | OOM (trước → sau) | Mất trace (trước → sau) |
|---|---:|---:|---:|---:|---:|
| **DB-1A** · 50 RPS ghi thuần | 100% → **100%** | 2,16s → **2,08s** | — | 0 → **0** | 0 → **0** |
| **DB-1B** · 50 RPS + 16 luồng đọc F04 | 83,4% → **100%** | 41,69s → **2,60s** | 40/177 → **3.844/3.844** | 6 → **0** | 3 → **0** |
| **DB-2** · 40 RPS + 40 luồng đọc F04 | 54,4% → **100%** | 49,44s → **2,45s (20,2×)** | 0/2.258 → **7.530/7.530** | 4 → **0** | 20 → **0** |
| **DB-3** · Tắt Redis 30 giây giữa tải | — → **100% (1.500/1.500)** | — → **2,09s** | Fallback ghi thẳng PG | — → **0** | — → **0** |
| **DB-4** · Tắt PostgreSQL 25 giây giữa tải | 65,7% → **100% (750/750)** | 6,60s → **2,06s** | Xả bù từ Stream/Spool | 0 → **0** | **61 → 0** |

*Kiểm toán toàn vẹn: SHA-256 khớp 100% across `17.650/17.650` request mock / HTTP / `requests` / `attempts`, `0` trùng lặp, `0` pending/spool tồn đọng sau phục hồi.*

---

## 5. Chaos, Guardrail `safety-6`, ROI & Kiểm thử tự động

- **Chaos tầng Gateway & Router (`70/70` PASS):** Provider `429` (`20/20`), Timeout `25s` (`20/20`), tắt thật IRT trên GCP `60s` (`30/30`), tự động phục hồi định tuyến IRT (`10/10`).
- **Guardrail `safety-6` (`101/101` PASS):** PII `30/30` HTTP 200 (`0/30` rò rỉ outbound, đã vá lỗi 502 reservation với mã lô số), Prompt Injection bị chặn **`30/30` (100%, `$0` LLM)**, Benign **`0/40`** chặn nhầm.
- **Chất lượng & ROI (Eval v3 · 304 prompt LLM thật):** giữ **`97,99%`** chất lượng, tiết kiệm **`91,28%`** chi phí; điểm hòa vốn hạ tầng (`$307,39/tháng`) là **`55.789 request/tháng`**.
- **Kiểm thử phần mềm tự động:** **`1.782/1.782` pytest PASS** (0 fail, 0 skip), microbatch unit tests `12/12` PASS, parity IRT `3/3` khớp hoàn toàn.
