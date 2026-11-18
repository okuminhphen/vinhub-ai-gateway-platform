# F05 — Validation

## Regression và policy trong luồng Gateway local

Test HTTP chạy regression fixture F05 cho ứng viên có cùng policy ID, phiên bản và hash F03. Thiếu báo cáo hoặc thiếu xác nhận Admin trả 409 và Gateway vẫn dùng policy cũ. Xác nhận Admin cùng PASS hợp lệ làm request tiếp theo chọn model và ghi đúng phiên bản policy mới. Evidence fixture có `eligible_for_production=false`. T036 và T040 vẫn chờ fingerprint, nguồn giá và evidence bền vững đã duyệt. [Ca kiểm thử](../../tests/test_api/test_gateway.py)

- HTTP loopback xác nhận Playground đổi từ `policy_v1` / `model_strong` sang `policy_v2` / `model_balanced` sau khi Admin xác nhận. Trước đó, yêu cầu activate thiếu report hoặc thiếu confirm trả 409 và policy giữ nguyên.
- Chromium kiểm tra Admin chạy benchmark hai chiến lược và regression PASS, rồi chia sẻ report cho hai app. Engineer chỉ đọc và xuất báo cáo của app được cấp. Thu hồi share làm export trả 404 và gỡ dữ liệu đang hiển thị. Build demo dùng `NEXT_PUBLIC_G1_DEMO_POLICY_VERSION=policy_v2` để gửi đúng ứng viên F03. [Quickstart](quickstart.md)
- CLI regression fixture trả `pass` (exit 0), `fail` (exit 1) và `insufficient_data` (exit 1). Python 3.11 chạy `python -m pytest tests/ -v` đạt 443 ca. Ruff, `npm run lint`, `npm run build` và `npm run test:evaluations` (6 ca) đạt.

## Ghép nhánh F04/F05 ngày 18/11/2026

Nhánh local `feature/f04-f05-monitoring-evaluation` ghép bản demo `c7a8d04` với `origin/feature/f04-f05-monitoring-evaluation` tại `f4748de`. Worktree nằm ở `.worktrees/f04-f05-merge` trong repo chính.

- Dùng API F04 tại `src/api/observability.py`, model F05 tại `src/models/evaluation.py` và các service `evaluation_*` của bản demo làm hợp đồng cho frontend đã duyệt. Chọn các implementation này khi giải quyết phần F04/F05 trùng chức năng từ nhánh GitHub, bao gồm các test tương ứng của bản demo.
- Giữ catalog, policy, activation và bộ test F03 từ `bc7c462`. `PolicyServices` sử dụng cổng `GateEvidenceProvider` của F03. Provider mặc định rỗng trả thiếu bằng chứng, chờ adapter F05 thuộc T040.
- `src/main.py` đăng ký API F03 cùng API F04 và F05. Bộ hồi quy mới xác nhận OpenAPI có đủ ba nhóm, schema metrics phù hợp frontend và header scaffold F03 không cấp quyền vào F04/F05.
- Metadata nghiệm thu và chính sách T030 của F04 được mang vào worktree ghép. Nhánh `codex/f05-f02-integration` tiếp tục chứa phần nối phiên F02 của T035. Nhánh ghép này dùng mốc demo độc lập làm nền.

| Kiểm tra bản ghép | Kết quả |
| --- | --- |
| `python -X utf8 -m pytest tests/ -v` | 266 passed trên Python 3.12.2, Windows. |
| `python -m ruff check src/ tests/ eval/run_routing_eval.py` | Đạt. |
| `npm.cmd run lint` | Đạt. |
| `npm.cmd run test:evaluations` | 6 passed, gồm đối chiếu DTO TypeScript từ API fixture. |
| `npm.cmd run build` với preview F04/F05 | Đạt, gồm Overview, Requests, Evaluation và report cấp app. |

Các lệnh pytest/lint/build được chạy ngoài sandbox sau khi tiến trình trong sandbox bị kẹt. Worktree tái sử dụng `.venv` và `client/node_modules` từ checkout chính bằng junction. Frontend giữ các màn đã duyệt. Các bước nối Gateway, dữ liệu bền vững, giá và fingerprint production tiếp tục theo task tích hợp của F04/F05.

Ngày 17/11/2026, checkout `codex/005-f04-observability-monitoring`. Hoàn thành T001–T033 bằng fixture. Các quyết định D01–D08 vẫn cần chốt cho production.

## Nghiệm thu tích hợp G1 trên develop

Kiểm tra nhánh `codex/f04-f05-g1-integration` trên nền `8dd0012`. Tái sử dụng T035 từ `8b4ac6c`. F04, F05 và API quản trị F03 cùng dùng phiên F02. AppShell chỉ hiện Evaluation với Admin. Route báo cáo Engineer kiểm đồng thời quyền `read` app và grant chia sẻ đang hiệu lực.

| Task | Kết quả |
| --- | --- |
| **T035, đã nối F02** | Test app chính dùng token do `POST /api/v1/auth/login` cấp cho Admin, Engineer A và Engineer B. Kiểm tra 401/403/404, hai app, thu hồi membership F02 và share F05, phạm vi report/cases/detail/export. Chromium chạy benchmark và regression PASS có nhãn demo. Mỗi Engineer mở đúng báo cáo đã được chia sẻ, link app khác trả 404 và export sau revoke gỡ dữ liệu đang hiển thị. |
| **T036, fixture** | Test giá theo UTC dispatch trước và đúng mốc đổi, classifier/fallback, thiếu giá giữ coverage thiếu. Test đổi prompt, model revision hoặc safety làm evidence cũ mismatch. Candidate lookup F03 độc lập với policy active. Cổng đọc snapshot và bảng giá F03 chưa được nối vào F05 production. |
| **T040, adapter test** | `test_evaluation_activation.py` gọi API login F02, chạy rồi đọc report F05 và gọi endpoint activate thật của F03. Thiếu run, FAIL, thiếu số đo, PASS sai version, PASS hết hạn và PASS thiếu confirm đều trả 409, giữ nguyên active và lịch sử. PASS đúng version có confirm kích hoạt trong test với nguồn gate được inject. Sau khi kích hoạt version mới, bằng chứng gốc đã thu hồi bị từ chối khi rollback. Rollback thành công với PASS mới và confirm đúng version. Nguồn mặc định của F03 trả `EVIDENCE_MISSING` kể cả khi F05 fixture có PASS. |

Chạy `.venv/Scripts/python.exe -m pytest tests/ -v --tb=short` đạt **434 test**. `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` đạt. `npm run lint`, `npm run build` với cờ demo và `npm run test:evaluations` đạt, gồm **6 test client contract**. Chromium kiểm hai vai trò, hai app và màn hẹp 390 px. **0 lượt gọi provider.** [Cách chạy](quickstart.md#2-khởi-động-preview)

### Hợp đồng F03 còn thiếu cho T036/T040

- **T036** — `get_candidate_snapshot(version)` và catalog `Model.prices[]` đã có. Cần nguồn snapshot Fixed Model cùng model/provider revision và app scope được resolve. Candidate fingerprint cần schema canonical gồm prompt/template, classifier/router, sampling/retry và safety/PII. Chốt khóa model/revision và version lịch sử giá đã ghim cho từng run. [Đối chiếu chi tiết](#t036--đầu-vào-f03-còn-chờ-xác-nhận)
- **T040** — `GateEvidenceProvider.get_report(run_id)` chỉ trả bản rút gọn và chưa nhận binding kỳ vọng từ F03. Cần chốt chỗ F03 dựng `expected_binding` độc lập từ snapshot, scope, baseline, dataset held-out, execution settings, rubric và criteria. Cần nguồn bằng chứng bền vững và có thẩm quyền để gọi `GateResolver.resolve_gate(run_id, expected_binding, now_utc)` trong giao dịch activate/rollback, kiểm cả provenance, TTL và revoke trước khi đổi active. Adapter test chỉ chạy trong `tests/`. [Hợp đồng tích hợp](contracts/integration.md#f05--f03-gate-evidence)

## Nghiệm thu bản demo độc lập

Ngày 18/11/2026, worktree sạch từ `6a81143` trên `codex/006-f05-evaluation-optimization`. Windows, Python 3.11.4, Node.js 24.14.1 và Next.js 16.4.6. Cài mới từ `requirements.txt` và `client/package-lock.json`. Pip mặc định trên Windows gặp lỗi mã hóa chú thích trong requirements, chạy lại với `-X utf8` đã cài thành công. [Hướng dẫn chạy](quickstart.md)

### Admin benchmark

Admin chạy từ Chromium và HTTP loopback. POST trả `202/pending`; lượt chạy hoàn tất **4/4 cặp** và có đủ hai chiến lược. CLI tạo 8 result từ cùng 4 case và ghi report/cases theo run ID `eval_5357b54fcf0c477eaab4682b22d19b37`.

| Chiến lược | Quality (coverage) | Chi phí USD (coverage) | p95 ms (coverage) | Thành công |
| --- | --- | --- | --- | --- |
| Fixed Model | 1,00 (4/4) | 0,00540 (4/4) | 1.000 (4/4) | 4/4 |
| Intelligent Routing | 0,667 (3/4) | 0,005495, phần đo được (3/4) | 11.620 (3/4) | 3/4 |

Chromium mở được chi tiết case latency 0 ms, lọc theo chiến lược và xuất JSON đúng bộ lọc.

### Regression held-out

| Scenario | Gate | Exit strict | p95 coverage | Run ID |
| --- | --- | --- | --- | --- |
| `pass` | PASS | 0 | 4/4 | `eval_5537003277cc4c57bcd8f28687777e53` |
| `fail` | FAIL, quality 0,75 và delta −0,25 | 1 | 4/4 | `eval_22c8f0f377924502a41206b40069cda1` |
| `insufficient_data` | Thiếu dữ liệu | 1 | 3/4 | `eval_2f11d981769d46889b6f6d6e1d0c6f9a` |

Cả ba lượt CLI hoàn tất, artifact có `eligible_for_production=false` và không ghi response held-out. Test API bao phủ cả ba kết quả. Chromium xác nhận badge **Đạt** cho scenario pass.

### Quyền đọc báo cáo Engineer

HTTP loopback dùng run `eval_a01b64e7d53e489ab31cdd10e63dee56`. Request thiếu auth trả 401 và Engineer chạy benchmark trả 403. Trước khi share, Engineer nhận 404 trên report, danh sách case, chi tiết case và export. Sau khi Admin chia sẻ cùng report cho cả hai app, Engineer A chỉ truy cập projection `app_001` và các case của app đó. Link `app_002`, báo cáo chưa chia sẻ và báo cáo bị thu hồi dùng cùng nội dung 404. Sau DELETE share trả 204, cả bốn đường đọc của app tiếp tục trả 404. Chromium kiểm thêm dữ liệu đang hiện bị gỡ khi export sau thu hồi, và layout 390 px không tràn ngang.

### Kiểm tra trước commit

- `.venv/Scripts/python.exe -m pytest tests/ -v` — **241 passed**.
- `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` — đạt.
- `npm run lint`, `npm run build` với cờ fixture và `npm run test:evaluations` — lint/build đạt, **6 test contract đạt**.
- Các số liệu là fixture, **0 lượt gọi provider**. Trạng thái T034–T044 vẫn mở trên nhánh demo.

## Nghiệm thu T030–T031

T030 có ba mockup tương tác cho Admin Evaluation và báo cáo cấp app của Engineer. Đã kiểm tra bằng Chromium tại 1024, 390 và 320 px. Các phương án hiển thị đủ trạng thái, giữ N/A và số 0, mở đúng case, giới hạn báo cáo Engineer theo app và ẩn dữ liệu khi quyền bị thu hồi. Người giao việc chọn **Lịch sử** trong preview và xác nhận UI ổn. [Các phương án](ui-preview.md)

T031 đã hoàn thành. Typed client dùng Bearer token do caller cung cấp và giữ nguyên key cùng body từ lúc tạo `EvaluationSubmission` đến lúc retry. Kiểm tra sinh dữ liệu trực tiếp từ FastAPI fixture và đối chiếu DTO bằng TypeScript, sau đó thử transport bằng các response này. Các ca bao phủ 202, trạng thái chạy, gate, null và số 0, cursor, share/revoke 204, export đúng app và lỗi 401/403/404/409/422.

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run test:evaluations` từ `client/` | 6 pass và DTO fixture qua `tsc`. |
| `npm.cmd run lint` từ `client/` | Đạt. |
| `npm.cmd run build` từ `client/` | Đạt khi chạy lại sau lỗi EPIPE của worker trong sandbox Windows. |
| `git diff --check` | Đạt. |

## T032 — Đã duyệt bản chạy thử

Platform Admin mở **Evaluation** ngay sau **Request Traces** trong sidebar fixture. Trang `/evaluations` dùng bố cục Lịch sử đã chọn, với danh sách lượt chạy trong lần mở trang ở cột trái và kết quả bên phải. F05 có địa chỉ API riêng để giữ dịch vụ F04 hoạt động độc lập. Các lệnh chạy preview nằm trong [quickstart](quickstart.md).

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run lint` và `npm.cmd run build` với cờ preview | Đạt. Build có route `/evaluations`. |
| `npm.cmd run test:evaluations` | 6 pass. DTO đối chiếu với API fixture, gồm pending/running/failed và idempotency. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | 241 pass. CORS của preview chấp nhận frontend loopback và từ chối origin ngoài danh sách. |
| Chromium ở 1440 và 390 px | Chạy benchmark, chọn history, lọc chiến lược, kiểm tra giữ focus, mở case có 0 ms và N/A, xem timeout/fallback, xuất JSON đúng filter. Regression fixture kết luận thiếu dữ liệu khi p95 chỉ có 3/4 cặp. Không có lỗi JavaScript và không tràn ngang trang ở 390 px. |
| Ruff cho harness/test Python và `git diff --check` | Đạt. |

Người giao việc đã duyệt bản chạy trên trình duyệt theo [quy trình UI](../../client/AGENTS.md). Các lần chạy dùng fixture và không gọi provider.

## T033 — Đã duyệt bản chạy thử

Platform Admin mở benchmark đã hoàn tất trong Evaluation, chọn app để chia sẻ và lấy link. AI Engineer mở `/applications/{app_id}/evaluation-reports/{report_id}` để xem so sánh chiến lược, lọc nhóm và case, mở chi tiết và tải JSON. Preview dùng phiên Engineer của `app_001` và API fixture. Người giao việc đã duyệt màn báo cáo chia sẻ theo [quy trình UI](../../client/AGENTS.md). Kết nối phiên Dashboard thật thuộc T035.

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run lint` và `npm.cmd run build` với cờ preview | Đạt. Build có route dynamic cấp app. |
| `npm.cmd run test:evaluations` | 6 pass và DTO fixture qua `tsc`. |
| `.venv/Scripts/python.exe -m pytest tests/test_api/test_evaluations.py -q` | 16 pass, gồm kiểm tra chia sẻ, export và thu hồi quyền theo app. |
| Chromium ở 1440 và 390 px với API fixture | Admin chia sẻ cùng báo cáo cho hai app. Engineer chỉ thấy dữ liệu của app mình, mở case có latency 0 ms, tải JSON đúng app và bộ lọc. Trang không tràn ngang ở 390 px. Link sai app, sai định dạng, báo cáo thiếu và đã thu hồi cùng hiện thông báo không tìm thấy. Thử export sau khi bị thu hồi gỡ dữ liệu đang hiển thị. |

### Review phụ thuộc sau T033

- **T034:** D01–D07 còn chờ xác nhận cho production, gồm nguồn và quyền dùng dataset, rubric/calibration, profile/ngân sách, ngưỡng gate, TTL/phạm vi và retention.
- **T035:** F02 `0b483da` có `get_current_user`, quyền đọc app từ `AppStore` và `AppShell` có phiên đăng nhập. Cần review cách nối dependency và dùng menu chung cho Evaluation và báo cáo app. Sau đó kiểm tra 401/403/404, thu hồi chia sẻ và cách ly hai app với token F02 trên checkout tích hợp.
- **T036:** F03 `bc7c462` có `get_candidate_snapshot` và lịch sử giá theo `effective_from`. Cần thống nhất fingerprint bao phủ model/provider revision, prompt và safety/PII, cùng cách ghim snapshot baseline và phiên bản giá theo UTC dispatch. Contract `GateEvidenceProvider` với F03 được review riêng ở T040.

Đã kiểm tra các commit trên origin trong đợt duyệt T033. Các nhánh F02/F03 được fetch để đọc và chưa được merge. Đợt này chỉ cập nhật tài liệu, giữ kết quả kiểm thử T033 phía trên.

## T035 — Tích hợp F02, đã duyệt UI

Đã triển khai trên `codex/f05-f02-integration`, ghép F05 `6a81143` với F02 `0b483da`. F05 sử dụng phiên Bearer do F02 cấp. Quyền đọc app được lấy lại từ F02 cho từng request; Engineer cần thêm chia sẻ còn hiệu lực của báo cáo. Trang Evaluation dùng AppShell và menu chỉ xuất hiện cho Platform Admin. Link báo cáo mở lại đúng địa chỉ sau khi đăng nhập. Báo cáo app dùng layout chung, giữ các bảng và bộ lọc đã duyệt ở T033.

| Kiểm tra | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **287 passed**. Ba test mới vào app chính, đăng nhập qua `/api/v1/auth/login` với Admin và hai Engineer ở hai app khác nhau. Bao phủ 401, 403, 404 cùng nội dung an toàn, bỏ membership F02 và thu hồi share F05. Kiểm report, danh sách case, chi tiết và export; app còn quyền vẫn đọc được. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | Đạt. |
| `npm.cmd run lint`, `npm.cmd run build`, `npm.cmd run test:evaluations` | Đạt ở worktree tích hợp. Sáu test typed client đạt. |
| Chromium, 1440 px và 390 px | Admin đăng nhập và chia sẻ benchmark cho hai app. Mỗi Engineer đăng nhập từ link báo cáo, chỉ xem được app mình, mở link app kia nhận cùng thông báo 404. Engineer A tải JSON có đúng phạm vi, truy cập thẳng Evaluation bị chặn. Sau khi Admin thu hồi A qua API, lần export tiếp theo xóa dữ liệu đang hiển thị và báo 404. Trang Engineer không tràn ngang ở 390 px. |

Luồng thử dùng tài khoản F02 và AppStore in-memory. Dataset, snapshot, execution và clock vẫn là fixture, không gọi provider. Phiên bản tích hợp dùng cùng API origin cho phiên F02 và request F05. Ngày 18/11/2026, người giao việc xác nhận tiếp tục sau khi xem preview AppShell tích hợp theo [quy trình UI](../../client/AGENTS.md). [Cách chạy lại](quickstart.md#preview-dashboard-tích-hợp-f02)

## T036 — Đầu vào F03 còn chờ xác nhận

Đối chiếu `origin/feature/f03-model-policy` tại `0e0f51f` ngày 18/11/2026. Implementation F03 từ `bc7c462` cung cấp `get_candidate_snapshot(version)` độc lập với active policy. `CatalogService.list_models(actor)` cho Admin đọc `Model.id` và `prices[]` gồm `effective_from`, `price_in` và `price_out`, đơn vị USD/triệu token. Snapshot policy ghim mức giá tại lúc tạo. T036 cần snapshot lịch sử giá để tính theo thời điểm UTC của mỗi dispatch.

- F03/F01 cần chốt nguồn và schema canonical cho model/provider revision, classifier/router, prompt/template, sampling/retry và safety/PII. `config_hash` hiện có chưa ghim đủ các trường này để từ chối evidence cũ khi chúng đổi.
- Cần xác nhận nguồn snapshot Fixed Model và cách ánh xạ scope global của F03 vào app scope đã được resolve cho run F05.
- Cần xác nhận cổng đọc lịch sử giá bất biến cho cả hai chiến lược và các lượt classifier/fallback, khóa model/revision và version để đối chiếu khi audit. Chốt việc bắt buộc timezone ở `PriceInput.effective_from` và chuẩn hóa UTC. F05 áp giá trên khoảng từ `effective_from` đến trước mốc kế tiếp. Thiếu giá giữ là thiếu coverage theo hợp đồng F05.

T036 còn mở. Chạy lại pytest cho test_evaluations.py, test_evaluation_consumers.py và test_evaluation_metrics.py đạt 45 test, bao gồm binding và chi phí bằng fixture. [Hợp đồng F03/F01](contracts/integration.md#f01f03--f05-execution)

## Nghiệm thu T024–T029

Xác minh lại ngày 17/11/2026 theo yêu cầu tiếp tục cùng phạm vi: sáu task T024–T029 vẫn đã hoàn thành; không phát sinh thay đổi code. Chạy lại `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_reports.py tests/test_services/test_evaluation_quality.py tests/test_api/test_evaluations.py -q` đạt **28 passed** trong 1,69 giây; `.venv/Scripts/python.exe -m pytest tests/ -v` đạt **239 passed** trong 12,70 giây. Ruff và `git diff --check` tiếp tục đạt. Không có extension hook; tiếp tục dừng trước T030.

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_reports.py tests/test_services/test_evaluation_quality.py tests/test_api/test_evaluations.py -v` | **28 passed**, 1,08 giây. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **239 passed**, 11,09 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt. |

T024 viết test report/query/share trước schema/service. T025 thêm grant theo report/app và metadata projection. T026 nhóm task/difficulty/actual model, giữ mẫu số và coverage sau khi lọc. T027 thêm API cases/detail/export, share/revoke và app projection. T028 thêm quality observation/policy/model binding có validation. T029 thêm publication HTTP, resolver và consumer tests F04.

| Tình huống | Kết quả |
| --- | --- |
| Hai app | Engineer A có app A và report grant A chỉ nhận 2 case mỗi strategy; không có app B, dev_3/dev_4 hoặc cấu hình hiệu lực toàn hệ thống trong report/export/cases. Engineer B không đọc A. Ngoài quyền và case không tồn tại cùng 404. |
| Share/revoke | Share lặp trả cùng grant, revoke ngừng GET/export/lookup. Share lại cấp generation mới; publication gắn grant cũ tiếp tục bị chặn tới khi Admin công bố lại. Report lịch sử bất biến. Pending/unknown app không share được. |
| Filters/cursor | Task/model/outcome/strategy và difficulty dùng trên tập case đã scope. Cursor dùng created_at cùng case/strategy/repetition để phân định timestamp trùng; dùng cursor khác phạm vi không mở quyền. Query cố truyền application_id khác bị từ chối 422. |
| Nhóm và N/A | App B/router/summary thiếu latency trả p95 null, coverage 0/1. Cửa sổ rỗng có quality/cost/latency/success_rate null. Insight chỉ chọn metric có số đo và case/request refs hỗ trợ; không áp ngưỡng production. |
| Final model và billing | App A/router: balanced có 2 final responses, quality 0,5. Strong có 0 final responses/quality null, nhưng nhận timeout + classifier cost 0,000975 USD. Balanced nhận 0,0042 USD. Tổng model-attributed cost bằng 0,005175 USD. |
| Quality provenance | App A/balanced/router score 0,5, coverage 2/2; source là observation ID tra được theo quyền. Không tạo observation router cho strong chỉ có timeout/classifier. Sai rubric/model revision/hash, thiếu coverage hoặc hết hạn không xuất QualityScore. |
| Không trộn nguồn | Khi hai strategy cùng gọi strong nhưng score 1 và 0, policy chọn strategy trả đúng 1 hoặc 0. Nhiều run chọn publication hợp lệ mới nhất, không trung bình các run hoặc rubric. Điểm 0 giữ nguyên; score null/coverage 0 vẫn lưu provenance và không projection. |
| Consumer F04 | Resolver trả đúng bốn field QualityScore hiện có. `metrics_by_model` nhận quality cho balanced, strong giữ N/A. Revoke share làm tất cả projection quality của app đó ngừng xuất. Không thay schema/API vận hành F04. |
| Held-out | Management cases/detail/export bỏ messages/reference/response và input hash riêng từng case. Mặc định từ chối chia sẻ held-out khi D07 chưa chốt; quality publication held-out luôn bị từ chối. |
| HTTP | Missing auth 401, Engineer mutation 403, publication cần grant active và policy server. Publish lặp cùng provenance/grant trả observation cũ. Client không truyền score hoặc policy tự tạo qua body. |

Policies thử `quality_router_fixture_v1` và `quality_fixed_fixture_v1` do fixture server nạp: cùng rubric fixture, đúng strategy, source fixture, coverage 100%, tối thiểu 1 final-response measurement, TTL một giờ từ completed_at, chọn run hợp lệ mới nhất. Đây là tham số thử D08, không phải quyết định production. Khi chưa có fingerprint model từ F03, fixture hash chỉ bao phủ model_id/revision; nguồn thật cần fingerprint do server cấp.

Không gọi provider thật. Không đổi frontend hoặc API vận hành F04; không chạy frontend lint/build và chưa xác minh CI Python 3.11. Repo/grant/publication lưu memory. F02/F03/G1 thật và kết nối resolver vào nguồn F04 thuộc T035/T036/T038/T041; T030 trở đi giữ mở. Cảnh báo pytest-asyncio về loop scope hiện có vẫn xuất hiện.

## Nghiệm thu T019–T023

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_gate.py tests/test_services/test_evaluation_consumers.py tests/test_api/test_evaluations.py tests/test_eval_scripts.py -v` | **52 passed**, 8,50 giây. |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **222 passed**, 9,11 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt. |

T019 viết các test gate trước schema/logic. T020 bổ sung GateCheck/GateEvaluation/GateBinding/GateEvidence có validation cho PASS, coverage, số hữu hạn và provenance. T021 tính sáu check từ case measurements đã ghim và commit report/evidence/status trong cùng transaction memory. T022 thêm tạo/approve rubric và criteria, giữ timestamp duyệt ở server và từ chối sửa version đã duyệt. T023 cung cấp `GateResolver.resolve_gate(evaluation_run_id, expected_binding, now_utc)` cùng consumer double F03.

| Tình huống | Bằng chứng kiểm tra |
| --- | --- |
| PASS | 4/4 case held-out: quality 1, delta 0, cost 0,005 USD, p95 1.000 ms, success 1, safety violations 0. Sáu check pass. |
| FAIL | Một response sai: quality 0,75, delta −0,25; gate fail. Khi vừa vi phạm quality vừa thiếu latency, check thiếu vẫn được giữ. Safety violation đã đo được cũng fail khi còn một safety sample thiếu. |
| Thiếu dữ liệu | Bỏ quality/cost/latency/safety: không PASS; coverage và reason được giữ. Scenario thiếu latency có 3/4 sample. |
| Min samples/approval | Đếm case khác nhau, repetitions không tăng số case độc lập. Criteria draft hoặc approved từ lúc started_at trở đi không tạo PASS; admission từ chối split sai/criteria thiếu. |
| Binding | Thay riêng prompt/safety/classifier/model revision làm mismatch. Kiểm policy version, sampling settings, app scope, held-out version/hash, baseline revision/hash, rubric/scorer/calibration, criteria version/hash. |
| Thời hạn/thu hồi | Chấp nhận tại completed_at và trước valid_until một microsecond; từ chối ngay tại valid_until, trước completed_at hoặc sau revoke. Revoke lặp giữ timestamp đầu; report đã hoàn tất giữ nguyên. |
| Transaction/lifecycle | Lỗi tại evidence publish rollback cả evidence/report/completed; checkpoints được dùng lại, không gọi lại execution đã có result. Pending/failed/benchmark không cấp evidence. |
| F03 | Port chỉ đọc; fixture PASS bị production context từ chối. Live-source double thử activate/rollback: Admin và confirm vẫn bắt buộc, sai/hết hạn/thu hồi không đổi active. Đây là contract test, chưa nối module F03 thật. |
| API/CLI | Admin-only create/approve/run, version approved bất biến, judge cần calibration từ registry server. Tạo → duyệt → chạy bằng version mới đạt. API không trả prompt/reference/response held-out. CLI strict trả 0/1/1 cho pass/fail/insufficient_data; artifact held-out bỏ response. |

Execution/scorer/price/clock vẫn là fixture; **0 provider calls thật**. Fixture clock tiến một microsecond mỗi lần đọc và tiến theo latency script, bảo đảm thứ tự approval/start mà không sleep. TTL thử là một giờ. `eligible_for_production=false` cho mọi run thật sự được harness này tạo ra. Live-source double chỉ nằm trong test, không bật live execution hoặc eligibility từ HTTP body.

Lệnh regression trong [quickstart](quickstart.md) hiện chạy được. Dùng thêm `--fixture-scenario fail` hoặc `--fixture-scenario insufficient_data` để kiểm nhánh strict. T024 trở đi, F03/F01/F02/G1 thật và các quyết định production vẫn ngoài đợt này. Cảnh báo pytest-asyncio về loop scope hiện có vẫn xuất hiện; chưa chạy CI Python 3.11 hoặc provider thật. Không thay frontend nên không chạy frontend lint/build.

## Kết quả kiểm thử mốc T001–T018

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest tests/ -v` | **178 passed**, 7,21 giây; Python 3.12.2, Windows. |
| `.venv/Scripts/python.exe -m ruff check src/ tests/ eval/run_routing_eval.py` | **All checks passed**. |
| `git diff --check` | Đạt sau dọn dòng trắng cuối file. |

Kiểm tra gồm dataset canonical SHA-256/Decimal/Unicode, version bất biến và rollback publish, import F05/legacy tường minh, cross-split input/lineage, metadata held-out, quyền 401/403, paired execution và scope trước dispatch, snapshot history, idempotency theo actor, zero/null/coverage, giá theo UTC dispatch, classifier/fallback billing, scorer error, timeout/cancelled, claim đồng thời, checkpoint/re-delivery và atomic report publish.

Có cảnh báo cấu hình `asyncio_default_fixture_loop_scope` từ pytest-asyncio hiện có. Không thay cấu hình test chung trong phạm vi này. Không sửa agent hoặc frontend, không chạy UI lint/build; chưa xác minh Python 3.11 CI.

## Demo CLI

```powershell
.venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir <output-dir>
```

Exit 0, run `eval_1051d68940514056979450a6737c804f`, completed. Artifact theo run ID gồm `report.json` và `cases.json`; không ghi đè report prototype. Chạy lại tạo run/artifact khác.

## Demo API HTTP loopback

Chạy `.venv/Scripts/python.exe -m tests.fixtures.f05.preview`, bind `127.0.0.1:8015`; dùng identity Admin thử được inject riêng. POST `/api/v1/admin/evaluations/runs` trả **202/pending**, GET sau worker trả **200/completed**, progress **4/4 pairs**. Gửi lại cùng key/body nhận cùng run ID; khác body trả **409**. Thiếu auth trả **401**, Engineer chạy benchmark trả **403**. Summary CLI/API bằng nhau. Đã dừng preview sau demo. Cách gọi có thể lặp lại trong [quickstart](quickstart.md).

## Số đo fixture

Development có 4 case, 2 app, 2 strategy, 1 repetition: **8 result, 10 billed-call records**. Một logical execution router có fallback, một provider error, một quality/usage/cost/latency đo bằng 0, một result thiếu latency. Clock được điều khiển, không sleep theo latency giả lập.

| Strategy | Quality (coverage) | Execution cost USD (case coverage) | p50 / p95 ms (coverage) | Success |
| --- | --- | --- | --- | --- |
| Fixed Model | 1,0 (4/4) | 0,00540 (4/4) | 1.000 / 1.000 (4/4) | 4/4 |
| Intelligent Routing | 0,666667 (3/4) | 0,005495, tổng phần đo được (3/4) | 120 / 11.620 (3/4) | 3/4 |

Router có cost-call coverage 5/6; một call xảy ra trước thời điểm có giá nên case cost giữ null. Fallback đầy đủ là 0,005175 USD, gồm timeout 0,0009 + response 0,0042 + classifier 0,000075. Case ở đúng mốc giá mới có cost 0,00032 USD. Paired quality delta −0,333333 trên 3/4 cặp. Quality error null; quality 0 được giữ trong trung bình. Judge cost null vì scorer rule không thực hiện billed judge call.

Mọi execution/scorer/price/clock dùng fixture. Provider calls thật **0**, chi phí provider thật **0**. Số đo trên là dữ liệu tổng hợp phục vụ kiểm tra pipeline.

## Giới hạn tại mốc T001–T018

Repository/job/artifact là memory/local fixture; auth F02, F01 eval execution, F03 catalog/giá và G1 persistence/worker thuộc các task tích hợp. Main app đã đăng ký router dưới `/api/v1`, dependency mặc định không bật credential fixture. Preview auth tách khỏi main app.

Tại mốc T001–T018, MVP chỉ nhận benchmark development với profile fixture tin cậy; gate/CLI regression được bổ sung ở đợt T019–T023 nêu trên. Sharing/quality F04 bắt đầu T024; production judge/provider và UI có task riêng. Benchmark tiếp tục trả regression/valid_until null và eligible_for_production false. Live execution chưa được expose.

Report lưu frozen snapshot/config/settings/price versions và case result giữ model revision, rubric/source, price hash. Bảo vệ dữ liệu fixture gồm mask email/key/credential và giới hạn response artifact; policy dữ liệu/provider thật vẫn cần D07 và F01. Các ngưỡng fixture không được áp dụng thành tiêu chí production.
