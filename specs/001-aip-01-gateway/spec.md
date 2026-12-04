# Đặc tả AIP-01 — AI Agent Gateway định tuyến model đa nhà cung cấp

**Nhánh làm việc** `codex/spec-kit` · **Ngày soạn** 2026-11-15 · **Trạng thái** Bản dự thảo để team duyệt

Các ứng dụng nội bộ cần một điểm gọi LLM chung. Gateway phân tích độ khó của tác vụ, chọn model theo chi phí, chất lượng và độ trễ, chuyển sang phương án dự phòng khi có lỗi và cung cấp dữ liệu để team kiểm chứng quyết định định tuyến.

Yêu cầu sản phẩm chi tiết và mã F01–F05 lấy từ PRD G1. Các spec triển khai ghi rõ phần yêu cầu được nghiệm thu ở từng lần giao. [PRD G1](../../docs/g1/PRD.md) · [Brief](../../docs/g1/Brief.md) · [Wireframe và UI Flow](../../docs/g1/Wireframe_UI_Flow.md)

Team tra [năm đặc tả tính năng và hợp đồng tích hợp](feature-map.md) để chọn phần việc và phối hợp giữa FE, BE và AI.

## Kịch bản người dùng và kiểm thử

### F01 — Định tuyến tự động (P1)

Kỹ sư AI gửi prompt từ ứng dụng hoặc Playground. Gateway chọn model được policy cho phép. Người dùng nhận kết quả hoặc lỗi cuối rõ ràng khi đã hết phương án dự phòng.

1. Với bộ tác vụ thử có ba mức `easy`, `medium`, `hard`, hệ thống trả `task_type`, `difficulty`, `confidence` và chọn model theo policy. Khi phân loại lỗi hoặc có độ tin cậy thấp, dùng phương án an toàn theo policy.
2. Khi model ưu tiên lỗi hoặc hết thời gian chờ, gateway thử model dự phòng được phép trong ngân sách của request. Trace ghi lại từng lần thử và kết quả cuối.
3. Với dữ liệu thử có PII, phần gửi tới provider ngoài đã được che. Khi không thể xử lý PII theo policy, luồng chỉ được đi qua phương án nội bộ được phép hoặc trả lỗi.

### F02 — Tích hợp ứng dụng (P1)

Kỹ sư AI đăng nhập, quản lý ứng dụng thuộc phạm vi được cấp, quản lý API key của ứng dụng và thử prompt trong Playground. Admin nền tảng quản lý ứng dụng trên toàn hệ thống.

1. Kỹ sư có thể tạo ứng dụng được phép, cấp key và gửi một request xác thực đúng ứng dụng. Gateway key chỉ hiện đầy đủ lúc tạo. Lần truy cập sau chỉ thấy thông tin nhận diện đã che, và hệ thống lưu hash của key.
2. Key đã bị thu hồi bị từ chối. Khi kỹ sư thử đọc hoặc thao tác trên ứng dụng ngoài quyền, hệ thống từ chối kể cả khi gọi trực tiếp API.
3. Playground hiển thị kết quả và thông tin định tuyến mà người dùng được phép xem.

### F03 — Quản lý model và policy (P1)

Admin nền tảng quản lý danh mục model, policy, điều kiện fallback và ngân sách. Kỹ sư AI xem thông tin được cấp quyền.

1. Admin tạo phiên bản policy ứng viên. Các request production tiếp tục dùng phiên bản đang hoạt động trong quá trình đánh giá.
2. Một ứng viên bị chặn khi thiếu kết quả hồi quy, không đạt ngưỡng, bị từ chối hoặc chưa có phê duyệt cần thiết. Sau khi cả hai điều kiện đạt cho đúng phiên bản, admin có thể kích hoạt policy.
3. Khi nội dung ứng viên đổi sau đánh giá hoặc phê duyệt, bằng chứng của phiên bản trước không đủ để kích hoạt phiên bản mới.
4. Admin có thể khôi phục phiên bản policy đã lưu. Bản được khôi phục phải có kết quả hồi quy hợp lệ và được Admin xác nhận trước khi áp dụng production. Lịch sử ghi phiên bản và người thực hiện.

### F04 — Quan sát và cảnh báo (P2)

Kỹ sư AI theo dõi ứng dụng được cấp. Admin nền tảng thấy toàn hệ thống và có thể xem chi phí, độ trễ, kết quả định tuyến và chất lượng theo model.

1. Từ một request thử thành công sau fallback, người dùng được phép xem được model đã thử, kết quả và số liệu vận hành tương ứng.
2. Khi số liệu vượt ngân sách chi phí hoặc độ trễ đã cấu hình, hệ thống ghi cảnh báo cho phạm vi bị ảnh hưởng. Chất lượng chưa có kết quả eval được hiển thị là chưa có dữ liệu.

### F05 — Đánh giá và tối ưu (P1 cho cổng hồi quy)

Admin nền tảng chạy và quản lý eval. Kỹ sư AI xem kết quả có liên quan đến ứng dụng được cấp. Eval so sánh ứng viên với cấu hình tham chiếu theo chất lượng, chi phí và độ trễ trên dữ liệu giữ riêng.

1. Chạy **Fixed Model** và **Intelligent Router** trên cùng phiên bản tập test và cùng cách chấm. Báo cáo nhận diện phiên bản ứng viên, baseline, dataset, chất lượng, chi phí, độ trễ có dữ liệu và kết luận đạt hoặc không đạt.
2. Sau khi thử một thay đổi routing, prompt/model hoặc quy tắc chặn an toàn, kết quả hồi quy quyết định thay đổi có đủ điều kiện áp dụng hay không.
3. Ở phạm vi nâng cao, admin xem được các phương án trên đường biên Pareto và các cảnh báo suy thoái hoặc dấu hiệu rủi ro bảo mật gắn với trace được phép sử dụng.

### Tình huống biên

- Model dự phòng cũng lỗi, hoặc filter an toàn, giới hạn ngân sách và quyền egress loại bỏ mọi model ứng viên.
- Key đã hết hiệu lực hoặc đã bị thu hồi trong khi ứng dụng cố gửi request.
- Dữ liệu chất lượng chưa đủ để chấm. Báo cáo phân biệt thiếu dữ liệu, lỗi khi đánh giá và kết quả không đạt.
- Một trace có PII hoặc chứa dấu hiệu prompt injection. Dữ liệu dùng cho chẩn đoán và replay phải được xử lý theo quyền truy cập và chính sách dữ liệu.

## Yêu cầu

### Phân quyền giữa hai vai trò

| Feature | Kỹ sư AI | Admin nền tảng |
| --- | --- | --- |
| F01. Intelligent Auto Routing | Sử dụng gateway trong phạm vi ứng dụng được cấp | Cấu hình policy định tuyến |
| F02. Application Integration | Quản lý app, API key và Playground ở phạm vi được cấp | Quản lý ứng dụng toàn hệ thống |
| F03. Model & Routing Policy | Xem thông tin được phép | Quản lý danh mục model và policy |
| F04. Observability & Monitoring | Theo dõi ứng dụng được cấp | Theo dõi toàn hệ thống |
| F05. Evaluation & Optimization | Xem kết quả liên quan | Chạy và quản lý eval |

### Yêu cầu chức năng

- **FR-001 (F02)** — Web triển khai trực tuyến, đăng nhập được với hai vai trò Kỹ sư AI và Admin nền tảng. Kiểm tra quyền ở phía xử lý request theo vai trò và phạm vi ứng dụng.
- **FR-002 (F02)** — Quản lý ứng dụng, cấp và thu hồi Gateway key, và cung cấp Playground cho ứng dụng được cấp. Hệ thống gắn request với đúng app. Gateway key chỉ hiển thị đầy đủ khi tạo và lưu dưới dạng hash. Key ứng dụng và key nhà cung cấp nằm ngoài dữ liệu trace và log.
- **FR-003 (F01)** — Nhận request `model=auto` qua Gateway API, phân loại thành `task_type`, `difficulty` (`easy`, `medium`, `hard`) và `confidence`. Chọn trong ít nhất ba model qua nhiều nhà cung cấp theo policy, chất lượng kỳ vọng, chi phí và độ trễ. Dùng phương án an toàn theo policy khi kết quả phân loại thiếu tin cậy.
- **FR-004 (F01)** — Lập thứ tự các lựa chọn dự phòng. Khi model lỗi hoặc timeout, chỉ thử phương án đáp ứng policy, an toàn và ngân sách request. Trả lỗi cuối khi không còn phương án hợp lệ.
- **FR-005 (F01)** — Che PII trước mỗi lần gọi provider ngoài, kể cả fallback. Nếu không thể che an toàn, áp dụng cách xử lý theo chính sách đã duyệt và chặn truyền dữ liệu chưa được che ra ngoài.
- **FR-006 (F03)** — Quản lý danh mục model, policy có phiên bản, hạn mức và cấu hình fallback. Mọi thay đổi policy production, gồm khôi phục một bản đã lưu, phải có kết quả hồi quy đạt cho đúng phiên bản và xác nhận của Admin có quyền. Ghi người thực hiện và phiên bản trong lịch sử policy.
- **FR-007 (F04)** — Ghi trace theo request, ứng dụng và phiên bản policy, gồm lý do định tuyến, model được thử, độ trễ, chi phí, lỗi và dữ liệu chất lượng nếu có. Liên kết request với trace để Playground và màn theo dõi hiển thị metadata theo vai trò và quyền trên ứng dụng.
- **FR-008 (F04)** — Dashboard hiển thị chi phí, độ trễ và chất lượng theo model, với nguồn đo chất lượng và tình trạng thiếu dữ liệu. Hệ thống cảnh báo khi chi phí hoặc độ trễ vượt ngân sách cấu hình.
- **FR-009 (F05)** — So sánh Fixed Model và Intelligent Router trên cùng tập test và cùng cách chấm. Kiểm định mọi thay đổi cấu hình định tuyến, prompt/model hoặc quy tắc chặn an toàn trên tập held-out trước khi áp dụng. Ghi lại baseline, phiên bản ứng viên, dataset, kết quả và quyết định. Thiếu bằng chứng hoặc không đạt ngưỡng sẽ chặn áp dụng.
- **FR-010 (F05, nâng cao)** — Đánh giá và mô phỏng các phương án định tuyến bằng trace thực tế được phép sử dụng. Ưu tiên chi phí và độ trễ thấp hơn, chất lượng cao hơn. Hiển thị các phương án trên đường biên Pareto và bằng chứng cho các điểm suy thoái hoặc dấu hiệu rủi ro bảo mật cần kiểm tra.
- **FR-011 (F03–F05, nâng cao)** — Đề xuất policy từ metrics lịch sử, hỗ trợ A/B test, lưu preference theo từng ứng dụng và gửi cảnh báo qua kênh email hoặc Slack được cấu hình. Policy được đề xuất tiếp tục phải đạt hồi quy và qua HITL trước khi áp dụng production. [Đặc tả tối ưu policy theo app](../010-app-policy-optimization/spec.md)

### Phạm vi bản đầu

Bản đầu hướng tới web online có hai vai trò, tích hợp app và Playground, routing tới ít nhất ba model, fallback, dashboard và cảnh báo trên hệ thống. Che PII, bảo vệ key, HITL cho đổi policy production và hồi quy trên held-out là các ràng buộc phát hành của bản đầu. Từ ngày 29/11/2026, bản đầu thêm phân tích Pareto ở mức đọc báo cáo benchmark F05 và [cache phản hồi Gateway](../007-gateway-response-cache/spec.md). Từ ngày 03/12/2026, bổ sung đề xuất [nâng cấp guardrail định tuyến, quyền egress theo ứng dụng và Global Policy](../009-router-safety-global-policy/spec.md) (đã duyệt ngày 04/12/2026, thuộc G1). Đề xuất policy tự động, mô phỏng và phân tích trên trace thật, A/B test, preference và thông báo ra kênh ngoài nằm trong backlog sau bản G1.

### Thực thể chính

- **Người dùng, ứng dụng và quyền truy cập** — Hai vai trò, các ứng dụng được cấp quyền và vòng đời key tích hợp.
- **Model và chính sách định tuyến** — Model khả dụng, giới hạn và phiên bản policy gồm cả thứ tự fallback.
- **Request và lượt thử model** — Dữ liệu định tuyến, chi phí, độ trễ, trạng thái, nguyên nhân lỗi và dữ liệu chất lượng nếu có.
- **Cảnh báo ngân sách** — Phạm vi ứng dụng hoặc hệ thống, ngưỡng bị vượt và số liệu quan sát.
- **Tập held-out, lần eval và quyết định áp dụng** — Phiên bản dữ liệu, baseline, ứng viên, kết quả và bằng chứng duyệt.

## Tiêu chí thành công

- **SC-001** — Demo trực tuyến đăng nhập được bằng hai vai trò. Bộ kiểm thử quyền xác nhận các thao tác ngoài phạm vi bị từ chối.
- **SC-002** — Bộ demo định tuyến bao phủ ít nhất ba model qua nhiều nhà cung cấp và có ca lỗi hoặc timeout dẫn tới fallback được trace.
- **SC-003** — Với mẫu PII đã gắn nhãn, kiểm tra đầu ra ở mỗi provider ngoài xác nhận dữ liệu nhạy cảm của mẫu được che hoặc request bị chặn.
- **SC-004** — Dashboard đối chiếu được chi phí, độ trễ và chất lượng theo model với dữ liệu thử. Hai kịch bản vượt ngân sách chi phí và độ trễ đều tạo cảnh báo.
- **SC-005** — Bộ thử phát hành có các ca thiếu báo cáo, báo cáo không đạt, thiếu duyệt policy, kích hoạt ứng viên đủ điều kiện và khôi phục bản trước đủ điều kiện. Hệ thống ghi đúng phiên bản được áp dụng và người xác nhận.
- **SC-006** — Với phạm vi nâng cao, trên cùng một tập trace đã duyệt, báo cáo so sánh ít nhất hai phương án trên ba chỉ số và liên kết kết quả kiểm tra suy thoái hoặc rủi ro với trace tương ứng.

## Giả định và quyết định cần chốt

- Các app nội bộ và quyền truy cập được cấu hình cho từng người dùng hoặc nhóm. Team sẽ chốt cách gán quyền cụ thể cho bản triển khai.
- Team chốt thang đo chất lượng theo nhóm tác vụ, baseline, tập held-out, ngưỡng đạt và mức suy giảm chấp nhận được. Các ngưỡng phải được ghi trước khi dùng kết quả để phê duyệt phát hành.
- Team chốt ngân sách chi phí và độ trễ, cửa sổ cảnh báo và quyền gửi ra ngoài cho từng nhóm dữ liệu. Đồng thời chốt nguồn trace được phép sử dụng, thời gian lưu và kênh nhận cảnh báo.
- Người được phép phê duyệt và cách xử lý khi ứng viên không đạt được ghi trong quy trình production của team.
