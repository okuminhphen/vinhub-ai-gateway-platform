# AIP-01 G1 — Năm đặc tả và hợp đồng tích hợp

Mỗi dòng là một đặc tả tính năng để team lập kế hoạch và nghiệm thu. [PRD G1](../../docs/g1/PRD.md) xác định phạm vi sản phẩm. [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md) mô tả luồng giao diện. [Đặc tả AIP-01](spec.md) tập hợp mục tiêu và ràng buộc xuyên tính năng.

| Feature | Phần nhóm phụ trách | Dữ liệu giả lập để khởi động song song |
| --- | --- | --- |
| [F01 Intelligent Auto Routing](../002-f01-prompt-routing/spec.md) | Gateway API, classifier, router, gọi provider, retry/fallback và kết quả định tuyến. Router giả lập là mốc đầu trong cùng spec. | Ngữ cảnh app, snapshot policy, model và đồng hồ giả lập. |
| [F02 Application Integration](../003-f02-application-integration/spec.md) | Danh tính app, quyền truy cập, xác thực Gateway key, trang Login, Applications & Keys và Playground. | Hai vai trò, hai app và response Gateway mẫu cho Playground. |
| [F03 Model & Routing Policy](../004-f03-model-routing-policy/spec.md) | Provider, model registry, policy có phiên bản, lịch sử kích hoạt và màn Models & Routing Policy. | Catalog mẫu và kết quả gate giả lập trong môi trường test. |
| [F04 Observability & Monitoring](../005-f04-observability-monitoring/spec.md) | Thu trace, tổng hợp metrics, cảnh báo, Overview và Request Traces. | Trace đã lọc dữ liệu cho hai app, có success, lỗi và fallback. |
| [F05 Evaluation & Optimization](../006-f05-evaluation-optimization/spec.md) | Dataset, chạy benchmark, báo cáo, kết quả hồi quy và màn Evaluation. | Dataset nhỏ có nhãn, candidate snapshot và router chạy có đầu ra cố định. |

Các yêu cầu chung về phân quyền, bảo vệ dữ liệu và vận hành áp dụng cho cả năm tính năng. Đối chiếu [yêu cầu phi chức năng của G1](../../docs/g1/PRD.md#7-yêu-cầu-phi-chức-năng) và [nguyên tắc dự án](../../.specify/memory/constitution.md) khi lập plan.

## Hợp đồng giữa các nhóm

Các hàng mô tả dữ liệu tối thiểu và chủ sở hữu. Chốt schema cụ thể bằng ví dụ thành công và lỗi khi lập plan, trước khi nối code của bên cung cấp và bên sử dụng. Giữ quy tắc phân quyền, dữ liệu nhạy cảm và phiên bản nhất quán ở cả hai phía.

| Bên cung cấp → bên sử dụng | Dữ liệu và quy tắc cần giữ |
| --- | --- |
| F02 → F01, F03, F04, F05 | Backend xác thực và cấp ngữ cảnh gồm danh tính, vai trò/phạm vi và mã app khi có. Gateway key xác định đúng một app. Backend tự kiểm tra quyền theo tài nguyên, kể cả khi gọi endpoint trực tiếp. Không truyền key thô giữa các nhóm. |
| F03 → F01, F05 | F01 đọc snapshot đang active theo phạm vi áp dụng. Snapshot mang phiên bản, danh sách model/capability, thứ tự theo task và `easy` / `medium` / `hard`, ràng buộc, tuyến retry/fallback. F05 nhận đúng snapshot ứng viên để đánh giá mà không đổi policy đang active. |
| F01 → F02, F05 | F02 gọi luồng Gateway cho Playground và hiển thị nội dung trả về, mã request, classification, model, lý do định tuyến, fallback, độ trễ và chi phí khi có dữ liệu. F05 dùng điểm chạy có thể gắn snapshot ứng viên trong môi trường eval và cần cùng định nghĩa kết quả/lỗi với Gateway. |
| F01 → F04 | Sự kiện trace có mã request liên kết history/trace, mã app, thời điểm, policy version, classification, lựa chọn model và kết quả từng lượt thử, cùng token/latency nếu đo được. F04 sở hữu schema lưu/đọc, F01 phát sự kiện đã loại key và xử lý nội dung nhạy cảm. |
| F03 → F04, F05 | Giá input/output gắn model, đơn vị và khoảng hiệu lực để bên tính chi phí dùng đúng thời điểm. Thiếu giá hoặc usage phải thể hiện là chưa đủ dữ liệu. |
| F05 → F03, F04 | F03 nhận bằng chứng gate gắn đúng cấu hình ứng viên, bộ held-out, phiên bản tiêu chí, kết quả và thời điểm; F03 giữ quyền kích hoạt sau xác nhận của Admin. F04 dùng điểm chất lượng có nguồn và phạm vi tương ứng, hiển thị `N/A` khi thiếu. |

Các endpoint tại mục 10 của [PRD G1](../../docs/g1/PRD.md#10-api-đề-xuất) là điểm xuất phát. Review đường dẫn, kiểu dữ liệu, mã lỗi và fixture tích hợp trong [AIP-01 System Contracts](../../docs/Contracts.md). Bên sở hữu review cùng bên dùng trước khi đổi schema API, mã lỗi, định danh hoặc quy tắc version. Cập nhật spec, bên gọi và test liên quan trong cùng thay đổi.

## Tổ chức làm song song

1. Mỗi nhóm lấy cùng mốc `develop` sau khi các spec được chia sẻ, tạo nhánh riêng và chọn đúng thư mục spec khi chạy `$speckit-plan` rồi `$speckit-tasks`. `.specify/feature.json` chỉ chọn tính năng hiện tại của checkout. Checkout riêng giúp các agent không giành cùng vùng làm việc.
2. Cử một đầu mối review cho đường dẫn/router gốc, auth, layout/navigation dùng chung và migrations. Đề xuất F02 phụ trách phần vỏ giao diện và auth/app context vì nhóm này làm Login và Applications; các nhóm còn lại phụ trách màn hình và API tính năng của mình.
3. Khóa ví dụ hợp đồng ở trên rồi triển khai trên fixture. Khi tích hợp, kiểm tra danh tính app và snapshot policy trước, sau đó nối Gateway–Playground–Trace, chạy benchmark trên cùng router, cuối cùng kiểm tra gate thực tế và thao tác kích hoạt từ Admin. Có thể dùng một policy thử nghiệm chuẩn bị sẵn cho bài test Gateway; gói tích hợp production cần kiểm tra đủ luồng gate.

Ví dụ yêu cầu cho agent phụ trách F02: `$speckit-plan cho specs/003-f02-application-integration. Đọc feature-map.md của AIP-01, thống nhất hợp đồng app context và Playground với F01, dùng fixture để bắt đầu độc lập.`

Team cần chốt provider/model thật, phân loại và ngưỡng tin cậy, cấu hình PII, ngưỡng regression và retention theo [PRD G1](../../docs/g1/PRD.md#13-giả-định-và-điểm-cần-xác-nhận). Fixture chỉ minh họa cách phối hợp, các giá trị nghiệm thu thật theo quyết định đã ghi trong plan của tính năng.

## Tích hợp luồng thật

Team bắt đầu từ `develop`. Tạo `.env` riêng từ `.env.example` rồi chạy PostgreSQL, Redis và backend theo [README](../../README.md#chạy-hạ-tầng-và-backend-bằng-docker-compose). Backend tự áp dụng migration G1. Kho app, key và trace đã nối PostgreSQL. Catalog/policy F03 và evaluation F05 còn việc tích hợp. Khi thêm schema, thống nhất tên migration với lead và thêm file mới theo [Database Design](../../docs/Database_Design.md#4-thứ-tự-migration-và-điểm-cần-chốt).

| Phụ trách | Việc bắt đầu | Bàn giao cho nhóm khác |
| --- | --- | --- |
| Kiên · F01 | Khởi tạo Gateway với một model thật cho test local. Hoàn thiện classifier, egress, fallback và nghiệm thu nhiều provider ở mốc sau. | F02 nhận response và request ID qua Playground. F04 nhận trace. F05 có cổng chạy theo snapshot đã ghim. [T022–T023](../002-f01-prompt-routing/tasks.md#tích-hợp-g1) |
| Linh · F02 | Tạo Admin và Engineer local trong PostgreSQL. Kiểm thử login, app scope, cấp và thu hồi key. | Cấp app hợp lệ để F01 và F04 chạy nghiệm thu. F05 tiếp tục dùng auth và quyền app đã tích hợp. [T023–T024](../003-f02-application-integration/tasks.md#tích-hợp-postgresql-và-gateway-thật) |
| Hoàng · F03 | Lưu catalog và policy version, cung cấp snapshot thử cho đúng app và lịch sử giá. | F01 nhận snapshot active, F04 nhận giá theo thời điểm, F05 nhận candidate/baseline/giá đã ghim. Màn Admin, gate và audit có task riêng. [Plan](../004-f03-model-routing-policy/plan.md) · [Tasks](../004-f03-model-routing-policy/tasks.md) |
| Phụng · F04/F05 | F04 triển khai lưu ngưỡng/cảnh báo theo chính sách đã duyệt. F05 chốt dữ liệu, tiêu chí và kho lưu để mở đường cho migration. | Xác nhận trace ở mốc local. Khi có đầu vào F01/F03, nối chi phí, benchmark và hồi quy. F05 trả evidence cho F03 và quality có nguồn cho F04. [Tasks F04](../005-f04-observability-monitoring/tasks.md#phase-7--tích-hợp-dùng-chung-và-nghiệm-thu) · [Tasks F05](../006-f05-evaluation-optimization/tasks.md#phase-6--tích-hợp-provider-và-nghiệm-thu-chung) |

**Mốc nghiệm thu local:** Engineer đăng nhập, tạo app và Gateway key, gửi một prompt tổng hợp qua Playground, nhận phản hồi từ model thật và mở đúng trace PostgreSQL bằng request ID. Gọi Gateway API bằng key vừa cấp để kiểm tra app scope. Sau khi thu hồi key, cùng lời gọi bị từ chối. Ghi kết quả vào PR của các phần liên quan. Mốc này dùng cấu hình thử có phạm vi app và ngân sách đã chốt. Bằng chứng held-out và xác nhận của Admin tiếp tục là điều kiện khi đổi policy production.

Giữ fixture cho test tự động và demo có nhãn rõ. Khi nối dependency thật, kiểm tra nguồn dữ liệu ở đường chạy thường và giữ nguyên các ca test về quyền, lỗi và thiếu dữ liệu.
