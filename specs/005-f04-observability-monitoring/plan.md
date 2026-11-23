# Implementation Plan — F04 Observability & Monitoring

**Branch** codex/005-f04-observability-monitoring · **Date** 2026-11-17 · **Spec** [F04](spec.md)

**Input** — Thu trace F01, truy vấn theo quyền ứng dụng, dựng Dashboard, rồi bổ sung cảnh báo. Dùng trace mẫu trong lúc F01 hoàn thiện Gateway.

## Summary

F04 sở hữu schema thu, lưu và đọc trace. Dùng cùng schema cho fixture và đầu nhận trace nội bộ từ Gateway. Triển khai theo thứ tự 1) thu trace và attempt, 2) lịch sử, chi tiết và metrics có kiểm tra quyền, 3) Overview và Request Traces, 4) ngưỡng và cảnh báo. [Bảng hợp đồng tích hợp F01–F05](../001-aip-01-gateway/feature-map.md) · [System Contracts §3.4](../../docs/Contracts.md#34-f04--monitoring--trace)

## Technical Context

| Mục | Hướng triển khai |
| --- | --- |
| Runtime | Python 3.11, FastAPI, Pydantic. Next.js App Router, TypeScript và Tailwind theo repo. |
| Lưu trữ | PostgreSQL theo thiết kế G1. Một giao dịch ghi request và attempt. Tính metrics trực tiếp từ hai bảng ở G1. Dùng cùng bộ dữ liệu mẫu để kiểm tra repo và giao diện. |
| Kiểm thử | pytest cho validation, quyền, pricing, aggregation và cảnh báo. Test tích hợp HTTP dùng fixture hai app với auth và nguồn giá giả lập. Test trình duyệt theo hai vai trò. |
| Phạm vi | Overview, Request Traces và cảnh báo trong Dashboard. Nhận quyền từ F02, giá từ F03 và điểm chất lượng có nguồn từ F05. |
| Vận hành | Phân trang cursor và lọc theo khoảng thời gian. Chưa có mục tiêu tải được team chốt. Đo trên dữ liệu mẫu khi kiểm tra truy vấn và báo cáo kích thước dữ liệu đã dùng. |

Repo hiện có API chat và frontend prototype. Plan F01 hiện có bao phủ router và trace nghiệm thu trong bộ nhớ. Gateway G1 cần phát schema đã lọc theo System Contracts. F04 dùng contract G1 làm đầu vào cho fixture, rồi nối adapter khi đầu phát F01 sẵn sàng. [Spec kỹ thuật](../../docs/team-spec.md) · [Plan F01](../002-f01-prompt-routing/plan.md)

## Constitution Check

| Nguyên tắc | Kiểm tra thiết kế |
| --- | --- |
| I. Spec dẫn dắt thay đổi | Bốn mốc bên dưới bao phủ F04-01 đến F04-10 và tiêu chí chất lượng dữ liệu của spec. |
| II. Trách nhiệm FE, BE và AI | F01 phát metadata, backend F04 lưu và kiểm tra quyền, frontend dùng API đã lọc. Đổi trường hoặc mã lỗi cần review cùng bên phát và bên gọi. |
| III. Duyệt hành động rủi ro | F04 đọc phiên bản policy để hiển thị trace. Chỉnh ngưỡng cảnh báo là thao tác riêng của Admin. |
| IV. Kiểm tra bằng dữ liệu thử | Dùng fixture giá đổi theo thời điểm, fallback nhiều attempt, dữ liệu thiếu và hai phạm vi quyền. Khi có adapter thật, chạy lại luồng Gateway → Playground → Trace. |
| V. Cấu hình và dữ liệu vận hành | Allowlist metadata tại biên ghi, lọc phạm vi phía server trước truy vấn và tổng hợp. Fixture chỉ chứa dữ liệu tổng hợp. |

Thiết kế phù hợp với [nguyên tắc dự án](../../.specify/memory/constitution.md), [Brief G1](../../docs/g1/Brief.md) và [PRD G1](../../docs/g1/PRD.md#f04-ai-gateway-observability--monitoring). Các giá trị vận hành đề xuất ở cuối plan cần review trước khi dùng production.

## Project Structure

### Documentation (this feature)

- [spec.md](spec.md) giữ yêu cầu và tiêu chí nghiệm thu.
- Plan này ghi thứ tự triển khai, biên tích hợp và ma trận kiểm thử.

### Source Code (repository root)

| Vùng dự kiến | Trách nhiệm |
| --- | --- |
| src/models/observability.py | Kiểu trace, attempt, metrics và ngưỡng/cảnh báo. |
| src/services/observability.py | Thu và lưu trace, truy vấn theo phạm vi đã xác thực, tổng hợp số liệu và đánh giá ngưỡng. Dùng migration PostgreSQL dùng chung của G1. |
| src/api/observability.py | Routes Monitoring & Trace, gọi dependency auth/app context chung từ F02. |
| client/src/app/overview/ và client/src/app/requests/ | Overview, Request Traces và liên kết từ mã request ở Playground. Phối hợp F02 về shell, route và navigation. |
| tests/conftest.py, tests/test_services/ và tests/test_api/ | Trace và giá mẫu, test dịch vụ, hợp đồng HTTP và phân quyền. |

**Structure Decision** — Tính năng nằm trong backend và frontend hiện có. F04 cung cấp một đầu nhận nội bộ dùng chung cho fixture và Gateway. Chốt adapter, migration và nơi đăng ký router với đầu mối tích hợp trước khi sửa vùng dùng chung.

## Implementation Sequence

### 1. Nhận và lưu trace từ F01 · F04-06–08

Dựng đầu nhận trace hoàn tất và seed hai app, hai model, có success trực tiếp, lỗi, fallback thành công, cancelled và thiếu trường đo. Dùng fixture theo ví dụ §3.4 trước. Backend ghi request và toàn bộ attempt trong cùng giao dịch. Khi nhận lại cùng trace thì giữ một bản ghi; payload xung đột cùng ID phải bị từ chối với chẩn đoán an toàn. Chỉ nhận metadata theo allowlist, gồm mã lý do hoặc mô tả đã lọc. Phối hợp xử lý ràng buộc FK app/model/policy với F02/F03 trước khi nối PostgreSQL dùng chung. [Thiết kế database](../../docs/Database_Design.md#f01f04--request-và-attempt)

| Dữ liệu và hành vi cần thống nhất với F01 | Điều kiện nghiệm thu khi nối thật |
| --- | --- |
| Định danh, phạm vi và thời điểm | Trace dùng đúng request ID của Gateway metadata và x-request-id, cùng app ID từ ngữ cảnh xác thực. created_at và dispatched_at dùng UTC, latency tính bằng ms. Chốt mapping ID policy/model giữa API và cơ sở dữ liệu. |
| Classification và routing | Chốt task_type, difficulty easy/medium/hard, confidence, policy_version đã dùng, selected_model, actual_model, lý do định tuyến đã lọc, fallback_used, fallback_models và pii_masked_count nếu có. Bảo toàn null khi chưa tới bước tương ứng. |
| Trạng thái và attempt | Request có success/error/cancelled. Attempt có success/timeout/error/cancelled, số thứ tự từ 1, model thực gọi, thời điểm dispatch, latency, usage và mã lỗi công khai. Chỉ ghi lượt đã dispatch. Retry cùng model là attempt mới. Fallback ghi việc đã gửi sang model khác. Phân biệt ATTEMPT_TIMEOUT và GATEWAY_TIMEOUT. |
| Usage và chi phí | Chốt đơn vị token, USD và ý nghĩa null/0. Usage cấp trace lấy từ attempt trả kết quả. F04 dùng usage theo attempt và bảng giá F03 có hiệu lực lúc dispatch để tính estimated_cost_usd. Ngân sách dispatch nội bộ của F01 là số đo riêng. |
| Bàn giao và dữ liệu nhạy cảm | F01 chỉ phát metadata đã lọc. F04 kiểm tra tiếp trước khi ghi. Với request đã vào router, lưu trace hoàn tất trước khi trả kết quả để Playground mở được ngay, kể cả nhánh lỗi. Khi caller hủy, vẫn lưu cancelled. Lỗi trước router có thể chỉ có mã tương quan. Review cùng F01 cách xử lý lỗi ghi để bảo đảm hợp đồng khả dụng của trace. |

**Mốc kiểm tra** — Fixture fallback theo contract có một request, thứ tự model_strong timeout rồi model_balanced success. Trace cho thấy usage trả về 470 token, còn metrics tính 590 token trên cả hai attempt và 0.0051 USD. Test ghi lặp, rollback khi lỗi ghi attempt và loại prompt, response, key, PII thô, lỗi provider thô khỏi dữ liệu đã lưu lẫn phản hồi. Khi F01 sẵn sàng, đối chiếu ID từ Gateway và Playground với trace ngay sau response, gồm success, lỗi, fallback và hủy.

### 2. Truy vấn lịch sử, trace và metrics · F04-01–05

- History dùng GET /api/v1/requests, lọc theo thời gian, app, model và trạng thái. Phân trang với thứ tự (created_at, id) giảm dần. Trace detail dùng GET /api/v1/requests/{request_id}. Áp dụng phạm vi quyền trước lookup, phân trang và tổng hợp ở backend. Cursor không mang quyền và phải áp dụng lại cùng filter và quyền hiện tại.
- GET /api/v1/metrics/summary và GET /api/v1/metrics/by-model lọc theo cửa sổ request UTC nửa mở [from, to), app và model. Khi lọc model, chọn request có attempt của model đó và đếm request phân biệt. Số đo cấp attempt chỉ đóng góp cho đúng model. Phân bố tổng quan nhóm theo model trả kết quả, có nhóm chưa có model trả kết quả. Breakdown theo model hiển thị số request phân biệt chạm model và số attempt, nên tổng số request theo model có thể lớn hơn số request toàn hệ thống.
- Tỷ lệ success, error và fallback cấp request lấy mẫu số là số request trong phạm vi. Theo dõi cancelled riêng. Tỷ lệ lỗi cấp model tính trên attempt, phân biệt timeout, lỗi và hủy. Tính latency request từ giá trị end-to-end và latency model từ attempt. Dùng percentile nearest-rank, với chỉ số ceil(p × n) trên mẫu đo đã sắp tăng dần. Tổng và trung bình chi phí dùng số thập phân và đơn giá F03 hiệu lực tại dispatched_at, tách input/output và dùng đúng đơn vị báo giá. Chi phí trung bình mỗi request dùng các request có chi phí đầy đủ; tổng quan ghi rõ độ bao phủ.
- Phân biệt cửa sổ rỗng, số 0 đo được và số đo thiếu. Nếu chỉ có một phần mẫu, trả số đo phần có dữ liệu kèm số mẫu hợp lệ và tổng số mẫu. Chi phí cấp trace là null khi chưa đủ để tính tổng. Quality chỉ hiển thị khi F05 hoặc nguồn được cấu hình trả kết quả phù hợp model, phạm vi và quyền, có nhãn nguồn. [Hợp đồng API](../../docs/Contracts.md#34-f04--monitoring--trace)

Với router thử, summary giữ các trường trong §3.4 và bổ sung `coverage` (`available`, `total` cho token, chi phí theo attempt, chi phí đầy đủ theo request và latency), `daily_requests` theo ngày UTC và `model_distribution` với `model_id` có thể là null. Breakdown trả mảng theo model, với `quality` là danh sách điểm có nguồn và app tương ứng hoặc null. History trả `items` gồm metadata tóm tắt và `next_cursor`. Trace detail trả cả attempt theo thứ tự.

### 3. Dựng Dashboard bằng dữ liệu mẫu · F04-01–05

- Overview dùng metric cards, biểu đồ request theo thời gian và theo model, bộ lọc app/model/thời gian, bảng request gần đây. Request Traces dùng danh sách, filter và chi tiết có timeline attempt. UI dùng đúng các trường API, hiển thị N/A và độ bao phủ khi thiếu dữ liệu. Chờ nguồn điểm phù hợp trước khi hiện điểm chất lượng.
- Dùng fixture trả theo cùng contract để dựng và kiểm tra giao diện trước. Nối API đã kiểm thử quyền ở mốc 2. Dùng S1/S4 và shell chung với F02. Theo quy trình duyệt UI của client, đưa phương án preview trước khi triển khai đầy đủ và lấy xác nhận với preview kết quả. [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md) · [Hướng dẫn frontend](../../client/AGENTS.md)

### 4. Thêm cảnh báo · F04-09–10

- Admin xem/tạo ngưỡng qua GET/POST /api/v1/admin/alert-thresholds và cập nhật hoặc tắt qua PATCH /api/v1/admin/alert-thresholds/{id}. Schema đề xuất gồm chỉ số, ngưỡng dương, đơn vị, application_id hoặc phạm vi hệ thống, window, enabled và phiên bản cấu hình. GET /api/v1/alerts dùng cùng phạm vi quyền như metrics. Engineer chỉ xem cảnh báo app được cấp; Admin xem cả app và hệ thống.
- Đề xuất tổng chi phí USD và p95 latency ms. Cho chọn cửa sổ 1 giờ hoặc 24 giờ, mặc định 1 giờ, chia mốc UTC không chồng lấn. Đánh giá các cửa sổ đã đóng theo cấu hình có hiệu lực ở đầu cửa sổ, dùng bộ tổng hợp ở mốc 2. Tạo cảnh báo khi cửa sổ có request, mọi request đều có số đo cần cho chỉ số đang xét, và giá trị lớn hơn ngưỡng. Lưu phạm vi, chỉ số, giá trị đo, ngưỡng, đơn vị, thời điểm và cửa sổ. Dùng khóa duy nhất theo phiên bản ngưỡng và đầu cửa sổ để chạy lại không tạo bản sao. Tắt ngưỡng dừng đánh giá mới; cảnh báo đã tạo giữ giá trị lúc phát.
- Dùng fixture với clock điều khiển được. Kiểm tra dưới, bằng, trên ngưỡng cho cả hai chỉ số. Kiểm tra cửa sổ rỗng, dữ liệu thiếu, ranh giới thời gian, chạy lại cùng cửa sổ, đổi ngưỡng, tắt ngưỡng, và lọc cảnh báo đúng app.

Contract fixture dùng `metric` là `total_cost_usd` hoặc `p95_latency_ms`, `threshold` là chuỗi thập phân dương, `window_hours` là 1 hoặc 24, `enabled` là boolean và `application_id` là null cho hệ thống. Đơn vị do backend xác định. PATCH cập nhật giá trị, cửa sổ hoặc trạng thái của cùng chỉ số và phạm vi. Thay đổi áp dụng từ cửa sổ bắt đầu khi phiên bản mới đã có hiệu lực. Cửa sổ đang mở dùng phiên bản tại lúc bắt đầu. GET alerts lọc theo app và phần giao với khoảng `[from, to)`. Fixture đánh giá cửa sổ UTC vừa đóng khi gọi bộ đánh giá trực tiếp. Lịch chạy và chính sách dữ liệu đến muộn thuộc T030–T031.

### PR 1 — Overview, telemetry và vận hành F04

- Tái sử dụng read scope, lịch sử giá và thuật toán percentile hiện có. Thêm chuỗi ngày UTC vào response summary theo ngày tạo request, sau khi áp dụng bộ lọc app/model. Trả ngày có dữ liệu ở API và suy ra ngày trống khi hiển thị. Giữ `daily_requests` tương thích.
- Gắn breakdown provider bằng model của attempt đã qua bộ lọc. PostgreSQL chỉ đọc định danh và tên provider từ catalog. Dữ liệu trace và giá đã ghi vẫn là nguồn số đo.
- Chạy CLI F04 hiện có bằng bộ lập lịch ngoài tiến trình API. Kiểm thử trên kho cô lập và ghi hướng dẫn cho lúc triển khai.
- Langfuse nhận metadata qua exporter OTLP hiện có. Ghi riêng bằng chứng loopback, thử lỗi/timeout và đối chiếu instance thật khi có cấu hình.

## Validation

| Nhóm | Cách kiểm tra |
| --- | --- |
| Quyền ở API | Tạo Engineer chỉ có app A, Engineer chỉ có app B, Admin và caller không đăng nhập. Gọi trực tiếp history, trace detail, summary, by-model và alerts. Với Engineer A, gọi không có app filter chỉ ra A và số tổng khớp fixture A. Thử ép app B bằng query, ID trace hoặc cursor của Admin/B. App hoặc trace ngoài quyền trả 404 như ID không tồn tại, cursor không mở rộng phạm vi, số tổng và nội dung phản hồi không lộ B. Lặp đối xứng cho Engineer B. |
| Quyền quản trị | Admin thấy chi tiết và tổng hợp A+B, xem cảnh báo hệ thống và tạo/chỉnh/tắt ngưỡng. Engineer gọi trực tiếp endpoint quản trị nhận 403. Caller thiếu xác thực nhận 401. |
| Số liệu và hợp đồng | Đối chiếu metrics với fixture hai app, gồm fallback, retry cùng model, timestamp ngay trước/vào mốc đổi giá, token bằng 0, thiếu giá, thiếu usage, thiếu latency và thiếu nguồn quality. So từng nhóm metric, mẫu số, percentile, cursor không trùng/mất dòng khi trùng timestamp và trace khớp đúng thứ tự model của Gateway. |
| Giao diện và hồi quy | Dùng trình duyệt kiểm tra filter hai vai trò, mở chi tiết bằng mã Playground, trạng thái rỗng/N/A và cảnh báo. Khi triển khai, chạy python -m pytest tests/ -v, đặt test vào cấu trúc hiện có và bảo đảm tối thiểu ba ca API phù hợp. Chạy npm run lint và npm run build trong client khi thay đổi frontend. |

## Decisions to Confirm Before Production

### T030 — Chính sách production đã duyệt

**Xác nhận** — Người giao việc duyệt phương án T030 ngày 17/11/2026 cho lần triển khai G1 đầu tiên.

| Quyết định | Giá trị đã duyệt |
| --- | --- |
| Retention trace và attempt | 30 ngày tính từ `created_at` UTC của request. Xóa request cùng toàn bộ attempt theo FK cascade. Trace chỉ chứa metadata đã lọc. |
| Retention cảnh báo | 30 ngày tính từ thời điểm phát `created_at` UTC. Cảnh báo giữ giá trị đo và ngưỡng lúc phát. Giữ phiên bản ngưỡng còn được cảnh báo tham chiếu. |
| Backup | Mỗi ngày dọn bản ghi quá hạn trước khi tạo snapshot PostgreSQL mã hóa. Giữ snapshot 7 ngày tính từ lúc tạo và chỉ cấp quyền cho đầu mối vận hành. Sau khi phục hồi, áp dụng retention trước khi mở lại API. Một bản ghi có thể còn trong backup đến tối đa 37 ngày kể từ mốc bắt đầu retention của bản ghi đó. |
| Cửa sổ cảnh báo | 1 giờ hoặc 24 giờ, mặc định 1 giờ. Các cửa sổ nửa mở `[start, end)` theo UTC. Dùng phiên bản ngưỡng có hiệu lực lúc bắt đầu cửa sổ. |
| Điều kiện đủ dữ liệu | Có ít nhất một request và mọi request có số đo cần thiết cho chỉ số đang xét. Phát khi giá trị đo lớn hơn ngưỡng. Dùng khóa ngưỡng, phiên bản và đầu cửa sổ để chạy lại an toàn. |
| Dữ liệu đến muộn | Chờ 10 phút sau khi cửa sổ đóng. Job dùng trace đã ghi trước hoặc đúng hạn chờ, kể cả khi job chạy trễ hoặc chạy lại. Trace ghi muộn hơn vẫn xuất hiện trong lịch sử và metrics trong thời hạn lưu. Cửa sổ đã chốt giữ kết quả cảnh báo. |

T025 và T031 cần thống nhất nơi ghi thời điểm lưu trace UTC để áp dụng hạn dữ liệu đến muộn. Mỗi lần thay đổi chính sách sau này ghi ngày duyệt và thời điểm hiệu lực trong plan. Cảnh báo đã phát giữ số đo và ngưỡng ban đầu.

## Trạng thái tích hợp

- T025 triển khai adapter trace PostgreSQL qua `TraceStore`. Migration giữ ID opaque của API để nối FK và dùng `latency_ms integer NULL` có ràng buộc không âm ở cả hai bảng. `recorded_at` do PostgreSQL đặt lúc ghi, riêng với `created_at` của lượt gọi. Đây là mốc lưu để T031 dùng khi xét dữ liệu đến muộn. [Quyết định schema](../../docs/Database_Design.md) · [Nghiệm thu](validation.md#t025--postgresql-và-luồng-gateway)
- F01 tại commit `4628c2b` có `RoutingTrace` và cổng lưu trace trong bộ nhớ cho router thử. Đầu nhận F04 cần `created_at` và `dispatched_at` UTC để truy vấn và chọn giá, còn đồng hồ của router thử dùng số mili giây đơn điệu. Chốt nguồn timestamp UTC ở biên Gateway, quy tắc ánh xạ kết quả/mã lỗi/lý do định tuyến, usage từng attempt và thứ tự lưu trace trước khi trả response. `cost_units` phục vụ ngân sách dispatch của F01. F04 tính USD từ usage và bảng giá phiên bản F03.
- T026 dùng dependency F02 trên `develop` `8dd0012` để dựng caller, đọc quyền app và hiển thị dashboard cùng phiên. Đã kiểm HTTP và Chromium bằng token login. Người giao việc đã duyệt AppShell F04. [Nghiệm thu](validation.md#nghiệm-thu-tích-hợp-f02-và-playground-fixture)
- Nghiệm thu trace thật qua Playground cần cùng request ID trong trace, metadata và response header, kiểm tra success/error/fallback/cancelled và quyền hai app. [Hợp đồng F01–F05](../001-aip-01-gateway/feature-map.md) · [Hợp đồng Trace G1](../../docs/Contracts.md#34-f04--monitoring--trace)

## Complexity Tracking

Dùng truy vấn trên schema G1 để triển khai các chỉ số ban đầu. Tính trước số liệu hoặc tách pipeline chỉ được xem xét khi đo cho thấy truy vấn hiện tại vượt mục tiêu đã chốt.

## T034 · Từ KPI đến request gây lỗi

Dùng lại Overview, Request Traces và kho trace. Giữ app/model/thời gian khi mở từ KPI. Lọc request và attempt trong truy vấn có scope trước cursor, với ca hồi quy timeout rồi fallback thành công. Duyệt preview theo hướng dẫn frontend trước khi chốt giao diện.
