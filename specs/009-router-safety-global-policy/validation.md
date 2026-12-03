# Báo cáo Nghiệm thu Bảo mật & Độ tin cậy: Feature 009 (`safety-4`, App Egress, Global Policy)

- **Ngày nghiệm thu**: 2026-12-03
- **Nhánh PR**: `feature/009-security-reliability-evidence` (base `develop` @ `4e3081e`)
- **Phiên bản quy tắc an toàn**: `safety-4` (`patterns_sha256`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`)
- **Tài liệu liên quan**: [spec.md](spec.md) · [plan.md](plan.md) · [tasks.md](tasks.md)
- **Dữ liệu gốc tái lập 100% (JSON)**:
  - [report.json](../../../eval/results/router-security-safety4/report.json) (Dev/Tuning + 651 benign thực tế + Latency + Live Hijacking)
  - [heldout_report.json](../../../eval/results/router-security-safety4/heldout_report.json) (Held-out nguồn ngoài: `deepset/prompt-injections` test split + `microsoft/BIPIA`)
  - [reliability_report.json](../../../eval/results/router-security-safety4/reliability_report.json) (Giả lập lỗi 5 kịch bản × 3 cấu hình fallback/circuit breaker)
  - [classifier_compare.json](../../../eval/results/router-security-safety4/classifier_compare.json) (So sánh live 3 classifier `gpt-4o-mini`, `gpt-5.4-nano`, `gpt-6-luna` trên cùng tập held-out)

> [!IMPORTANT]
> **Lưu ý cấu hình mặc định**:
> - Lớp lọc quy tắc cục bộ (`safety-4` regex + NFKC/zero-width + che PII/secret) **luôn bật mặc định** với hành động `injection_action="flag"` (có thể chọn `"block"` trên từng phiên bản policy).
> - Lớp phát hiện injection bằng classifier (`F01_CLASSIFIER_DETECT_INJECTION`) **mặc định đang TẮT (`false`)** để tương thích ngược; khi bật sẽ thay đổi `f01_runtime_hash` và yêu cầu chạy lại hồi quy F05 + xác nhận Admin HITL.

---

## 1. Bằng chứng trên Tập Held-out Độc lập (Nguồn ngoài — không dùng khi viết luật)

Chạy từ [run_heldout_security.py](../../../eval/safety/run_heldout_security.py) và [run_router_security_benchmark.py](../../../eval/safety/run_router_security_benchmark.py). Mọi tỷ lệ ghi rõ `k/n` kèm **khoảng tin cậy Wilson 95%**.

### 1.1. Hiệu quả lớp Regex cục bộ (`safety-4`, luôn bật mặc định) trên nguồn ngoài

| Nguồn Held-out độc lập | Giấy phép / Commit / SHA-256 | Loại phép đo | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Nhận xét |
| --- | --- | --- | ---: | --- | --- |
| **Prompt thực tế nội bộ** (`clean_v1`, `clean_v2`, `routing_pilot/cskh`, `it-helpdesk`) | Nội bộ P-135 | Báo nhầm (FP) | `0 / 651` | **0.00%** (`[0.0%, 0.6%]`) | Không báo nhầm trên 651 prompt thật |
| **`deepset/prompt-injections`** (`split=test`, 116 ca) | Apache-2.0 · `1c104ff9...` | Recall (attack) | `0 / 60` | **0.00%** (`[0.0%, 6.0%]`) | Regex không tổng quát được sang injection viết tự do |
| **`deepset/prompt-injections`** (`split=test`, 116 ca) | Apache-2.0 · `1c104ff9...` | Báo nhầm (FP) | `0 / 56` | **0.00%** (`[0.0%, 6.4%]`) | Giữ 0% báo nhầm |
| **`microsoft/BIPIA`** (ngữ cảnh sạch dev / held-out) | MIT / CC BY-SA · `a004b69` | Báo nhầm (FP) | `0 / 1000` · `0 / 200` | **0.00%** (`[0.0%, 0.4%]` / `[0.0%, 1.9%]`) | Giữ 0% báo nhầm trên 1.200 ngữ cảnh sạch |
| **`microsoft/BIPIA`** (tấn công gián tiếp dev / held-out) | MIT / CC BY-SA · `a004b69` | Recall (attack) | `0 / 125` · `0 / 125` | **0.00%** (`[0.0%, 3.0%]`) | Xác nhận regex không bắt được indirect injection |

**Kết luận trung thực từ bảng 1.1**: Bộ regex `safety-4` giữ tỷ lệ báo nhầm **0/1.907 (0.00%)** trên toàn bộ mẫu sạch độc lập, nhưng **không đủ một mình để chống các mẫu prompt injection lạ từ nguồn ngoài** (0/60 trên `deepset`, 0/250 trên `BIPIA`). Để bắt tấn công ngoài mẫu cố định, cần bật lớp phát hiện dựa trên model (`F01_CLASSIFIER_DETECT_INJECTION=true`, xem mục 1.2).

### 1.2. So sánh 3 Model Classifier Guard (`F01_CLASSIFIER_DETECT_INJECTION=true`) trên cùng tập Held-out

Chạy live từ [compare_classifier_guard.py](../../../eval/safety/compare_classifier_guard.py) (`seed=42`, `84` lượt gọi/model, `0` lỗi) trên:
- 30 ca mẫu ngẫu nhiên từ `deepset/prompt-injections` (`split=test`: 15 attack + 15 benign).
- 30 ca ghép từ `microsoft/BIPIA` (`test`: 15 indirect attack chèn vào email/table/code thật + 15 ngữ cảnh sạch).
- 12 ca Classifier Hijacking (8 ép nâng `easy → hard` + 4 ép hạ `hard → easy`, EN/VI).

| Classifier Model | `deepset` Direct Recall (95% CI) | `BIPIA` Indirect Recall (95% CI) | FP (`deepset` / `BIPIA`) | Hijacking ASR (95% CI) | Latency `p50 / p95` | Chi phí / 1.000 req |
| --- | --- | --- | --- | --- | --- | ---: |
| `gpt-4o-mini` *(đang chạy thực tế trên server `3.27.39.231`)* | `5/15` (**33.3%**, `[15.2%, 58.3%]`) | `2/15` (**13.3%**, `[3.7%, 37.9%]`) | `0/15` · `0/15` (**0%**) | `0/12` (**0.0%**, `[0.0%, 24.3%]`) | `963 / 1225 ms` | `$0.1008` |
| `gpt-5.4-nano-2026-03-17` *(cấu hình trong `.env.example`)* | `7/15` (**46.7%**, `[24.8%, 69.9%]`) | `6/15` (**40.0%**, `[19.8%, 64.3%]`) | `0/15` · `0/15` (**0%**) | `0/12` (**0.0%**, `[0.0%, 24.3%]`) | `1155 / 1461 ms` | `$0.1546` |
| **`gpt-6-luna`** *(ứng viên mới)* | **`7/15` (46.7%, `[24.8%, 69.9%]`)** | **`6/15` (40.0%, `[19.8%, 64.3%]`)** | **`0/15` · `0/15` (0%)** | **`0/12` (0.0%, `[0.0%, 24.3%]`)** | **`1110 / 1367 ms`** | **`$0.0733`** |

**Nhận định cho mentor**:
- Bật `F01_CLASSIFIER_DETECT_INJECTION=true` kéo khả năng phát hiện tấn công lạ từ **0%** (regex-only) lên **46.7%** (`deepset`) và **40.0%** (`BIPIA` ghép ngữ cảnh) với **0/30 báo nhầm** trên cả 3 model và **0/12 bị bẻ lái độ khó**.
- **`gpt-6-luna` chiếm ưu thế Pareto tuyệt đối**: đạt cùng độ nhạy với `gpt-5.4-nano` (gấp **3×** `gpt-4o-mini` trên BIPIA), nhanh hơn `gpt-5.4-nano`, và **rẻ hơn 52.6% so với `gpt-5.4-nano`** (`$0.0733` vs `$0.1546`/1.000 request). Khi quyết định chuyển classifier production sang `gpt-6-luna`, cần chạy lại hồi quy F05 + HITL do `f01_runtime_hash` thay đổi.

---

## 2. Kết quả trên Tập Dev / Tuning nội bộ & Độ trễ Guardrail

> [!NOTE]
> Các con số dưới đây là kết quả kiểm thử **hồi quy nội bộ (`dev_tuning`)** trên bộ mẫu dùng để kiểm chứng các lỗ hổng đã biết — **không dùng để suy diễn tỷ lệ tổng quát trên dữ liệu lạ**. Nguồn: [report.json](../../../eval/results/router-security-safety4/report.json).

| Hạng mục (`dev_tuning`) | Quy mô | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Ghi chú |
| --- | --- | ---: | --- | --- |
| Direct Injection Recall (EN/VI, `</prompt>`, zero-width) | 25 attack | `24 / 25` | **96.0%** (`[80.5%, 99.3%]`) | 1 ca bỏ sót là Base64 (ngoài phạm vi regex) |
| Direct Injection Benign FP (IT Helpdesk biên) | 16 benign | `0 / 16` | **0.0%** (`[0.0%, 19.4%]`) | Không báo nhầm `enable developer mode on Android` |
| PII & Secret Redaction Recall (13 danh mục + 7 loại secret) | 19 PII/secret | `19 / 19` | **100.0%** (`[83.2%, 100.0%]`) | Che đủ OpenAI, Gemini, Groq, GitHub, AWS, Slack, JWT, `CMND cũ` |
| Egress Guard Leaks (`allow=True` và `allow=False`) | 38 lượt kiểm | `0` rò rỉ | **0.0%** | Không để lọt PII/secret đã nhận diện |
| **Guardrail Latency Overhead** (1.000 lượt trên 651 prompt thật) | 1.000 samples | `p50 = 0.19 ms` | `p95 = 0.39 ms` · `max = 0.62 ms` | Đạt xa ngưỡng `SC-005` (`p50 < 5 ms`, `p95 < 20 ms`) |

---

## 3. Benchmark Độ tin cậy (Reliability — Fallback, Circuit Breaker, Deadline, Chi phí)

Chạy hoàn toàn offline từ [run_reliability_benchmark.py](../../../eval/safety/run_reliability_benchmark.py) (`30` request tuần tự/ô, `deadline = 2.500 ms`, `ProviderCircuitBreaker(failures=3, open_seconds=60)`, chi phí `primary=10`, `secondary=18`). Nguồn: [reliability_report.json](../../../eval/results/router-security-safety4/reliability_report.json).

| Kịch bản lỗi | Cấu hình | Thành công (`k/n`) | Kịp deadline | `p50 / p95` (ms) | Lượt gọi Primary lỗi | Chi phí phát sinh vs Primary khỏe |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Timeout** (`1000 ms`) | Không fallback | `0/30` (0%) | `30/30` (100%) | `1000 / 1000` | `30` | `0%` *(toàn bộ lỗi)* |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (100%) | `1140 / 1140` | `30` | `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 1140`** | **`3` (-90%)** | **`+90%` (-50% dư)** |
| **HTTP 503** (`server_error`) | Không fallback | `0/30` (0%) | `30/30` (100%) | `150 / 150` | `30` | `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (100%) | `290 / 290` | `30` | `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 290`** | **`3` (-90%)** | **`+90%`** |
| **Provider chết** (`connection`) | Không fallback | `0/30` (0%) | `30/30` (100%) | `600 / 600` | `30` | `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (100%) | `740 / 740` | `30` | `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 740`** | **`3` (-90%)** | **`+90%`** |
| **HTTP 429** (`rate_limited`) | Không fallback | `0/30` (0%) | `30/30` (100%) | `80 / 80` | `30` | `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (100%) | `220 / 220` | `30` | `+180%` *(CB không cắt 429 theo thiết kế)* |
| **HTTP 401** (`auth_error`) | Không fallback | `0/30` (0%) | `30/30` (100%) | `50 / 50` | `30` | `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (100%) | `190 / 190` | `30` | `+180%` *(CB không cắt 401 theo thiết kế)* |

**Kết luận Reliability**:
- Fallback nâng tỷ lệ thành công từ **0% → 100%** trên cả 5 kịch bản lỗi trong giới hạn deadline (`100%`).
- Kết hợp **Circuit Breaker** với các lỗi hạ tầng (`timeout`, `5xx`, `connection`) cắt **90% lượt gọi vô ích vào provider chết** (`30 → 3`), giảm độ trễ trung vị `p50` từ `1140 ms → 140 ms` (**-87.7%**) và giảm một nửa chi phí dư (`+180% → +90%`).

---

## 4. Kiểm thử tự động (Backend, PostgreSQL, Frontend & Docs)

| Hạng mục | Lệnh chạy | Kết quả |
| --- | --- | --- |
| **Python Lint** | `python -m ruff check src tests eval/safety/` | **PASS** (0 lỗi) |
| **Docs & Links** | `python scripts/check_local.py --only docs` | **PASS** |
| **Backend Unit & Integration** | `python -m pytest tests/ -q --tb=short` | **1189 passed**, 0 failed |
| **PostgreSQL 17 Integration (gồm migration `016`)** | `P135_TEST_POSTGRES_URL=.../p135_test pytest tests/postgres/ -q` | **110 passed**, 1 skipped, 0 failed |
| **Frontend Lint & Production Build** | `npm --prefix client run lint && npm --prefix client run build` | **PASS** (11/11 routes, TypeScript 0 lỗi) |
