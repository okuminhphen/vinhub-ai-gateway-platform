# Hồ sơ nghiệm thu F04

## Nghiệm thu bản tích hợp G1

Ngày 2026-11-23, gộp PR #18 (`230c34f`), F04 live (`e676492`) và dashboard G1 (`480d927`) từ `develop` tại `8dcb8b5`. Chỗ xung đột ở Models giữ cả danh sách model do provider trả, thông báo xác minh và trạng thái sẵn sàng dùng trong policy.

| Ca | Kết quả |
| --- | --- |
| Catalog và quyền gọi provider | Kết nối OpenAI và Gemini thành công. `gpt-5-nano`, `gpt-5-mini`, `gemini-3.5-flash-lite` và `gemini-3.1-flash-lite` đều trả văn bản trong probe. |
| Playground với policy active trên PostgreSQL thử | `req_14cd21bc146c408fbec4ab9a4fc713fc`, classifier trả easy, `gpt-5-nano` gọi thật và thành công. |
| Gateway API với app key | `req_afcb16780629448f9564f1ee4de69853`, classifier trả medium, `gpt-5-mini` gọi thật và thành công. |
| Timeout → fallback → trace | `req_87329793b1604fb0837365ffa8050b69`, mô phỏng timeout OpenAI ở lượt đầu. `gemini-3.5-flash-lite` gọi thật và thành công ở lượt hai. |
| Cảnh báo PostgreSQL | Dữ liệu tổng hợp trong một cửa sổ UTC đã đóng sinh cảnh báo chi phí và p95. Chạy lần hai giữ nguyên hai cảnh báo. |
| Dashboard tích hợp | Edge qua Next.js production build và FastAPI fixture xác nhận chọn/lưu model, trạng thái model, tìm trace timeout và mở Policies, Playground. |
| Kiểm tra tĩnh và client | Ruff, frontend lint/build và 6 ca hợp đồng Evaluation đều đạt. Preview đã được duyệt. `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 thử nghiệm đạt 597 ca, 17 cảnh báo thư viện, trong 482,02 giây. |

Smoke Gateway dùng fixture gate cho policy test trong schema cô lập. Kích hoạt production vẫn đòi hỏi evidence held-out đúng cấu hình và xác nhận Admin. Benchmark live qua CLI đã có trên nhánh F04. Luồng F05 production còn T034 và T038–T044 theo các quyết định nghiệp vụ chưa được xác nhận. Với demo local, có thể chạy `python scripts/run_f04_jobs.py evaluate-alerts` để đánh giá cửa sổ đã đóng. Lịch chạy định kỳ và Langfuse staging được kiểm tra riêng.

## T034 · Điều tra từ Overview đến Request Traces

Ngày 2026-11-23, kiểm tra trên worktree từ `develop` tại `8dcb8b5`. Các bộ lọc fallback, lỗi request và lỗi/trạng thái attempt áp dụng trước khi phân trang. Test PostgreSQL với upstream giả lập xác nhận OpenAI timeout, Gemini thành công và truy vấn chỉ trả đúng trace. Bộ lọc model và lỗi attempt phải khớp cùng lượt gọi. Engineer vẫn nhận 404 khi mở trace ngoài app được cấp.

Preview Edge đã duyệt. Kiểm tra trên desktop và mobile giữ app/model/từ ngày/đến trước ngày khi chuyển từ Overview sang Request Traces. `npm run lint` và `npm run build` đạt. Bộ test tập trung F03/F04 và Playground trên PostgreSQL 17 đạt **31 ca**. Ruff đạt.

Toàn bộ suite với `APP_ENV=development`, `LIVE_DEMO_ENABLED=false` và PostgreSQL 17 thử nghiệm. `python -m pytest tests/ -v --tb=short` đạt **569 ca**, 17 cảnh báo thư viện, 401,02 giây. Sau khi sắp xếp lại bộ lọc để tránh xung đột với nhánh F04 live, chạy lại 13 test API, truy vấn và ca fallback PostgreSQL đều đạt. `python -m ruff check src tests` đạt.

T031–T032, biểu đồ chi phí/p95 và gom theo provider là các mốc riêng. Nhánh `feat/f04-live-observability` có bản làm việc về cảnh báo, retention và nguồn quality F05 cần review tích hợp.

## T025 — PostgreSQL và luồng Gateway

Ngày 19/11/2026 trên `codex/mvp-integration`. Startup FastAPI dùng `DATABASE_URL` PostgreSQL để áp dụng migration nền F02, các bảng tham chiếu F03 và kho trace F04. Kiểm thử dùng PostgreSQL 16 riêng. ID opaque nối trực tiếp qua FK, `latency_ms` nullable và `recorded_at` riêng với lúc bắt đầu lượt gọi. [Quyết định schema](../../docs/Database_Design.md)

| Phạm vi | Kết quả |
| --- | --- |
| **F02** | Chạy Uvicorn ở cấu hình production ba lần trên cùng schema thử. App và quyền Admin/Engineer giữ nguyên. Key hợp lệ sau restart vẫn resolve đúng app và qua được xác thực Gateway. App tắt trả 403. Sau thu hồi và restart tiếp theo, key trả 401 và mốc thu hồi giữ nguyên. DB lưu hash và prefix. |
| **T025** | Cùng ID và payload ghi đồng thời chỉ tạo một request. Payload xung đột bị từ chối. Attempt sai FK làm rollback cả request và attempt đã ghi. Đọc lại đúng ID, latency `null` và `0`. Cursor PostgreSQL đi qua timestamp trùng nhau theo thứ tự ID và scope app. FK giá chặn bản giá khác model. |
| **T028 trên PostgreSQL** | Gateway HTTP và Playground dùng cùng router với provider tổng hợp. Thành công và timeout → fallback trả cùng ID mà F04 đọc được ngay. Provider error trả 502 có trace. Hủy task ở biên Gateway ghi trace `cancelled`. Lỗi commit trace trả 503 cùng ID và giữ kho nhất quán. Engineer app khác nhận 404, Admin đọc được trace. |
| **Điều kiện đổi policy** | Bộ hồi quy F03/F05 tiếp tục chặn bằng chứng thiếu, sai hoặc chưa có Admin xác nhận. Luồng PASS hợp lệ và Admin confirm qua nguồn fixture tiếp tục đạt. Adapter PostgreSQL đợt này bổ sung bảng tham chiếu F03, chưa ghi trạng thái active hay thay nguồn evidence production. |

Chạy `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` đạt **455 ca**. Ruff cho `src/`, `tests/` và `eval/run_routing_eval.py` đạt. [Bộ test PostgreSQL F04](../../tests/test_services/test_observability_postgres.py) · [Chạy lại nghiệm thu F02](../003-f02-application-integration/quickstart.md#chạy-với-postgresql)

**Còn mở.** T027 phải cấp và ghim phiên bản giá theo thời điểm dispatch. Chi phí hiện trả `null` trên đường startup PostgreSQL. F01 T022 nối một provider local để kiểm tra trace. F01 T023 nối policy active, kiểm định classifier và egress, rồi nghiệm thu nhiều model. Giữ T028 mở đến khi đủ giá và luồng live G1. T031/T032 phụ trách worker cảnh báo và retention.

## Gateway HTTP dùng chung trace với Playground

- Test gọi `POST /v1/chat/completions` bằng Gateway key của app mới tạo và gọi Playground bằng token F02. Cả hai đi qua router F01. Khi provider tổng hợp báo timeout, F04 ghi hai attempt theo thứ tự timeout → success, có thời điểm dispatch UTC và token usage khi provider trả.
- `x-request-id`, metadata completion và trace F04 khớp. Dashboard token đọc trace theo quyền app. Gateway key không đọc được API quản trị và key thu hồi không dispatch.
- Payload provider tổng hợp xác nhận mọi message được kiểm tra egress và email tổng hợp được che cả ở lượt chính lẫn fallback. Kho trace chỉ lưu metadata.
- Test review PR #8 xác nhận key Gateway do F02 cấp được che trước cả lượt chính và fallback, đồng thời được che khi model trả về. Adapter trả kết quả sai kiểu hoặc tự hủy trả `502 PROVIDER_ERROR` với request ID đọc được trong F04; trace ghi một attempt lỗi.
- HTTP loopback và Chromium xác nhận Engineer A tìm đúng trace fallback theo request ID, Engineer B nhận 404 và Admin xem được trace của hai app. Ca success của B và ca timeout/fallback của A dùng cùng router F01 với Gateway.
- T028 đã kiểm thử lưu bền vững ở mục T025. Phần giá versioned từ catalog F03 và kiểm định egress với provider live còn mở. [Ca kiểm thử](../../tests/test_api/test_gateway.py) · [Cách chạy demo](../006-f05-evaluation-optimization/quickstart.md#2-khởi-động-preview)

**Mốc kiểm tra** — Nhánh `codex/005-f04-observability-monitoring`, commit `32a5a93`, ngày 17/11/2026. Hồ sơ ghi kết quả với trace mẫu và các ca cần chạy trên tích hợp G1. T033 chờ đủ phụ thuộc trong [danh sách task](tasks.md).

## Nghiệm thu tích hợp F02 và Playground fixture

Kiểm tra trên nhánh `codex/f04-f05-g1-integration` từ `origin/develop` `8dd0012`. API F04 dựng caller từ `get_current_user` và quyền `read` app của F02 theo từng request. Overview và Request Traces nằm trong AppShell F02. Bộ lọc app lấy từ API F02.

| Phần | Bằng chứng |
| --- | --- |
| **T026, tích hợp API/UI** | `test_observability_gateway.py` dùng token đăng nhập F02 của hai Engineer và Admin trên app chính. Thiếu token hoặc chỉ có token fixture cũ trả 401, Engineer gọi quản lý ngưỡng trả 403. History và metrics của mỗi Engineer chỉ có app mình. Ép app qua query và đọc trace app khác trả 404 như trace không tồn tại. Admin thấy hai app và gọi được quản lý ngưỡng. Khi gỡ quyền đọc app, cùng token Engineer vẫn đăng nhập được nhưng đọc trace nhận 404 và lịch sử rỗng. Admin vẫn đọc được trace. |
| **T026, Chromium** | Engineer A đăng nhập, gửi request ở Playground và chọn **View Trace**. Khi chưa đăng nhập, link trace giữ đúng request ID qua trang login. Engineer B mở chính URL của A nhận **Không tìm thấy trace**. Admin mở Overview thấy cả hai request, Engineer A chỉ thấy dữ liệu IT Helpdesk. Kiểm 1440 và 390 px. Người giao việc đã duyệt AppShell tích hợp ngày 18/11/2026 theo [quy trình UI](../../client/AGENTS.md). |
| **T028, fixture** | HTTP Playground gọi `RoutingPort` fixture và ghi qua `ingest_trace` trước response. `gateway_metadata.request_id`, header `x-request-id` và trace ID khớp. Một trace success có một attempt. Ca fallback có timeout `model_strong` rồi success `model_balanced`. Trace dùng app ID thực của F02 và `policy_fixture_v1`, không chứa prompt hoặc response. |

`.venv/Scripts/python.exe -m pytest tests/ -v --tb=short` đạt **434 ca**. Ruff, frontend lint và production build với cờ demo đạt. Demo loopback gắn nhãn **Dữ liệu demo tổng hợp**, có **0 lượt gọi provider**. [Cách chạy](../006-f05-evaluation-optimization/quickstart.md#2-khởi-động-preview)

**Hợp đồng F01 cho T028 tại mốc PR #7.** Khi kiểm thử bằng `RoutingPort` fixture, F01 còn thiếu ánh xạ UTC, usage từng attempt và request ID xuyên luồng. Gateway local ở phần đầu hồ sơ đã bổ sung các trường này. Production còn cần T025/T027 để lưu và định giá, cùng nghiệm thu cách xử lý lỗi ghi trên kho dùng thật. [Hợp đồng trace](../../docs/Contracts.md#34-f04--monitoring--trace)

## Kết quả với trace mẫu

| Kiểm tra | Kết quả |
| --- | --- |
| `python -m ruff check src/ tests/` | Đạt. |
| `python -m pytest tests/ -v` | 136 ca đạt, gồm 28 ca API F04 cho metrics, lịch sử, trace, ngưỡng và cảnh báo. |
| `npm run lint` và `npm run build` trong `client/` | Đạt với cấu hình preview F04. |
| Overview | Ở lần duyệt UI, số request của Admin, Engineer A và Engineer B khớp API mẫu với 5, 3 và 2. Bộ lọc app/model/ngày, dữ liệu rỗng, số 0, N/A và độ bao phủ qua kiểm tra. |
| Request Traces trên Edge qua API mẫu | Mở từ Overview và Playground mẫu. Đạt các ca phân trang, lọc theo app/model/ngày/trạng thái, thành công, lỗi, fallback, hủy, số 0 và N/A. Trace ngoài quyền và mã vắng cùng trả 404. Đã kiểm tra bố cục desktop và màn hình hẹp. |
| Cảnh báo trên Edge qua API mẫu | Admin thấy 2 cảnh báo, Engineer A thấy 1, Engineer B thấy 0. Đã đối chiếu UTC, USD/ms, tạo/sửa/tắt ngưỡng, snapshot ngưỡng lúc phát, khoảng ngày rỗng và bố cục màn hình hẹp. |

Quy trình nạp dữ liệu và các URL mẫu nằm trong [hướng dẫn preview](ui-preview.md). Trace `req_001` có một request, hai lượt gọi và 470 token ở kết quả cuối. Metrics cộng 590 token của hai lượt và 0,0051 USD.

## Ca nghiệm thu tích hợp G1

| Task | Kiểm tra khi phụ thuộc sẵn sàng |
| --- | --- |
| T025 | Trên PostgreSQL dùng chung, gửi lại cùng ID và payload để xác nhận chỉ một request được lưu. Gửi cùng ID với payload khác để xác nhận từ chối. Làm lỗi khi ghi attempt và xác nhận rollback cả request. Đối chiếu cursor với các trace cùng timestamp thuộc hai app. Ghi và đọc lại latency `null` và `0` ở cả cấp request lẫn attempt. |
| T026 | Dùng token và grants thử từ F02. Xác nhận 401 khi thiếu xác thực, 403 khi Engineer quản trị ngưỡng và cùng phản hồi 404 cho trace ngoài quyền hoặc chưa tồn tại. Đối chiếu phạm vi Dashboard, lịch sử và cảnh báo với Engineer A, Engineer B và Admin. |
| T027 | Nạp hai phiên bản giá F03 của cùng model. Đối chiếu attempt ngay trước và đúng mốc đổi giá. Xác nhận attempt cũ giữ giá tại lúc dispatch, giá hoặc usage thiếu trả null và usage đo được bằng 0 giữ nguyên. |
| T028 | Gọi Gateway và Playground thật ở bốn ca success, error, fallback và cancelled. So ID trong API metadata, header và trace. Xác nhận trace đọc được ngay sau response khi có kết quả HTTP. Với ca hủy, tra trace theo ID tương quan của lượt gọi. Đối chiếu thứ tự lượt, policy, usage, app scope và metadata đã lọc. |
| T029 | Nối kết quả F05 có khóa model/app và nhãn nguồn. Xác nhận Engineer chỉ thấy điểm đúng phạm vi và UI hiển thị N/A khi thiếu nguồn phù hợp. |
| T031–T032 | Dùng [chính sách production đã duyệt](plan.md#t030--chính-sách-production-đã-duyệt) và cơ sở dữ liệu thử. Chạy các ca biên bên dưới khi có migration và job. |
| T033 | Chạy toàn bộ pytest, lint, production build và luồng Gateway → Playground → Trace, Overview và cảnh báo trên trình duyệt với quyền thật của hai vai trò. |

### Ca biên theo chính sách T030

| Ca | Kỳ vọng |
| --- | --- |
| Cửa sổ 08:00–09:00 UTC, job được gọi trước 09:10 | Cửa sổ còn trong thời gian chờ. |
| Request thuộc cửa sổ, trace ghi lúc 09:09:59 hoặc 09:10:00 UTC | Được tính vào cửa sổ nếu đủ số đo, kể cả khi job bắt đầu sau 09:10. |
| Request thuộc cửa sổ, trace ghi sau 09:10:00 UTC | Trace vẫn xuất hiện trong lịch sử và metrics trong thời hạn lưu. Kết quả cảnh báo của cửa sổ đã chốt được giữ nguyên. |
| Job đánh giá cùng phạm vi, ngưỡng, phiên bản và đầu cửa sổ hai lần | Chỉ có một cảnh báo nếu vượt ngưỡng. |
| Trace và cảnh báo đạt mốc 30 ngày UTC | Job dọn trace cùng attempts và cảnh báo hết hạn. Các bản ghi mới hơn mốc giữ lại theo chính sách. |
| Khôi phục snapshot thử | Áp dụng retention trước khi mở API và đối chiếu quyền đọc theo app. Snapshot đến hạn 7 ngày được loại theo chính sách backup. |

## Nghiệm thu F04 dùng dữ liệu thật, Langfuse và F05 (2026-11-23)

**Nhánh** — `feat/f04-live-observability` (từ `develop` `8dcb8b5`). Kiểm tra trên schema cô lập của PostgreSQL 17 thật (`p135-infra-postgres-1`, migration `001`–`005`) và Google Gemini API thật (`gemini-3.1-flash-lite`, `gemini-3-flash-preview` qua `ActivePolicyGateway` + `LiteLLMProvider`).

### 1. Bằng chứng live với provider thật + PostgreSQL thật

| Ca kiểm tra | Request ID (Playground/Gateway = `x-request-id` = Trace) | Trạng thái | Model | Lượt gọi | Token | Cost (USD) | Latency (ms) | Ghi chú |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Playground + mẫu chứa PII & key giả (`live_easy_pii`) | `req_6b9e04d4263d49b98193a33af0fb2a20` | `success` | `gemini-3.1-flash-lite` | 1 | 28 (25 in / 3 out) | `0.0000037` | `3250` | `policy_v1`, `pii_masked_count=2`, trả lời `120` |
| Gateway `/v1/chat/completions` (`live_gateway_strong`) | `req_89df5de6414b44838832032d2b6e3909` | `success` | `gemini-3-flash-preview` | 1 | 52 (11 in / 41 out) | `0.0001058` | `1765` | Khớp usage & bảng giá F03 (`0.30/2.50` per 1M) |
| Langfuse outage resilience (live Gemini khi `LANGFUSE_HOST` không kết nối được) | `req_8f263f346aed4d2dace1edd3aa0dabee` | `success` | `gemini-3.1-flash-lite` | 1 | đo được | đo được | đo được | Gateway trả HTTP 200, F04 đọc trace HTTP 200, exporter ghi nhận `ConnectError` ngoài luồng chính |

- **Phân quyền F02 trên PostgreSQL thật:** Engineer A thấy đúng 2 request App A (`80 tokens`, `$0.0001095`, `p95=3250 ms`), Engineer B thấy 1 request App B (`16 tokens`, `$0.0000022`), Admin thấy cả 3 (`96 tokens`, `$0.0001117`). Engineer A đọc trace App B trả `404`, lọc metrics App B trả `404`, gọi `/admin/alert-thresholds` trả `403`, caller chưa đăng nhập trả `401`.
- **F05 Live Benchmark trên Gemini thật (`eval_dc69583e23a2499d8ad6f369bfdf92aa`, 4 ca, `rubric_live_v1` / `RuleScorer`):**
  - `fixed_model` (`gemini-3-flash-preview` × 4): Quality `1.00`, Cost `$0.0007024`, Avg latency `2894.5 ms`, P95 `6656 ms`, Success `4/4`.
  - `intelligent_router` (`gemini-3.1-flash-lite` × 3 + `gemini-3-flash-preview` × 1): Quality `1.00`, Cost `$0.0005461` (`-22.3%`), Avg latency `1785.25 ms` (`-38.3%`), P95 `2437 ms` (`-63.4%`), Success `4/4`.
  - **Cô lập traffic benchmark:** `total_requests` vận hành trước benchmark = `3`, sau benchmark = `3`. Quality đã publish hiện trên `GET /api/v1/metrics/by-model` cho App A (Engineer A/Admin) và `null` (`N/A`) cho App B (Engineer B).

### 2. Ca kiểm tra tự động bằng provider giả lập & PostgreSQL thật

- **Fallback 2 lượt (timeout model đầu → thành công model dự phòng):** Kiểm chứng trong `tests/postgres/test_observability_postgres.py::test_t026_t028_t029_playground_fallback_scoping_and_quality_on_postgres` (Overview ghi 1 request thành công có fallback, `total_attempts=2`; Trace ghi 2 lượt gọi đúng thứ tự `timeout` → `success`) và `tests/test_services/test_langfuse_telemetry.py::test_langfuse_fallback_timeline_and_pii_secret_exclusion`.
- **T025/T027/T030–T032 trên PostgreSQL thật:** `tests/postgres/test_observability_postgres.py` kiểm chứng rollback nguyên tử, replay idempotent, conflict 409/error, cursor cùng timestamp, mốc đổi giá F03 (`before`/`at`/`NULL`), hạn dữ liệu muộn 10 phút T030, chống trùng lặp cảnh báo khi chạy lại job và dọn dữ liệu 30 ngày (cascade attempts + giữ phiên bản ngưỡng).
- **Langfuse metadata-only & PII/key filtering:** Kiểm chứng qua loopback collector trong chạy live (`batches_received=3`, `pii_leaked=false`, `key_leaked=false`, `prompt_leaked=false`, span `classifier` → `routing_decision` → `provider_attempt_1`) và unit/API test `tests/test_services/test_langfuse_telemetry.py`.

### 3. Phần còn chờ trước khi nghiệm thu live đầy đủ

- **Langfuse staging endpoint thật:** Chưa có `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` của môi trường Langfuse staging thật trong `.env`; hiện đã kiểm chứng qua OTLP v4 loopback collector (`/api/public/otel/v1/traces`, header `x-langfuse-ingestion-version: 4`) và unit/integration test.
- **OpenAI API key thật & Small LLM classifier live:** `OPENAI_API_KEY` hiện trong `.env` trả HTTP 401 khi gọi `https://api.openai.com/v1/models`, nên luồng live chạy bằng `GEMINI_API_KEY` thật (2 model Gemini). Cần thay `OPENAI_API_KEY` hợp lệ để chạy live cross-provider OpenAI + Gemini và `OpenAIPromptClassifier`.
- **Kiểm tra trình duyệt trực tiếp với server live:** Đã chạy đầy đủ API + PostgreSQL + `npm run lint` + `npm run build`; chưa chạy lại phiên trình duyệt thủ công trên stack live.

## Khắc phục 5 lỗi review F04/F05 sau commit `294c66e` (2026-11-23)

### 1. Tóm tắt kiểm thử hồi quy cho 5 lỗi review

| # | Lỗi review | Thay đổi chính | Ca kiểm thử hồi quy |
| --- | --- | --- | --- |
| 1 | Quyền gọi provider ngoài trong F05 | `IsolatedGatewayExecutor` dùng chung `parse_external_egress_apps(F01_EXTERNAL_EGRESS_APP_IDS)` và `allow_external_egress` cho cả `fixed_model` và `intelligent_router` trong `src/evaluation/live_execution.py` và `eval/run_routing_eval.py`. | `tests/test_services/test_evaluation_live.py::test_f05_external_egress_denied_blocks_both_strategies_before_classifier_or_provider` (chứng minh 0 lượt classifier & 0 lượt provider khi app ngoài allowlist). |
| 2 | Langfuse legacy ingest | Thay `/api/public/ingestion` bằng `LangfuseOtlpHttpSink` gửi OTLP/HTTP JSON tới `/api/public/otel/v1/traces` kèm `x-langfuse-ingestion-version: 4`, Basic Auth, giữ `gateway_request_id` và metadata allowlist (không `input`/`output`). | `tests/test_services/test_langfuse_telemetry.py::test_langfuse_otlp_http_sink_sends_authenticated_v4_trace`, `test_langfuse_otlp_ingest_rejection_raises_and_is_isolated_from_gateway_and_f04` (HTTP 400, 401 và `partialSuccess.rejectedSpans=2`), `test_gateway_and_f04_survive_langfuse_outage` (`ConnectError`). |
| 3 | Cảnh báo chạy trễ | Thêm bảng `alert_evaluation_checkpoints` (`migrations/005_f04_alerts.sql`) và `pending_windows()` (`src/observability/service.py`, `src/observability/adapters/postgres_store.py`) để chạy bù mọi cửa sổ đã đóng quá grace 10 phút T030, giữ chống trùng và mốc `recorded_at <= window_end + 10m`. | `tests/postgres/test_observability_postgres.py::test_t031_delayed_alert_job_catches_up_closed_window_and_dedups_on_rerun` (cửa sổ `08:00–09:00` vượt ngưỡng, lần chạy đầu `10:11` tạo đúng 1 cảnh báo loại trace muộn `09:10:01`, chạy lại tạo 0 cảnh báo mới). |
| 4 | Benchmark và chi phí classifier | `eval/run_routing_eval.py` dùng chung `ActiveRoutingSettings` classifier config/price ở chế độ active policy; `IsolatedGatewayExecutor` ghi lượt classifier vào `ExecutionOutcome.auxiliary_calls` và báo `INCOMPLETE_BILLING` nếu thiếu usage hoặc giá. | `tests/test_services/test_evaluation_live.py::test_f05_classifier_and_model_calls_both_billed_in_report` (1 lượt classifier + 1 lượt model trả lời, đối chiếu cả 2 lượt trong báo cáo) và `test_f05_classifier_missing_usage_or_price_reports_incomplete_billing`. |
| 5 | Điểm quality trên F04 | Thêm `f05_report_shares` và mở rộng `f04_quality_observations` (`migrations/005_f04_alerts.sql`); `PostgresQualityStore.list_active` kiểm tra đồng thời app, F03 live `model_revision`/`model_configuration_hash`, nguồn, coverage (`min_samples`, `minimum_coverage`), thời hạn (`valid_until`) và quyền chia sẻ đang hoạt động. | `tests/postgres/test_observability_postgres.py::test_t029_f05_quality_returns_na_on_revision_change_share_revocation_coverage_and_expiry` (đổi revision giữ nguyên `model_id` và thu hồi share đều trả `None`/`N/A`). |

### 2. Bằng chứng live mới trên PostgreSQL 17 thật + Gemini thật + OTLP v4

| Ca kiểm tra | Request ID (Playground/Gateway = `x-request-id` = Trace = OTLP `gateway_request_id`) | Trạng thái | Model | Lượt gọi | Token | Cost (USD) | Latency (ms) | Ghi chú |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Playground + PII & key giả | `req_59c5c0626ed94883b43c3bd019005f89` | `success` | `gemini-3-flash-preview` | 1 | 24 (21 in / 3 out) | `0.0000138` | `1640` | `policy_v1`, `pii_masked_count=2`, OTLP v4 `pii_or_key_leaked=false` |
| Gateway `/v1/chat/completions` | `req_ddafe868077e4aab919530a7cb7ca212` | `success` | `gemini-3-flash-preview` | 1 | 111 (15 in / 96 out) | `0.0002445` | `1703` | `policy_v1`, OTLP v4 `version_header=4`, `span_names=[gateway.route, classifier, routing_decision, provider_attempt_1]` |
| F05 Live Benchmark (`eval_dc0e079306354442ae9f97da3bd29090`) | 4 ca (`rubric_live_v1`, `F01_EXTERNAL_EGRESS_APP_IDS` có app A) | `completed` | `fixed_model`: `gemini-3-flash-preview` × 4; `intelligent_router`: `gemini-3.1-flash-lite` × 3 + `gemini-3-flash-preview` × 1 | 4 + 4 | đủ 4/4 | `fixed`: `0.0006024`, `router`: `0.0005416` (`-10.1%`) | `fixed` P95 `6578`, `router` P95 `4421` (`-32.8%`) | Quality cả 2 là `1.00`; `total_requests` vận hành giữ nguyên `2 → 2`; thu hồi share grant trên F04 trả `quality=null` (`N/A`) ngay lập tức |

### 3. Tình trạng các hạng mục còn mở (chưa tự đánh dấu live)

- **API Evaluation live & worker F05 (`src/evaluation/api.py`):** Chưa nối `app.state.evaluation_sources` trong `src/main.py` khi chạy PostgreSQL (hiện mới có `InMemoryEvaluationRepository` cho fixture/CLI; F05 T038–T039 kho PostgreSQL & worker chạy nền là mốc tiếp theo). Benchmark live hiện chạy qua CLI `eval/run_routing_eval.py --mode live`.
- **Helper bind snapshot dùng chung với Gateway:** `eval/run_routing_eval.py` hiện dùng chung `ActiveRoutingSettings` (egress allowlist `F01_EXTERNAL_EGRESS_APP_IDS`, classifier model/timeout/price) nhưng chưa gom chung helper bind snapshot/token-plan của `ActivePolicyGateway` — dự kiến refactor ở mốc tiếp theo cùng F05 production.
- **Lịch chạy alerts và retention:** Logic PostgreSQL bền vững (`PostgresAlertMonitor.evaluate()` có checkpoint chạy bù, `purge_expired()`, Admin `POST /api/v1/admin/alerts/evaluate` và CLI `scripts/run_f04_jobs.py`) đã hoàn chỉnh và kiểm thử trên PostgreSQL thật; hạ tầng cron/systemd/container scheduler định kỳ là mốc triển khai tiếp theo.
- **Benchmark held-out:** Chờ team chốt quyết định nghiệp vụ D01–D07 (F05 T034: bộ dữ liệu held-out production, judge đã hiệu chỉnh, ngưỡng hồi quy chính thức) và cấp `OPENAI_API_KEY` hợp lệ nếu cần nghiệm thu live classifier OpenAI + routing liên nhà cung cấp.
- **Langfuse staging thật:** Chưa có `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` của staging trong `.env` nên chưa thể xác nhận trace hiển thị trực tiếp trên UI Langfuse staging; giao thức OTLP v4 (bao gồm HTTP `302`, `rejectedSpans` dạng số `2` và chuỗi `"2"`, lan truyền `application_id`/`environment`/`tags` xuống span con) đã được xác minh qua test tự động và loopback collector.

## Khắc phục 4 điểm review sau commit `2280b7c` (2026-11-23)

| # | Điểm review | Thay đổi chính | Kiểm thử xác minh |
| --- | --- | --- | --- |
| 1 | Quality theo model revision từ snapshot run | `publish_benchmark_quality()` trong `src/evaluation/live_execution.py` lấy `model_revision` + `model_configuration_hash` từ `report.baseline`/`report.candidate` và đối chiếu `actual_model_revision`, `rubric_hash`, `scorer_version`, `quality.source` của từng `CaseResult` (không đọc lại live DB lúc publish). | `tests/postgres/test_observability_postgres.py::test_t029_publish_uses_run_snapshot_revision_rejects_stale_and_allows_price_only_change` (benchmark ở rev A → đổi capability sang rev B trước khi publish → điểm A trả `N/A` cho B; đổi riêng `model_prices` vẫn giữ điểm hợp lệ). |
| 2 | Thu hồi và chia sẻ lại báo cáo | Thay `UNIQUE (report_id, application_id)` bằng partial unique index `f05_report_shares_active_uidx ... WHERE revoked_at IS NULL` (`migrations/005_f04_alerts.sql`). `PostgresQualityStore.grant_report_share()` luôn phát hành `grant_id` mới khi chia sẻ lại sau thu hồi, giữ nguyên hàng cũ đã thu hồi. | `tests/postgres/test_observability_postgres.py::test_t029_revoke_and_reshare_creates_new_grant_and_keeps_old_score_na_until_republished` (`publish → revoke → share lại` tạo `grant_id` mới, điểm cũ tiếp tục `N/A` cho tới khi publish mới theo grant mới). |
| 3 | Langfuse OTLP v4 | `LangfuseOtlpHttpSink` tắt `follow_redirects`, coi mọi HTTP `>= 300` (gồm `302`) là lỗi, parse `partialSuccess.rejectedSpans` cả dạng số (`2`) và chuỗi (`"2"`), và truyền allowlisted `application_id`, `environment`, `tags` sang mọi span con (`classifier`, `routing_decision`, `provider_attempt_N`). | `tests/test_services/test_langfuse_telemetry.py::test_langfuse_fallback_timeline_and_pii_secret_exclusion`, `test_langfuse_otlp_http_sink_sends_authenticated_v4_trace`, `test_langfuse_otlp_ingest_rejection_raises_and_is_isolated_from_gateway_and_f04` (HTTP `302`, `400`, `401`, `rejectedSpans=2`, `rejectedSpans="2"`). |
| 4 | Migration `005_f04_alerts.sql` | Kiểm tra trực tiếp PostgreSQL `p135-infra-postgres-1`: `public.schema_migrations` chỉ ở `001`–`004`, `g1_f03_ui_*` chỉ ở `001`–`003`; các lần chạy `005` trước chỉ nằm trên schema thử tạm đã xóa (`g1_test_*`, `f04_review_verify`). Giữ nguyên `005` gộp trước khi merge. | `tests/postgres/test_observability_postgres.py::test_migration_005_upgrades_develop_schema_and_is_idempotent` (nâng cấp từ `001`–`004` có dữ liệu F02/F03/F04 lên `005`, kiểm tra toàn vẹn dữ liệu, đủ 6 bảng + index mới và idempotent khi chạy lại `migrate()`). |

## Kiểm tra lại luồng cấp quyền F05 và phản hồi Langfuse

- F04 chỉ nhận điểm khi grant của đúng báo cáo và app còn hiệu lực. Retry với grant đã thu hồi bị từ chối ngay cả khi đã cấp grant mới. Hai lần cấp quyền đồng thời cùng nhận một grant đang hiệu lực. Retry công bố cũng giữ nguyên việc thu hồi riêng một điểm.
- Langfuse chỉ tính thành công khi nhận HTTP 200 với phản hồi OTLP JSON hợp lệ. Kiểm tra qua HTTP loopback xác nhận JSON rỗng hợp lệ được chấp nhận, còn HTML và phản hồi có span bị từ chối được ghi là lỗi export.
- `python -m pytest tests/ -v --tb=short` đạt 594 ca trên PostgreSQL 16 riêng. `ruff check src/ tests/ eval/ scripts/run_f04_jobs.py`, `npm --prefix client run lint` và `npm --prefix client run build` đều đạt. Cấu hình endpoint và credential Langfuse staging còn thiếu nên chưa xác minh giao diện Langfuse của team.

## PR 1 · Nghiệm thu F04 trên develop ngày 23/11/2026

Nền `origin/develop` đã fetch là `70aeb92`. Overview và Request Traces dùng PostgreSQL 17.5 trong database preview riêng. PR giữ nguyên routing, fallback, quyền app và cổng kích hoạt policy. Không có migration mới.

| Ca | Kết quả |
| --- | --- |
| Overview qua Edge, Admin | Mở trang chưa có ngày, API dùng `[2026-11-17, 2026-11-24)` UTC cho KPI, biểu đồ và lịch sử. Tổng 3 request, 4 lượt gọi. Một trace từ Gemini thật, hai trace thử cho số 0 và số thiếu. Một trace thử cũ nằm ngoài cửa sổ. |
| Lọc và quyền | Admin lọc app/model. Engineer B chỉ thấy 2 request thuộc app được cấp, không thấy request Gemini của app A. Bảng theo ngày phân biệt 0 request, 0 ms và `N/A`. Kiểm tra Edge desktop và viewport 390 px. |
| Alert định kỳ trên PostgreSQL test | Chạy CLI `schedule --alert-every-seconds 1 --purge-every-seconds 2 --runs 2 --late-grace-minutes 10 --retention-days 30`. Với ngưỡng p95 50 ms và trace 80 ms, hai lượt phát 1 rồi 0 cảnh báo. |
| Retention định kỳ trên PostgreSQL test | Hai lượt xóa 1 rồi 0 trace. Bản ghi 31 ngày và attempt bị xóa, trace còn hạn và attempt giữ nguyên. Ca retention riêng xác minh alert hết hạn bị xóa và phiên bản ngưỡng được giữ. |

Người giao việc duyệt bản biểu đồ đường ngày 23/11/2026 sau khi xem lại preview dùng PostgreSQL.

### Request thật và OTLP

- Request `req_0c886b97a147441d98a89a833d276dc9` trả HTTP 200 từ Playground. View Trace mở cùng ID và policy `local_v_3ac637af5bac0f3a076b8870`. Request xuất hiện trong cửa sổ mặc định của Overview.
- Lượt 1 là `gpt-5-nano`, 109 ms, timeout có mã `SIMULATED_TIMEOUT`, 0 token và 0 USD. Provider OpenAI bị khóa egress trong harness. Lượt 2 gọi một lần thật tới `gemini-3.5-flash-lite`, thành công sau 906 ms. Tổng request đo được 1.015 ms, 24 token và 0,0000226 USD. API, biểu đồ và truy vấn PostgreSQL khớp. Demo lưu chi phí tại lúc gọi và trace demo này không có `model_price_id`.
- Collector HTTP loopback nhận payload JSON với header v4 và Basic Auth. OTel trace ID là `00933d8ee51a541793d6db9dfed2fef7`. Có root, classifier, routing decision và hai provider attempt. Classifier trong ca thật dùng rubric local. Nội dung prompt, response, địa chỉ email tổng hợp và secret đều vắng khỏi payload.
- Đã gửi lại chính payload đó tới Langfuse self-hosted v4.84.0 sau khi instance khởi động. Endpoint OTLP v4 trả HTTP 200 JSON, không từ chối span. Đã đăng nhập giao diện Langfuse local, thấy đúng trace và đủ năm span, đối chiếu `gateway_request_id` trong tab Metadata. Input và output hiển thị trống.
- Các ca `collector-ok`, `collector-error` và `collector-timeout` dùng HTTP transport fixture với kho trace PostgreSQL. Gateway trả kết quả và trace PostgreSQL vẫn truy vấn được khi collector báo lỗi hoặc timeout.

### Lệnh kiểm thử

- `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17.5 riêng. 601 pass, 0 skip, 0 fail, 17 cảnh báo thư viện. Toàn bộ suite dùng fixture cho provider. Luồng browser/Gemini và ingest Langfuse được chạy riêng như trên.
- `python -m ruff check src tests eval scripts/run_f04_jobs.py`, `npm --prefix client run lint`, `npm --prefix client run build` và `node --test client/scripts/test-observability.mjs` đạt. Node có 3 pass, 0 skip, 0 fail.
- [Runbook alert, retention và Langfuse](runbook.md).

[PR #20](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/20) đã merge vào `develop` tại `2621e5c`.

## Chi phí classifier F01 · 30/11/2026

PR #35 ghi lượt classifier thành `auxiliary_calls` với migration `010_f04_auxiliary_calls.sql`. F01 giữ usage do provider trả kể cả khi validation schema thất bại. F04 cộng chi phí của lượt phụ vào tổng request, còn F05 dùng cùng usage để tính độ phủ. Lượt thiếu usage giữ chi phí request chưa đo. Chi phí và token của phản hồi Gateway lấy từ model sinh.

- `tests/test_services/test_classifier_cost.py` kiểm có hoặc thiếu usage khi sai schema, chi phí và token theo model, Langfuse và điều kiện cache hit.
- `tests/postgres/test_active_policy_gateway.py` kiểm Gateway miss lưu classifier và lượt sinh. Playground đọc cache hit dùng request ID mới, ghi chi phí 0, giữ danh sách lượt gọi phụ rỗng, và gửi một root span Langfuse gắn với trace nguồn.
- `tests/postgres/test_observability_postgres.py` và `tests/postgres/test_evaluation_postgres.py` kiểm chi phí lưu bền, nguồn quality D08, phạm vi app, grant, revision, giá và TTL. Observation CLI cũ vẫn có thể lưu cho lịch sử. Overview chỉ đọc observation D08.

Backend kiểm với PostgreSQL và provider giả lập. Telemetry cache hit kiểm tra payload OTLP tại test, chưa đo trên collector Langfuse production.

## T033 · Ba phiên dashboard trên PostgreSQL fixture

Ngày 30/11/2026, mở Overview, Requests và cùng một trace sinh từ Playground trên DB cô lập `p135_acceptance`. Admin và Engineer được cấp app thấy ba request và đọc trace với HTTP 200. Engineer ngoài scope nhận 404 khi đọc metrics theo app, danh sách request theo app và trace theo ID. Hai phiên live trên stack đích và Langfuse staging còn chờ. [Request ID, status và ảnh từng vai trò](../../docs/g1/acceptance.md#phiên-trình-duyệt-f04--fixture)

## T033 · Quality theo quyền trên backend dev

Ngày 01/12/2026, chạy dashboard Next.js với backend dev chính tại cổng 8000, build từ `f45d9e0`. Dùng ba phiên Edge độc lập và app demo tổng hợp `app_1b6abaabec054c489937a5c12fdd5970`. Kho D08 dev chưa có bản công bố hợp lệ tại thời điểm kiểm. API trả ba dòng model không giới hạn ngày, tất cả `quality=null`. Ảnh Overview dùng cửa sổ mặc định 7 ngày, có hai dòng model, cả hai hiện `N/A`.

| Vai trò | GET metrics by-model theo app demo | Kết quả | Ảnh |
| --- | --- | --- | --- |
| Platform Admin | 200 | API có 3 dòng thiếu Quality, ảnh thấy 2 dòng N/A trong 7 ngày | [Overview](../../docs/g1/evidence/quality-dev-admin.png) |
| AI Engineer được cấp app | 200 | API có 3 dòng thiếu Quality, ảnh thấy 2 dòng N/A trong 7 ngày | [Overview](../../docs/g1/evidence/quality-dev-engineer.png) |
| AI Engineer ngoài scope | 404 | Overview báo không tải được dữ liệu khi mở URL gắn app ngoài scope | [Overview](../../docs/g1/evidence/quality-dev-outside.png) |

Đối chiếu thêm trace PhungAPP `req_faf64b562be04acaafc3d6cb0e061a6b` trả 200 cho Admin và 404 cho hai Engineer ngoài quyền PhungAPP. Ca UI hiển thị nguồn D08 khi có điểm vẫn cần một benchmark dev live đủ điều kiện công bố. Ảnh chỉ chụp vùng bảng hoặc thông báo quyền, loại email và thông tin đăng nhập khỏi ảnh.

Langfuse 4.84 đã có tiến trình tại cổng 3038. Env backend dev chưa có cặp `LANGFUSE_PUBLIC_KEY` và `LANGFUSE_SECRET_KEY` của project staging. Còn chờ người giao việc đặt key trong env để xác minh trace chỉ chứa metadata.

## 12/12/2026 — Chi phí khi thiếu số đo của một lượt

- Test API đối chiếu `recorded_cost_usd` ở danh sách, chi tiết trace và metadata Playground. Ca kiểm thử gồm chi phí đầy đủ, số tiền một phần, phần đã ghi nhận bằng 0 và không có lượt nào có giá.
- Trình duyệt ở 1.440 px và 390 px gọi API local với dữ liệu mẫu. Lượt đầu timeout, lượt dự phòng có giá 0,0005482 USD. Bảng hiện số tiền đã ghi nhận và nhãn thiếu dữ liệu. Chi tiết nêu một lượt gọi model chưa có chi phí và đánh dấu lượt timeout là “Chưa ghi nhận”.
