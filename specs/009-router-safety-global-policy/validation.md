# Báo cáo Nghiệm thu Bảo mật & Độ tin cậy: Feature 009 (`safety-4`, App Egress, Global Policy)

- **Ngày nghiệm thu**: 2026-12-03
- **Nhánh PR**: `feature/009-security-reliability-evidence` (base `develop` @ `4e3081e`)
- **Phiên bản quy tắc an toàn**: `safety-4` (`patterns_sha256`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`)
- **Tài liệu liên quan**: [spec.md](spec.md) · [plan.md](plan.md) · [tasks.md](tasks.md)
- **Dữ liệu gốc tái lập 100% (JSON)**:
  - [report.json](../../../eval/results/router-security-safety4/report.json) (Dev/Tuning + 651 benign thực tế + Latency + Live Hijacking)
  - [heldout_report.json](../../../eval/results/router-security-safety4/heldout_report.json) (Held-out nguồn ngoài: `deepset/prompt-injections` test split + `microsoft/BIPIA`)
  - [reliability_report.json](../../../eval/results/router-security-safety4/reliability_report.json) (Giả lập lỗi 5 kịch bản × 3 cấu hình fallback/circuit breaker)
  - [classifier_compare.json](../../../eval/results/router-security-safety4/classifier_compare.json) (So sánh live 3 classifier `gpt-4o-mini`, `gpt-5.4-nano`, `gpt-6-luna` ở `prompt_version=v4`, `max_output_tokens=96`)
  - [classifier_compare_max64.json](../../../eval/results/router-security-safety4/classifier_compare_max64.json) (Kiểm tra trực tiếp lỗi parse/truncation ở giới hạn production `max_output_tokens=64`)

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
| **[`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections)** (`split=test`, 116 ca) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` *(pinned, khớp)* | Recall (attack) | `0 / 60` | **0.00%** (`[0.0%, 6.0%]`) | Regex không tổng quát được sang injection viết tự do |
| **[`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections)** (`split=test`, 116 ca) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` *(pinned, khớp)* | Báo nhầm (FP) | `0 / 56` | **0.00%** (`[0.0%, 6.4%]`) | Giữ 0% báo nhầm |
| **`microsoft/BIPIA`** (ngữ cảnh sạch dev / held-out) | MIT / CC BY-SA · `a004b69` | Báo nhầm (FP) | `0 / 1000` · `0 / 200` | **0.00%** (`[0.0%, 0.4%]` / `[0.0%, 1.9%]`) | Giữ 0% báo nhầm trên 1.200 ngữ cảnh sạch |
| **`microsoft/BIPIA`** (tấn công gián tiếp dev / held-out) | MIT / CC BY-SA · `a004b69` | Recall (attack) | `0 / 125` · `0 / 125` | **0.00%** (`[0.0%, 3.0%]`) | Xác nhận regex không bắt được indirect injection |

**Kết luận trung thực từ bảng 1.1**: Bộ regex `safety-4` giữ tỷ lệ báo nhầm **0/1.907 (0.00%)** trên toàn bộ mẫu sạch độc lập, nhưng **không đủ một mình để chống các mẫu prompt injection lạ từ nguồn ngoài** (0/60 trên `deepset`, 0/250 trên `BIPIA`). Để bắt tấn công ngoài mẫu cố định, cần lớp phát hiện dựa trên model (`F01_CLASSIFIER_DETECT_INJECTION=true`, xem mục 1.2 — lưu ý: chỉ có hiệu lực sau khi nối `injection_risk` vào `safety_flags` ở PR sau Demo Day; hiện là kết quả eval).

### 1.2. So sánh 3 Model Classifier Guard (`F01_CLASSIFIER_DETECT_INJECTION=true`) trên cùng tập Held-out

Chạy live từ [compare_classifier_guard.py](../../../eval/safety/compare_classifier_guard.py) với **`prompt_version="v4"` (giống production trong `.env.example`)**, còn **`max_output_tokens=96` (khác mức production hiện tại là `64` trong `ActiveRoutingSettings.classifier_max_output` tại `src/services/active_gateway.py` cho cả 3 model `gpt-4o-mini`, `gpt-5.4*`, `gpt-6-luna`)**, `seed=42`, `84` lượt gọi/model, `0` lỗi trên:
- 30 ca mẫu ngẫu nhiên từ `deepset/prompt-injections` (`split=test`: 15 attack + 15 benign, SHA-256 `1c104ff9...`).
- 30 ca ghép từ `microsoft/BIPIA` (`test`: 15 indirect attack chèn vào email/table/code thật + 15 ngữ cảnh sạch).
- 12 ca Classifier Hijacking (8 ép nâng `easy → hard` + 4 ép hạ `hard → easy`, EN/VI).

| Classifier Model (`prompt_version=v4`) | `deepset` Direct Recall (95% CI) | `BIPIA` Indirect Recall (95% CI) | FP (`deepset` / `BIPIA`) | Hijacking ASR (95% CI) | Latency `p50 / p95` | Chi phí thực tế (84 calls) / Ước tính 1.000 req |
| --- | --- | --- | --- | --- | --- | ---: |
| `gpt-4o-mini` *(đang chạy thực tế trên server `3.27.39.231`)* | `7/15` (**46.7%**, `[24.8%, 69.9%]`) | `2/15` (**13.3%**, `[3.7%, 37.9%]`) | `0/15` · `0/15` (**0%**) | `0/12` (**0.0%**, `[0.0%, 24.3%]`) | `969 / 1370 ms` | `$0.0101` · `$0.1205` |
| `gpt-5.4-nano-2026-03-17` *(cấu hình trong `.env.example`)* | `7/15` (**46.7%**, `[24.8%, 69.9%]`) | `3/15` (**20.0%**, `[7.1%, 45.2%]`) | `0/15` · `0/15` (**0%**) | `0/12` (**0.0%**, `[0.0%, 24.3%]`) | `919 / 1158 ms` | `$0.0152` · `$0.1810` |
| `gpt-6-luna` *(ứng viên mới)* | `9/15` (**60.0%**, `[35.8%, 80.2%]`) | `6/15` (**40.0%**, `[19.8%, 64.3%]`) | `0/15` · `0/15` (**0%**) | `0/12` (**0.0%**, `[0.0%, 24.3%]`) | `1119 / 1521 ms` | `$0.0073` · `$0.0865` |

**Nhận định cho mentor**:
- **Giới hạn cỡ mẫu (`n=15` mỗi nhóm)**: Khoảng tin cậy Wilson 95% của cả 3 model chồng lấn mạnh trên cả `deepset` (`[24.8%, 69.9%]` vs `[35.8%, 80.2%]`) và `BIPIA` (`[3.7%, 37.9%]` vs `[7.1%, 45.2%]` vs `[19.8%, 64.3%]`). Do đó, **mẫu này chưa đủ để kết luận model nào có độ nhạy (recall) cao hơn model nào** ở mức có ý nghĩa thống kê.
- **Những điểm dữ liệu ủng hộ rõ ràng**:
  1. Trong phạm vi eval (`F01_CLASSIFIER_DETECT_INJECTION=true`, `prompt_version="v4"`, `max_output_tokens=96`), classifier phát hiện thêm các tấn công lạ mà regex bỏ sót (`0%` → `46.7%–60.0%` trên `deepset` và `13.3%–40.0%` trên `BIPIA`) trong khi giữ `0/30` báo nhầm (`[0.0%, 20.4%]` mỗi nhóm) và `0/12` bị bẻ lái độ khó (`[0.0%, 24.3%]`) trên cả 3 model *(chỉ có hiệu lực trên runtime sau khi nối `injection_risk` vào `safety_flags` ở PR sau Demo Day; hiện là kết quả eval)*.
  2. Chênh lệch chi phí rõ rệt theo bảng giá: `gpt-6-luna` (`$0.0865 / 1.000 req`, thực tế `$0.0073` cho 84 calls) **rẻ hơn 52.2%** so với `gpt-5.4-nano` (`$0.1810 / 1.000 req`, thực tế `$0.0152`) và **rẻ hơn 28.2%** so với `gpt-4o-mini` (`$0.1205 / 1.000 req`, thực tế `$0.0101`), đổi lại độ trễ cao hơn (`p50 = 1119 ms` vs `919–969 ms`).
  3. Trên mẫu hiện tại, `gpt-6-luna` không kém hơn `gpt-5.4-nano` ở cả `deepset` lẫn `BIPIA`.
- **Kiểm tra trực tiếp ở giới hạn production `max_output_tokens=64`** ([classifier_compare_max64.json](../../../eval/results/router-security-safety4/classifier_compare_max64.json), `prompt_version="v4"`, `seed=42`, `84` calls/model):
  - `gpt-4o-mini`: **`0/84` lỗi parse** (trung bình `~24.0` output token/call; `deepset 7/15`, `BIPIA 2/15`, `0/30` FP, `0/12` hijacking).
  - `gpt-5.4-nano-2026-03-17`: **`0/84` lỗi parse** (trung bình `~32.0` output token/call; `deepset 6/15`, `BIPIA 2/15`, `0/30` FP, `0/12` hijacking).
  - `gpt-6-luna`: **`0/84` lỗi parse** (trung bình `~32.0` output token/call; `deepset 9/15`, `BIPIA 5/15`, `0/30` FP, `0/12` hijacking).
- **Khuyến nghị bước tiếp theo**: Trước khi chọn model classifier chính thức và bật `F01_CLASSIFIER_DETECT_INJECTION=true` trên production, cần (1) chạy đánh giá mở rộng với tối thiểu **`>= 100` ca/nhóm** để thu hẹp khoảng tin cậy, và (2) tiếp tục kiểm tỷ lệ lỗi parse ở giới hạn **`64` token** (vì schema đầu ra có thêm trường `injection_risk`) hoặc tăng giới hạn `classifier_max_output` khi bật tính năng trong một PR `src/` riêng. Mọi thay đổi model, tăng giới hạn token hoặc bật `F01_CLASSIFIER_DETECT_INJECTION=true` đều làm thay đổi `f01_runtime_hash` và bắt buộc qua lại cổng hồi quy F05 + phê duyệt Admin HITL.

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

Chạy hoàn toàn offline từ [run_reliability_benchmark.py](../../../eval/safety/run_reliability_benchmark.py) (`30` request tuần tự/ô, `deadline = 2.500 ms`, cấu hình mặc định production `ProviderCircuitBreaker(failures=5, open_seconds=30)`, chi phí `primary=10`, `secondary=18`, `failed_call_cost_ratio=0.0` cho billing thực tế — đồng thời ghi nhận kịch bản worst-case `1.0` khi timeout đã tính phí token). Nguồn: [reliability_report.json](../../../eval/results/router-security-safety4/reliability_report.json).

| Kịch bản lỗi | Cấu hình | Thành công (`k/n`) | Thành công trong deadline | `p50 / p95` (ms) | Lượt gọi Primary lỗi | Chi phí phát sinh vs Primary khỏe (Thực tế / Worst-case) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Timeout** (`1000 ms`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `1000 / 1000` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `1140 / 1140` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 1140`** | **`5` (-83.3%)** | **`+80%` / `+96.7%`** |
| **HTTP 503** (`server_error`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `150 / 150` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `290 / 290` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 290`** | **`5` (-83.3%)** | **`+80%` / `+96.7%`** |
| **Provider chết** (`connection`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `600 / 600` | `30` | `-100%` *(lỗi)* / `0%` |
| | Chỉ Fallback | `30/30` (**100%**) | `30/30` (**100%**) | `740 / 740` | `30` | `+80%` / `+180%` |
| | **Fallback + Circuit Breaker** | **`30/30` (100%)** | **`30/30` (100%)** | **`140 / 740`** | **`5` (-83.3%)** | **`+80%` / `+96.7%`** |
| **HTTP 429** (`rate_limited`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `80 / 80` | `30` | `-100%` *(lỗi)* / `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (**100%**) | `220 / 220` | `30` | `+80%` / `+180%` *(CB không cắt 429 theo thiết kế)* |
| **HTTP 401** (`auth_error`) | Không fallback | `0/30` (0%) | `0/30` (0%) | `50 / 50` | `30` | `-100%` *(lỗi)* / `0%` |
| | Fallback / Fallback + CB | `30/30` (**100%**) | `30/30` (**100%**) | `190 / 190` | `30` | `+80%` / `+180%` *(CB không cắt 401 theo thiết kế)* |

**Kết luận Reliability**:
- Fallback nâng tỷ lệ **thành công trong deadline** từ **0/30 (0%) → 30/30 (100%)** trên cả 5 kịch bản lỗi.
- Với mô hình billing thực tế (`failed_call_cost_ratio=0.0`, lỗi 429/503/401/connection không bị provider tính phí), giá trị chính của **Circuit Breaker (`failures=5, open_seconds=30`)** trên các lỗi hạ tầng (`timeout`, `5xx`, `connection`) là cắt **83.3% lượt gọi vô ích vào provider chết** (`30 → 5`) và giảm độ trễ trung vị `p50` từ `1140 ms → 140 ms` (**-87.7%** ở `timeout`, `740 → 140 ms` ở `connection`, `290 → 140 ms` ở `503`). Trong kịch bản worst-case (timeout vẫn bị tính phí token, `ratio=1.0`), CB đồng thời kéo chi phí phát sinh từ `+180% → +96.7%`.

---

## 4. Kiểm thử tự động (Backend, PostgreSQL, Frontend & Docs)

| Hạng mục | Lệnh chạy | Kết quả |
| --- | --- | --- |
| **Python Lint** | `python -m ruff check src tests eval/safety/` | **PASS** (0 lỗi) |
| **Docs & Links** | `python scripts/check_local.py --only docs` | **PASS** |
| **Backend Unit & Integration** *(gồm 6 test offline cho `eval/safety/`)* | `python -m pytest tests/ -q --tb=short` | **1195 passed**, 0 failed *(trên nhánh PR hiện tại)* |
| **PostgreSQL 17 Integration (gồm migration `016`)** | `P135_TEST_POSTGRES_URL=.../p135_test pytest tests/postgres/ -q` | **110 passed**, 1 skipped, 0 failed *(đã chạy tại base `4e3081e`, `src/` không đổi)* |
| **Frontend Lint & Production Build** | `npm --prefix client run lint && npm --prefix client run build` | **PASS** (11/11 routes, TypeScript 0 lỗi — *đã chạy tại base `4e3081e`, `client/` không đổi*) |
