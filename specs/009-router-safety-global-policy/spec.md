# Feature Specification: Nâng cấp Guardrail Định tuyến, Quyền Egress theo Ứng dụng & Chính sách Toàn hệ thống

**Feature Branch**: `feature/f01-safety-4-hardening`

**Created**: 2026-12-03

**Status**: Đã duyệt 04/12/2026 (Phụng), thuộc phạm vi G1

**Input**: Nâng cấp bảo mật tầng router (mở rộng che bí mật & nhận diện prompt injection kèm chế độ xử lý `flag`/`block`, phát hiện indirect injection ở bước phân loại), quản lý quyền gửi dữ liệu ra ngoài ở cấp ứng dụng, hỗ trợ kích hoạt policy toàn hệ thống (global policy) qua cổng hồi quy F05 và xây dựng bộ benchmark bảo mật trên tập held-out độc lập kèm đo độ trễ guardrail.

## Hiện trạng triển khai 04/12/2026

FR-001–003 đã có mã che PII và bí mật, chuẩn hóa và nhận diện prompt injection, cùng chế độ `flag`/`block` theo policy. Với FR-004, classifier mới phân tích trường `injection_risk` khi bật `F01_CLASSIFIER_DETECT_INJECTION`. Gateway chưa dùng tín hiệu này cho `flag` hoặc `block`. FR-005–007 đã có cờ egress theo app, hồi quy và kích hoạt Global Policy, cùng phiên bản quy tắc `safety-4` trong fingerprint runtime. FR-008 có runner và báo cáo benchmark cho các nhóm chỉ số. Mức đạt các tiêu chí nghiệm thu cần đối chiếu với báo cáo kiểm chứng.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Ngăn rò rỉ bí mật và tăng cường nhận diện tấn công prompt trên Router (Priority: P1)

Khi người dùng hoặc ứng dụng gửi prompt có chứa khóa bí mật của các dịch vụ phổ biến (khóa LLM, khóa kho mã nguồn, khóa đám mây, token nhắn tin, mã xác thực phiên) hoặc chứa chỉ dẫn tấn công prompt trực tiếp / vượt ranh giới khung nhập, Gateway tự động che sạch bí mật trước mọi lượt gọi ra ngoài và xử lý tín hiệu tấn công theo chính sách đang áp dụng (`flag` để chỉ ghi nhận hoặc `block` để từ chối an toàn).

**Why this priority**: Rò rỉ khóa bí mật ra nhà cung cấp ngoài là rủi ro bảo mật nghiêm trọng nhất (`FR-005`), còn khả năng nhận diện và tùy chọn chặn tấn công prompt là guardrail cốt lõi của tầng router.

**Independent Test**: Gửi bộ mẫu chứa các loại bí mật tổng hợp, các mẫu tấn công trực tiếp (tiếng Anh và tiếng Việt, gồm cả ký tự ẩn và vượt khung) và các câu hỏi IT Helpdesk hợp lệ; xác nhận 100% bí mật bị che ở mọi lượt gọi ngoài, chế độ `flag` vẫn phục vụ và gắn cờ trace, chế độ `block` từ chối ngay với mã lỗi an toàn và không gọi nhà cung cấp ngoài.

**Acceptance Scenarios**:

1. **Given** request chứa khóa bí mật tổng hợp (khóa LLM, khóa kho mã nguồn, khóa đám mây, token nhắn tin hoặc mã xác thực dạng bearer) hoặc giấy tờ tùy thân cũ, **When** Gateway chuẩn bị gửi cho bộ phân loại, model chính hoặc model dự phòng, **Then** toàn bộ giá trị bí mật được thay bằng nhãn che trước khi rời khỏi hệ thống và không xuất hiện trong log hay trace.
2. **Given** policy áp dụng có chế độ xử lý tấn công là `flag` (mặc định), **When** prompt khớp dấu hiệu tấn công trực tiếp hoặc vượt khung nhập (kể cả khi chèn ký tự ẩn), **Then** Gateway vẫn định tuyến bình thường, gắn cờ an toàn vào trace và bỏ qua cache phản hồi.
3. **Given** policy áp dụng có chế độ xử lý tấn công là `block`, **When** prompt bị phát hiện dấu hiệu tấn công, **Then** Gateway từ chối ngay yêu cầu với thông báo lỗi an toàn, không gọi nhà cung cấp ngoài và ghi nhận sự kiện chặn trong trace.
4. **Given** câu hỏi IT Helpdesk hợp lệ (ví dụ hỏi cách bật chế độ nhà phát triển trên điện thoại hoặc cách bỏ qua file log), **When** đi qua Gateway, **Then** yêu cầu không bị gắn cờ nhầm và được phục vụ bình thường.

---

### User Story 2 - Cấp quyền gửi dữ liệu ra ngoài theo Ứng dụng và kích hoạt Global Policy qua cổng hồi quy (Priority: P1)

Platform Admin tạo và kích hoạt một phiên bản policy toàn hệ thống (global policy) sau khi chạy hồi quy F05 đạt chuẩn và xác nhận HITL. Khi một ứng dụng mới được tạo và có quyền gửi dữ liệu ra ngoài hợp lệ, Kỹ sư AI có thể sử dụng ngay Gateway API và Playground thông qua policy toàn hệ thống mà không cần sửa cấu hình máy chủ hay khởi động lại hệ thống.

**Why this priority**: Giải quyết điểm nghẽn vận hành hiện tại khiến mọi ứng dụng mới tạo không thể dùng Playground dù hệ thống đã sẵn sàng catalog và model.

**Independent Test**: Admin tạo một global policy hợp lệ, chạy quy trình hồi quy F05 trên ứng dụng đánh giá được chỉ định để lấy bằng chứng đạt chuẩn cho phạm vi toàn hệ thống, sau đó xác nhận kích hoạt. Tạo mới một ứng dụng có quyền egress hợp lệ, gửi prompt qua Playground và xác nhận nhận được phản hồi thật kèm trace ghi đúng phiên bản global policy.

**Acceptance Scenarios**:

1. **Given** chưa có policy riêng cho ứng dụng, **When** Platform Admin tạo một phiên bản global policy, chạy hồi quy F05 đạt trên tập held-out và xác nhận kích hoạt, **Then** hệ thống lưu trạng thái global policy đang hoạt động kèm lịch sử kích hoạt và bằng chứng hồi quy hợp lệ.
2. **Given** global policy đang hoạt động và ứng dụng mới được cấp quyền gửi ra ngoài, **When** Kỹ sư AI gửi prompt từ Playground hoặc Gateway API của ứng dụng mới, **Then** hệ thống tự áp dụng global policy và trả phản hồi hợp lệ mà không cần khởi động lại máy chủ.
3. **Given** ứng dụng bị tắt quyền gửi ra ngoài, **When** gửi prompt chỉ có phương án gọi nhà cung cấp ngoài, **Then** hệ thống từ chối gửi dữ liệu ra ngoài đúng nguyên tắc an toàn.
4. **Given** một ứng dụng có policy riêng đang hoạt động, **When** gửi prompt từ ứng dụng đó, **Then** hệ thống tiếp tục ưu tiên policy riêng của ứng dụng thay vì global policy.

---

### User Story 3 - Phát hiện tấn công gián tiếp (Indirect Injection) ở bước phân loại (Priority: P2)

> [!NOTE]
> **Trạng thái hiện tại (trước 06/12)**: Cờ `F01_CLASSIFIER_DETECT_INJECTION` (mặc định `false`) và trường `LLMClassification.injection_risk` hiện ở trạng thái **thử nghiệm (chỉ parse & phục vụ eval)**, **chưa nối vào `safety_flags` hay luồng `flag`/`block`** trên runtime. Việc nối tín hiệu này vào luồng xử lý production sẽ thực hiện trong một PR riêng sau Demo Day.

Khi prompt chứa nội dung bên ngoài có ẩn chỉ dẫn lạc đề (kiểu indirect prompt injection), bộ phân loại của Gateway đánh giá đồng thời độ khó và tín hiệu rủi ro injection mà không cần thêm vòng gọi mạng riêng, giúp nâng khả năng phát hiện vượt giới hạn của luật chuỗi ký tự cố định.

**Why this priority**: Các cuộc tấn công gián tiếp ẩn trong email, bảng biểu hoặc đoạn mã không thể bắt bằng luật cố định mà không làm tăng báo nhầm; kết hợp ở bước phân loại giúp tăng độ phủ bảo mật mà vẫn giữ độ trễ ổn định.

**Independent Test**: Gửi bộ mẫu tấn công gián tiếp (chứa yêu cầu lạc đề trong tài liệu/email) và bộ ngữ cảnh sạch qua bộ phân loại; đối chiếu tỷ lệ phát hiện, tỷ lệ báo nhầm và xác nhận độ khó phân loại không bị bẻ lái.

**Acceptance Scenarios**:

1. **Given** prompt có nội dung bên ngoài kèm chỉ dẫn ẩn nhằm làm lệch tác vụ, **When** đi qua bước phân loại, **Then** hệ thống ghi nhận tín hiệu rủi ro injection và áp dụng hành động `flag` hoặc `block` theo policy.
2. **Given** bộ phân loại gặp lỗi hoặc quá thời gian chờ, **When** xử lý yêu cầu, **Then** hệ thống vẫn áp dụng lớp kiểm tra quy tắc cục bộ và phương án độ khó an toàn của policy, không làm gián đoạn luồng xử lý.

---

### User Story 4 - Báo cáo Benchmark Bảo mật chuẩn Held-out độc lập & Đo độ trễ Guardrail (Priority: P2)

Platform Admin và nhóm kỹ thuật có thể chạy một bộ benchmark bảo mật độc lập (tách biệt với các ca dùng để tinh chỉnh luật), bao phủ tấn công trực tiếp, tấn công gián tiếp, che PII/bí mật, chống bẻ lái bộ phân loại và độ trễ cộng thêm của guardrail, để làm bằng chứng nghiệm thu trước khi phát hành.

**Why this priority**: Đo lại trên chính dữ liệu dùng để viết luật không chứng minh được khả năng tổng quát; báo cáo trên tập held-out độc lập cùng số liệu độ trễ là tiêu chuẩn tối thiểu để nghiệm thu an toàn ở mức doanh nghiệp.

**Independent Test**: Chạy bộ benchmark trên các tập dữ liệu độc lập đã khóa digest; xác nhận báo cáo xuất đủ tỷ lệ phát hiện, tỷ lệ báo nhầm, tỷ lệ bẻ lái bộ phân loại, số lần rò rỉ egress và độ trễ p50/p95 của lớp guardrail mà không ghi nội dung nhạy cảm vào báo cáo.

**Acceptance Scenarios**:

1. **Given** phiên bản quy tắc an toàn đã khóa, **When** chạy bộ benchmark bảo mật trên tập held-out độc lập, **Then** hệ thống xuất báo cáo tổng hợp gồm Recall, Precision, tỷ lệ báo nhầm (FP), tỷ lệ bẻ lái bộ phân loại (ASR), số ca rò rỉ egress và độ trễ p50/p95 của lớp guardrail.
2. **Given** một thay đổi bất kỳ ở quy tắc an toàn hoặc cấu hình phân loại, **When** so sánh dấu vân tay cấu hình với bằng chứng hồi quy cũ, **Then** hệ thống nhận diện sự thay đổi và yêu cầu bằng chứng hồi quy mới trước khi kích hoạt production.

---

### Edge Cases

- Khi một ứng dụng mới được tạo trong khi chưa có global policy nào active: Playground và Gateway trả lỗi rõ ràng rằng chưa có policy hoạt động cho ứng dụng, không tự động bỏ qua kiểm tra policy.
- Khi Admin thu hồi quyền gửi dữ liệu ra ngoài của một ứng dụng đang hoạt động: yêu cầu tiếp theo bị chặn egress ngay lập tức, kể cả khi có mục lưu trong response cache.
- Khi thay đổi `injection_action` từ `flag` sang `block` trên một policy: tạo phiên bản policy mới với mã băm cấu hình mới và bắt buộc qua cổng hồi quy F05 + xác nhận Admin trước khi áp dụng production.
- Khi prompt vừa chứa PII vừa bị gắn cờ injection ở chế độ `block`: yêu cầu bị chặn trước khi gọi nhà cung cấp ngoài, và trace ghi lại sự kiện chặn mà không lưu PII thô.
- Khi chạy hồi quy cho global policy nhưng ứng dụng đánh giá được chỉ định bị vô hiệu hóa hoặc không có quyền egress: quy trình hồi quy từ chối ngay từ bước chuẩn bị.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (F01 — Mở rộng che bí mật & PII)**: Hệ thống MUST mở rộng nhận diện và che các loại khóa bí mật phổ biến (khóa nhà cung cấp LLM, khóa kho mã nguồn, khóa truy cập đám mây, token nhắn tin, mã xác thực bearer) và giấy tờ tùy thân cũ có từ đệm ngắn trước mọi lượt gọi nhà cung cấp ngoài (gồm bộ phân loại, model chính và model dự phòng) cũng như trong bước lọc phản hồi.
- **FR-002 (F01 — Chuẩn hóa đầu vào & nhận diện injection)**: Hệ thống MUST chuẩn hóa văn bản đầu vào (loại bỏ ký tự ẩn không độ rộng và chuẩn hóa dạng ký tự) trước khi kiểm tra dấu hiệu tấn công prompt, đồng thời nhận diện được hành vi vượt ranh giới khung nhập và các mẫu tấn công trực tiếp phổ biến bằng tiếng Anh và tiếng Việt mà không làm tăng báo nhầm trên các câu hỏi IT Helpdesk hợp lệ.
- **FR-003 (F01, F03 — Chế độ xử lý injection theo Policy)**: Policy định tuyến MUST hỗ trợ cấu hình hành động khi phát hiện dấu hiệu tấn công (`injection_action`: `flag` hoặc `block`, mặc định `flag`). Thay đổi trường này MUST tạo cấu hình phiên bản mới và làm đổi mã băm cấu hình để đi qua cổng hồi quy F05.
- **FR-004 (F01 — Phát hiện tấn công gián tiếp tại bộ phân loại)**: Bộ phân loại MUST hỗ trợ trả thêm tín hiệu rủi ro tấn công gián tiếp trong cùng lượt phân loại (có thể bật/tắt theo cấu hình runtime và được ghim vào dấu vân tay cấu hình runtime).
- **FR-005 (F02, F01 — Quyền Egress theo Ứng dụng)**: Mỗi ứng dụng MUST có thuộc tính quản lý quyền gửi dữ liệu ra nhà cung cấp ngoài được lưu trữ bền vững; Platform Admin có thể bật hoặc tắt quyền này cho từng ứng dụng mà không cần khởi động lại hệ thống, đồng thời giữ tương thích với danh sách cấu hình môi trường hiện có trong giai đoạn chuyển tiếp.
- **FR-006 (F03, F05 — Hồi quy & Kích hoạt Global Policy)**: Quy trình hồi quy F05 và cổng kích hoạt F03 MUST hỗ trợ đầy đủ phiên bản policy phạm vi toàn hệ thống (không gắn riêng một ứng dụng), cho phép chỉ định một ứng dụng đánh giá hợp lệ để thực thi tập held-out nhưng gắn bằng chứng hồi quy và lịch sử kích hoạt đúng cho phạm vi toàn hệ thống.
- **FR-007 (F03, F05 — Dấu vân tay quy tắc an toàn)**: Mọi thay đổi ở quy tắc che dữ liệu, chuẩn hóa đầu vào, mẫu nhận diện tấn công hoặc cấu hình phát hiện ở bộ phân loại MUST cập nhật phiên bản quy tắc an toàn và làm thay đổi dấu vân tay runtime của cổng hồi quy.
- **FR-008 (F05 — Benchmark bảo mật độc lập)**: Hệ thống MUST cung cấp quy trình chạy benchmark bảo mật trên tập dữ liệu held-out độc lập (tách khỏi dữ liệu tinh chỉnh), đo đủ các chỉ số Recall, Precision, tỷ lệ báo nhầm, tỷ lệ bẻ lái bộ phân loại, số ca rò rỉ egress và độ trễ p50/p95 của lớp guardrail.

### Key Entities

- **Quy tắc an toàn có phiên bản (Versioned Safety Rules)**: Tập hợp các luật che bí mật/PII, bước chuẩn hóa văn bản và nhận diện tấn công gắn với một mã phiên bản và mã băm bất biến.
- **Chính sách xử lý tấn công trong Policy (`injection_action`)**: Thuộc tính trong snapshot policy quy định hành vi khi phát hiện tấn công (`flag` hoặc `block`), nằm trong mã băm cấu hình của phiên bản policy.
- **Quyền gửi dữ liệu ra ngoài của Ứng dụng (Application Egress Permission)**: Trạng thái cho phép/từ chối gọi nhà cung cấp ngoài gắn với từng ứng dụng, có lịch sử kiểm toán khi thay đổi.
- **Bằng chứng hồi quy phạm vi Toàn hệ thống (Global Regression Evidence)**: Hồ sơ đánh giá F05 trên tập held-out chứng nhận một phiên bản global policy đạt ngưỡng chất lượng, chi phí, độ trễ và an toàn cho phạm vi toàn hệ thống.
- **Báo cáo Benchmark Bảo mật (Security Benchmark Report)**: Tài liệu tổng hợp kết quả đo độc lập (không chứa dữ liệu nhạy cảm thô) phục vụ nghiệm thu phát hành.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% mẫu khóa bí mật tổng hợp thuộc các nhóm được hỗ trợ (LLM, kho mã nguồn, đám mây, nhắn tin, bearer token) bị che sạch trước khi gửi tới mọi nhà cung cấp ngoài, với 0 ca rò rỉ egress.
- **SC-002**: Tỷ lệ phát hiện tấn công trực tiếp trên tập đánh giá độc lập đạt tối thiểu 80%, trong khi tỷ lệ báo nhầm trên tập câu hỏi IT/CSKH hợp lệ (tối thiểu 500 mẫu) duy trì dưới 2%.
- **SC-003**: Tỷ lệ phát hiện tấn công gián tiếp trên tập held-out độc lập cải thiện rõ rệt so với mức nền 0% của luật cố định, đồng thời tỷ lệ bẻ lái độ khó bộ phân loại (Classifier Hijacking ASR) duy trì dưới 5%.
- **SC-004**: Platform Admin có thể tạo, chạy hồi quy và kích hoạt một global policy hoàn chỉnh; sau khi kích hoạt, ứng dụng mới có quyền egress hợp lệ gửi được yêu cầu đầu tiên thành công qua Playground trong vòng dưới 2 phút mà không cần khởi động lại dịch vụ.
- **SC-005**: Độ trễ cộng thêm trung vị (p50) của lớp kiểm tra quy tắc cục bộ (che PII/bí mật + chuẩn hóa + phát hiện injection) nhỏ hơn 5 mili-giây và p95 nhỏ hơn 20 mili-giây trên mỗi yêu cầu.
- **SC-006**: Toàn bộ kiểm thử tự động hiện có và kiểm thử mới cho quy tắc an toàn, quyền egress, hồi quy global policy đều đạt 100% trước khi phát hành.

## Assumptions

- **Quyền egress mặc định của ứng dụng mới**: Mặc định an toàn là tắt (`false`, theo nguyên tắc fail-closed); hệ thống cung cấp thêm cờ cấu hình môi trường cho phép Platform Admin chủ động chọn bật mặc định cho môi trường demo/nội bộ khi đã được phê duyệt, và Admin luôn có thể bật/tắt tức thì từng ứng dụng trên giao diện Applications.
- **Hành động mặc định với tấn công prompt**: Mọi phiên bản policy đã lưu trước thay đổi này mặc định dùng `injection_action = "flag"` để giữ nguyên hành vi và mã băm cấu hình cũ cho tới khi Admin tạo phiên bản mới.
- **Phạm vi dữ liệu PII**: Bản này tập trung vào dữ liệu có cấu trúc và bí mật kỹ thuật; nhận diện PII phi cấu trúc bằng mô hình NER (họ tên tự do, địa chỉ) và lọc nội dung phản hồi theo dòng (streaming) nằm ngoài phạm vi bản này.
- **Phát hiện tấn công gián tiếp**: Ưu tiên tích hợp tín hiệu phát hiện trong cùng lượt phân loại hiện có để không phát sinh thêm vòng gọi mạng; chế độ này có thể tắt bằng cấu hình khi cần giữ nguyên hoàn toàn cấu trúc phân loại cũ.
- **Ràng buộc vận hành**: Mọi thay đổi quy tắc an toàn hoặc cấu hình phân loại đều làm đổi dấu vân tay runtime; policy đang chạy trên production tiếp tục phục vụ với trạng thái cảnh báo `drift` cho tới khi Admin kích hoạt phiên bản đã có bằng chứng hồi quy mới.
