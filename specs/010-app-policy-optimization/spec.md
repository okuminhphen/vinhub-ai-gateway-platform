# Feature Specification: Agent tối ưu routing policy theo ứng dụng

**Feature Branch** `codex/app-policy-recommendations`  
**Created** 2026-12-04  
**Status** Implemented (pilot)

Platform Admin xem đề xuất dựa trên metrics lịch sử cho từng ứng dụng, duyệt draft, so sánh routing A/B và nhận cảnh báo vượt ngân sách. Chatbot và phân tích định kỳ dùng cùng bằng chứng. Preference theo ứng dụng và kết quả thử nghiệm giúp hệ thống tính lại đề xuất ở các vòng sau. Đây là phần mở rộng sau G1 của AIP-01 FR-011. [AIP-01](../001-aip-01-gateway/spec.md) · [Kế hoạch đã chốt](../../tasks/policy-optimization/plan.md)

## User Scenarios & Testing

**Phạm vi dashboard hiện tại.** Routing Policy chỉ hiển thị Policy thủ công và Thử nghiệm A/B. Các luồng chat, đề xuất và lưu ưu tiên bên dưới vẫn được hỗ trợ qua API cho Admin. Dashboard không còn giao diện trợ lý. Lịch phân tích và dữ liệu hiện có được giữ nguyên.

### US1 · Hỏi chatbot cách tối ưu policy đang chạy (P1)

Admin chọn ứng dụng qua API và hỏi “Tối ưu policy hiện tại cho tôi”. Trợ lý đọc Dynamic Jev, preference và trace của app, rồi trình bày một thay đổi có căn cứ hoặc lý do thiếu tín hiệu.

**Independent Test** — Dùng app có Dynamic Jev active và trace hợp lệ. Kiểm tra fallback khác provider sau lỗi chưa phục hồi, chuyển sang ưu tiên độ trễ/chi phí khi có model phù hợp hơn, và chuyển về Cân bằng khi tỷ lệ lỗi từ 20%. Diff hiển thị snapshot, số đo và link trace.

1. **Given** mẫu đủ và ứng viên đủ điều kiện, **when** Admin hỏi tối ưu, **then** chatbot trình bày diff, cost đã đo, số mẫu, trace và điều kiện cần kiểm thử. Chi phí dành trước cho lượt gọi được ghi riêng với chi phí thực đo.
2. **Given** cùng phiên chat, **when** Admin hỏi tiếp “Vì sao không dùng mini?”, **then** chatbot dùng cùng app và proposal, giải thích bằng số liệu liên quan. Nếu policy đã đổi, chatbot đánh dấu đề xuất cũ.
3. **Given** thiếu mẫu, cost hoặc model phù hợp, **when** Admin hỏi, **then** hệ thống ghi dữ kiện còn thiếu và không tạo diff thiếu căn cứ.

### US2 · Duyệt proposal để tạo draft và quyết định kích hoạt (P1)

Admin xem bằng chứng và xác nhận tạo draft hoặc bỏ qua proposal qua API. Trên dashboard, liên kết phiên bản từ tab **Thử nghiệm A/B** mở đúng phiên bản trong **Policy thủ công**. Liên kết cũ `?view=advisor` mở tab thủ công. Admin xác nhận riêng và ghi lý do khi kích hoạt hoặc khôi phục policy.

**Independent Test** — Seed một proposal. Hai lần gửi cùng quyết định tạo đúng một draft. Ca bỏ qua và ca proposal đã cũ giữ policy active.

1. **Given** proposal hợp lệ, **when** Admin xác nhận tạo draft, **then** hệ thống tạo một version bất biến và ghi người duyệt, lý do và liên kết proposal.
2. **Given** active, catalog hoặc preference ảnh hưởng quyết định đã đổi, **when** Admin duyệt proposal cũ, **then** hệ thống yêu cầu phân tích lại.
3. **Given** draft có cấu hình hợp lệ, **when** Platform Admin xác nhận kích hoạt và nhập lý do, **then** hệ thống áp dụng bản nháp và ghi audit.

### US3 · Tạo policy đầu tiên và nhớ preference của app (P2)

Admin đặt ngân sách, mục tiêu chất lượng và ưu tiên cho app, rồi hỏi “Đề xuất hộ tôi một policy khi tạo mới”.

**Independent Test** — Dùng hai app có catalog hoặc preference khác nhau. Hỏi tạo mới khi app thứ nhất kế thừa Global Policy và app thứ hai chưa có policy. Kiểm tra mỗi câu trả lời dùng đúng app và preference của nó.

1. **Given** app kế thừa global, **when** chatbot đề xuất một cấu hình khởi đầu, **then** giao diện ghi rõ nguồn policy đang áp dụng, các giả định và phạm vi app của proposal.
2. **Given** app chưa có lịch sử, **when** có cấu hình tham chiếu đủ căn cứ, **then** chatbot ghi đây là cấu hình cần kiểm thử. Nếu thiếu thông tin bắt buộc để chọn, chatbot chỉ hỏi thông tin đó.
3. **Given** một ưu tiên được nhập trong chat, **when** Admin xác nhận lưu, **then** app có preference version mới và audit. Khi đổi app hoặc mở phiên khác, chatbot áp dụng đúng ngữ cảnh và quyền.

### US4 · Tự phân tích lịch sử theo lịch (P2)

Admin bật phân tích định kỳ cho app. Hệ thống kiểm tra metrics mỗi ngày và hiển thị proposal mới khi đủ điều kiện.

**Independent Test** — Giả lập hai lượt cùng kỳ và một lượt ngày kế tiếp. Kiểm tra không có đề xuất trùng, không phát sinh gọi LLM, và lượt sau phản ánh dữ liệu mới.

1. **Given** đủ tín hiệu mới, **when** đến kỳ, **then** hệ thống lưu tối đa một proposal cho app với phạm vi bằng chứng và version liên quan.
2. **Given** không có cơ hội đủ căn cứ hoặc một đề xuất tương tự đang mở, **when** đến kỳ, **then** hệ thống ghi lý do bỏ qua và không gửi thông báo đề xuất.
3. **Given** policy đã được kích hoạt, **when** kỳ sau đã đủ mẫu, **then** phân tích sử dụng đúng phiên bản và dữ liệu sau kích hoạt. Kết quả A/B hợp lệ được dùng để ưu tiên hoặc bỏ đề xuất tiếp theo.

### US5 · Thử A/B định tuyến và xem bằng chứng (P2)

Admin dùng một app để so policy active A và draft B. Khi tạo thử nghiệm live, Admin chọn chia theo request hoặc Gateway key. Admin xác nhận trực tiếp và ghi lý do rồi xem chất lượng, chi phí, latency và lỗi theo từng nhánh.

**Independent Test** — Với app đã opt-in, dùng Gateway key gửi request vào cả hai nhánh. Mỗi request chạy đúng một snapshot Dynamic Jev. Kiểm tra gán cố định theo key, cap, dừng B khi chạm guardrail và kết quả khi thiếu mẫu. Manifest cũ có mã held-out tiếp tục đối chiếu bằng chứng đã ghi.

1. **Given** A và B đúng scope, bằng chứng phù hợp còn hiệu lực và Admin đã duyệt thử, **when** có request đủ điều kiện, **then** request được gán A hoặc B một cách ổn định. Hệ thống ghi nhánh và kết quả kể cả khi request lỗi. Với live, request phải qua Gateway key còn hiệu lực của app và thuộc danh sách nếu có. Playground nằm ngoài thử nghiệm.
2. **Given** chạm giới hạn thử, hết hạn hoặc bằng chứng không còn hiệu lực, **when** có request mới, **then** hệ thống ngừng cấp B. Request đang chạy giữ snapshot đã nhận và policy active giữ trạng thái.
3. **Given** thiếu mẫu, thiếu số đo bắt buộc hoặc tỷ lệ gán lệch có ý nghĩa, **when** Admin mở kết quả, **then** báo cáo hiển thị lý do chưa thể kết luận và các số thực đo.

### US6 · Nhận cảnh báo vượt ngân sách qua email hoặc Slack (P2)

Admin chọn kênh được phép theo app. Khi vượt ngân sách trong cửa sổ đã cấu hình, hệ thống ghi cảnh báo và gửi thông báo tới từng kênh đã bật.

**Independent Test** — Giả lập app vượt ngưỡng, xử lý cùng sự kiện hai lần và một lỗi gửi tạm. Kiểm tra thông báo đến đúng hai adapter thử, thông tin đo có nguồn và dashboard phân biệt đang gửi, đã gửi hoặc gửi thất bại.

1. **Given** số đo chi phí đã biết vượt ngưỡng, **when** đến lần kiểm tra cảnh báo, **then** mỗi kênh đã bật có một công việc gửi cho cùng sự kiện.
2. **Given** số đo đã biết còn dưới ngưỡng nhưng coverage thiếu, **when** kết quả được trình bày, **then** ứng dụng ghi thiếu dữ liệu thay vì kết luận tổng chi phí đã biết là tổng thực.
3. **Given** lần gửi lỗi, **when** thử lại, **then** hệ thống giữ cùng danh tính thông báo, ghi trạng thái và báo lỗi cuối nếu hết lượt thử lại.

### Edge Cases

- Mô hình chat hoặc một công cụ lỗi. Proposal đã lưu vẫn xem được. Lỗi hoặc phần thiếu số liệu hiển thị rõ để Admin chọn thử lại hoặc tiếp tục xem bằng chứng.
- Chỉ có cache hit, request chỉ định model thủ công hoặc timeout mô phỏng. Bộ tối ưu fallback thật phải phân biệt và loại các tín hiệu này khỏi mẫu suy luận tương ứng.
- Lỗi chặn an toàn, thiếu quyền egress, timeout và quota là các nhóm riêng. Đề xuất Routing Policy giữ nguyên guardrail của app.
- Khi Admin yêu cầu đề xuất Guardrail Policy, trợ lý tính số lượt bị chặn đầu vào và số request có lượt che PII từ trace gốc của app trong 7 ngày, bỏ cache hit và request bị hủy. Cần ít nhất 30 request. Tín hiệu che PII có thể đề xuất bổ sung che ở lớp chưa dùng, và mã chặn injection có thể đề xuất gắn cờ. Chỉ dùng số tổng hợp và không suy ra loại PII hay tỷ lệ chặn nhầm. Trợ lý lưu bản nháp chưa áp dụng và giữ bản nháp sẵn có. Admin mở bản nháp trong Guardrail Policy để mô phỏng, rồi xác nhận áp dụng qua luồng F03.
- App bị tắt, thiếu quyền, đổi snapshot hoặc đổi runtime. Hệ thống không mở thử nghiệm live và vô hiệu hóa các quyết định dựa trên cấu hình cũ.
- Budget thử nghiệm và ngưỡng thông báo là hai ràng buộc riêng. Khi không thể bảo đảm giới hạn thử, hệ thống ngừng cấp B trước khi gọi provider.
- Lỗi audit, chạy đồng thời hoặc gửi lại quyết định. Hệ thống chỉ ghi một hiệu lực nghiệp vụ. Lần gửi thông báo có kết quả bất định được theo dõi riêng với lần xác nhận thất bại.
- A/B qua các phiên hoặc lượng traffic quá thấp. Kết quả chưa đủ bằng chứng được giữ riêng, không tự chọn nhánh thắng.

## Requirements

### Functional Requirements

| ID | Yêu cầu |
| --- | --- |
| FR-001 | Mỗi lần phân tích, chat, preference, proposal, thử nghiệm hoặc gửi cảnh báo có đúng một app đã xác thực. Admin chỉ làm việc trên app thuộc phạm vi quản trị. |
| FR-002 | Chatbot hỗ trợ intent tối ưu và tạo mới, tự chọn công cụ đã cấp để đọc bằng chứng, giữ ngữ cảnh theo app và trả thẻ có policy trước/sau hoặc ghi rõ chưa có policy để so. Lượt đầu yêu cầu model chọn tool. Hệ thống phân biệt chưa gọi được tool, thiếu bằng chứng, vướng điều kiện và có đề xuất. Lỗi tool hoàn tất lượt chat với trạng thái an toàn để Admin tiếp tục hỏi. |
| FR-003 | Diff có đúng snapshot nguồn, version/hash, preference, cửa sổ, phạm vi mẫu, kết quả kiểm tra và các trace được phép. Trình bày riêng số thực đo, ước tính và dữ kiện thiếu. |
| FR-004 | Tối ưu Dynamic Jev dùng trace cùng app/phiên bản và model đã xác minh trong pool. Fallback ưu tiên model khác provider đã thành công và còn vừa ngân sách. Có thể chuyển chiến lược theo p95, chi phí hoặc lỗi từ 20%. Đề xuất chi phí đồng bộ trần ước tính Jev và giới hạn request theo preference. Loại trace explicit, cache hit, cờ an toàn, thử nghiệm, hủy và timeout mô phỏng. |
| FR-005 | Lập lịch mặc định mỗi 24 giờ theo app bật tính năng, phân tích bằng logic kiểm thử được và ghi lý do bỏ qua. Retry và trùng kỳ không mở proposal trùng. Đường định kỳ không gọi LLM. Nếu có draft mới hơn bản active hoặc đã có đề xuất tương đương đang chờ, worker ghi lý do và bỏ qua. |
| FR-006 | Lưu preference version theo app, tách ràng buộc bắt buộc khỏi ưu tiên. Ghi người đổi và thời điểm. Thay đổi preference bắt buộc có xác nhận lưu riêng. Chat có phạm vi Admin/app và xóa được. |
| FR-007 | Proposal tạo mới trên app thiếu lịch sử chỉ dùng mẫu, catalog và benchmark đã duyệt. Kết quả phải ghi giả định, tình trạng kế thừa global nếu có và bài kiểm tra cần chạy. Proposal áp dụng riêng cho app. |
| FR-008 | Admin có hai hành động rõ ràng là tạo draft hoặc bỏ qua. Hệ thống tái kiểm scope và base, lưu kết quả cùng audit và trả cùng draft khi retry cùng quyết định. Chatbot chỉ đề xuất và validate. Admin có thể bỏ qua đề xuất đã cũ và việc tạo draft từ đề xuất đó bị từ chối. |
| FR-009 | A/B mặc định dùng xác nhận trực tiếp của Platform Admin, với lý do 10–500 ký tự. Live yêu cầu app đã opt-in. Khi caller gửi `held_out_run_id`, hệ thống kiểm bằng chứng theo quy tắc tương thích cho đúng snapshot và runtime. Áp dụng vào policy active dùng xác nhận riêng của F03. |
| FR-010 | Một app có tối đa một thử đang chạy. Ghim hai snapshot và định nghĩa traffic, đơn vị phân nhóm, tỷ lệ, thời hạn, cap, chỉ số và điều kiện dừng trước khi thử. Mỗi request chạy một nhánh. Thử live dùng ID request do Gateway tạo hoặc ID Gateway key đã xác thực. Chia theo Gateway key cần danh sách và đủ key phân biệt khi tạo và bắt đầu. Chia theo request cho phép bỏ trống danh sách để mọi key hợp lệ của app tham gia. Fixture chỉ chia theo request trong môi trường test. |
| FR-011 | Giữ bằng chứng A/B cho cả request thành công và lỗi. Dừng cấp B khi guardrail chạm, hết hạn, vượt cap hoặc bằng chứng mất hiệu lực. Sau đó hệ thống dùng A cho request mới khi A vẫn là active. Các ràng buộc F01 áp dụng như nhau cho hai nhánh. |
| FR-012 | Hiển thị số mẫu và độ phủ theo biến thể, p95, chi phí, tỷ lệ lỗi và chất lượng có nguồn. Cảnh báo lệch tỷ lệ gán và báo chưa kết luận nếu thiếu điều kiện. Kết quả A/B hợp lệ gắn với policy và làm đầu vào cho phân tích kỳ sau, không tự kích hoạt. Chi phí thiếu usage giữ phần dự trù và báo thiếu độ phủ. Báo cáo nêu đơn vị gán và dùng số đơn vị đó để kiểm cỡ mẫu và SRM. Kiểm SRM cần tối thiểu năm đơn vị kỳ vọng mỗi nhánh. Với live theo request, cảnh báo cùng một client có thể gặp cả hai nhánh được hiển thị độc lập với kết luận. |
| FR-013 | Cảnh báo chi phí tiếp tục xuất hiện trên dashboard và được đưa tới email và/hoặc Slack do Admin bật cho app. Gom trùng theo sự kiện và kênh, thử lại có giới hạn và ghi trạng thái từng kênh. |
| FR-014 | Dữ liệu vận hành gửi tới provider chat hoặc kênh thông báo giới hạn ở metadata được phép, đã lọc theo app. Câu hỏi chat được lọc dữ liệu nhạy cảm trước khi gọi provider. Giao diện, log, công cụ và thông báo không để lộ prompt Gateway, output thô, PII hay bí mật. |
| FR-015 | Mọi quyết định tạo draft, bỏ qua, bắt đầu/dừng thử và kích hoạt phải đối chiếu được bằng actor, app, version và timestamp. |

### Tối ưu theo lịch sử khi dùng Routing Policy chung

- Chat và tác vụ theo lịch lấy phiên bản có hiệu lực của app, gồm policy dùng chung hoặc toàn hệ thống. Đề xuất tối ưu từ nguồn chung tạo bản nháp riêng sau khi Admin xác nhận. Phiên bản nguồn và các app khác giữ trạng thái đang áp dụng.
- Phân tích tối ưu cần ít nhất 30 request đủ điều kiện trong 7 ngày. Khi so chi phí hoặc độ trễ, mỗi model được so cần ít nhất 10 số đo. Tín hiệu fallback hoặc tỷ lệ lỗi cần ít nhất 3 lỗi phù hợp. IRT chỉ dùng trace được chấm bởi IRT khi tính đề xuất. Chat ghi cỡ mẫu thực tế, chi phí ghi nhận, p95 và độ phủ.
- Với IRT, đề xuất độ trễ bỏ model chậm đã đo khỏi danh sách cho phép đã khai báo và giữ chế độ định tuyến. Thay đổi chi phí và độ ổn định chỉ có đề xuất khi cấu hình làm đổi chế độ hoặc giới hạn có hiệu lực. Chuỗi dự phòng IRT ưu tiên model được cấu hình nếu model đó đủ điều kiện. Các số đo lịch sử là căn cứ để thử bản nháp. Việc đo trên cấu hình ứng viên xác nhận tác động trước khi phát hành.

### Key Entities

- **Preference và phiên chat** — cấu hình có version của app và ngữ cảnh lượt hỏi thuộc một Admin và app.
- **Lượt phân tích và đề xuất** — phạm vi thời gian, tín hiệu, số mẫu, trace, policy nguồn, ứng viên và trạng thái review.
- **Quyết định duyệt** — actor, lý do, phiên bản đầu vào, draft hoặc kết quả bỏ qua.
- **Thử nghiệm và quan sát A/B** — A/B, bằng chứng, đơn vị gán, cap, hạn, trạng thái và kết quả theo nhánh.
- **Cảnh báo và lần gửi** — mức ngân sách, số đo có độ phủ, kênh, trạng thái gửi và số lần thử lại.

## Success Criteria

### Measurable Outcomes

- **SC-001** — Chat trả đúng chiến lược, trọng số và model theo trace Jev. Tối ưu sinh diff `smart_routing` và `constraints` có thể đối chiếu với bản nháp đã tạo. Câu hỏi tiếp theo dùng đúng app và proposal.
- **SC-002** — Trong các ca thử retry và chạy đồng thời, một app/kỳ chỉ ghi một kết quả phân tích hữu hiệu, một tín hiệu chỉ mở một proposal tương đương đang chờ, một quyết định chỉ tạo một draft và phân tích định kỳ gọi LLM 0 lần.
- **SC-003** — Các ca từ chối, thiếu quyền, thiếu/hết hạn/sai bằng chứng, đổi version và gửi lại quyết định đều giữ trạng thái active đúng theo hợp đồng F03.
- **SC-004** — Tất cả request đủ điều kiện trong fixture A/B có một nhánh và một snapshot. Báo cáo chứa cả lượt lỗi, phát hiện lệch tỷ lệ fixture và dừng cấp request mới vào B khi chạm guardrail.
- **SC-005** — Một sự kiện vượt ngân sách tạo được trạng thái gửi đối chiếu trên cả hai kênh giả lập khi cùng bật. Xử lý lại không tạo thêm công việc gửi cho cùng sự kiện và kênh.
- **SC-006** — Hai app thử giữ dấu vết preference, chat và proposal tách riêng. Mọi lỗi dữ liệu thiếu và thiếu quyền có trạng thái hoặc thông báo rõ ràng cho Admin.
- **SC-007** — Ghi số gọi provider ngoài pipeline hiện có và p50/p95 Gateway khi bật/tắt A/B trên cùng fixture. Một request A/B không chạy thêm chiến lược đối chứng. Ngưỡng latency live do Admin chốt trước thử.

## Assumptions

- Pilot bắt đầu với PhungAPP và một app kiểm tra cách ly. Thứ tự giao có thể kết thúc MVP đầu ở US1 + US2, còn feature đầy đủ bao gồm cả US3–US6.
- Mặc định pilot dùng cửa sổ 7 ngày và mỗi 24 giờ phân tích. Điều kiện mẫu và cận cải thiện của live được cấu hình trước khi bật. Fixture đi qua các ngưỡng đã ghi cho fixture của riêng nó.
- A/B trước hết chạy fixture. Bật traffic thật chỉ sau khi Admin duyệt app, quyền egress, ngân sách, cách phân nhóm và ngưỡng dừng. Thiếu cấu hình thì để live tắt. 10% B là ví dụ, tỷ lệ còn phụ thuộc cỡ mẫu và mức ảnh hưởng được duyệt.
- Live theo request phù hợp khi cần so chỉ số theo từng request. Nếu cần giữ các request của một Gateway key trong cùng nhánh, Admin chọn chia theo Gateway key.
- Ưu tiên và đề xuất tối ưu áp dụng theo app. Admin xác nhận riêng khi tạo draft và kích hoạt phiên bản.
- Thông báo thật cần đích được Admin cấu hình. Có thể nghiệm thu bằng adapter giả lập. Memory chat theo giới hạn lưu và chính sách PII hiện hành. Trước live, Admin phải chốt thời hạn lưu và quyền gửi ngoài.

