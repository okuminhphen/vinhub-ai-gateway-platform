# PRD G1 — AIP-01 AI Agent Gateway

**Phiên bản** 0.1 · **Trạng thái** Bản nháp chờ xác nhận · **Phạm vi** G1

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
| Đo hiệu quả trên cùng bộ thử | So sánh quality theo đáp án hoặc rubric, estimated cost theo usage và giá hiệu lực, latency theo phép đo thực tế. Báo cáo ghi phạm vi dữ liệu và phân bố định tuyến. |
| Duyệt thay đổi production có bằng chứng | Bộ nghiệm thu có ca thiếu bằng chứng, hồi quy không đạt, thiếu xác nhận, kích hoạt hợp lệ và khôi phục hợp lệ. Đối chiếu phiên bản và người xác nhận trong lịch sử. |

Kết quả benchmark ban đầu là đầu vào để team chốt model tham chiếu, thước đo chất lượng, mức suy giảm chấp nhận được và ngưỡng chi phí, độ trễ, an toàn. Team ghi các ngưỡng được duyệt trước khi chạy hồi quy dùng cho quyết định production.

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
| **Must** | F05 Routing Evaluation & Optimization | Benchmark offline, báo cáo so sánh và cổng hồi quy cho production |
| **Should** | Phân tích Pareto (F05) | Hiển thị các phương án trên đường biên Pareto chi phí × độ trễ × chất lượng từ báo cáo benchmark F05 đã có, trên màn Evaluation. Không replay trace thật. Đưa vào G1 ngày 29/11/2026. |
| **Should** | Cache phản hồi Gateway (F01) | Cache theo ứng dụng, bật qua policy F03 và nằm trong cổng hồi quy. [Spec cache](../../specs/007-gateway-response-cache/spec.md). Đưa vào G1 ngày 29/11/2026. |
| **Won’t trong G1** | Mở rộng định tuyến và vận hành | A/B traffic, đề xuất policy tự động, tối ưu Pareto tự động hoặc mô phỏng trên trace thật, tự rollout hoặc tự rollback, thông báo email/Slack, fine-tuning, RAG nghiệp vụ, điều phối multi-agent nhiều nghiệp vụ, billing và cách ly tenant ở cấp hạ tầng |

Phân công tính năng hiện tại gồm Kiên phụ trách F01, Linh phụ trách F02, Hoàng phụ trách F03, Phụng phụ trách F04 và F05.

## 6. Tính năng và tiêu chí nghiệm thu

Tiêu chí nghiệm thu ở cấp feature xác định phạm vi cam kết G1. Các user story là gợi ý để team phân rã công việc và chốt tiêu chí cấp story khi lên kế hoạch sprint.

### F01. Intelligent Auto Routing

**Pain point giải quyết.** Model cố định khó phù hợp với mọi tác vụ. Request dễ gián đoạn khi model ưu tiên lỗi hoặc timeout.

**User story.** Là AI Engineer, tôi muốn Gateway tự chọn model phù hợp cho request và dùng phương án dự phòng khi có lỗi, để ứng dụng duy trì được luồng xử lý.

**Tiêu chí nghiệm thu**

- Request hợp lệ với `model=auto` nhận kết quả phân loại gồm `task_type`, `difficulty` và `confidence`. Khi phân loại lỗi hoặc dưới ngưỡng, Gateway dùng phương án an toàn do policy quy định.
- Gateway chọn model theo phiên bản policy đang hiệu lực, quyền ứng dụng, khả năng model và ràng buộc chất lượng, chi phí, độ trễ. Gateway gọi model qua LiteLLM. Demo gọi được ít nhất ba model qua nhiều provider. Danh sách model và request chỉ định model tuân theo quyền ứng dụng.
- Khi gặp timeout hoặc lỗi được policy cho phép, Gateway thử phương án dự phòng theo thứ tự và trong giới hạn số lượt, thời gian, chi phí. Khi hết phương án hợp lệ, Gateway trả lỗi cuối có mã request.
- Trước mỗi lượt gửi ra provider ngoài, Gateway kiểm tra quyền gửi và che PII, kể cả lượt classifier chạy ngoài và lượt fallback. Khi không thể che an toàn, hệ thống chặn lượt gửi ra ngoài.
- Response và trace đối chiếu được theo mã request. Người có quyền xem được model được chọn hoặc thực gọi, lý do, trạng thái fallback, độ trễ và chi phí khi có dữ liệu.

### F02. Application Integration & API Key Management

**Pain point giải quyết.** Engineer phải lặp lại công việc tích hợp và quản lý kết nối LLM ở từng ứng dụng.

**User story.** Là AI Engineer, tôi muốn tạo ứng dụng và cấp key để tích hợp Gateway, rồi kiểm tra request trước khi sử dụng trong ứng dụng.

**Tiêu chí nghiệm thu**

- Hai vai trò đăng nhập được. Engineer tạo, xem và cập nhật ứng dụng trong phạm vi được cấp. Admin quản lý ứng dụng toàn hệ thống. API từ chối truy cập ngoài quyền kể cả khi được gọi trực tiếp.
- Mỗi Gateway key thuộc đúng một ứng dụng. Key chỉ hiện đầy đủ lúc tạo và được lưu dưới dạng hash. Key sai, key đã thu hồi và ứng dụng bị vô hiệu hóa đều bị từ chối trước khi gọi provider.
- Engineer có endpoint, hướng dẫn xác thực và ví dụ request. Playground gửi bằng danh tính ứng dụng đã xác thực, hiển thị response và kết quả định tuyến thực, đồng thời mở đúng trace từ lịch sử.

### F03. Model & Routing Policy Management

**Pain point giải quyết.** Admin khó quản lý cấu hình tập trung, xác định policy đang chạy và truy lại người xác nhận thay đổi.

**User story.** Là Platform Admin, tôi muốn quản lý model và policy có phiên bản để thử một cấu hình ứng viên trước khi áp dụng cho production.

**Tiêu chí nghiệm thu**

- Admin quản lý provider, trạng thái model, khả năng xử lý và giá có hiệu lực theo thời điểm. Policy quy định model được phép, thứ tự theo tác vụ hoặc độ khó, hạn mức và fallback. Cấu hình lỗi được báo rõ để Admin sửa.
- Admin xác minh được kết nối provider và gọi thử đúng model trước khi dùng model cùng cấu hình đầy đủ trong policy mới.
- Trong lúc đánh giá ứng viên, request production tiếp tục theo phiên bản đang chạy. Request đang xử lý dùng cùng phiên bản policy đến khi kết thúc.
- Kích hoạt và khôi phục policy production đều yêu cầu bằng chứng hồi quy còn hiệu lực, đạt cho đúng cấu hình và có xác nhận của Admin có quyền. Thiếu bằng chứng, không đạt, lệch phiên bản hoặc chưa xác nhận đều chặn áp dụng. Lịch sử ghi phiên bản, người thực hiện và thời điểm.

### F04. AI Gateway Observability & Monitoring

**Pain point giải quyết.** Engineer và Admin khó lần từ chi phí, độ trễ hoặc lỗi về request và lượt gọi model cụ thể.

**User story.** Là AI Engineer hoặc Platform Admin, tôi muốn truy từ chỉ số tổng hợp đến từng request để biết model nào xử lý và nguyên nhân lỗi hoặc fallback.

**Tiêu chí nghiệm thu**

- Dashboard lọc theo thời gian, ứng dụng và model. Số liệu gồm số request, token, chi phí ước tính, latency gồm p50/p95 khi có đủ dữ liệu, tỷ lệ lỗi, fallback và chất lượng có nguồn. Engineer chỉ xem phạm vi ứng dụng được cấp. Admin xem toàn hệ thống.
- Trace theo mã request ghi ứng dụng, phân loại, lý do định tuyến, policy version, model và kết quả từng lượt, cùng chi phí, độ trễ khi đo được. Fallback được ghi như lượt gọi thuộc cùng request.
- Admin cấu hình ngưỡng chi phí và độ trễ. Khi vượt ngưỡng, Dashboard hiển thị chỉ số, giá trị đo, ngưỡng và phạm vi cảnh báo cho người có quyền.
- Dashboard phân biệt cửa sổ rỗng, giá trị đo bằng 0 và giá trị thiếu. Chỉ số chưa có nguồn phù hợp hiển thị `N/A`.

### F05. Routing Evaluation & Optimization

**Pain point giải quyết.** Admin thiếu kết quả so sánh nhất quán để biết policy mới có cải thiện hiệu quả hay gây suy giảm chất lượng.

**User story.** Là Platform Admin, tôi muốn đối chiếu Fixed Model với Intelligent Routing và kiểm tra hồi quy trước khi quyết định áp dụng một thay đổi.

**Tiêu chí nghiệm thu**

- Admin quản lý dataset có phiên bản và chạy hai chiến lược trên cùng tập request, điều kiện tương đương và cùng cách chấm. Báo cáo lưu baseline, cấu hình ứng viên, phiên bản dataset, nguồn số liệu và kết quả.
- Báo cáo có quality, cost, latency, success rate và phân bố định tuyến khi có dữ liệu. Admin truy về ca thử hoặc trace hỗ trợ nhận định về tác vụ hoặc model cần xem xét. AI Engineer chỉ xem báo cáo được chia sẻ cho ứng dụng được cấp.
- Thay đổi policy, prompt/model hoặc quy tắc an toàn có ảnh hưởng tới production phải qua hồi quy trên held-out. Bằng chứng gắn với đúng cấu hình, dataset và bộ tiêu chí đã duyệt. Chỉ tiêu bắt buộc thiếu dữ liệu hoặc không đạt sẽ chặn `PASS`. F03 kiểm tra bằng chứng khi Admin xác nhận áp dụng.

## 7. Yêu cầu phi chức năng

- **Bảo mật và riêng tư.** Web dùng HTTPS. Backend kiểm tra vai trò và quyền theo tài nguyên. Provider key nằm trong cấu hình bảo mật phía server. Trace và log không chứa key hoặc PII chưa che. Trace mặc định lưu metadata tối thiểu. Nội dung prompt/response chỉ được lưu khi chính sách cho phép và đã xử lý dữ liệu nhạy cảm.
- **Độ tin cậy và hiệu năng.** Timeout, retry và fallback có giới hạn. Đo end-to-end latency và overhead của Gateway, gồm bước phân loại. Báo cáo chi phí tính các lượt classifier và fallback khi có usage và giá tương ứng.
- **Khả năng đối chiếu.** Mã request liên kết API, Playground, lịch sử và trace. Các lần eval lưu phiên bản dữ liệu, cách chấm, giá và cấu hình để đọc lại kết quả. Số liệu thử với provider giả lập được ghi rõ nguồn.

## 8. Điều kiện hoàn thành G1

G1 hoàn thành khi bản demo trực tuyến đáp ứng các tiêu chí Must ở mục 6 và team có kết quả kiểm chứng cho ba luồng sau.

1. AI Engineer đăng nhập, tạo ứng dụng demo và Gateway key, gửi request qua API và Playground. Kiểm tra truy cập ngoài quyền, thu hồi key và đối chiếu request với trace.
2. Gateway dùng policy để định tuyến tới ít nhất ba model qua nhiều provider. Mô phỏng timeout để kiểm tra fallback, kiểm tra PII bằng dữ liệu tổng hợp tại từng lượt gọi ngoài và đối chiếu Dashboard theo hai vai trò.
3. Admin chạy benchmark Fixed Model và Intelligent Routing, xem báo cáo, kiểm tra chặn kích hoạt khi hồi quy không đạt hoặc thiếu duyệt, sau đó kích hoạt và khôi phục policy khi có đủ bằng chứng và xác nhận.

Hồ sơ nghiệm thu gồm kết quả demo, báo cáo benchmark và bằng chứng kiểm thử các ca chặn. Khi áp dụng production, cổng hồi quy dùng bộ tiêu chí và bằng chứng hợp lệ cho cấu hình thực tế.

## 9. Câu hỏi cần chốt

Đầu mối và mốc dưới đây là đề xuất để team xác nhận khi review.

| Quyết định | Đầu mối đề xuất | Mốc chốt |
| --- | --- | --- |
| Ba model/provider cho demo, quota, giá và ngân sách | F01 + F03 | Trước demo tích hợp provider |
| Taxonomy, rubric độ khó, Small LLM classifier và ngưỡng confidence | F01 + F05 | Trước khi đánh giá classifier |
| Quy tắc ưu tiên quality/cost/latency, retry và fallback | F01 + F03 | Trước nghiệm thu định tuyến |
| Baseline, quyền dùng dataset, split, quy mô bộ thử, rubric và hiệu chuẩn judge | F05 | Trước benchmark nghiệm thu |
| Ngưỡng hồi quy, hiệu lực bằng chứng và người có quyền xác nhận | F03 + F05 | Trước khi áp dụng policy production |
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
