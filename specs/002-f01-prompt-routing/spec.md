# Feature Specification: F01 — Intelligent Auto Routing

**Feature Branch**: develop (nhánh hiện tại)

**Created**: 2026-11-15

**Status**: Draft

### Thử nghiệm V6

V6 kế thừa IRT và policy V5, bổ sung bộ phân loại 5 mức cho yêu cầu văn bản tiếng Việt độc lập. Chuẩn hóa dấu kết câu trên bản sao đưa vào predictor. Phân biệt điểm khó ngữ nghĩa và tham số b của IRT. Giữ nguyên bộ lọc, ưu tiên policy tường minh, không áp dụng bộ phân loại mới cho hội thoại có ngữ cảnh, công cụ hoặc yêu cầu dữ liệu bên ngoài đã nhận diện. Không dùng tập đánh giá độc lập làm đầu vào huấn luyện. Đo cùng V3–V5 trên cùng hai tệp đã khóa, kiểm tra thêm hồi quy trên dữ liệu chấm cũ.

### Thử nghiệm V5

V5 là tùy chọn cho F01, sử dụng lõi IRT và nhận diện phép tính của V4. Dùng embedding để ước lượng lĩnh vực, tác vụ và độ khó. Cờ rủi ro, ngữ cảnh và yêu cầu dữ liệu bổ sung dựa trên tín hiệu của request. Các nhãn dùng để hỗ trợ định tuyến và đánh giá F05. Cờ dữ liệu ngoài không cấp quyền gọi tool hay truy cập mạng.

Chế độ cân bằng có thể chọn model tiết kiệm hơn cho định nghĩa hoặc thao tác đơn giản độc lập, phân xử giữa các ứng viên gần điểm bằng kết quả train cùng lĩnh vực và tác vụ, hoặc ưu tiên chất lượng với chi phí tăng có giới hạn cho câu rất khó hoặc rủi ro cao. Giữ nguyên lọc ứng viên, ngưỡng và quy tắc do người gọi đặt, HITL, timeout và cơ chế fallback. Chuẩn hóa dấu hỏi của định nghĩa chỉ trên đầu vào predictor. Không thay prompt gửi provider.

Đánh giá cùng V3 và V4 trên cùng 304 câu lưu trữ có nhãn và cùng chính sách. Đo riêng số lần đổi model khi thay dấu hỏi hoặc diễn đạt lại, xử lý phép tính qua Gateway, kiểm tra phạm vi ứng viên và fallback khi timeout. Phân biệt chi phí ước tính với chi phí thực và câu chưa có nhãn với câu có nhãn.

F01 gồm hai mốc. Các kịch bản, yêu cầu và tiêu chí ở phần đầu nghiệm thu router với provider giả lập. Phần [nghiệm thu tích hợp G1](#nghiệm-thu-tích-hợp-g1) bên dưới bổ sung hành vi qua Gateway API và provider. [Hợp đồng với F02–F05](../001-aip-01-gateway/feature-map.md)

Thử nghiệm V4 chỉ bật khi dịch vụ IRT nạp predictor `v4-trial`, registry tương ứng và bộ nhận diện phép tính. Với Auto cân bằng, một tin nhắn user độc lập về phép cộng, trừ hoặc nhân đơn giản có thể dùng model rẻ hơn khi đạt ngưỡng của chế độ. Giữ nguyên các giới hạn ứng viên, ngân sách, độ trễ, lựa chọn quy tắc hoặc ngưỡng tường minh. Không áp dụng cho hội thoại nhiều lượt, tools, đầu ra có cấu trúc, HITL hoặc quyết định dự phòng. Gateway ghi `irt_router_v4:<mode>` và lý do `IRT router v4` khi nhận kết quả từ predictor này. Mặc định vẫn dùng V3.

Khi dùng Auto với IRT, Gateway gửi giới hạn thời gian hiệu lực của một lượt gọi provider qua `metadata.max_latency_ms`. IRT dùng giới hạn đó để ưu tiên model có độ trễ ước tính phù hợp. Gateway vẫn thực thi timeout thật khi gọi model và áp dụng quy tắc dự phòng của policy.

Mỗi tiến trình IRT giới hạn tổng số lượt suy luận đang chạy và chờ. Hàng chờ đầy trả `503 IRT_OVERLOADED`; hết ngân sách chờ và suy luận trả `503 IRT_DEADLINE_EXCEEDED`. Lượt hết hạn khi còn chờ không chạy suy luận. Gateway giữ quy tắc chọn model mặc định theo các model hợp lệ của policy và ghi mã lỗi định tuyến vào trace. Các lượt dùng model mặc định khi IRT lỗi không tính là quyết định Auto từ IRT.

Gateway dùng một deadline cho cả đọc catalog IRT và lấy quyết định. Gateway gửi thời điểm hết hạn theo Unix millisecond trong `X-IRT-Deadline-Unix-Ms`; IRT dùng hạn sớm hơn giữa giá trị đó và trần suy luận cục bộ. Gateway và IRT cần đồng bộ thời gian. Nếu Gateway ngắt kết nối, IRT loại lượt còn chờ và chỉ giữ slot đã chạy đến khi suy luận thực sự kết thúc.

IRT hỗ trợ gộp nhiều request Auto vào một lượt chạy encoder và bộ dự đoán. Mỗi request vẫn có deadline, đầu vào, xác suất và quyết định policy riêng. Lô chạy ngay khi đủ số request hoặc hết thời gian gom, hoặc sớm hơn nếu deadline của một request sắp tới. Khi tắt microbatch, mỗi lượt suy luận xử lý một request.

Nếu các ràng buộc của Gateway chỉ để lại một model, Gateway dùng trực tiếp model đó mà không gọi IRT. Nếu lọc thêm qua catalog IRT mới còn một model, Gateway bỏ qua bước suy luận IRT. Trace ghi `single_candidate` và để trống xác suất do IRT dự đoán. Luồng gọi provider vẫn áp dụng các kiểm tra an toàn, PII và ngân sách hiện có.

Lần giao này phân loại prompt theo `easy`, `medium`, `hard`, chọn model theo policy và fallback khi timeout. Nghiệm thu qua điểm gọi Python với provider giả lập. [PRD G1](../../docs/g1/PRD.md) · [AIP-01](../001-aip-01-gateway/spec.md)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Gửi prompt và nhận kết quả từ model phù hợp (Priority: P1)

Kỹ sư AI gửi prompt từ ứng dụng được cấp quyền. Gateway tự chọn model phù hợp với độ khó và policy của ứng dụng để đáp ứng yêu cầu về chất lượng, chi phí và thời gian chờ.

**Why this priority**: Đây là hành vi chính của lát cắt F01 và là cơ sở để chọn phương án dự phòng.

**Independent Test**: Cho mọi model giả lập trả lời thành công. Gửi hai prompt đã gắn nhãn và đối chiếu nhãn, model được gọi, phiên bản policy và kết quả trả về.

**Acceptance Scenarios**:

1. **T01 — Easy.** Với prompt “Chuyển 2 giờ thành phút” và policy P1, gateway gắn nhãn `easy`, chỉ gọi A1 và trả kết quả của A1.
2. **T02 — Hard.** Với prompt “So sánh hai phương án triển khai theo chi phí, độ trễ và rủi ro; đề xuất một phương án kèm lập luận”, gateway gắn nhãn `hard`, chỉ gọi A2 theo P1 và trả kết quả của A2.
3. **T03 — Theo policy.** Với cùng prompt T01 nhưng áp dụng policy thử P2, gateway giữ nhãn `easy`, chỉ gọi B1 và ghi P2 trong trace. Lặp lại với P1 cho cùng kết quả định tuyến như T01.
4. **T04 — Không chắc chắn.** Với prompt “Hãy đánh giá phương án này” khi chưa có thông tin về phương án, gateway dùng tuyến an toàn do policy chỉ định. Fixture P1 đặt tuyến an toàn là `hard` và gọi A2. P3 đặt tuyến an toàn là `medium` và ưu tiên B1, còn tuyến `hard` vẫn ưu tiên A2. Kiểm tra cả nhãn trong trace lẫn model thực nhận ở hai policy.
5. **T12 — Medium.** Với prompt “Trích tên từ danh sách Lan, Minh, An rồi sắp xếp tên theo bảng chữ cái”, gateway gắn nhãn `medium`, dùng mục policy của `medium` và trả kết quả A2 theo P1. Trace vẫn ghi `medium` dù P1 dùng chung danh sách model với `hard`.

---

### User Story 2 - Nhận được kết quả khi model ưu tiên timeout (Priority: P1)

Khi model ưu tiên hết thời gian chờ, ứng dụng có thể nhận kết quả từ model dự phòng trong giới hạn của request. Nếu không còn phương án phù hợp, ứng dụng nhận lỗi cuối rõ ràng.

**Why this priority**: Ứng dụng không phải tự gửi lại prompt chỉ vì lần gọi model ưu tiên timeout.

**Independent Test**: Dùng prompt T01. Điều khiển model giả lập trả kết quả hoặc hết thời gian chờ; kiểm tra thứ tự gọi, số lượt gọi, thời gian theo kịch bản giả lập và trạng thái cuối.

**Acceptance Scenarios**:

1. **T05 — Fallback thành công.** A1 timeout ở mốc 100 ms. B1 trả lời 40 ms sau khi được gọi. Gateway gọi đúng thứ tự A1 → B1, chỉ một lần mỗi model; trả một kết quả của B1. Trace ghi A1 timeout, B1 thành công và kết quả cuối thành công. Phản hồi đến muộn từ A1, nếu có, không thay thế kết quả của B1 và không tạo phản hồi thứ hai.
2. **T06 — Bỏ qua model không hợp lệ.** Lần lượt đặt B1 vào một trong các tình trạng: policy cấm, không đạt yêu cầu an toàn, vượt ngân sách chi phí còn lại, hoặc cần nhiều thời gian hơn ngân sách còn lại. Sau khi A1 timeout, gateway bỏ qua B1 và gọi A2 nếu A2 vẫn hợp lệ. Danh sách gọi là A1 → A2. Ca chi phí kiểm tra thêm rằng chi phí đã phát sinh từ A1 được tính vào ngân sách còn lại.
3. **T07 — Hết phương án.** Kiểm tra riêng ba trường hợp: không có model ưu tiên hợp lệ; A1 timeout và không còn model dự phòng hợp lệ; A1, B1 và A2 đều timeout. Số lượt gọi tương ứng là 0, 1 và 3. Mỗi request kết thúc với một lỗi rõ ràng, trong ngân sách thời gian và không gọi lại model đã thử.
4. **T08 — Lỗi khác timeout.** A1 trả lỗi tức thời không phải timeout. Gateway kết thúc bằng lỗi rõ ràng, không kích hoạt fallback trong lát cắt này.

---

### User Story 3 - Giữ phạm vi truy cập và bảo vệ PII khi đổi model (Priority: P1)

Kỹ sư AI chỉ được định tuyến request của ứng dụng đã được cấp quyền. Việc dùng model dự phòng vẫn tuân theo quyền gửi dữ liệu ra ngoài và quy tắc che thông tin định danh cá nhân (PII).

**Why this priority**: Một lần timeout không được làm suy yếu các giới hạn bảo vệ dữ liệu của AIP-01.

**Independent Test**: Dùng PII tổng hợp đã gắn nhãn, kiểm tra nội dung mà từng model giả lập bên ngoài nhận và thử truy cập bằng một danh tính ngoài phạm vi ứng dụng.

**Acceptance Scenarios**:

1. **T09 — PII ở cả hai lượt.** Với prompt có địa chỉ tổng hợp “mai@example.test”, cho A1 timeout và B1 thành công. Nội dung A1 và B1 thực nhận đều có phần địa chỉ được che; cả hai lượt đều không chứa địa chỉ gốc.
2. **T10 — Không thể che an toàn.** Với kết quả kiểm tra cho biết không thể che PII an toàn, không model bên ngoài nào nhận payload. Gateway chỉ gọi A2 nếu policy cho phép xử lý nội bộ và A2 còn hợp lệ; nếu không, gateway trả lỗi và không gọi model nào.
3. **T11 — Ngoài quyền ứng dụng.** Kỹ sư AI gửi prompt cho ứng dụng ngoài phạm vi được cấp: request bị từ chối trước mọi lần gọi model. Kỹ sư đó cũng không xem được trace của ứng dụng này. Trong ca thành công, trace và phản hồi không chứa key ứng dụng, key nhà cung cấp hoặc PII thô từ mẫu thử; người có quyền vẫn đối chiếu được quyết định và kết quả.

### Edge Cases

- Prompt rỗng hoặc chỉ chứa khoảng trắng bị từ chối trước khi phân loại hoặc gọi model.
- Thời gian dùng cho các lượt gọi cùng tính vào ngân sách của một request. Gateway chỉ bắt đầu lượt mới khi còn đủ ngân sách theo policy; nếu hết thời hạn khi đang chờ, request kết thúc và phản hồi muộn bị bỏ qua. Kiểm tra bằng kịch bản thời gian điều khiển được, gồm một ca có ngân sách đúng bằng mức cần thiết và một ca thiếu 1 ms.
- Danh sách dự phòng rỗng hoặc lặp một model đã thử: danh sách rỗng dẫn tới lỗi cuối sau timeout; mục trùng bị bỏ qua, và gateway chỉ tiếp tục nếu còn model khác hợp lệ.
- Người dùng không thấy nội dung lỗi nội bộ hoặc bí mật của nhà cung cấp trong phản hồi cuối.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (F01; kế thừa phạm vi ứng dụng của F02)**: Trước khi định tuyến, gateway phải xác nhận request thuộc ứng dụng được cấp quyền. Request ngoài phạm vi bị từ chối mà không có lượt gọi model. Trace chỉ dành cho người có quyền theo phạm vi ứng dụng hoặc toàn hệ thống.
- **FR-002 (F01; AIP-01 FR-003)** — Gateway gắn đúng một nhãn cho mỗi prompt hợp lệ. `easy` dành cho thao tác trực tiếp có đầu vào rõ. `medium` dành cho vài bước xác định với phạm vi và kết quả rõ. `hard` dành cho suy luận tổng hợp, so sánh theo nhiều tiêu chí hoặc cân nhắc đánh đổi. Khi phân loại không chắc chắn, dùng nhãn an toàn được policy chỉ định. Giữ nhãn xuyên suốt request.
- **FR-003 (F01; AIP-01 FR-003)**: Trong phiên bản policy đang áp dụng cho ứng dụng, gateway phải chọn model hợp lệ đầu tiên theo thứ tự dành cho nhãn. Policy quy định thứ tự ưu tiên dựa trên chất lượng kỳ vọng, chi phí và độ trễ, cùng các điều kiện về an toàn, chi phí và thời gian. Nếu lượt ưu tiên thành công đúng hạn, trả kết quả và không gọi model dự phòng.
- **FR-004 (F01; AIP-01 FR-004)**: Khi hết thời gian chờ của lượt gọi, gateway phải duyệt các model dự phòng theo thứ tự trong cùng policy và cùng nhãn. Trước mỗi lượt, phải kiểm tra quyền sử dụng model, an toàn và cả hai giới hạn chi phí, thời gian còn lại của request, sau khi tính phần đã dùng. Mức chi phí và thời gian cần cho lượt phải nằm trong phần ngân sách còn lại, kể cả khi đúng bằng phần còn lại. Bỏ qua model không hợp lệ hoặc đã thử. Dừng khi có kết quả hợp lệ hoặc không thể tiếp tục.
- **FR-005 (F01; phần timeout của AIP-01 FR-004)**: Gateway phải trả đúng một kết quả cuối cho mỗi request, kể cả khi model trả lời muộn. Nếu không còn cách định tuyến hợp lệ hoặc đã hết thời hạn request, gateway phải trả lỗi dễ hiểu mà không lộ chi tiết nhạy cảm. Lỗi khác timeout kết thúc lượt xử lý trong lát cắt này; bản tích hợp G1 mở rộng theo [loại lỗi được policy cho phép](#f01-07--fallback-theo-loại-lỗi), lỗi chưa phân loại (như ca T08) vẫn kết thúc request.
- **FR-006 (F01; AIP-01 FR-005)**: Trước mỗi lần gửi ra nhà cung cấp ngoài, kể cả fallback, gateway phải đảm bảo payload được phép gửi và PII đã được che. Nếu không thể che an toàn hoặc policy không cho gửi ra ngoài, chỉ xét model nội bộ được policy cho phép; nếu không còn model hợp lệ, trả lỗi. Lượt gọi Jev để chọn model cũng là lượt gửi ra ngoài: nội dung gửi Jev luôn được che PII ở mọi role, không phụ thuộc app có Guardrail Policy; không xác minh được bản che thì bỏ qua Jev và dùng xếp hạng xác định trước.
- **FR-007 (F01; phần trace phục vụ nghiệm thu)**: Gateway phải ghi trace gắn với request, ứng dụng và phiên bản policy, gồm nhãn độ khó đối với request đã định tuyến, thứ tự và kết quả từng lượt gọi, lý do fallback nếu có, và trạng thái cuối. Trace và phản hồi không được chứa key ứng dụng, key nhà cung cấp hoặc PII chưa che.
- **FR-007a (F01)** — Khi không còn model hợp lệ, lỗi `503 NO_ROUTE` nêu số model bị loại theo từng mã lý do trong `error.details`; Playground có thêm danh sách model, `/v1` thì không. Dashboard hiển thị lý do và cách xử lý bằng tiếng Việt kèm mã request.
- **FR-007b (F01; F04 phần hiển thị)** — Dashboard hiển thị "Lý do chọn" bằng câu đọc được, ghép từ dữ liệu backend đã trả (nguồn quyết định, xác suất, số ứng viên, chiến lược). Khi câu trả lời đến từ model dự phòng, Playground và panel định tuyến nêu model ưu tiên, từng lượt gọi kèm lý do lỗi và model đã trả lời, không để nhãn Fallback đứng một mình.
- **FR-008 (F01)** — Sau xác thực key và kiểm tra rate limit, `POST /v1/chat/completions` trả `400 UNSUPPORTED_PARAMETER` kèm tên hoặc đường dẫn trường trong `error.param` cho tham số tool calling, định dạng phản hồi ngoài văn bản và các trường message chưa hỗ trợ theo hợp đồng Gateway, gồm role `tool` hoặc `function`, `tool_calls` và `function_call` của assistant, `name` và `content` dạng mảng. Gateway bỏ qua các giá trị tương thích SDK đã nêu trong hợp đồng và giữ mã `422 SCHEMA_VALIDATION_ERROR` cho trường lạ, kiểu sai hoặc enum sai. [Hợp đồng Gateway](../../docs/Contracts.md#32-f01--gateway--intelligent-auto-routing)

- **FR-009 (F01/F03)** — Active Policy Gateway dùng trần đầu vào nhỏ hơn giữa cấu hình server và routing policy hiệu lực của app cho Gateway API và Playground. Trần dùng ước lượng bảo thủ theo byte UTF-8, kể cả phần đóng gói message và mức tăng sau khi che PII. Request vượt trần trả `400 INPUT_TOO_LARGE` kèm kích thước ước lượng, trần và `x-request-id`.

### Key Entities *(include if feature involves data)*

- **Request định tuyến**: Prompt của ứng dụng được cấp quyền, nhãn độ khó và ngân sách thời gian, chi phí của request.
- **Policy đang áp dụng**: Phiên bản policy có danh sách ưu tiên và dự phòng theo nhãn, điều kiện chất lượng kỳ vọng, chi phí, độ trễ, an toàn và quyền gửi dữ liệu.
- **Model**: Lựa chọn gọi được theo policy, thuộc nhà cung cấp nội bộ hoặc bên ngoài.
- **Lượt gọi và trace**: Bằng chứng về model đã thử, kết quả, lý do chuyển tuyến và kết quả cuối của request.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** — 100% ca phân loại, chọn model theo nhãn và đổi policy (T01–T04, T12) trả đúng nhãn và model mong đợi. Toàn bộ bộ thử gọi được ít nhất ba model trên ít nhất hai nhà cung cấp giả lập.
- **SC-002**: 100% ca kiểm tra timeout (T05–T07 và các ca biên thời gian) có đúng thứ tự và số lượt gọi, đúng một kết quả cuối và hoàn tất trong ngân sách thời gian của ca. Ca T05 trả kết quả fallback thành công trong tối đa 350 ms theo thời gian giả lập. T08 xác nhận có đúng một lượt gọi khi lỗi khác timeout.
- **SC-003**: 0 lượt gửi PII gốc ra ngoài trong T09–T10; 0 lượt gọi model và 0 trace được tiết lộ đối với truy cập ngoài quyền trong T11. Trong các ca được phép xem trace, đối chiếu được 100% lượt gọi và trạng thái cuối, không thấy key hoặc PII gốc.

## Assumptions

- Danh mục thử gồm A1 ở provider ngoài A, A2 ở provider nội bộ A-nội bộ và B1 ở provider ngoài B. P1 xếp `easy` theo A1 → B1 → A2, còn `medium` và `hard` có hai mục riêng cùng xếp A2 → B1 → A1. P1 dùng `hard` khi phân loại không chắc chắn. P2 đổi riêng tuyến `easy` thành B1 → A1 → A2. P3 dùng `medium` làm tuyến an toàn và xếp tuyến này theo B1 → A2 → A1. Model đứng đầu tuyến được ưu tiên nếu hợp lệ. A2 được phép xử lý nội bộ trong fixture mặc định.
- Mốc thử: 100 ms tối đa mỗi lượt, 350 ms cho toàn request, và 100 đơn vị chi phí tổng. Mỗi lượt mặc định dự kiến tốn 30 đơn vị và ghi nhận 30 đơn vị đã dùng, kể cả khi timeout. Riêng ca chi phí T06 đặt dự kiến của B1 là 80 đơn vị, cao hơn 70 đơn vị còn lại sau A1. Ca thời gian T06 đặt hạn toàn request là 150 ms, thời gian cần cho B1 là 100 ms và cho A2 là 40 ms: sau khi A1 timeout ở mốc 100 ms, gateway bỏ qua B1 và A2 trả lời sau 30 ms. Ca biên dùng cùng kịch bản nhưng thay phần thời gian còn lại cho A2 lần lượt bằng 40 ms và 39 ms; lượt A2 chỉ được bắt đầu ở ca 40 ms. Dùng thời gian điều khiển được và dữ liệu tổng hợp để kiểm tra thành công, timeout, lỗi và các giới hạn mà không cần gọi mạng hoặc dùng key thật.
- Dùng sẵn policy và phạm vi ứng dụng phục vụ kiểm thử. Định tuyến, fallback khi timeout và kiểm tra egress chạy qua điểm gọi Python nội bộ. Quản trị policy production, dashboard và luồng tích hợp bên ngoài thuộc lần giao tiếp theo.
- Giá trị ngân sách, tiêu chí chất lượng và quyền gửi dữ liệu ở production do team chốt theo AIP-01. Các giá trị thử chỉ dùng để nghiệm thu lát cắt này; việc áp dụng policy production vẫn tuân theo yêu cầu đánh giá hồi quy và phê duyệt của AIP-01.

### Đối chiếu yêu cầu F01 trong G1

| Mã PRD | Phần nghiệm thu ở `002` | Phần tích hợp tiếp theo |
| --- | --- | --- |
| `F01-01` | Điểm gọi nội bộ với ngữ cảnh app đã xác thực | Gateway API tương thích OpenAI và `model=auto` |
| `F01-02`–`F01-04` | Ba mức `difficulty` và tuyến an toàn theo policy khi không chắc chắn | Small LLM classifier, `task_type`, `confidence` và ngưỡng tin cậy |
| `F01-05`–`F01-07` | Chọn model theo độ khó, policy và ngân sách. Thử provider giả lập và fallback có giới hạn khi timeout | Tích hợp LiteLLM, dùng thêm task type/trạng thái model và [cấu hình fallback theo loại lỗi](#f01-07--fallback-theo-loại-lỗi) |
| `F01-08`–`F01-09` | Trace nội bộ có nhãn, policy, model, kết quả từng lượt và lý do fallback | Lý do chọn model và metadata đầy đủ qua Gateway API, Playground và Trace |
| `F01-10` | Kiểm thử quyền egress và che PII ở từng lượt | Chốt loại PII, quy tắc production và kiểm thử với provider tích hợp |

## Nghiệm thu tích hợp G1

### Kịch bản và yêu cầu

| Mã PRD | Hành vi cần có | Cách kiểm tra |
| --- | --- | --- |
| `F01-01` | Gateway nhận request tương thích OpenAI Chat Completions qua `POST /v1/chat/completions`. `model=auto` dùng router. Model được chỉ định phải có cấu hình và thuộc quyền của app. `GET /v1/models` liệt kê model được phép cho app đã xác thực qua F02. | Với hai app quyền khác nhau, gọi danh sách rồi thử dùng model ngoài quyền và key bị thu hồi. Các request bị từ chối không gọi provider. |
| `F01-02`, `F01-03`, `F01-04` | Small LLM classifier trả loại tác vụ, độ khó `easy` / `medium` / `hard` và độ tin cậy. Khi dưới ngưỡng hoặc không có phân loại hợp lệ, router dùng phương án an toàn do policy quy định. | Chạy tập có nhãn và tình huống confidence thấp; trace thể hiện nguồn phân loại và lý do dùng tuyến an toàn. |
| `F01-05`, `F01-06` | Router dùng phiên bản policy đang hiệu lực, loại tác vụ, độ khó, quyền và ràng buộc chi phí/chất lượng/độ trễ/capability để chọn model đủ điều kiện. Thực thi qua LiteLLM, có ít nhất ba model đã cấu hình gọi được, thuộc nhiều provider. | Dùng cấu hình để các request đi tới ba model; đổi policy giữa hai request rồi xác minh mỗi request giữ snapshot của mình cho tới khi kết thúc. |
| `F01-07` | Chỉ fallback khi [loại lỗi](#f01-07--fallback-theo-loại-lỗi) nằm trong `fallback_on` của policy đang áp dụng, theo thứ tự model hợp lệ và trong giới hạn số lần, thời gian, chi phí. Mỗi lượt kiểm tra lại egress và che PII. Trace ghi mã lỗi từng lượt. Hết phương án trả lỗi có mã request. | Giả lập timeout, HTTP 429, 5xx, lỗi kết nối, lỗi auth 401/403, lỗi 400 hoặc nội dung, loại lỗi bị bỏ khỏi policy và hết ngân sách; xác nhận đúng thứ tự, số lần gọi, payload đã che và mã lỗi trong trace. |
| `F01-08`, `F01-09` | Trả nội dung và metadata định tuyến theo quyền gồm mã request, classification, model ưu tiên/thực thi, lý do chọn, trạng thái fallback, độ trễ và chi phí khi đủ dữ liệu. Trace gửi F04 ghi thêm policy version, kết quả từng lượt và lý do chuyển tuyến. Playground F02 hiển thị kết quả từ Gateway và liên kết được tới trace theo mã request. | Dùng một request thành công và một request fallback; so khớp mã request và model giữa API, Playground, history và trace. Kiểm tra cách thể hiện khi thiếu dữ liệu chi phí. |
| `F01-10` | Che PII và kiểm tra quyền gửi trước mỗi lượt ra provider ngoài, kể cả classifier nếu chạy bên ngoài và model dự phòng. Nếu che thất bại, chặn lượt gửi ra ngoài; trace chỉ chứa dữ liệu được phép. | Gửi dữ liệu PII tổng hợp qua nhiều lượt, kể cả ép lỗi bộ che; kiểm tra payload thực tế mà từng provider nhận và dữ liệu lưu trace. |

### F01-07 — Fallback theo loại lỗi

Bản mặc định ban đầu được duyệt ngày 29/11/2026. Bản cập nhật Demo Day bổ sung `auth` vào mặc định cho policy mới. Policy chọn tập con của năm loại được phép trong trường [`fallback_on`](../004-f03-model-routing-policy/spec.md#f03-07--loại-lỗi-được-fallback). Mỗi model chỉ được thử một lần trong một request; gateway không gọi lại cùng model.

| Loại lỗi | Nguồn | Mã lỗi của lượt trong trace | Fallback |
| --- | --- | --- | --- |
| `timeout` | Hết hạn chờ của lượt, timeout của SDK, HTTP 408 hoặc 504 | `ATTEMPT_TIMEOUT` | Mặc định bật |
| `rate_limited` | HTTP 429, gồm cả hết quota | `PROVIDER_RATE_LIMITED` | Mặc định bật |
| `server_error` | HTTP 5xx khác 504 | `PROVIDER_SERVER_ERROR` | Mặc định bật |
| `connection` | Không kết nối được hoặc đứt kết nối khi gọi provider | `PROVIDER_CONNECTION_ERROR` | Mặc định bật |
| `bad_request` | HTTP 4xx khác 401, 403, 408, 429 | `PROVIDER_BAD_REQUEST` | Không cấu hình được |
| `auth` | HTTP 401 hoặc 403 từ provider | `PROVIDER_AUTH_ERROR` | Mặc định bật cho policy mới |
| `content` | Provider báo vi phạm chính sách nội dung | `PROVIDER_CONTENT_REJECTED` | Không cấu hình được |
| `unknown` | Lỗi xử lý phản hồi hoặc lỗi chưa phân loại | `PROVIDER_ERROR` | Không cấu hình được |

- Phân loại dựa trên nguyên nhân gốc: lỗi đường truyền, rồi mã HTTP mà provider thực trả. Mã 500 hoặc 422 do thư viện tự gán cho lỗi xử lý nội bộ không được coi là lỗi của provider.
- Một số provider không báo riêng lỗi nội dung; khi đó lượt được ghi `PROVIDER_BAD_REQUEST` và cũng không fallback. Phản hồi rỗng (`OUTPUT_TOKEN_LIMIT`: hết token khi chưa có nội dung; `EMPTY_COMPLETION`: không trả nội dung) là lỗi của model nên luôn thử model hợp lệ tiếp theo nếu request còn hạn, không phụ thuộc `fallback_on` (từ 10/12/2026; trước đó kết thúc request). Hết model mà lượt cuối là phản hồi rỗng thì trả `502` với đúng mã đó. Model chỉ định trực tiếp không chuyển model.
- Lượt thất bại có trạng thái `timeout` khi loại là `timeout`, các loại còn lại có trạng thái `error`. `fallback_used` là `true` khi sau lượt thất bại có thêm một lượt khác.
- Snapshot có `fallback_on` đã lưu giữ nguyên danh sách. Xác thực key và quyền ứng dụng diễn ra trước lượt gọi provider.
- Loại lỗi không nằm trong `fallback_on`: `timeout` trả `504 GATEWAY_TIMEOUT`, loại khác trả `502 PROVIDER_ERROR`. Hết model hợp lệ với `model=auto` trả `503 NO_ROUTE`; hết deadline trả `504 GATEWAY_TIMEOUT`. Sau ít nhất một lượt gọi lỗi, nếu các model còn lại bị bỏ vì không đủ thời gian (`insufficient_time`, `deadline_exhausted`) thì cũng trả `504 GATEWAY_TIMEOUT`. Model chỉ định trực tiếp không chuyển model.
- HTTP 429 và 503 ghi usage bằng 0. Các lỗi khác để chi phí chưa rõ khi provider không báo usage. Ngân sách dispatch đã hạch toán cho lượt lỗi vẫn được tính.

#### Khôi phục PII theo request

Gateway thay PII bằng token đánh số theo loại, ví dụ `[EMAIL_1_<mã-request>]`. Phần ngẫu nhiên thay đổi theo request để token từ hội thoại khác không ánh xạ lại dữ liệu. Chỉ token đầy đủ thuộc request được khôi phục trong câu trả lời cho ứng dụng. Danh sách ánh xạ nằm trong bộ nhớ request. Khóa và mật khẩu luôn được che, kể cả trong chế độ `off`.

`F01_RESPONSE_PII_FILTER=mask` là mặc định. `off` giữ PII model tự sinh, `mask` che và `block` trả lỗi khi phản hồi còn PII do model sinh. Active Gateway nhận ngoại lệ theo app qua `F01_RESPONSE_PII_FILTER_OVERRIDES`, ví dụ `app:off,app2:block`. Chỉ giá trị khác mặc định tham gia fingerprint. Cache bỏ qua request có PII và từ chối ghi phản hồi còn PII, kể cả khi app dùng `off`.

#### Circuit breaker theo provider

Gateway dùng chung trạng thái theo `provider_id` trong mỗi tiến trình. Sau 5 lỗi liên tiếp trong nhóm timeout, lỗi máy chủ hoặc lỗi kết nối, Gateway bỏ qua provider 30 giây và ghi `provider_circuit_open` cho model bị bỏ qua. Lượt bị bỏ qua không tiêu ngân sách lượt gọi. Hết thời gian mở, chỉ một request được thử một lượt. Thành công đóng circuit, lỗi thuộc nhóm đếm mở lại circuit. Các provider khác tiếp tục xử lý bình thường. Đổi ngưỡng hoặc thời gian qua `F01_CIRCUIT_FAILURES` và `F01_CIRCUIT_OPEN_SECONDS`. Fingerprint đưa cấu hình này vào bằng chứng hồi quy.

#### Mô phỏng timeout online

`F01_FAULT_INJECTION_APP_IDS` mặc định rỗng. Với app được liệt kê, thẻ `[simulate-timeout]` trong message người dùng làm lượt sinh hợp lệ đầu tiên kết thúc với `SIMULATED_TIMEOUT`. Lượt mô phỏng có usage và chi phí 0, bỏ qua cache và tuân theo policy fallback. Gateway bỏ thẻ khỏi mọi message trước bước phân loại và gửi provider, kể cả khi app không bật mô phỏng. Chế độ demo local dùng cùng đường xử lý và giữ thời gian chờ đã cấu hình.

## Điều kiện hoàn thành F01

- Gateway API, Playground và Trace đi qua cùng luồng routing. Bài kiểm tra xuyên suốt xác nhận cả luồng thành công và fallback được phép.
- Trong môi trường development, Playground có thể thử một phiên bản bản nháp theo phạm vi ứng dụng qua loopback khi backend được cấu hình phiên bản và thời điểm hết hạn. Quyền ứng dụng, egress, PII và giới hạn lượt gọi vẫn được kiểm tra. Trace ghi phiên bản đã dùng. Gateway API và trạng thái kích hoạt F03 tiếp tục dùng chính sách đã áp dụng.
- Bài demo định tuyến thực tới ít nhất ba model đã cấu hình. Các nhánh lỗi, quyền và bảo vệ PII phải kiểm thử được bằng provider giả lập có thể quan sát payload.
- Schema extension của response tương thích OpenAI, tập model thật, taxonomy và ngưỡng confidence, phạm vi PII và danh sách lỗi có thể fallback chốt trong plan tích hợp (đang là đề xuất ở mục F01-07). Dùng [PRD G1](../../docs/g1/PRD.md#f01-intelligent-auto-routing) và [hợp đồng tích hợp](../001-aip-01-gateway/feature-map.md) khi chốt với F02–F05.
- Nâng cấp bảo mật `safety-4`, chế độ xử lý prompt injection (`flag`/`block`, trả `400 SAFETY_BLOCKED` khi chặn) và quyền egress theo ứng dụng được mô tả chi tiết tại [Đặc tả 009 — Nâng cấp Guardrail & Global Policy](../009-router-safety-global-policy/spec.md).
