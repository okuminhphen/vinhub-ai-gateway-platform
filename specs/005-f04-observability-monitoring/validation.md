# Hồ sơ nghiệm thu F04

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

- **Langfuse staging endpoint thật:** Chưa có `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` của môi trường Langfuse staging thật trong `.env`; hiện đã kiểm chứng qua HTTP ingestion collector loopback và unit/integration test.
- **OpenAI API key thật & Small LLM classifier live:** `OPENAI_API_KEY` hiện trong `.env` trả HTTP 401 khi gọi `https://api.openai.com/v1/models`, nên luồng live chạy bằng `GEMINI_API_KEY` thật (2 model Gemini). Cần thay `OPENAI_API_KEY` hợp lệ để chạy live cross-provider OpenAI + Gemini và `OpenAIPromptClassifier`.
- **Kiểm tra trình duyệt trực tiếp với server live:** Đã chạy đầy đủ API + PostgreSQL + `npm run lint` + `npm run build`; chưa chạy lại phiên trình duyệt thủ công trên stack live.
