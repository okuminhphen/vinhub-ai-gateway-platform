---
description: "Danh sách triển khai F04 Observability & Monitoring"
---

# Tasks — F04 Observability & Monitoring

**Đầu vào** — [Spec F04](spec.md) · [Plan F04](plan.md) · [Hợp đồng giữa các nhóm](../001-aip-01-gateway/feature-map.md) · [System Contracts §3.4](../../docs/Contracts.md#34-f04--monitoring--trace) · [Thiết kế PostgreSQL](../../docs/Database_Design.md)

**Cách đọc** — **Fixture** có thể hoàn thành với trace mẫu, danh tính/quyền, giá và dữ liệu đánh giá thử. **Tích hợp** cần hợp đồng hoặc dịch vụ dùng chung đã sẵn sàng. **Production** cần quyết định còn mở trong plan. [P] đánh dấu các task có thể giao song song sau khi đủ phụ thuộc và không sửa cùng tệp. Mỗi task có điều kiện kiểm tra để bàn giao riêng.

## Phase 1 — Setup

- [X] T001 **Fixture.** Tạo bộ dữ liệu tổng hợp theo §3.4 trong `tests/fixtures/f04_traces.json` và fixture nạp dữ liệu trong `tests/conftest.py`. Có hai app, hai model, Engineer A/B, Admin và caller chưa xác thực, success, error, fallback, retry cùng model, cancelled, mốc đổi giá và ca thiếu số đo. **Trước** — Không có. **Kiểm tra** — Fixture fallback có đúng một request, hai attempt và hai bộ usage 120/470 token, cost lần lượt 0.0009/0.0042 USD. App B có dữ liệu khác A để phát hiện rò rỉ.

## Phase 2 — Nền tảng thu trace

- [X] T002 **Fixture.** Định nghĩa kiểu nội bộ RequestTrace và RequestAttempt trong `src/models/observability.py`. Dùng request ID, app ID, mốc UTC, ms, USD, model ưu tiên/model trả kết quả, phiên bản policy, classification easy/medium/hard, fallback và mã lỗi an toàn. Request nhận success/error/cancelled. Attempt nhận success/timeout/error/cancelled, số thứ tự từ 1, chỉ gồm lượt đã dispatch. Giữ null của trường chưa đo hoặc chưa thực hiện. **Trước** — T001. **Kiểm tra** — Parse các trace mẫu và từ chối trạng thái, thứ tự hoặc đơn vị không hợp lệ.
- [X] T003 [P] **Fixture.** Viết test lưu trace trong `tests/test_services/test_observability_ingest.py`. Bao phủ ghi nguyên tử, lỗi ghi attempt, gửi lặp cùng ID, xung đột cùng ID, cancelled và lọc metadata. **Trước** — T002. **Kiểm tra** — Test bắt được request mồ côi, trùng số liệu và rò prompt, response, key, PII hoặc lỗi provider thô.
- [X] T004 [P] **Fixture.** Xây quy tắc phạm vi đọc/ghi trong `src/services/observability_access.py` với test `tests/test_services/test_observability_access.py`. Nhận vai trò và app scope đã xác thực từ dependency có thể thay bằng fixture. Xác định tập app được phép trước thao tác đọc. Chỉ Admin quản trị ngưỡng hoặc xem cảnh báo hệ thống. **Trước** — T001, T002. **Kiểm tra** — Engineer A/B chỉ nhận scope của mình, Admin có scope hệ thống, scope client tự khai không mở rộng quyền.
- [X] T005 **Fixture.** Triển khai đầu nhận trace và giao diện kho lưu trong `src/services/observability.py`, với kho giả lập cho bộ thử. Lọc metadata theo allowlist trước lưu, lưu request và attempts theo một thao tác nguyên tử, bỏ qua bản ghi giống hệt đã có và từ chối bản xung đột. **Trước** — T002, T003. **Kiểm tra** — Chạy `python -m pytest tests/test_services/test_observability_ingest.py -v`. Kiểm tra giao dịch PostgreSQL ở T025.

## Phase 3 — US1 Theo dõi metrics theo app và model (P1)

**Kết quả** — Có API tổng quan và breakdown theo model. Màn Overview hoàn tất ở T018.

**Kiểm thử độc lập** — Fixture hai app, hai model và hai thời điểm giá cho kết quả tính trước. Engineer nhìn đúng tổng của app mình, Admin thấy tổng cả hai.

### Test

- [X] T006 [P] [US1] **Fixture.** Viết test tính số liệu trong `tests/test_services/test_observability_metrics.py`. Kiểm tra fallback chỉ đếm một request, quy attempt về đúng model, giá ngay trước và tại mốc đổi, latency mẫu p50/p95, tổng/trung bình chi phí, chất lượng có nguồn, cửa sổ rỗng, số 0 và dữ liệu thiếu/bao phủ một phần. **Trước** — T005. **Kiểm tra** — Fixture fallback kỳ vọng 590 token, 0.0051 USD, hai attempt và một request. Test phát hiện lỗi mẫu số hoặc gán thiếu dữ liệu thành 0.
- [X] T007 [P] [US1] **Fixture.** Viết test hợp đồng cho GET `/api/v1/metrics/summary` và `/api/v1/metrics/by-model` trong `tests/test_api/test_observability_metrics.py`. **Trước** — T004, T005. **Kiểm tra** — Không truyền app filter vẫn chỉ thấy app trong quyền; ép app ngoài quyền trả 404; Admin thấy A+B; thiếu xác thực trả 401; lọc model/thời gian không làm lộ số tổng của app khác.

### Triển khai

- [X] T008 [US1] **Fixture.** Tính estimated cost theo model thực gọi và giá input/output hiệu lực tại `dispatched_at` bằng Decimal trong `src/services/observability.py`. Giá hoặc usage thiếu cho số đo null, số đo 0 giữ nguyên. Giữ usage cấp trace là usage của attempt trả kết quả và chỉ có tổng cost cấp trace khi đủ số đo. **Trước** — T005, T006. **Kiểm tra** — Qua nhóm test mốc đổi giá, fallback và giá trị thiếu trong T006.
- [X] T009 [US1] **Fixture.** Tổng hợp số request, tỷ lệ success/error/fallback, cancelled, token, cost, trung bình và p50/p95 nearest-rank, phân bố theo model trả kết quả và breakdown theo model trong `src/services/observability.py`. Lọc scope trước tổng hợp, dùng khoảng UTC nửa mở, tách request phân biệt khỏi attempt. Trả độ bao phủ và điểm chất lượng có nguồn/phạm vi phù hợp khi fixture cung cấp. **Trước** — T004, T006, T008. **Kiểm tra** — Qua toàn bộ test T006, kể cả cùng một request có nhiều attempt và latency theo hai cấp.
- [X] T010 [US1] **Fixture.** Nối hai endpoint metrics vào `src/api/observability.py` và đăng ký router trong `src/main.py` sau khi thống nhất vị trí đăng ký chung. Response theo §3.4, giá dạng chuỗi thập phân và số đo thiếu dùng null. **Trước** — T007, T009. **Kiểm tra** — Chạy `python -m pytest tests/test_api/test_observability_metrics.py -v`.

## Phase 4 — US2 Truy vết kết quả routing (P1)

**Kết quả** — Đọc được lịch sử và chi tiết theo mã request. Màn Request Traces hoàn tất ở T019.

**Kiểm thử độc lập** — Seed trace success, lỗi và fallback. Mở đúng mã để xem thứ tự lượt, policy và số liệu. Trace ngoài quyền và trace không tồn tại có cùng phản hồi 404.

### Test

- [X] T011 [P] [US2] **Fixture.** Viết test hợp đồng GET `/api/v1/requests` và `/api/v1/requests/{request_id}` trong `tests/test_api/test_observability_traces.py`. **Trước** — T004, T005. **Kiểm tra** — Trace fallback khớp thứ tự và metadata, app B trả 404 khi Engineer A xem trực tiếp hoặc ép filter. Cursor lấy từ B hoặc Admin không mở rộng quyền. Admin đọc được hai app và caller chưa xác thực nhận 401.
- [X] T012 [P] [US2] **Fixture.** Viết test truy vấn trong `tests/test_services/test_observability_queries.py`. **Trước** — T004, T005. **Kiểm tra** — Lọc đúng theo thời gian/app/model/status, phân trang ổn định khi nhiều request trùng timestamp, không nhân đôi rows vì retry/fallback và không trả metadata ngoài allowlist.

### Triển khai

- [X] T013 [US2] **Fixture.** Triển khai history và lookup trace có scope trong `src/services/observability.py`. Lọc trước lookup, phân trang theo cặp `(created_at, id)` giảm dần và áp dụng lại filter/quyền ở mỗi trang. Trả attempts theo thứ tự và giữ trường thiếu là null. **Trước** — T004, T008, T009, T012. **Kiểm tra** — Chạy test T012 và đối chiếu fallback với §3.4.
- [X] T014 [US2] **Fixture.** Nối routes history/detail trong `src/api/observability.py` theo contract `items/next_cursor` và 404 giống nhau khi thiếu trace hoặc ngoài quyền. **Trước** — T010, T011, T013. **Kiểm tra** — Chạy `python -m pytest tests/test_api/test_observability_traces.py -v`.

## Phase 5 — Dashboard với fixture · Hoàn tất US1 và US2

- [X] T015 [US1] **Fixture.** Đưa 2–3 phương án preview Overview và hướng liên kết sang Request Traces theo S1/S4, trình bày trong `specs/005-f04-observability-monitoring/ui-preview.md`. Dùng dữ liệu hai app và bố cục tham chiếu trong `client/AGENTS.md`. **Trước** — T010, T014. **Kiểm tra** — Người giao việc chọn phương án trước khi triển khai đầy đủ theo quy trình duyệt UI.
- [X] T016 [US1] **Fixture.** Thêm client HTTP có kiểu cho metrics/history/detail ở `client/src/lib/observability.ts`. Dùng cùng response contract cho dữ liệu mẫu và API, xử lý trường null và ánh xạ mã request vào chi tiết. **Trước** — T010, T014. **Kiểm tra** — Đối chiếu responses thành công, rỗng, thiếu số đo và 404 với fixture API.
- [X] T017 [US1] **Fixture.** Dựng Overview tại `client/src/app/overview/page.tsx` theo phương án đã chọn. Có KPI, chuỗi thời gian, phân bố model, filters và request gần đây. **Trước** — T015, T016. **Kiểm tra** — Preview bằng Admin/Engineer, đổi filter và đối chiếu KPI với fixture, kiểm tra rỗng/N/A/độ bao phủ.
- [X] T018 [US1] **Fixture.** Nối Overview với API đã kiểm quyền tại `client/src/app/overview/page.tsx` và gửi preview để duyệt. **Trước** — T017. **Kiểm tra** — Dùng trình duyệt so sánh KPI A/B/A+B với API và nhận xác nhận UI.
- [X] T019 [US2] **Fixture.** Dựng Request Traces ở `client/src/app/requests/page.tsx`, có filters, phân trang, chi tiết timeline và đường mở bằng mã request từ link Playground mẫu. **Trước** — T015, T016, T018. **Kiểm tra** — Preview success/error/fallback, ngoài quyền và dữ liệu thiếu với hai vai trò, nhận xác nhận UI.

## Phase 6 — US3 Cảnh báo vượt ngưỡng (P2)

**Kết quả** — Admin quản lý ngưỡng và Dashboard hiển thị cảnh báo theo phạm vi.

**Kiểm thử độc lập** — Clock giả lập hai cửa sổ đo cho tổng chi phí và p95 latency. Chỉ tạo một cảnh báo khi đủ số đo và vượt ngưỡng, đọc theo đúng app.

### Test

- [X] T020 [P] [US3] **Fixture.** Viết test bộ đánh giá ở `tests/test_services/test_observability_alerts.py`. **Trước** — T009, T018, T019. **Kiểm tra** — Dưới/bằng/trên ngưỡng cho cả hai chỉ số, cửa sổ UTC 1 giờ/24 giờ, dữ liệu rỗng hoặc thiếu, chạy lại không trùng, đổi cấu hình hoặc tắt ngưỡng.
- [X] T021 [P] [US3] **Fixture.** Viết test hợp đồng GET/POST `/api/v1/admin/alert-thresholds`, PATCH `/api/v1/admin/alert-thresholds/{id}` và GET `/api/v1/alerts` trong `tests/test_api/test_observability_alerts.py`. **Trước** — T004, T018, T019. **Kiểm tra** — Admin tạo/chỉnh/tắt được, Engineer quản trị nhận 403, app ngoài quyền nhận 404 khi chỉ rõ app, danh sách Engineer chỉ chứa cảnh báo app được cấp và bỏ cảnh báo toàn hệ thống.

### Triển khai

- [X] T022 [US3] **Fixture.** Tạo kiểu alert/threshold trong `src/models/observability.py` và bộ đánh giá trong `src/services/observability.py`. Ngưỡng dương, USD hoặc ms theo chỉ số, phạm vi app/hệ thống, cửa sổ, trạng thái và phiên bản. Dùng cửa sổ đã đóng, cấu hình ở đầu cửa sổ, dữ liệu đủ và so sánh lớn hơn. Khóa chống trùng theo phiên bản ngưỡng và đầu cửa sổ. **Trước** — T020, T021. **Kiểm tra** — Chạy `python -m pytest tests/test_services/test_observability_alerts.py -v`.
- [X] T023 [US3] **Fixture.** Thêm routes quản lý ngưỡng và đọc cảnh báo ở `src/api/observability.py`. Áp dụng auth/app scope trước truy vấn, kiểm tra role Admin khi ghi và giữ snapshot ngưỡng đã phát. **Trước** — T021, T022. **Kiểm tra** — Chạy `python -m pytest tests/test_api/test_observability_alerts.py -v`.
- [X] T024 [US3] **Fixture.** Thêm danh sách cảnh báo và thao tác ngưỡng dành cho Admin vào `client/src/app/overview/page.tsx`, nối các API ở `client/src/lib/observability.ts`. **Trước** — T018, T023. **Kiểm tra** — Preview cho hai vai trò, xác nhận scope, số đo/ngưỡng/đơn vị/mốc thời gian và trạng thái rỗng. Nhận xác nhận UI theo `client/AGENTS.md`.

## Phase 7 — Tích hợp dùng chung và nghiệm thu

Thực hiện T031 sau T023, T025 và T030 của F04, rồi T032 sau T031. Hai phần này có thể triển khai song song với việc F01/F03 nối provider và catalog. Cùng F01 T022 xác nhận request ID trên Playground mở đúng trace PostgreSQL, kể cả khi chưa có giá. T027 cần lịch sử giá từ F03, T029 cần nguồn quality từ F05. T028 và T033 vẫn cần nghiệm thu luồng G1 đầy đủ. [Mốc tích hợp chung](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật)

- [X] T025 **Tích hợp.** Nối kho trace/attempt với PostgreSQL qua `TraceStore` theo `docs/Database_Design.md`. Dùng migration chung trong `migrations/` với FK app/model/policy. **Kiểm tra** — `tests/test_services/test_observability_postgres.py` xác nhận khóa duy nhất, rollback request khi lỗi attempt, dedup và cursor theo app trên PostgreSQL 16.
- [X] T026 **Tích hợp.** Thay auth fixture bằng dependency F02 trong `src/api/observability.py` và nối shell/navigation chung của F02 tại `client/src/app/(dashboard)/layout.tsx` và `client/src/components/AppShell.tsx`. **Trước** — T014, T019, T023, T024 và F02 cung cấp app context/shell. **Kiểm tra** — Chạy lại bộ test 401/403/404 với token và grants thử do F02 cấp, xác nhận Engineer A không thấy app B qua API hoặc UI.
- [X] T027 **Tích hợp.** Nối bảng giá phiên bản F03 ở `src/services/observability.py` và mở rộng test `tests/test_services/test_observability_metrics.py`. **Trước** — T008, T009, T025 và F03 chốt model ID, đơn vị, khoảng hiệu lực. **Kiểm tra** — Giá trước/tại mốc đổi khớp, giá hoặc usage thiếu giữ null, không áp giá mới cho attempt cũ. **Bằng chứng** — `PostgresVersionedPricing`, ca `before`/`at`/`NULL` trong `tests/postgres/test_observability_postgres.py`. [Validation](validation.md)
- [X] T028 **Tích hợp.** Nối Gateway F01 vào đầu nhận F04 ở `src/services/observability.py` sau khi hai bên chốt schema, thứ tự ghi và lỗi ghi. Dùng test mới `tests/test_api/test_observability_gateway.py`. **Trước** — T025, T026, T027 và F01 phát trace G1 đã lọc. **Kiểm tra** — Với Gateway/Playground, cùng ID trong response/header mở đúng trace ngay sau kết quả, kiểm tra success/error/fallback/cancelled, cùng app scope và không có dữ liệu nhạy cảm. **Bằng chứng** — Ca success, provider error, timeout → fallback và cancelled trên PostgreSQL, cùng các request live Gateway/Playground ngày 23/11 trong [validation](validation.md).
- [X] T029 **Tích hợp.** Ghép nguồn quality F05 vào breakdown ở `src/services/observability.py`, kiểm tra trong `tests/test_services/test_observability_metrics.py`. **Trước** — T009, T027 và F05 cung cấp khóa ghép, nguồn và phạm vi. **Kiểm tra** — Chỉ hiện điểm có nguồn đúng model/app và quyền, còn thiếu nguồn giữ null và UI hiện N/A. **Bằng chứng** — `PostgresQualityStore.list_active`, ca `test_t029_*` trong `tests/postgres/test_observability_postgres.py`. Chính sách công bố production D08 vẫn thuộc F05 T041.
- [X] T030 **Production.** Chốt policy lưu trữ và chạy cảnh báo trong `specs/005-f04-observability-monitoring/plan.md` trước khi bật trên dữ liệu thật. Ghi quyết định về retention trace/cảnh báo, backup, cửa sổ, quy tắc đủ dữ liệu và thời gian chờ dữ liệu muộn. **Trước** — T022 và team xác nhận. **Kiểm tra** — Có quyết định cụ thể cho từng mục đang mở, đối chiếu đề xuất 30 ngày và 1 giờ/24 giờ với giá trị đã duyệt.
- [X] T031 **Tích hợp.** Lưu bền vững ngưỡng/cảnh báo và nối job đánh giá cửa sổ theo quyết định đã duyệt trong `src/services/observability.py` và migration chung G1. Thêm ca job trong `tests/test_services/test_observability_alerts.py`. **Trước** — T023, T025, T030. **Kiểm tra** — Chỉ xử lý cửa sổ đủ dữ liệu, thử dữ liệu đến muộn theo quy tắc đã duyệt và chạy lại không nhân bản cảnh báo. **Bằng chứng** — `migrations/005_f04_alerts.sql`, `PostgresAlertMonitor` có checkpoint chạy bù, ca `test_t031_*` trên PostgreSQL. Lịch chạy định kỳ `scripts/run_f04_jobs.py` thuộc bước triển khai.
- [X] T032 **Tích hợp.** Áp dụng retention đã duyệt cho trace/attempt và cảnh báo. Thêm ca lưu trữ và dọn dữ liệu hết hạn trong `tests/test_services/test_observability_postgres.py`. **Trước** — T025, T030, T031. **Kiểm tra** — Trên database thử, xóa trace hết hạn cùng attempts, giữ trace còn hạn và kiểm tra hạn lưu cảnh báo theo cấu hình. **Bằng chứng** — `purge_expired()` 30 ngày, cascade attempts và giữ phiên bản ngưỡng trong `tests/postgres/test_observability_postgres.py`. Lịch chạy định kỳ thuộc bước triển khai.
- [ ] T033 **Tích hợp.** Test, lint/build và luồng live API đã ghi trong [validation](validation.md). Dashboard fixture 30/11 xác nhận Admin và Engineer được cấp app đọc cùng trace, Engineer ngoài scope nhận 404. [Ảnh và request ID](../../docs/g1/acceptance.md#phiên-trình-duyệt-f04--fixture) Stack dev đã kiểm Quality N/A theo ba phiên. Còn chờ điểm D08 hợp lệ để kiểm nhãn nguồn và cặp key cho Langfuse staging. [Biên bản Quality dev](validation.md#t033--quality-theo-quyền-trên-backend-dev) [Biên bản nghiệm thu](../../docs/g1/acceptance.md)

- [X] T034 [US2] Nối KPI lỗi/fallback với Request Traces và thêm bộ lọc lỗi ở cấp request và attempt. Kiểm thử ca OpenAI timeout rồi Gemini thành công, giữ bộ lọc và quyền app khi phân trang.

## Dependencies & Execution Order

- **Thu trace mẫu** — T001–T005 mở đường cho US1 và US2.
- **Truy vấn theo quyền** — Hoàn tất metrics T010 và lịch sử/trace T014 trước khi duyệt Dashboard T015.
- **Dashboard** — T015–T019 đưa US1 và US2 lên giao diện bằng fixture. US3 dùng số liệu của US1 và Dashboard đã duyệt.
- **Tích hợp chung** — PostgreSQL và app context mở đường cho Gateway thật. Giá F03 và quality F05 được đối chiếu với các test đã chạy bằng fixture. Quyết định production mở đường cho lưu cảnh báo và retention.

### Parallel Opportunities

| Sau khi có | Có thể giao riêng |
| --- | --- |
| T002 | T003 kiểm tra thu trace và T004 làm quy tắc quyền, ở các tệp khác nhau. |
| T004 và T005 | T006/T007 soạn test metrics và T011/T012 soạn test truy vết. |
| T018 và T019 | T020 kiểm tra logic cảnh báo và T021 kiểm tra hợp đồng HTTP. |

## Implementation Strategy

MVP dùng trace mẫu để demo Overview theo quyền và Request Traces với một request fallback. Đối chiếu số liệu và test ngoài quyền trước khi thêm cảnh báo. Sau đó dùng fixture để nghiệm thu dưới/bằng/trên ngưỡng, rồi nối lần lượt các nguồn dùng chung theo điều kiện từng task. Mỗi lượt có thể giao một mã task kèm các phụ thuộc đã hoàn thành.

## Trạng thái kiểm chứng

- **T010 và T014** — Đã đăng ký router dưới `/api/v1` trong `src/main.py` theo vị trí đã xác nhận. 14 ca HTTP đạt qua app chính với fixture, gồm ca ứng dụng mặc định từ chối credential mẫu. Auth F02 thuộc T026.
- **T016** — Đã đối chiếu client TypeScript với response fixture qua app chính cho dữ liệu có scope, cửa sổ rỗng, null, cursor, fallback và 404. Lint và production build của client đều đạt.
- **T015** — Đã xác nhận phương án **Điều tra** trong [ui-preview.md](ui-preview.md).
- **T017** — Overview đã kiểm tra trong Edge qua API FastAPI với trace mẫu. Admin thấy 5 request, Engineer A thấy 3 và Engineer B thấy 2. Bộ lọc app/model/ngày, dữ liệu rỗng, số 0, N/A và độ bao phủ khớp API.
- **T018** — Đã nối metrics, model breakdown và request history vào Overview. `npm run lint` và `npm run build` đạt. Người giao việc đã duyệt UI Overview.
- **T019** — Kiểm tra Edge qua API mẫu đạt với Admin và AI Engineer, gồm mở từ Overview và Playground mẫu, phân trang, lọc, thành công, lỗi, fallback, hủy, số 0, N/A và 404 ngoài quyền. Người giao việc đã duyệt UI Request Traces.
- **T020–T023** — 24 ca pytest đạt cho quy tắc cửa sổ UTC, ngưỡng, phiên bản, ghi một lần và quyền Admin/Engineer. Bộ đánh giá fixture nhận đồng hồ điều khiển được. Job và lưu trữ production thuộc T030–T032.
- **T024** — Overview đã hiển thị cảnh báo và quản lý ngưỡng qua API fixture. Edge xác nhận Admin thấy 2 cảnh báo, Engineer A thấy 1 cảnh báo app, Engineer B thấy danh sách rỗng. Tạo/sửa/tắt ngưỡng, bộ lọc ngày và snapshot cảnh báo đã phát qua kiểm tra. Người giao việc đã duyệt UI cảnh báo.
- **T030** — Người giao việc xác nhận [chính sách production](plan.md#t030--chính-sách-production-đã-duyệt) ngày 17/11/2026. Retention trace/attempt và cảnh báo 30 ngày, snapshot mã hóa 7 ngày, cửa sổ UTC 1/24 giờ, yêu cầu đủ số đo và hạn dữ liệu muộn 10 phút.
- **Kiểm tra fixture** — `python -m pytest tests/ -v` đạt 136 ca, gồm 24 ca dịch vụ/API cảnh báo. Ruff, `npm run lint`, `npm run build` và các luồng UI fixture trên Edge đều đạt. Xem [cách chạy lại](ui-preview.md).

### Điều kiện còn thiếu để tích hợp

Ngày 17/11/2026, người giao việc chọn tiếp tục tích hợp F04 khi các nhánh phụ thuộc của team sẵn sàng. Mốc tiếp theo là T025 với migration nền G1 đã chốt.

| Task | Điều kiện cần có |
| --- | --- |
| T025 | Migration nền G1 cho app, model, policy version và kho trace đã nghiệm thu. |
| T027 | T025 và bảng giá phiên bản F03 với model ID, đơn vị token và khoảng hiệu lực đã chốt. |
| T028 | T025–T027 và Gateway F01 phát trace G1 đã lọc cùng ID với response/header. Nhánh `feature/f01-gateway-routing` tại `4628c2b` đã có router và trace trong bộ nhớ với provider giả lập. Các điểm cần thống nhất để nối nằm trong [plan](plan.md#trạng-thái-tích-hợp). |
| T029 | T027 và nguồn điểm F05 có khóa ghép, nhãn nguồn và phạm vi model/app. |
| T031 | T025 và mốc ghi trace UTC từ kho dùng chung để lưu bền vững ngưỡng/cảnh báo và đánh giá theo hạn T030. |
| T032 | T025 và T031 để dọn dữ liệu hết hạn trên PostgreSQL thử nghiệm và kiểm tra việc giữ các bản ghi còn hạn. |
| T033 | Đã ghi kết quả fixture và danh sách ca G1 trong [hồ sơ nghiệm thu](validation.md). Hoàn tất các mốc tích hợp và chạy luồng Gateway → Playground → Trace thật với hai vai trò. |

### Trạng thái trên nhánh tích hợp G1

- **T026** — API và UI đã dùng phiên và quyền app F02. Đã kiểm thử 401/403/404, phạm vi hai Engineer và Admin qua API cùng Chromium. Người giao việc đã duyệt AppShell F04.
- **T028** — Gateway và Playground dùng cùng router, ghi trace PostgreSQL qua kho T025. Đã kiểm chứng success, timeout → fallback, provider error và cancel với provider tổng hợp. Giữ task mở đến khi nối giá T027 và nghiệm thu Gateway live T022. [Kết quả](validation.md#t025--postgresql-và-luồng-gateway)

## PR 1 · Nghiệm thu F04 trên develop

- [X] T035 Sửa cửa sổ mặc định Overview và thêm chuỗi năm chỉ số theo ngày UTC cùng breakdown từng attempt theo provider. Kiểm tra quyền, số 0, số thiếu, fallback và giá lưu trong PostgreSQL. Gửi preview Overview.
- [X] T036 Nghiệm thu metadata OTLP, lỗi và timeout collector. Ghi request ID xuyên suốt và xác minh Langfuse thật khi có instance và key dự án.
- [X] T037 Thử lịch chạy evaluate-alerts và purge-expired trên PostgreSQL test. Kiểm tra chống trùng, dữ liệu còn hạn và ghi runbook.
- [X] T038 Chạy bộ kiểm thử, đối chiếu request Playground → Trace → Overview, tự review phạm vi và mở PR vào develop. Ghi kết quả và các mục chờ duyệt.

## Chi phí classifier F01 trong F04

- [X] T039 Ghi lượt classifier trong migration 010 và giữ usage khi sai schema. Kiểm chi phí, độ phủ, truy vấn theo model, cache hit không sinh lượt phụ và metadata Langfuse. Đã kiểm thử Gateway, eval và PostgreSQL giả lập provider. [Biên bản chi phí classifier](validation.md#chi-phí-classifier-f01--30112026)

## Cờ an toàn trong trace

- [X] T040 Thêm `safety_flags` qua migration 014, model, hai kho trace, bộ lọc API và Request Traces; kiểm allowlist, phạm vi app và PostgreSQL.
- [ ] T041 F01 điền `safety_flags` trong Gateway (ngoài vùng sửa của luồng F04).

## Routing có đáng không

- [X] T042 Thêm phí classifier, phân bố độ khó → model và so sánh “luôn dùng một model” vào summary và Overview; kiểm số tính tay trên fixture, phạm vi app, thiếu giá và PostgreSQL.

