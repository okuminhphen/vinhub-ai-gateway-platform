# PRD G1 — AIP-01 AI Agent Gateway

**Phiên bản** 0.3 · **Cập nhật** 11/12/2026 · **Trạng thái** Chờ team ký xác nhận ở mục 10 · **Phạm vi** G1 · [Nhật ký thay đổi](#11-nhật-ký-thay-đổi)

AIP-01 cung cấp một Gateway API dùng chung cho các ứng dụng nội bộ gọi nhiều nhà cung cấp LLM. Với `model=auto`, Gateway lọc các model app được phép dùng, gửi hội thoại đã che PII tới router IRT do nhóm tự huấn luyện và tự host, rồi gọi model router chọn và thử model dự phòng khi gặp lỗi được phép. Kỹ sư AI kiểm tra kết quả theo ứng dụng. Admin nền tảng theo dõi toàn hệ thống và xác nhận thay đổi policy.

## 1. Bài toán sản phẩm

Khi tích hợp LLM trực tiếp, mỗi ứng dụng phải tự chọn model, xử lý lỗi provider, quản lý tích hợp và thu thập số liệu. Chi phí, chất lượng và độ trễ khó so sánh giữa các ứng dụng, nhất là khi một request phải gọi nhiều model.

### Pain points ưu tiên

| Pain point | Quy trình hiện tại và điểm vướng | Tác động | Nguyên nhân gốc |
| --- | --- | --- | --- |
| Tích hợp LLM lặp lại ở từng ứng dụng | Engineer tích hợp trực tiếp theo từng provider và sửa lại cấu hình khi đổi model | Tốn công tích hợp và bảo trì từng ứng dụng | Thiếu API và cơ chế cấp key dùng chung |
| Model cố định khó phù hợp với mọi tác vụ | Các request có độ khó khác nhau được gửi đến cùng model | Câu dễ tốn hơn mức cần thiết, câu khó nhận kết quả kém | Thiếu cơ chế ước lượng model nào trả lời đúng câu này với giá thấp nhất |
| Request dễ gián đoạn khi provider lỗi | Mỗi ứng dụng tự xử lý timeout và tự chọn phương án dự phòng | Request có thể thất bại khi model ưu tiên gặp sự cố | Thiếu quy tắc fallback tập trung và có giới hạn |
| Khó kiểm soát thay đổi chính sách | Admin phải rà cấu hình model và quy tắc định tuyến ở nhiều nơi | Khó xác định phiên bản nào đang chạy và ai đã xác nhận | Thiếu danh mục chung, policy có phiên bản và lịch sử áp dụng |
| Khó truy nguyên chi phí, độ trễ hoặc lỗi | Engineer và Admin phải tổng hợp số liệu rồi lần theo từng ứng dụng | Khó xác định model và lượt gọi gây chậm, tăng chi phí hoặc lỗi | Thiếu trace theo request và cách đo thống nhất |
| Khó biết cách định tuyến có đáng tiền | Admin thiếu phép so sánh cùng bộ thử giữa định tuyến và model cố định | Khó phát hiện chất lượng suy giảm hoặc chi phí tăng | Thiếu baseline chung và bộ thử giữ riêng |

**Quy mô.** Nhóm chưa có số đo tần suất và chi phí từ một doanh nghiệp thật. Bằng chứng định lượng duy nhất hiện có là tỷ lệ chi phí trên bộ thử 304 câu ở mục 2: cùng mức chất lượng gần nhau, router dùng 8,7% chi phí của việc gửi mọi câu tới model mạnh. Đo tần suất và USD/tháng trên lưu lượng thật là câu hỏi còn mở ở mục 9.

**Giả thuyết cần kiểm chứng.** Ở cùng mức chi phí, định tuyến theo câu hỏi cho chất lượng cao hơn việc luôn dùng một model. Phép thử dùng cùng bộ dữ liệu, cùng cách chấm và cùng bảng giá cho mọi chiến lược.

### So sánh với các giải pháp hiện có (L135-156)

| Tiêu chí | VinHub (P-135) | OpenRouter (`openrouter/auto`) | Portkey | LiteLLM Proxy | Not Diamond / Martian |
| --- | --- | --- | --- | --- | --- |
| Tự host bộ chọn model (không gửi prompt ra SaaS định tuyến ngoài) | **Có** (Router IRT v3 chạy nội bộ trong hạ tầng doanh nghiệp) | Không (SaaS bên thứ ba) | Một phần (gateway tự host, định tuyến luật/cấu hình) | Một phần (chủ yếu load-balance/fallback theo luật) | Không (API định tuyến SaaS) |
| Che PII vô điều kiện trước bước định tuyến & gọi provider | **Có** (kể cả khi app chưa gắn Guardrail Policy, hỗ trợ chuẩn VN: CCCD, SĐT, BHYT/BHXH, MST) | Không | Cấu hình plugin trả phí | Cần tự tích hợp guardrail ngoài | Không |
| Quản trị policy phiên bản + xác nhận duyệt production + audit | **Có** (Routing Policy & Guardrail Policy tách biệt, lịch sử kích hoạt & rollback) | Không | Gói Enterprise | Gói Enterprise | Hạn chế |
| Định tuyến tối ưu chi phí–chất lượng theo câu hỏi tiếng Việt | **Có** (huấn luyện trên 69% prompt doanh nghiệp tiếng Việt, công thức `P − λ × giá`) | Tổng quát (đóng) | Theo luật thủ công | Theo luật/độ trễ | Tập trung tiếng Anh |
| Mô hình chi phí | Tự vận hành (không thu % markup trên token provider) | Phụ phí/spread theo giao dịch | SaaS theo lưu lượng / gói Enterprise | OSS + Enterprise license | Theo lượt gọi router / Enterprise |

## 2. Mục tiêu và chỉ số

| Mục tiêu | Cách đo và điều kiện G1 |
| --- | --- |
| Tích hợp qua một Gateway API | Ít nhất một ứng dụng demo gọi được Gateway bằng API key. Playground dùng cùng luồng Gateway và truy được trace của request. |
| Định tuyến theo câu hỏi | Demo định tuyến tới ít nhất ba model gọi được qua nhiều provider. Trace mỗi request `model=auto` ghi model được chọn, xác suất trả lời đúng router ước lượng, chế độ và số model hợp lệ. |
| Duy trì xử lý khi model lỗi | Kiểm tra ca timeout, lỗi provider và phản hồi rỗng được thử model dự phòng, thứ tự lượt gọi và trường hợp hết phương án. Dashboard theo dõi tỷ lệ thành công, lỗi và fallback. |
| G-Core: không kém model mạnh quá nhiều với chi phí thấp hơn rõ | Trên bộ thử giữ riêng, chất lượng router thấp hơn model đơn mạnh tối đa 5 điểm phần trăm và tổng chi phí tối đa 70% model đó. |
| G-Cheap: hơn model rẻ ở cùng mức chi phí | Router đúng hơn mọi model đơn có chi phí không vượt chi phí của router trên cùng bộ thử. Chỉ tiêu này trả lời câu hỏi "router có đáng tiền hơn luôn dùng model rẻ không". |
| Duyệt thay đổi production | Bộ nghiệm thu có ca cấu hình sai, thiếu xác nhận, kích hoạt bản nháp hợp lệ và khôi phục phiên bản cũ. Lịch sử ghi phiên bản, người xác nhận, thời điểm và lý do. |

### Kết quả đo hiện hành (router IRT v3, 10/12/2026)

Bộ thử: 304 câu giữ riêng trong 3.865 request dạng ứng dụng doanh nghiệp (69% tiếng Việt, có system prompt, tài liệu RAG, `tools`, `response_format`). Cả 12 model đều trả lời thật từng câu và được chấm theo loại câu. Chi phí tính theo token vào/ra và giá hãng, so với việc gửi mọi câu tới Gemini 4 Carbon. [Báo cáo đầy đủ](../g3/evaluation-metrics.md#router-irt-v3-đang-chạy)

| Chiến lược | Đúng / 304 | % chi phí so với Carbon | Kết luận |
| --- | ---: | ---: | --- |
| Router chế độ `can_bang` (mặc định) | 96,4% | 8,7% | **Đạt G-Core** so với Carbon (98,4%): kém 2,0 điểm với 8,7% chi phí. So với model đơn mạnh nhất (Claude Opus 5.5 và Gemini 4 Neon, 98,7%) vẫn đạt: kém 2,3 điểm với khoảng 10% chi phí của các model đó |
| Router chế độ `dam_bao` | 96,7% | 17,8% | Đạt G-Core |
| Model đơn rẻ nhất: claude-haiku-5-5 | 90,1% | 1,7% | Router ở cùng mức chi phí đúng 92,4% (+7 câu) |
| Model đơn: deepseek-v4-flash | 94,4% | 8,4% | Router ở cùng mức chi phí đúng 96,4% (+6 câu) |
| Model đơn mạnh: gemini-4-carbon | 98,4% | 100% | Mốc tham chiếu |

**G-Cheap đạt trên bộ thử này.** Ở 8,7% chi phí, `can_bang` đúng hơn cả năm model đơn rẻ hơn nó (Haiku 90,1%, Qwen Flash 75,7%, GPT-5.6 Luna 92,8%, Gemini 3.1 Flash-Lite 84,9%, DeepSeek V4 Flash 94,4%). Từ khoảng 29% chi phí trở lên, router chỉ ngang các model mạnh.

**Giới hạn.** Bộ thử cùng nguồn với tập huấn luyện và chỉ giữ câu có ít nhất một model làm đúng, nên tỷ lệ đúng cao hơn lưu lượng thật. Chưa có khoảng tin cậy; với 304 câu, chênh dưới 1 điểm nằm trong sai số. Router phân nhóm câu hỏi tự nhiên kém hơn câu trong bộ dữ liệu (62,9% so với 87,8%). Đo lại trên bộ IT Helpdesk/CSKH thật là việc còn mở ở mục 9.

Kết quả của classifier theo độ khó (25/11–04/12) và router Jev (06–09/12) giữ làm lịch sử, không còn chạy: [Lý do và bằng chứng của ba giai đoạn](../g3/routing-journey.md).

## 3. Người dùng và phân quyền

**Người dùng chính: Kỹ sư AI (AI Engineer).** Engineer tích hợp LLM vào ứng dụng nội bộ như IT Helpdesk hay CSKH, quen gọi API OpenAI-compatible bằng code hoặc curl, hiện tự quản key và tự chọn model theo từng provider. Engineer quản lý ứng dụng và Gateway key trong phạm vi được cấp, thử prompt trong Playground, xem quyết định định tuyến, lịch sử, metrics và báo cáo được chia sẻ cho ứng dụng của mình.

**Người dùng phụ: Admin nền tảng (Platform Admin).** Admin vận hành Gateway: quản lý danh mục provider/model và key provider, Routing Policy và Guardrail Policy, quyền gửi dữ liệu ra ngoài của từng app, theo dõi toàn hệ thống và xác nhận kích hoạt policy.

**Người dùng ứng dụng nội bộ** dùng sản phẩm doanh nghiệp thông qua ứng dụng đã tích hợp, không đăng nhập Gateway.

**Bằng chứng chọn người dùng chính.** 5 phiếu dùng thử ngày 06–07/12 trên bản router Jev ([phiếu](../g3/Phản%20hồi%20trải%20nghiệm%20thử%20AI%20Agent%20Gateway%20%28Câu%20trả%20lời%29.xlsx)): 2 AI/ML Engineer, 1 Tech Lead/Platform Admin, 1 Backend/Full-stack Developer, 1 sinh viên nghiên cứu AI. 4/5 người hài lòng hoặc rất hài lòng, 3/5 thấy cách chọn model khá hợp lý, 3/5 sẽ hoặc có khả năng dùng cho dự án thật. Cả năm người đều bắt đầu từ việc tạo app, lấy key hoặc gửi prompt, tức luồng của Engineer. Góp ý chính:

- Sau khi tạo key, muốn mở ngay lệnh mẫu để chạy request đầu tiên.
- Muốn thấy tên model và lý do chọn ở đầu câu trả lời, nhất là trên điện thoại.
- Muốn thấy độ trễ và chi phí ngay trong danh sách request và sắp xếp được.
- Giao diện còn lẫn tiếng Việt và tiếng Anh; muốn thêm model và tăng bảo mật.

## 4. Đầu vào

| Đầu vào | Phạm vi G1 |
| --- | --- |
| Request từ ứng dụng | Chat Completions tương thích OpenAI qua `POST /v1/chat/completions`. Gateway xác thực API key gắn với ứng dụng. `model=auto` bật tự định tuyến. Model chỉ định phải nằm trong danh mục và được cấp cho ứng dụng. |
| Request từ Playground | Người dùng chọn ứng dụng được cấp quyền, nhập prompt và gửi qua cùng luồng Gateway. |
| Cấu hình định tuyến | Danh mục provider/model, giá theo token vào/ra, Routing Policy có phiên bản (chiến lược, model được phép, trần chi phí, trần input, lỗi được thử dự phòng) và Guardrail Policy có phiên bản. |
| Dữ liệu gửi router IRT | Toàn bộ hội thoại dạng văn bản sau khi che PII, danh sách model hợp lệ, chế độ và trần chi phí khi có. Ở phạm vi G1, Gateway `/v1/chat/completions` chỉ tiếp nhận request văn bản (trả `400 UNSUPPORTED_PARAMETER` nếu gửi `tools`, `tool_choice`, `functions`, `response_format` khác `text` hoặc `content` dạng mảng); dịch vụ router IRT đã hỗ trợ các trường này ở tầng router để mở rộng ở G2. Router chạy trong hạ tầng của nhóm, không lưu nội dung và không gọi dịch vụ ngoài. |
| Dataset đánh giá | Tập prompt có phiên bản, cách chấm theo loại câu và câu trả lời thật của từng model. Tập thử giữ riêng khỏi dữ liệu huấn luyện router. |

**Giới hạn mặc định** (Routing Policy có thể đặt thấp hơn): trần input 32.768 byte UTF-8, trần chi phí 0,10 USD mỗi request, chờ tối đa 25 s mỗi lượt gọi model và 60 s mỗi request, chờ router tối đa 2 s. PII được che gồm số điện thoại, CCCD/CMND, email, khóa bí mật, số thẻ, số tài khoản ngân hàng, mã BHYT/BHXH, hộ chiếu, mã số thuế, biển số xe và ngày sinh. Họ tên chưa được che (mục 9). Bộ thử dùng dữ liệu tổng hợp hoặc dữ liệu công khai được phép sử dụng.

## 5. Phạm vi và ưu tiên

| Ưu tiên | Feature | Phạm vi G1 |
| --- | --- | --- |
| **Must · Lõi** | F01 Intelligent Auto Routing | Lọc model hợp lệ, chọn model bằng router IRT tự host, thực thi, fallback có giới hạn, che PII và trả kết quả có thể truy vết |
| **Must** | F02 Application Integration & API Key Management | Đăng nhập hai vai trò, quản lý ứng dụng và key, hướng dẫn tích hợp, Playground |
| **Must** | F03 Model & Routing Policy Management | Danh mục model và key provider, Routing Policy và Guardrail Policy có phiên bản, xác nhận thay đổi production |
| **Must** | F04 AI Gateway Observability & Monitoring | Dashboard theo quyền, lịch sử và trace, cảnh báo chi phí hoặc độ trễ trên Dashboard |
| **Must** | F05 Routing Evaluation & Optimization | Benchmark router so với model đơn trên cùng bộ thử, báo cáo so sánh |
| **Must** | Guardrail, egress theo app và Global Policy (F01–F03) | Admin quản lý quyền egress theo app. Guardrail Policy che PII, chặn hoặc gắn cờ prompt injection. Đưa vào G1 ngày 04/12/2026. [Spec 009](../../specs/009-router-safety-global-policy/spec.md) · [Spec 011](../../specs/011-split-routing-guardrail-policies/spec.md) |
| **Should** | Phân tích Pareto (F05) | Các phương án trên biên chi phí × độ trễ × chất lượng từ báo cáo benchmark được chia sẻ theo app. Đưa vào G1 ngày 29/11/2026. |
| **Should** | Cache phản hồi Gateway (F01) | Cache theo ứng dụng, bật qua phiên bản Routing Policy. [Spec cache](../../specs/007-gateway-response-cache/spec.md). Đưa vào G1 ngày 29/11/2026. |
| **Could · có trong code, ngoài nghiệm thu G1** | Trợ lý policy (Policy Advisor), A/B routing, Trace Simulation, gửi cảnh báo qua kênh ngoài | Advisor chỉ đề xuất từ số đo theo app, Admin duyệt rồi xác nhận kích hoạt riêng. A/B chỉ chạy live với app trong danh sách cấu hình. Trace Simulation còn dùng công thức trọng số cũ. Cảnh báo ngoài chỉ gửi metadata qua kênh Admin bật. Không thuộc kịch bản nghiệm thu ở mục 8. |
| **Won’t trong G1** | Tự rollout hoặc rollback, phát lại trace thật | G1 giữ quyết định ở Admin. Trace chỉ lưu metadata, không có nội dung để phát lại. |
| **Won’t trong G1** | Fine-tuning model sinh, RAG, điều phối multi-agent | G1 tập trung vào định tuyến giữa các model đã tích hợp. |
| **Won’t trong G1** | Billing và cách ly tenant ở cấp hạ tầng | G1 đo chi phí và kiểm tra quyền theo ứng dụng. Billing và hạ tầng tenant cần thiết kế vận hành riêng. |

**Quyết định bỏ cổng hồi quy bắt buộc.** Trước 06/12, kích hoạt Routing Policy cần kết quả hồi quy F05 còn hiệu lực. Ngày 06/12/2026, khi chuyển lõi định tuyến sang Jev (commit `fc4cb6c`, `92735b8`), nhóm bỏ điều kiện này và gỡ màn `/evaluations`, vì cổng gắn với classifier và bộ 20 ca cũ, không còn đo đúng cơ chế mới. Từ 10/12 router IRT có bộ đo riêng (mục 2). Thay thế hiện tại:

- Admin kích hoạt trực tiếp với xác nhận và lý do. Lịch sử ghi người, thời điểm, phiên bản trước và sau.
- Khi Admin gửi kèm mã lượt đánh giá (`evaluation_run_id`), F03 kiểm bằng chứng đó trước khi kích hoạt.
- Trợ lý policy đề xuất cấu hình từ số đo thật của từng app; Admin duyệt và kích hoạt riêng.

Phân công tính năng: Kiên phụ trách F01 và router IRT, Linh phụ trách F02, Hoàng phụ trách F03, Phụng phụ trách F04 và F05.

## 6. Tính năng và tiêu chí nghiệm thu

Tiêu chí nghiệm thu ở cấp feature xác định phạm vi cam kết G1. Các user story là gợi ý để team phân rã công việc và chốt tiêu chí cấp story khi lên kế hoạch sprint.

### F01. Intelligent Auto Routing

**Pain point giải quyết.** Model cố định khó phù hợp với mọi tác vụ. Request dễ gián đoạn khi model ưu tiên lỗi hoặc timeout.

**User story.** Là AI Engineer, tôi muốn Gateway tự chọn model rẻ nhất vẫn trả lời tốt câu hỏi và dùng phương án dự phòng khi có lỗi, để ứng dụng tiết kiệm chi phí mà vẫn duy trì được luồng xử lý.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| App có key hợp lệ, Routing Policy và ít nhất hai model hợp lệ | Gửi `model=auto` | Gateway loại model không được phép, vượt trần chi phí hoặc context, hoặc bị guardrail chặn, rồi gửi hội thoại đã che PII cùng danh sách còn lại tới router IRT. Router ước lượng xác suất trả lời đúng P cho từng model và chọn model có P − λ × giá lớn nhất theo chế độ của policy: ưu tiên chi phí → `tiet_kiem`, ưu tiên chất lượng → `dam_bao`, còn lại → `can_bang`. Trace ghi model được chọn, P của các model, chế độ, số model hợp lệ và lý do bằng câu đọc được. Demo đối chiếu ít nhất ba model qua nhiều provider. |
| Router lỗi hoặc không trả lời trong 2 s | Gửi `model=auto` | Gateway dùng model mặc định đã cấu hình nếu model đó hợp lệ, nếu không thì xếp theo giá và độ trễ. Request vẫn được xử lý. Trace ghi nguồn quyết định là phương án dự phòng, không phải router. |
| App có quyền với một model cụ thể | Liệt kê model hoặc gửi request với model chỉ định | API chỉ đưa các model được cấp quyền vào danh sách và chỉ thực thi model được phép. |
| Model được chọn gặp lỗi nằm trong danh sách lỗi được thử dự phòng, hoặc trả lời rỗng | Tiếp tục xử lý request | Gateway thử model kế tiếp trong giới hạn 25 s mỗi lượt, 60 s mỗi request và trần chi phí. Phản hồi rỗng luôn được thử model kế tiếp. Hết phương án thì API trả lỗi cùng mã request. Đã gọi model mà hết thời gian thì trả `504`. |
| Có lượt gửi tới router hoặc ra provider ngoài, gồm lượt sinh, fallback, đánh giá live và trợ lý chat | Chuẩn bị gửi | Nội dung gửi đi đã che PII, kể cả khi app chưa gắn Guardrail Policy. App không có quyền egress thì không lượt nào tới provider ngoài; không còn model hợp lệ thì trả lỗi kèm mã request. |
| Guardrail Policy của app đặt chặn prompt injection | Prompt khớp mẫu injection | Gateway trả `400 SAFETY_BLOCKED` với thông báo của policy trước khi gọi router và provider. Trace ghi cờ an toàn và chi phí 0. |
| App chưa gắn Guardrail Policy | Prompt khớp mẫu injection | Gateway gắn cờ, tiếp tục định tuyến, bỏ qua cache và ghi cờ an toàn vào trace. |
| Request đã được xử lý | Người có quyền mở trace bằng mã request | Trace ghi model được chọn và thực gọi, lý do, các lượt fallback, độ trễ và chi phí khi đo được. |
| Có policy ứng viên thay đổi định tuyến | Admin xác nhận kích hoạt | F03 kiểm cấu hình và catalog của phiên bản đã chọn trước khi áp dụng. |

### F02. Application Integration & API Key Management

**Pain point giải quyết.** Engineer phải lặp lại công việc tích hợp và quản lý kết nối LLM ở từng ứng dụng.

**User story.** Là AI Engineer, tôi muốn tạo ứng dụng và cấp key để tích hợp Gateway, rồi kiểm tra request trước khi sử dụng trong ứng dụng.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Tài khoản Engineer hoặc Admin hợp lệ | Đăng nhập và thao tác với ứng dụng | Engineer chỉ truy cập phạm vi được cấp. Admin truy cập toàn hệ thống. API chặn truy cập ngoài quyền. |
| App được phép cấp key | Tạo, dùng và thu hồi key | Key chỉ hiện đầy đủ lúc tạo và được lưu dạng hash. Key sai, key bị thu hồi hoặc app bị tắt bị chặn trước khi gọi provider. |
| App đang active | Platform Admin bật hoặc tắt quyền gửi dữ liệu ra ngoài trên Applications | Request kế tiếp dùng quyền vừa lưu mà không cần khởi động lại. Thay đổi có audit. |
| Engineer có app và quyền Playground | Gửi request và mở trace | Playground dùng danh tính app. Response, quyết định định tuyến và trace liên kết cùng mã request. |

### F03. Model & Routing Policy Management

**Pain point giải quyết.** Admin khó quản lý cấu hình tập trung, xác định policy đang chạy và truy lại người xác nhận thay đổi.

**User story.** Là Platform Admin, tôi muốn quản lý model và policy có phiên bản để thử một cấu hình ứng viên trước khi áp dụng cho production.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Admin nhập key provider trên giao diện | Lưu và xác minh provider | Key được mã hóa phía server, không trả về client. Xác minh thành công hoặc trả lỗi cấu hình. |
| Admin thêm model mà router chưa đo năng lực | Mở trang Models | Model được đánh dấu router chưa chọn được. Router không chọn model này cho `model=auto`. |
| Phiên bản policy hợp lệ với catalog | Admin xác nhận kích hoạt hoặc khôi phục kèm lý do | Policy đúng phiên bản được áp dụng. Lịch sử ghi người xác nhận, thời điểm và lý do. |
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
| Có dữ liệu từ nhiều app và model | Lọc Dashboard và mở trace theo mã request | Chỉ thấy dữ liệu trong phạm vi quyền. Trace ghi app, policy, quyết định của router, model, kết quả từng lượt, độ trễ và chi phí đo được. |
| Admin đã đặt ngưỡng chi phí hoặc độ trễ | Số đo vượt ngưỡng | Dashboard hiển thị giá trị, ngưỡng và phạm vi cảnh báo cho người có quyền. |
| Có cửa sổ rỗng, giá trị 0 hoặc thiếu nguồn đo | Đọc báo cáo | Giao diện phân biệt ba trường hợp và hiện N/A với số liệu thiếu. |

### F05. Routing Evaluation & Optimization

**Pain point giải quyết.** Admin thiếu kết quả so sánh nhất quán để biết cách định tuyến có đáng tiền hơn model cố định.

**User story.** Là Platform Admin, tôi muốn đối chiếu router với từng model đơn trên cùng bộ thử để biết chất lượng và chi phí của mỗi chế độ.

**Tiêu chí nghiệm thu**

| Điều kiện (Given) | Thao tác (When) | Kết quả (Then) |
| --- | --- | --- |
| Có bộ thử giữ riêng và cách chấm đã ghim | Chạy router ở từng chế độ và từng model đơn trên cùng dữ liệu | Báo cáo ghi cấu hình, nguồn số liệu, tỷ lệ đúng, tổng chi phí và cỡ mẫu của từng chiến lược. |
| Có kết quả của router và model đơn | Đối chiếu với G-Core và G-Cheap ở mục 2 | Báo cáo kết luận đạt hoặc trượt cho từng chỉ tiêu và nêu giới hạn của phép đo. |
| Có báo cáo đã chia sẻ với một ứng dụng | Engineer mở báo cáo qua link đã cấp | Chỉ đọc được nội dung thuộc ứng dụng trong phạm vi quyền. |

## 7. Yêu cầu phi chức năng

- **Bảo mật và riêng tư.** Web dùng HTTPS. Backend kiểm tra vai trò và quyền theo tài nguyên. Key provider chỉ nằm phía server: nhập trên giao diện thì được mã hóa trong cơ sở dữ liệu, không trả về client. Trace và log không chứa key hoặc PII chưa che. Trace chỉ lưu metadata, không lưu nội dung prompt hay câu trả lời.
- **Dữ liệu ở bước chọn model.** Router IRT chạy trong hạ tầng của nhóm, chỉ nhận hội thoại đã che PII và danh sách model hợp lệ, không lưu nội dung và không gọi dịch vụ ngoài. Không bên thứ ba nào nhận nội dung request ở bước chọn model.
- **Độ tin cậy và hiệu năng.** Chờ router tối đa 2 s; quá hạn thì dùng phương án dự phòng ở F01. Hai request thử trên bản live ngày 11/12 ghi độ trễ chọn model 47–50 ms; chưa đo p95 trên lưu lượng thật. Chờ model tối đa 25 s mỗi lượt và 60 s mỗi request. Fallback có giới hạn số lượt, thời gian và chi phí.
- **Khả năng đối chiếu.** Mã request liên kết API, Playground, lịch sử và trace. Các lần đánh giá lưu phiên bản dữ liệu, cách chấm, giá và cấu hình để đọc lại kết quả. Số liệu thử với provider giả lập được ghi rõ nguồn.

## 8. Điều kiện hoàn thành G1

G1 hoàn thành khi bản demo trực tuyến đáp ứng các tiêu chí Must ở mục 6, có kết quả G-Core và G-Cheap ở mục 2, và team có kết quả kiểm chứng cho ba luồng sau.

1. AI Engineer đăng nhập, tạo ứng dụng demo và Gateway key, gửi request qua API và Playground. Kiểm tra truy cập ngoài quyền, thu hồi key và đối chiếu request với trace.
2. Gateway định tuyến tới ít nhất ba model qua nhiều provider, tối ưu chi phí trung bình theo quy tắc `P − λ × giá` (chế độ `tiet_kiem` đẩy mạnh câu dễ sang model rẻ; chế độ `can_bang` tối ưu điểm trung bình trên tập đa độ khó nên không đảm bảo mọi câu đơn lẻ đều chọn model rẻ nhất). Kiểm tra fallback khi model lỗi, che PII bằng dữ liệu tổng hợp, chặn prompt injection bằng Guardrail Policy, và đối chiếu Dashboard theo hai vai trò.
3. Admin tạo bản nháp, xác nhận kích hoạt và khôi phục phiên bản hợp lệ. Kiểm tra hệ thống chặn khi thiếu xác nhận hoặc cấu hình sai.

Hồ sơ nghiệm thu gồm kết quả demo, báo cáo benchmark và bằng chứng kiểm thử các ca chặn. Ảnh Playground và trace của năm tình huống ở luồng 2: [AI logs](../ai-logs/README.md).

## 9. Quyết định đã chốt và câu hỏi còn mở

### Đã chốt

| Quyết định | Chốt ngày | Căn cứ |
| --- | --- | --- |
| Lõi chọn model là router IRT v3 tự host, thay router Jev của TypeSafe | 10/12/2026 | [ADR 001](../adr/001-irt-router-thay-jev.md) |
| Model và provider: 11 model của OpenAI, Google, Anthropic và DeepSeek, gọi thẳng API từng hãng; Qwen Flash tắt | 10/12/2026 | Migration 027, 028; ADR 001 |
| Chế độ router theo chiến lược policy, mặc định `can_bang` | 10/12/2026 | ADR 001 |
| Lỗi được thử dự phòng: mặc định cả năm loại (timeout, 429, 5xx, lỗi kết nối, lỗi xác thực); phản hồi rỗng luôn thử tiếp | 10/12/2026 | Commit `0b50bb6` |
| Trần input 32.768 byte và trần chi phí 0,10 USD mỗi request làm mặc định | 08/12/2026 | PR #132 |
| Che PII trước mọi lượt gửi router và provider, kể cả khi app chưa gắn guardrail | 08/12/2026 | PR #136 |
| Bỏ cổng hồi quy bắt buộc khi kích hoạt policy | 06/12/2026 | Mục 5 |
| Bộ thử router: 3.865 request dạng doanh nghiệp, 304 câu giữ riêng | 10/12/2026 | [Báo cáo G3](../g3/evaluation-metrics.md#router-irt-v3-đang-chạy) |
| Môi trường demo: EC2 chạy Gateway và dashboard qua HTTPS, router chạy máy riêng nối qua SSH tunnel | 10/12/2026 | [Triển khai EC2](../../deploy/ec2/README.md) |

### Còn mở

| Câu hỏi | Đầu mối | Mốc |
| --- | --- | --- |
| Có che họ tên người trong prompt không (L135-104) | PO + Kiên (F01) | Trước Demo Day |
| Đo lại G-Core và G-Cheap trên bộ IT Helpdesk/CSKH thật, ít nhất 60 ca, kèm khoảng tin cậy | Phụng (F05) + Kiên | Sau Demo Day |
| Tần suất request và chi phí USD/tháng của một app doanh nghiệp thật, để định lượng pain point | PO | Sau Demo Day |
| Đo p95 độ trễ chọn model và độ trễ đầu cuối trên lưu lượng thật | Phụng (F04) | Sau Demo Day |
| Cập nhật Trace Simulation theo quy tắc P − λ × giá của router | Phụng (F04/F05) | Sau Demo Day |

Ngày Demo Day chờ mentor xác nhận (L135-110).

## 10. Xác nhận PRD

Team điền người và ngày khi duyệt bản 0.3.

| Vai trò | Phạm vi xác nhận | Người | Ngày | Trạng thái |
| --- | --- | --- | --- | --- |
| Đại diện sản phẩm G1 | Bài toán, người dùng, phạm vi và tiêu chí thành công | — | — | Chờ xác nhận |
| Tech Lead | Tính khả thi của F01–F05, các ràng buộc vận hành và kịch bản nghiệm thu | — | — | Chờ xác nhận |
| Đại diện vận hành Gateway | Phân quyền, giám sát và quy trình duyệt production | — | — | Chờ xác nhận |

## 11. Nhật ký thay đổi

| Phiên bản | Ngày | Thay đổi |
| --- | --- | --- |
| 0.3 | 11/12/2026 | Viết lại F01 theo router IRT v3 tự host, gồm dữ liệu gửi router và phương án khi router lỗi. Thay bảng kết quả bằng số đo router IRT v3, thêm chỉ tiêu G-Cheap so với model rẻ. Chọn AI Engineer làm người dùng chính, dùng 5 phiếu dùng thử. Ghi quyết định bỏ cổng hồi quy và cách thay thế. Chuyển Trợ lý policy, A/B, Trace Simulation và cảnh báo ngoài từ Won't sang Could vì đã có trong code. Tách câu hỏi đã chốt và còn mở, có đầu mối và mốc. Theo góp ý mentor ngày 08/12 (L135-2 đến L135-7). |
| 0.2 | 01/12–06/12/2026 | Chốt G-Core (01/12), công bố kết quả held-out của classifier (02–03/12), thêm guardrail, egress theo app và Global Policy theo spec 009 (04/12), policy dùng chung và nhiều Guardrail Policy mỗi app (06/12). |

**Tài liệu triển khai**

[Brief G1](Brief.md) · [Wireframe và luồng UI](Wireframe_UI_Flow.md) · [Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Bản đồ yêu cầu F01–F05](../../specs/001-aip-01-gateway/feature-map.md) · [Hợp đồng API](../Contracts.md) · [Thiết kế dữ liệu](../Database_Design.md) · [Sơ đồ kiến trúc](../architecture_diagram.md) · [ADR 001](../adr/001-irt-router-thay-jev.md)
