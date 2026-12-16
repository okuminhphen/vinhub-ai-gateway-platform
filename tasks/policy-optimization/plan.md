# Kế hoạch triển khai tối ưu routing policy theo ứng dụng

Bản bàn giao để cập nhật spec và chia việc. Phạm vi gồm chatbot dành cho Platform Admin, phân tích metrics định kỳ, thử A/B routing, cảnh báo ngân sách qua email/Slack, duyệt policy và lưu preference theo app. Đặc tả AIP-01 đã xếp các chức năng này vào FR-011 sau G1. [Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Checklist triển khai Spec Kit](../../specs/010-app-policy-optimization/tasks.md)

## 1. Kết quả cần demo

1. Admin mở **Policies**, chọn một app và hỏi **“Tối ưu policy hiện tại cho tôi”**. Chatbot gọi công cụ để lấy policy đang áp dụng, preference và metrics. Nó trả đúng một đề xuất có policy trước và sau, diff, lý do, nguồn số liệu và cách kiểm thử.
2. Khi Admin hỏi **“Đề xuất policy khi tạo mới”**, chatbot đưa ra cấu hình khởi đầu từ catalog được phép, preference và benchmark phù hợp. Nếu app đang kế thừa Global Policy, màn hình ghi rõ cấu hình đang có hiệu lực và phạm vi của draft mới. App chưa có dữ liệu vẫn xem được cấu hình tham chiếu khi có mẫu khả dụng đã duyệt.
3. Worker định kỳ chạy cùng bộ phân tích cho từng app. Đề xuất tự xuất hiện trong Policies khi có tín hiệu đủ mạnh và khác đề xuất đã mở. Admin có thể hỏi chatbot về đề xuất đó hoặc xem thẻ bằng chứng trực tiếp.
4. Admin có thể bỏ qua hoặc tạo draft. Sau validate và hồi quy, Admin có thể duyệt một thử nghiệm A/B. Dashboard hiển thị A/B, số mẫu, chất lượng, chi phí và độ trễ. Admin quyết định kích hoạt sau khi xem kết quả.
5. Khi chi phí vượt ngưỡng cấu hình, dashboard ghi cảnh báo và kênh email/Slack đã bật nhận thông báo. Worker dùng kết quả A/B và metrics sau khi đổi policy làm dữ liệu cho lượt phân tích tiếp theo.

## 2. Hiện trạng và phạm vi

| Phần | Đã có | Cần xây |
| --- | --- | --- |
| F01 và F03 | Snapshot, model catalog, fallback, kiểm tra ngân sách, policy có version, kiểm tra fingerprint và xác nhận kích hoạt | Gắn thử nghiệm với snapshot đã duyệt và chọn biến thể A/B cho đúng app |
| F04 | Trace theo app, model chính và fallback, classifier, cost, latency, lỗi, bộ lọc Overview và ngưỡng cảnh báo | Gắn nhãn thử nghiệm vào trace, đọc metrics theo biến thể, gửi cảnh báo ra kênh ngoài |
| F05 | Benchmark, held-out gate, báo cáo và bằng chứng gắn với ứng viên | So sánh A/B, lưu kết quả quan sát và đưa trở lại vòng đề xuất |
| MVP nhánh `codex/app-policy-recommendations` tại `0b4c15b` | API đọc đề xuất fallback theo app, trả diff và trace ID. Fixture tái hiện ca v20 → v21. API này chưa có trên `develop` tại mốc kiểm tra | Lưu proposal, nối Policies với chatbot, thêm worker, preference và phương án tạo mới |

Pilot dùng **một app mỗi lượt phân tích**, bắt đầu với PhungAPP và một quy tắc tối ưu fallback do timeout/ngân sách. Thử nghiệm dùng tối đa một cặp A/B đang chạy trên mỗi app. A/B thay cả snapshot routing, với một thay đổi được chỉ rõ trong diff. Mở rộng sang đổi model chính, threshold classifier, routing weight hoặc rate limit cần tiêu chí và bằng chứng riêng. [Hợp đồng F01–F05](../../docs/Contracts.md) · [Đặc tả F05](../../specs/006-f05-evaluation-optimization/spec.md) · [Bộ phân tích hiện có](../../src/evaluation/advisor/recommendations.py)

## 3. Kiến trúc

```text
Router F01 ──► Trace F04 ─────────────────────────────────────────┐
                                                                ▼
Worker theo lịch ────► Bộ phân tích và validate ◄──── Tools đọc dữ liệu
                            │                            ▲
                            ▼                            │
                    Proposal trong PostgreSQL      Chatbot trong Policies
                            │
                            ▼
      Admin tạo draft ──► F05 held-out ──► Admin duyệt chạy A/B
                                                    │
                                                    ▼
                                   Router chọn A hoặc B ──► Trace F04
                                                    │
                                                    ▼
                                    Báo cáo ──► Admin quyết định kích hoạt

F04 phát hiện vượt ngưỡng ──► Hàng đợi gửi cảnh báo ──► Email hoặc Slack
```

- **Router** chịu trách nhiệm chọn biến thể, chạy một snapshot và ghi trace. Backend giữ phân quyền, egress, PII, guardrail, ngân sách và các quy tắc fallback F01 cho cả hai nhánh. Cấu hình thử nghiệm đọc từ bản đã tải sẵn hoặc cache ngắn có cơ chế vô hiệu hóa. Đo độ trễ tăng thêm trước khi bật live.
- **Bộ phân tích bằng code** phục vụ cả worker và chatbot. Một nơi tính metrics, kế hoạch ngân sách, chọn ứng viên và validate. Worker chỉ cần hạ tầng Python/PostgreSQL hiện có cho pilot. Chạy phân tích theo lịch ngoài vòng đời mỗi tiến trình HTTP để nhiều replica web cùng khởi động vẫn chỉ có một lượt phân tích cho mỗi app và kỳ chạy.
- **Chatbot** cấp cho LLM các công cụ có schema rõ, giới hạn theo app và quyền của Admin. Mô hình chọn thông tin cần đọc và diễn giải bằng chứng. Các khoản chi phí, diff, kết quả validate và trạng thái duyệt lấy từ dữ liệu backend. Lượt chạy theo lịch bỏ qua lớp LLM. [Hướng dẫn thiết kế workflow và agent](https://www.anthropic.com/research/building-effective-agents#what-are-agents)
- **PostgreSQL** lưu preference, proposal, lượt duyệt, cấu hình A/B và hàng đợi gửi cảnh báo. Tái dùng audit F03, kết quả F05 và trace F04. Thêm aggregate hoặc cache khi số đo cho thấy truy vấn hiện có không đủ nhanh.

## 4. Chatbot và memory

Chat mở từ trang Policies, có app được chọn và policy version đang xem. Với đề xuất từ metrics, backend luôn lấy snapshot active của app tại lúc phân tích. Một lượt hỏi có giới hạn số lần gọi tool, timeout và kích thước dữ liệu lấy về. Tool trả metadata có cấu trúc. Tool đọc lỗi tự do chỉ bổ sung khi có nguồn log được phép, đã che PII và chứa đoạn trích nhỏ. [Quy trình duyệt UI trong client](../../client/AGENTS.md)

| Công cụ đề xuất | Đầu vào và đầu ra |
| --- | --- |
| Đọc ngữ cảnh app | Backend lấy app từ phiên chat đã xác thực. Trả preference đang hiệu lực, policy riêng hoặc Global Policy đang áp dụng, policy version và fingerprint. |
| Đọc metrics và trace | Chọn cửa sổ, phiên bản và nhóm đã cho phép. Trả số mẫu, số lượt lỗi theo mã, cost, p95 và độ phủ số liệu. Trace trả ID và metadata đã lọc. |
| Đề xuất tối ưu | Gọi bộ phân tích hiện có. Trả một diff, bằng chứng, điều kiện cần kiểm thử và trạng thái thiếu dữ liệu khi áp dụng. |
| Đề xuất thiết lập mới | Dùng mẫu đã duyệt, benchmark còn phù hợp và catalog trong phạm vi app. Trả candidate với nguồn tham chiếu và giả định. Có thể yêu cầu Admin xác định ngân sách hoặc ưu tiên khi thiếu giá trị bắt buộc. |
| Kiểm tra cấu hình ứng viên | Dùng validator F03, kiểm model, provider, ràng buộc, ngân sách và scope. Kết quả chỉ phục vụ review. |

UI dựng hai cột **Đang áp dụng** và **Đề xuất** từ snapshot có cấu trúc. Đối với app mới, cột đầu ghi rõ **Chưa có policy** hoặc **Đang kế thừa Global Policy**. Thẻ có diff từng trường, khoảng thời gian và mẫu quan sát, trace ID, trạng thái validate, kiểm thử cần chạy và kết quả đo nếu đã có. Backend giữ hai snapshot và các số đo gốc. LLM giải thích lợi ích kỳ vọng, giới hạn dữ liệu và trả lời câu hỏi tiếp theo của Admin.

**Memory của chat** lưu ngữ cảnh cuộc trao đổi theo Admin và app. Hệ thống nhớ cửa sổ thời gian, proposal đang xem và lựa chọn tạm, ví dụ “chỉ xem tuyến hard”. Mỗi lượt đọc lại dữ liệu hiện tại nếu câu hỏi liên quan đến policy version hoặc số liệu thay đổi. Đổi app mở ngữ cảnh riêng. Chốt thời hạn lưu, khả năng xóa lịch sử và bộ trường được gửi provider trước khi dùng live.

**Preference của app** lưu riêng, có version và audit. Tách ràng buộc bắt buộc như ngân sách trần, model được phép và ngưỡng an toàn khỏi ưu tiên mềm như giảm p95 hay ưu tiên chi phí. Thay đổi lâu dài đi qua thao tác lưu có xác nhận. Kết quả A/B và lý do Admin bỏ qua đề xuất được lưu làm bằng chứng cho vòng sau. Một quyết định bỏ qua có thể tránh lặp cùng đề xuất, còn chất lượng vẫn được đo bằng rubric, nhãn hoặc tín hiệu đã duyệt.

## 5. Worker theo lịch và vòng phản hồi

1. Mỗi 24 giờ, đọc app bật tính năng, snapshot active và preference version. Chốt mốc kết thúc cửa sổ và chỉ lấy metadata đúng app, phiên bản, nhóm tác vụ và kết quả phù hợp. Dùng cửa sổ 7 ngày làm mặc định đề xuất cho pilot, kèm giới hạn mẫu và chỉ báo quét chưa hết.
2. Tách `429`, timeout, lỗi kết nối, cảnh báo quota và reject đúng do guardrail. Theo dõi request logic, model được chọn và model thực thi riêng. Đếm chi phí classifier và tất cả attempt có số đo, gồm fallback. Hiện phần thiếu usage như thiếu dữ liệu. Tách cache hit khi phân tích hiệu năng model.
3. Nếu đủ bằng chứng, chọn một thay đổi khả thi bằng code. Ghi policy ID, version/hash, preference version, phạm vi thời gian, phiên bản quy tắc, số liệu và trace tham chiếu. Tuyến timeout dùng lại phép tính ngân sách của F01. Benchmark development dùng để sàng lọc. Held-out dùng làm gate sau khi chốt ứng viên.
4. Retry hoặc chạy song song trả về cùng kết quả trong một kỳ. Khóa duy nhất theo app và kỳ chạy bảo vệ việc claim. So diff cùng base hash, preference version và loại vấn đề để tránh mở nhiều proposal giống nhau qua các kỳ. Lượt thiếu mẫu hoặc không có ứng viên khả thi ghi lý do kết thúc và giữ im lặng.
5. Sau kích hoạt, dùng mốc kích hoạt và trace theo phiên bản để đo policy mới. So sánh nhóm tác vụ tương đương theo cùng cách tính. Ưu tiên bằng chứng A/B hợp lệ khi có. Kết quả thiếu mẫu tiếp tục chờ kỳ sau. Vòng này cập nhật các đề xuất tiếp theo, còn thay đổi policy active đi qua HITL.

## 6. HITL và trạng thái

| Thao tác | Điều kiện và kết quả |
| --- | --- |
| **Tạo draft để thử** | Backend xác thực Admin, đối chiếu app, base version/hash, preference version liên quan và catalog. Nếu ngữ cảnh đã đổi, báo đề xuất cũ và yêu cầu tạo lại. Nếu hợp lệ, ghi một draft bất biến của F03 và audit người duyệt. Gửi lại cùng yêu cầu trả cùng draft. |
| **Bỏ qua đề xuất** | Audit người và lý do. Candidate không đi vào hàng đợi đánh giá. Cùng diff chỉ xuất hiện lại theo quy tắc đã chốt khi có bằng chứng mới hoặc cấu hình đổi. |
| **Duyệt chạy A/B** | Snapshot ứng viên đã validate và có held-out PASS còn hiệu lực. Admin duyệt scope, tỷ lệ, thời gian và cap của thử nghiệm. Bật live chỉ khi spec đã chốt quyền thử nghiệm trên traffic thật. |
| **Xác nhận kích hoạt** | Tái dùng cổng F03. Kiểm lại bằng chứng, fingerprint, catalog, quyền Admin và quy tắc người duyệt thứ hai nếu môi trường bật. Kết quả A/B là bằng chứng bổ sung cho quyết định. |

Proposal có các trạng thái `pending_review`, `draft_created`, `dismissed`, `stale`. Version policy và thử nghiệm có vòng đời riêng. Nút trong chat gọi API duyệt đã xác thực. Chatbot chỉ nhận quyền phân tích và chuẩn bị đề xuất. Audit liên kết proposal, draft, evaluation run, experiment và activation. [Hợp đồng vòng đời policy F03](../../docs/Contracts.md#33-f03--provider-model--routing-policy)

## 7. A/B định tuyến

- **Chốt trước khi chạy.** App, traffic đủ điều kiện, đơn vị phân nhóm, hash A và B, phiên bản runtime, thời hạn, tỷ lệ, ngưỡng dừng, chỉ số chính, cỡ mẫu và mức chênh lệch cần phát hiện. Với bài toán fallback hard, có thể lấy tỷ lệ lỗi cuối của nhóm hard làm chỉ số chính. Đo thêm tỷ lệ phục hồi sau timeout, cost/request, p95 và chất lượng có nguồn.
- **Gán nhánh trước khi dispatch.** Bắt đầu thử trên fixture. Khi live được duyệt, hash ổn định theo experiment và ID giả danh của phiên hoặc đơn vị phù hợp. Chọn một nhánh mỗi request. Classifier, generation, retry và fallback ghi theo nhánh được gán. Cache tách theo snapshot. Nếu cache làm khó việc so sánh, test với cấu hình cache nhất quán và ghi rõ cách xử lý trong báo cáo.
- **Dừng thử có kiểm soát.** Hết hạn, cổng hết hiệu lực, fingerprint đổi hoặc vượt guardrail đã duyệt thì ngừng cấp request mới vào B. Những request đang xử lý tiếp tục theo snapshot đã ghim. Dừng thử nghiệm không sửa policy active. Nếu cần cap cứng cho B, kiểm tra reservation trước dispatch và đối soát với chi phí thực đo. Cảnh báo F04 có thể trễ nên dùng riêng cho thông báo.
- **Phân tích đúng mẫu.** Ghi số đơn vị được gán và số kết quả, cả lỗi và timeout. Kiểm tỷ lệ gán thực tế, độ phủ cost, quality và số mẫu. Thiếu dữ liệu, lệch tỷ lệ có ý nghĩa hoặc hết thời gian khi chưa đủ mẫu thì ghi **chưa kết luận**. 10% B chỉ là phương án giảm phạm vi ảnh hưởng ban đầu nếu số mẫu dự kiến cho phép. [Kiểm tra chênh lệch tỷ lệ mẫu trong A/B](https://www.microsoft.com/en-us/research/articles/diagnosing-sample-ratio-mismatch-in-a-b-testing/)

## 8. Cảnh báo ngân sách qua email và Slack

Tái dùng phát hiện ngưỡng F04. Một worker xử lý cảnh báo với nhịp riêng và ngắn hơn worker đề xuất policy. Khi vượt ngưỡng, lưu sự kiện và một hàng gửi cho từng kênh đã bật trong cùng giao dịch. Nội dung có app, cửa sổ, ngưỡng, tổng đã đo, độ phủ và link dashboard. Phân biệt cảnh báo vượt ngưỡng với cảnh báo thiếu dữ liệu chi phí.

Nhóm trùng theo app, ngưỡng, cửa sổ và kênh. Retry lỗi tạm với giãn cách, ghi lần thử và mã lỗi đã lọc. Dùng ID thông báo ổn định nếu kênh hỗ trợ chống gửi lại. Giữ trạng thái lỗi không khôi phục để Admin thấy email hoặc Slack chưa nhận. Destinations do Admin cấu hình và được lưu bằng tham chiếu bí mật. Adapter giả lập được dùng cho kiểm thử, còn lịch thật và đích gửi cần cấu hình rõ khi triển khai live. [Mẫu gộp và khử trùng cảnh báo](https://prometheus.io/docs/alerting/latest/alertmanager/)

## 9. Phác thảo dữ liệu và API cho buổi viết spec

Các tên dưới đây là gợi ý hợp đồng để chốt cùng frontend. Tái dùng endpoint đang có khi thao tác và quyền đã tương đương.

| Dữ liệu | Trường cần chốt |
| --- | --- |
| Preference | `application_id`, version, giá trị có đơn vị, ràng buộc cứng, ưu tiên mềm, người cập nhật, thời điểm hiệu lực |
| Proposal | `proposal_id`, app, nguồn chat/worker, base version/hash, preference version, reference của snapshot trước và candidate, diff chuẩn hoá, rule version, cửa sổ metrics, trace ID, trạng thái |
| Quyết định | Proposal, actor, hành động, lý do, thời điểm và ID draft hoặc experiment. Tái dùng audit F03 cho các thay đổi policy |
| Experiment | App, snapshot A/B, fingerprint, đơn vị/hạt giống phân nhóm, tỷ lệ, cap, metric chính, ngưỡng dừng, số mẫu dự kiến, thời hạn và trạng thái |
| Cảnh báo và gửi | Alert ID F04, app, destination reference, trạng thái, thời điểm thử lại, mã lỗi đã lọc và khoá chống trùng |
| Phiên chat | Chat ID, Admin, app, proposal tham chiếu, ngữ cảnh ngắn hạn, thời điểm hết hạn |

| API Management dự kiến | Trách nhiệm |
| --- | --- |
| `GET /admin/applications/{id}/policy-recommendations` | Tái dùng API phân tích đã có làm đầu vào cho tool và worker. Endpoint đọc kết quả phân tích giữ tính chỉ đọc. |
| `GET/PATCH /admin/applications/{id}/policy-preferences` | Đọc và lưu preference theo app. PATCH kèm version đang xem để xử lý cập nhật đồng thời. |
| `POST /admin/applications/{id}/policy-chat` | Nhận chat ID hoặc bắt đầu phiên trong app đã xác thực. Trả lời và tham chiếu proposal có cấu trúc. Dữ liệu app của tool được khóa từ phiên backend. |
| `GET /admin/applications/{id}/policy-proposals` và `POST .../policy-proposals/{proposal_id}/decision` | Đọc danh sách proposal đã lưu, tạo draft hoặc bỏ qua qua API có xác thực và khóa chống retry trùng. |
| `/admin/applications/{id}/routing-experiments` | Đọc cấu hình, tạo thử nghiệm theo quyền, dừng và xem kết quả. Việc kích hoạt cuối vẫn gọi endpoint F03 hiện có. |

Mỗi API lấy scope từ phiên đăng nhập và path đã kiểm tra. Worker chỉ có quyền cần thiết cho đọc dữ liệu và lưu proposal hoặc gửi cảnh báo. Kết quả tool sai schema hoặc thiếu nguồn chuyển thành báo thiếu bằng chứng. Khi LLM timeout, proposal có cấu trúc vẫn đọc được trên Policies.

## 10. Thứ tự triển khai

| Mốc | Deliverable | Điều kiện qua mốc |
| --- | --- | --- |
| **A. Spec và hợp đồng** | Cập nhật spec FR-011, PRD, phạm vi MVP, API và tiêu chí đo | Chốt quyền live A/B, định nghĩa chỉ số, retention và các mặc định pilot |
| **B. Tối ưu policy đang chạy** | Proposal bền vững, preference, worker 24 giờ, luồng duyệt tạo draft | Fixture v20 → v21 sinh đúng diff. Chạy lại không mở trùng. Admin xem trace và duyệt được draft |
| **C. Chatbot** | Chat trong Policies, tool calling giới hạn theo app, bảng trước/sau, memory và intent tạo mới | Hai lời nhắc mẫu chạy qua LLM giả lập. Đổi app tách ngữ cảnh. Từ chối proposal cũ hoặc ngoài quyền |
| **D. A/B và đo sau kích hoạt** | Gán nhánh, trace, báo cáo, dừng an toàn, vòng phản hồi vào worker | Bản fixture ghi được A/B kể cả ca lỗi. Bị chặn khi gate sai. Vượt trần dừng B. Kết quả chưa đủ ghi đúng trạng thái |
| **E. Email, Slack và nghiệm thu** | Gửi bất đồng bộ, retry, khử trùng, demo đầu-cuối | Một sự kiện vượt ngân sách sinh thông báo đúng app qua hai adapter giả lập. Dashboard, audit và bằng chứng có thể đối chiếu |

Chi tiết đầu việc, phụ thuộc và cách kiểm nằm trong [checklist](../../specs/010-app-policy-optimization/tasks.md). Kết nối gửi email và Slack có thể triển khai sau khi chốt sự kiện F04, song song với giao diện chatbot.

## 11. Những điểm cần chốt khi cập nhật spec

| Quyết định | Phương án để mang vào buổi chốt |
| --- | --- |
| Cho B nhận traffic thật ở đâu | Demo fixture trước. Chỉ bật live cho app pilot khi được duyệt. Ghi rõ đây là quyền thử có thời hạn, tách khỏi kích hoạt production lâu dài. |
| Tiêu chí đủ bằng chứng | Chốt số mẫu tối thiểu, mức cải thiện có ý nghĩa, chỉ số chính, tổng phí, p95 và giới hạn chất lượng/an toàn theo mỗi loại thay đổi. Dùng 7 ngày và chạy mỗi 24 giờ làm mặc định thử của worker. |
| Cách phân nhóm A/B | Chốt ID đầu vào hợp lệ và ổn định theo phiên nếu API client đã có. Nếu chỉ có request ID, chỉ dùng phân nhóm theo request cho tác vụ độc lập đã duyệt. |
| Mẫu tạo policy khi app mới | Chốt mẫu và benchmark được dùng, quy tắc tham chiếu Global Policy và trường preference bắt buộc. App thiếu bằng chứng hiển thị cấu hình tham chiếu và trạng thái cần kiểm định. |
| Duyệt, lưu trữ và quyền egress | Chốt ai được duyệt thử, ai được kích hoạt, thời hạn lưu chat/proposal, trường metrics được gửi LLM và các đích email/Slack được phép. |
| Giới hạn tài nguyên | Chốt token, timeout và số vòng tool cho chat. Đo phần latency Gateway tăng thêm trên fixture trước khi xác định ngưỡng triển khai. Chốt cap và thời gian kiểm ngân sách A/B riêng. |

## 12. Kịch bản bàn giao và kiểm thử

Demo dùng app fixture theo PhungAPP. Admin hỏi tối ưu, chatbot nêu timeout và chỉ ra diff hard fallback cùng trace. Lượt hỏi “vì sao không dùng mini?” dùng lại app và proposal đang xem. Admin bỏ qua một đề xuất, rồi tạo draft từ một đề xuất khác. F05 thử ca hồi quy, dashboard cho xem A/B giả lập, đẩy chi phí qua ngưỡng để kiểm hai kênh cảnh báo, và Admin xem lại kết quả trước khi quyết định kích hoạt.

Đo số lượt gọi LLM của worker định kỳ bằng 0, số truy vấn và p95 Gateway khi A/B tắt/bật, số đề xuất trùng khi retry, số lần gửi theo mỗi sự kiện và khả năng chạy xuyên suốt với provider giả lập. Chạy `python -m pytest tests/ -v` cho backend và `npm run lint`, `npm run build` trong `client/` cho UI. Báo rõ dữ liệu fixture, thử nghiệm live và những ca bị skip. [Quy định kiểm thử](../../AGENTS.md)
