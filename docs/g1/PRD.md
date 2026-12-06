# PRD G1 — AIP-01 AI Agent Gateway

**Phiên bản** 0.2 · **Trạng thái** Bản nháp chờ xác nhận · **Phạm vi** G1

AIP-01 cung cấp một Gateway API dùng chung cho các ứng dụng nội bộ gọi nhiều nhà cung cấp LLM. Với `model=auto`, Gateway phân loại request, chọn model đáp ứng chính sách định tuyến và thử phương án dự phòng khi gặp lỗi được phép. Kỹ sư AI có thể kiểm tra kết quả theo ứng dụng. Admin nền tảng có thể theo dõi toàn hệ thống và dùng kết quả benchmark để duyệt thay đổi policy.

## 1. Bài toán sản phẩm

Khi tích hợp LLM trực tiếp, mỗi ứng dụng phải tự chọn model, xử lý lỗi provider, quản lý tích hợp và thu thập số liệu. Chi phí, chất lượng và độ trễ khó so sánh giữa các ứng dụng, nhất là khi một request phải gọi nhiều model.

### Pain points ưu tiên

| Pain point | Quy trình hiện tại và điểm vướng | Tác động | Nguyên nhân gốc |
| --- | --- | --- | --- |
| Tích hợp LLM lặp lại ở từng ứng dụng | Engineer tích hợp trực tiếp theo từng provider và sửa lại cấu hình khi đổi model | Tốn công tích hợp và bảo trì từng ứng dụng | Thiếu API và cơ chế cấp key dùng chung |
| Model cố định khó phù hợp với mọi tác vụ | Các request có độ khó khác nhau được gửi đến cùng model | Tác vụ đơn giản có thể tốn hơn mức cần thiết, tác vụ khó có thể nhận kết quả kém | Thiếu cơ chế chọn model theo loại và độ khó của request |
| Request dễ gián đoạn khi provider lỗi | Mỗi ứng dụng tự xử lý timeout và tự chọn phương án dự phòng | Request có thể thất bại khi model ưu tiên gặp sự cố | Thiếu quy tắc fallback tập trung và có giới hạn |
| Khó kiểm soát thay đổi chính sách | Admin phải rà cấu hình model và quy tắc định tuyến ở nhiều nơi | Khó xác định phiên bản nào đang chạy và ai đã xác nhận | Thiếu danh mục chung, policy có phiên bản và lịch sử áp dụng |
| Khó truy nguyên chi phí, độ trễ hoặc lỗi | Engineer và Admin phải tổng hợp số liệu rồi lần theo từng ứng dụng | Khó xác định model và lượt gọi gây chậm, tăng chi phí hoặc lỗi | Thiếu trace theo request và cách đo thống nhất |
| Khó biết policy mới có cải thiện kết quả | Admin thiếu phép so sánh cùng bộ thử giữa định tuyến mới và model cố định | Khó phát hiện chất lượng suy giảm hoặc chi phí tăng trước khi áp dụng | Thiếu baseline chung, bộ test giữ riêng và tiêu chí hồi quy |

**Giả thuyết cần kiểm chứng.** Intelligent Routing có thể giảm chi phí để đạt mức chất lượng yêu cầu so với Fixed Model. Phép thử dùng cùng phiên bản dataset và cùng cách chấm cho hai chiến lược.

## 2. Mục tiêu và chỉ số

| Mục tiêu | Cách đo và điều kiện G1 |
| --- | --- |
| Tích hợp qua một Gateway API | Ít nhất một ứng dụng demo gọi được Gateway bằng API key. Playground sử dụng cùng luồng Gateway và truy được trace của request. |
| Định tuyến theo yêu cầu của tác vụ | Tập thử có nhãn `easy`, `medium`, `hard`. Demo định tuyến tới ít nhất ba model gọi được qua nhiều provider. Đối chiếu nhãn, model được chọn và lý do với policy. |
| Duy trì xử lý khi model lỗi | Kiểm tra ca timeout và lỗi provider được phép fallback, thứ tự lượt gọi và trường hợp hết phương án. Dashboard theo dõi tỷ lệ thành công, lỗi và fallback. |
| Đo hiệu quả trên cùng bộ thử (G-Core) | Trên held-out mới có ít nhất 60 ca, chất lượng của router ít nhất bằng Fixed-strong trừ 5 điểm phần trăm và tổng chi phí gồm classifier tối đa 70% Fixed-strong. Báo cùng kết quả Fixed-cheap, độ phủ và phân bố định tuyến. |
| Duyệt thay đổi production | Bộ nghiệm thu có ca cấu hình sai, thiếu xác nhận, kích hoạt bản nháp hợp lệ và khôi phục phiên bản cũ hợp lệ. Đối chiếu phiên bản và người xác nhận trong lịch sử. |

Đo router và hai đối chứng trên cùng tập held-out, cùng cách chấm và cùng điều kiện gọi model. Giá theo phiên bản hiệu lực. Tổng phí router gồm mọi lượt classifier, lượt sinh và fallback được tính phí. Công bố chất lượng, chi phí, p95, tỷ lệ hoàn tất và độ phủ từng chiến lược. Ghi dữ liệu thiếu số đo và nguyên nhân.

| Bằng chứng | Chất lượng router | Fixed-strong | Kết luận G-Core |
| --- | --- | --- | --- |
| Held-out 25–26/11/2026 | 66% (42/64) | 86% (55/64) | Chưa đạt. Chênh lệch 13/64 ca, tương đương khoảng 20 điểm phần trăm, vượt mức 5 điểm. [Báo cáo route quality](../../eval/results/f05-route-quality/REPORT.md) |
| Router v2 · held-out | kNN 88,8% (103/116), logistic 88,8% (103/116), Luna v4 91,4% (106/116) | 94,0% (109/116) | Router LLM (classifier Luna) đạt G-Core theo cận chi phí 57,82–58,83%. Rules-only đạt với 62,5% phí. kNN và logistic trượt chất lượng. Fixed-Luna nằm trên biên Pareto với 3,8% phí và ít hơn router LLM một câu đúng. [Phụ lục lượt 1](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/G_CORE_BOUNDS.md) |
| Fixed-Luna · held-out | 90,5% (105/116) | 94,0% (109/116) | Đạt. Dùng 3,8% phí Fixed-GPT-5.4 và nằm trên biên Pareto. |
| Held-out lượt 2 · Pair 2 | Rules-only 87,0% (87/100) | 88,0% (88/100) | Mọi router đều trượt. Rules-only dùng 79,82% phí. Classifier production trượt theo cận dưới 104,63%, Luna v4 trượt cả chất lượng 82/100 và cận dưới 73,08%. Oracle đạt 91/100 với 54,71% phí. [Phụ lục lượt 2](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/G_CORE_BOUNDS.md) |

Trong lượt 1, Fixed-Luna đạt G-Core với 105/116 ca và 3,8% chi phí Fixed-GPT-5.4. Router LLM đạt theo cận chi phí 57,82–58,83%. Trong lượt 2, mọi router đều trượt.

Policy demo PhungAPP đang chạy `policy_v23`. Ba model chính theo độ khó là Gemini 3.5 Flash-Lite (`easy`), GPT-OSS 120B (`medium`) và GPT-5.4 (`hard`). Model dự phòng tương ứng là GPT-OSS 120B, GPT-5.4 và GPT-OSS 120B. Ngày 02/12, Phụng chốt cấu hình model sinh của demo không dùng GPT-6 Luna vì Fixed-Luna không minh họa được định tuyến theo độ khó.

Cổng hồi quy F05 của `policy_v23` đạt 6/6 tiêu chí, với chi phí router 0,03076 USD và Fixed-GPT-5.4 0,0645275 USD trên cùng 20 ca. Báo cáo `report_eval_1ac1b88ce8dd4ba2b672ff35dc3ec417` thuộc run `eval_1ac1b88ce8dd4ba2b672ff35dc3ec417`. Bằng chứng `gate_1d24305389354e1f84efe2078a39f00b` còn hiệu lực đến 17:22:02 ngày 11/12/2026 (UTC+7). Đây là kết quả cổng kích hoạt cho policy và fingerprint cụ thể. G-Core được đo riêng trong bảng trên.

## 3. Người dùng và phân quyền

**Kỹ sư AI (AI Engineer)** tích hợp LLM vào ứng dụng nội bộ. Engineer quản lý ứng dụng và Gateway key trong phạm vi được cấp, thử prompt trong Playground, xem kết quả định tuyến, lịch sử, metrics và báo cáo được chia sẻ cho ứng dụng của mình.

**Admin nền tảng (Platform Admin)** vận hành Gateway. Admin quản lý danh mục provider/model, policy và fallback, theo dõi toàn hệ thống, chạy eval và xác nhận kích hoạt policy đủ điều kiện.

**Người dùng ứng dụng nội bộ** sử dụng sản phẩm doanh nghiệp thông qua ứng dụng đã tích hợp. Hai vai trò đăng nhập Gateway là AI Engineer và Platform Admin.

## 4. Đầu vào

| Đầu vào | Phạm vi G1 |
| --- | --- |
| Request từ ứng dụng | Chat Completions tương thích OpenAI qua `POST /v1/chat/completions`. Gateway xác thực API key gắn với ứng dụng. `model=auto` bật tự định tuyến. Model chỉ định phải được cấu hình và cấp quyền cho ứng dụng. |
| Request từ Playground | Người dùng chọn ứng dụng được cấp quyền, nhập prompt và gửi qua cùng luồng Gateway. |
| Cấu hình định tuyến | Danh mục provider/model, khả năng, trạng thái, giá theo thời điểm, policy có phiên bản, giới hạn và thứ tự fallback. |
| Dataset đánh giá | Tập prompt có phiên bản, đáp án hoặc rubric, nhãn task type và độ khó khi có. Tập held-out được giữ riêng khỏi dữ liệu phát triển và tinh chỉnh. |

Team chốt giới hạn request, loại PII, quyền gửi dữ liệu ra provider và quy mô dataset theo các quyết định ở mục 9. Bộ thử dùng dữ liệu tổng hợp hoặc dữ liệu được phép sử dụng theo chính sách của team.

## 5. Phạm vi và ưu tiên

| Ưu tiên | Feature | Phạm vi G1 |
| --- | --- | --- |
| **Must · Lõi** | F01 Intelligent Auto Routing | Phân loại, chọn model theo policy, thực thi, retry/fallback có giới hạn, che PII và trả kết quả có thể truy vết |
| **Must** | F02 Application Integration & API Key Management | Đăng nhập hai vai trò, quản lý ứng dụng và key, hướng dẫn tích hợp, Playground |
| **Must** | F03 Model & Routing Policy Management | Danh mục model, policy có phiên bản, cấu hình fallback và xác nhận thay đổi production |
| **Must** | F04 AI Gateway Observability & Monitoring | Dashboard theo quyền, lịch sử và trace, cảnh báo chi phí hoặc độ trễ trên Dashboard |
| **Must** | F05 Routing Evaluation & Optimization | Benchmark độc lập qua API hoặc công cụ offline và báo cáo so sánh |
| **Must** | Guardrail định tuyến, egress theo app và Global Policy (F01–F03) | Admin quản lý quyền egress theo app. Platform Admin xác nhận kích hoạt Global Policy hợp lệ. Gateway gắn cờ hoặc chặn prompt injection theo policy. Đưa vào G1 ngày 04/12/2026. [Spec 009](../../specs/009-router-safety-global-policy/spec.md) |
| **Should** | Phân tích Pareto (F05) | Hiển thị các phương án trên đường biên Pareto chi phí × độ trễ × chất lượng từ báo cáo benchmark F05 được chia sẻ theo app. Không replay trace thật. Đưa vào G1 ngày 29/11/2026. |
| **Should** | Cache phản hồi Gateway (F01) | Cache theo ứng dụng, bật qua phiên bản policy F03. [Spec cache](../../specs/007-gateway-response-cache/spec.md). Đưa vào G1 ngày 29/11/2026. |
| **Won’t trong G1** | A/B traffic, đề xuất policy, tối ưu Pareto, mô phỏng trên trace thật, tự rollout hoặc rollback | G1 ưu tiên benchmark có thể đối chiếu và quyết định của Admin. Trace hiện lưu metadata, thiếu đầu vào để replay. |
| **Won’t trong G1** | Thông báo email/Slack | Cảnh báo trên Dashboard đáp ứng kịch bản vận hành G1. |
| **Won’t trong G1** | Fine-tuning, RAG, điều phối multi-agent | G1 đánh giá định tuyến trên model và ứng dụng đã tích hợp. |
| **Won’t trong G1** | Billing và cách ly tenant ở cấp hạ tầng | G1 đo chi phí và kiểm tra quyền theo ứng dụng. Billing và hạ tầng tenant cần thiết kế vận hành riêng. |

Phân công tính năng hiện tại gồm Kiên phụ trách F01, Linh phụ trách F02, Hoàng phụ trách F03, Phụng phụ trách F04 và F05.

## 6. Tính năng và tiêu chí nghiệm thu

Tiêu chí nghiệm thu ở cấp feature xác định phạm vi cam kết G1. Các user story là gợi ý để team phân rã công việc và chốt tiêu chí cấp story khi lên kế hoạch sprint.

### F01. Intelligent Auto Routing

**Pain point giải quyết.** Model cố định khó phù hợp với mọi tác vụ. Request dễ gián đoạn khi model ưu tiên lỗi hoặc timeout.

**User story.** Là AI Engineer, tôi muốn Gateway tự chọn model phù hợp cho request và dùng phương án dự phòng khi có lỗi, để ứng dụng duy trì được luồng xử lý.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| App có key hợp lệ, policy và danh sách model được phép | Gửi `model=auto` | Gateway ghi `task_type`, `difficulty` và `confidence`. Phân loại lỗi hoặc dưới ngưỡng dùng tuyến an toàn theo policy. Model được chọn theo policy và khả năng. Demo đối chiếu ít nhất ba model qua nhiều provider. |
| App có quyền với một model cụ thể | Liệt kê model hoặc gửi request với model chỉ định | API chỉ đưa các model được cấp quyền vào danh sách và chỉ thực thi model được phép. |
| Model ưu tiên gặp lỗi được phép fallback | Tiếp tục xử lý request | Gateway thử theo thứ tự trong giới hạn số lượt, thời gian và ngân sách. Hết phương án thì API trả lỗi cùng mã request. |
| Có lượt classifier, lượt sinh hoặc fallback đi ra ngoài | Chuẩn bị gửi request | Gateway kiểm quyền egress, che PII và chặn lượt gửi khi chưa bảo vệ được dữ liệu. |
| Policy đặt `injection_action=block` | Prompt khớp mẫu injection | Gateway trả `400 SAFETY_BLOCKED` trước classifier và provider, đồng thời ghi trace có `safety_flags` và chi phí 0. |
| Policy đặt `injection_action=flag` | Prompt khớp mẫu injection | Gateway tiếp tục định tuyến, bỏ qua cache và gắn `safety_flags` vào trace. |
| Request đã được xử lý | Người có quyền mở trace bằng mã request | Trace ghi model được chọn hoặc thực gọi, lý do, fallback, độ trễ và chi phí khi đo được. |
| Có policy ứng viên thay đổi chất lượng hoặc định tuyến | Admin xác nhận kích hoạt | F03 kiểm tra cấu hình và catalog của snapshot đã chọn trước khi áp dụng. |

### F02. Application Integration & API Key Management

**Pain point giải quyết.** Engineer phải lặp lại công việc tích hợp và quản lý kết nối LLM ở từng ứng dụng.

**User story.** Là AI Engineer, tôi muốn tạo ứng dụng và cấp key để tích hợp Gateway, rồi kiểm tra request trước khi sử dụng trong ứng dụng.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Tài khoản Engineer hoặc Admin hợp lệ | Đăng nhập và thao tác với ứng dụng | Engineer chỉ truy cập phạm vi được cấp. Admin truy cập toàn hệ thống. API chặn truy cập ngoài quyền. |
| App được phép cấp key | Tạo, dùng và thu hồi key | Key chỉ hiện đầy đủ lúc tạo và được lưu dạng hash. Key sai, key bị thu hồi hoặc app bị tắt bị chặn trước khi gọi provider. |
| App đang active và nằm ngoài `F01_EXTERNAL_EGRESS_APP_IDS` | Platform Admin bật hoặc tắt egress trên Applications | Request kế tiếp dùng quyền vừa lưu mà không cần khởi động lại. Thay đổi có audit. |
| Engineer có app và quyền Playground | Gửi request và mở trace | Playground dùng danh tính app. Response, quyết định định tuyến và trace liên kết cùng mã request. |

### F03. Model & Routing Policy Management

**Pain point giải quyết.** Admin khó quản lý cấu hình tập trung, xác định policy đang chạy và truy lại người xác nhận thay đổi.

**User story.** Là Platform Admin, tôi muốn quản lý model và policy có phiên bản để thử một cấu hình ứng viên trước khi áp dụng cho production.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Admin có catalog và cấu hình mới | Xác minh provider, gọi thử model và kiểm tra policy ứng viên | Xác minh thành công hoặc trả lỗi cấu hình. Request đang chạy giữ nguyên phiên bản đã chọn. |
| Phiên bản policy hợp lệ với catalog | Admin xác nhận kích hoạt hoặc khôi phục | Policy đúng phiên bản được áp dụng. Audit ghi người xác nhận và thời điểm. |
| Hai app cùng dùng phiên bản v1 của một Routing Policy hoặc Guardrail Policy | Admin công bố v2 rồi chọn một app để áp dụng | App được chọn dùng v2. App còn lại tiếp tục dùng v1. |
| App có một Routing Policy và nhiều Guardrail Policy | Admin thay routing hoặc gỡ một guardrail trên app | App dùng bản routing mới hoặc gỡ đúng guardrail được chọn. Gateway tiếp tục áp dụng đồng thời các guardrail còn gắn. |
| Cấu hình sai hoặc thiếu xác nhận | Yêu cầu áp dụng policy | Yêu cầu bị chặn. Policy đang phục vụ được giữ nguyên. |
| App chưa có policy riêng đang hoạt động | Gửi request khi Global Policy đã được Admin kích hoạt | Gateway dùng Global Policy. Nếu app có policy riêng đang hoạt động, Gateway ưu tiên policy đó. |

### F04. AI Gateway Observability & Monitoring

**Pain point giải quyết.** Engineer và Admin khó lần từ chi phí, độ trễ hoặc lỗi về request và lượt gọi model cụ thể.

**User story.** Là AI Engineer hoặc Platform Admin, tôi muốn truy từ chỉ số tổng hợp đến từng request để biết model nào xử lý và nguyên nhân lỗi hoặc fallback.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Có dữ liệu từ nhiều app và model | Lọc Dashboard và mở trace theo mã request | Chỉ thấy dữ liệu trong phạm vi quyền. Trace ghi app, phân loại, policy, model, kết quả từng lượt, độ trễ và chi phí đo được. |
| Admin đã đặt ngưỡng chi phí hoặc độ trễ | Số đo vượt ngưỡng | Dashboard hiển thị giá trị, ngưỡng và phạm vi cảnh báo cho người có quyền. |
| Có cửa sổ rỗng, giá trị 0 hoặc thiếu nguồn đo | Đọc báo cáo | Giao diện phân biệt ba trường hợp và hiện N/A với số liệu thiếu. |

### F05. Routing Evaluation & Optimization

**Pain point giải quyết.** Admin thiếu kết quả so sánh nhất quán để biết policy mới có cải thiện hiệu quả hay gây suy giảm chất lượng.

**User story.** Là Platform Admin, tôi muốn đối chiếu Fixed Model với Intelligent Routing qua benchmark độc lập để theo dõi chất lượng và chi phí.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Có bộ thử và cách chấm đã ghim | Admin chạy router, Fixed-cheap và Fixed-strong trên cùng dữ liệu | Báo cáo ghi cấu hình, nguồn số liệu, quality, tổng phí, latency, tỷ lệ hoàn tất và phân bố định tuyến khi có số đo. |
| Held-out mới có ít nhất 60 ca | Đối chiếu kết quả với G-Core ở mục 2 | Đạt khi chất lượng router thấp hơn Fixed-strong tối đa 5 điểm phần trăm và tổng chi phí router tối đa 70% đối chứng này. Báo đồng thời Fixed-cheap. |
| Có báo cáo đã chia sẻ với một ứng dụng | Engineer mở báo cáo qua link đã cấp | Chỉ đọc được nội dung thuộc ứng dụng trong phạm vi quyền. |

## 7. Yêu cầu phi chức năng

- **Bảo mật và riêng tư.** Web dùng HTTPS. Backend kiểm tra vai trò và quyền theo tài nguyên. Provider key nằm trong cấu hình bảo mật phía server. Trace và log không chứa key hoặc PII chưa che. Trace mặc định lưu metadata tối thiểu. Nội dung prompt/response chỉ được lưu khi chính sách cho phép và đã xử lý dữ liệu nhạy cảm.
- **Độ tin cậy và hiệu năng.** Timeout, retry và fallback có giới hạn. Đo end-to-end latency và overhead của Gateway, gồm bước phân loại. Báo cáo chi phí tính các lượt classifier và fallback khi có usage và giá tương ứng.
- **Khả năng đối chiếu.** Mã request liên kết API, Playground, lịch sử và trace. Các lần eval lưu phiên bản dữ liệu, cách chấm, giá và cấu hình để đọc lại kết quả. Số liệu thử với provider giả lập được ghi rõ nguồn.

## 8. Điều kiện hoàn thành G1

G1 hoàn thành khi bản demo trực tuyến đáp ứng các tiêu chí Must ở mục 6, đạt G-Core ở mục 2 và team có kết quả kiểm chứng cho ba luồng sau.

1. AI Engineer đăng nhập, tạo ứng dụng demo và Gateway key, gửi request qua API và Playground. Kiểm tra truy cập ngoài quyền, thu hồi key và đối chiếu request với trace.
2. Gateway dùng policy để định tuyến tới ít nhất ba model qua nhiều provider. Mô phỏng timeout để kiểm tra fallback, kiểm tra PII bằng dữ liệu tổng hợp tại từng lượt gọi ngoài và đối chiếu Dashboard theo hai vai trò.
3. Admin tạo bản nháp, xác nhận kích hoạt và khôi phục phiên bản hợp lệ. Kiểm tra hệ thống chặn khi thiếu xác nhận hoặc cấu hình sai. Benchmark chạy riêng qua API hoặc công cụ offline.

Hồ sơ nghiệm thu gồm kết quả demo, báo cáo benchmark và bằng chứng kiểm thử các ca chặn. Audit ghi lại quyết định áp dụng production và người xác nhận.

## 9. Câu hỏi cần chốt

Đầu mối và mốc dưới đây là đề xuất để team xác nhận khi review.

| Quyết định | Đầu mối đề xuất | Mốc chốt |
| --- | --- | --- |
| Ba model/provider cho demo, quota, giá và ngân sách | F01 + F03 | Trước demo tích hợp provider |
| Taxonomy, rubric độ khó, Small LLM classifier và ngưỡng confidence | F01 + F05 | Trước khi đánh giá classifier |
| Quy tắc ưu tiên quality/cost/latency, retry và fallback | F01 + F03 | Trước nghiệm thu định tuyến |
| Baseline, quyền dùng dataset, split, quy mô bộ thử, rubric và hiệu chuẩn judge | F05 | Trước benchmark nghiệm thu |
| Tiêu chí đánh giá và người có quyền xác nhận | F03 + F05 | Theo yêu cầu của luồng đánh giá và kích hoạt |
| Cách cấp quyền app, giới hạn request, loại PII và quyền gửi mỗi nhóm dữ liệu ra provider | F01 + F02 | Trước khi dùng dữ liệu được phép ngoài bộ tổng hợp |
| Cửa sổ cảnh báo, trường trace, retention của trace và dữ liệu eval | F04 + F05 | Trước nghiệm thu giám sát và eval |
| Môi trường triển khai, domain/HTTPS và quản lý secrets | Tech Lead | Trước demo trực tuyến |

Nhóm dự kiến thử OpenAI (`gpt-4o-mini`, `gpt-4o`) và Google (`gemini-2.5-flash`), tùy quyền truy cập, quota và ngân sách. Bộ prompt dự kiến lấy từ ứng dụng demo, có đáp án hoặc rubric. Nhóm tham chiếu phương pháp so sánh của RouterBench.

Kiên và Hoàng nghiên cứu LiteLLM, fallback, điều phối có trạng thái với LangGraph và dùng ví dụ tương tự để hỗ trợ classifier. Phụng và Linh khảo sát nguồn dữ liệu, cách chấm và cách tách tập held-out.

## 10. Xác nhận PRD

Vai trò ký dưới đây là đề xuất. Team điền người và ngày xác nhận khi duyệt PRD.

| Vai trò | Phạm vi xác nhận | Người | Ngày | Trạng thái |
| --- | --- | --- | --- | --- |
| Đại diện sản phẩm G1 | Bài toán, người dùng, phạm vi và tiêu chí thành công | — | — | Chờ xác nhận |
| Tech Lead | Tính khả thi của F01–F05, các ràng buộc vận hành và kịch bản nghiệm thu | — | — | Chờ xác nhận |
| Đại diện vận hành Gateway | Phân quyền, giám sát, bằng chứng hồi quy và quy trình duyệt production | — | — | Chờ xác nhận |

**Tài liệu triển khai**

[Brief G1](Brief.md) · [Wireframe và luồng UI](Wireframe_UI_Flow.md) · [Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Bản đồ yêu cầu F01–F05](../../specs/001-aip-01-gateway/feature-map.md) · [Hợp đồng API](../Contracts.md) · [Thiết kế dữ liệu](../Database_Design.md) · [Sơ đồ kiến trúc](../architecture_diagram.md)
