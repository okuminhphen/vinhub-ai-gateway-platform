# Tasks — F01 định tuyến prompt và fallback khi timeout

Phạm vi `002` nghiệm thu router Python với policy, dữ liệu và provider giả lập. Luồng này chuẩn bị cho phần tích hợp Gateway API và LiteLLM sau. [Spec F01](spec.md) · [Plan](plan.md) · [Hợp đồng dịch vụ](contracts/f01-routing.md) · [Quickstart](quickstart.md)

Mã dạng `T001` là task triển khai. Mã dạng `T01` là ca nghiệm thu trong spec. `[P]` đánh dấu các task có thể viết song song khi đã hoàn thành phụ thuộc chung.

## Phase 1 — Chuẩn bị

- [x] T001 Xác nhận môi trường Python và chạy bộ `pytest tests/` để ghi nhận baseline trước khi thay đổi routing, đối chiếu lệnh trong `specs/002-f01-prompt-routing/quickstart.md` và cấu hình `pytest.ini`.

## Phase 2 — Nền tảng

- [x] T002 Tạo các kiểu dữ liệu dùng chung trong `src/models/routing.py` gồm `CallerContext`, `RoutingRequest`, `PolicySnapshot`, `ModelCandidate` và `RoutingResult`. Snapshot bất biến theo request, có tuyến riêng cho `easy`, `medium`, `hard`; `uncertain_difficulty` phải là một trong ba nhãn. ID model duy nhất, thời gian chờ dương và chi phí không âm. Kết quả có đúng một trạng thái cuối. Bao phủ FR-001–FR-005.
- [x] T003 [P] Sau T002, viết fixture quyền ứng dụng, P1/P2/P3, provider spy A1/A2/B1 và đồng hồ đơn điệu điều khiển được trong `tests/conftest.py`. Spy chỉ giữ payload tổng hợp của bộ thử, ghi model, thời điểm và số lượt thực nhận. Đồng hồ và bộ chờ dùng cùng một trục giả lập. Phục vụ các ca `T01`–`T12`.
- [x] T004 [P] Sau T002, định nghĩa biên `route_prompt`, provider async và các dependency đọc quyền, policy, clock, xử lý payload và lưu trace trong `src/services/prompt_routing.py`. `CallerContext` do bên gọi server đã xác thực cấp. Từ chối cấu hình tham chiếu model chưa có adapter. Các bài kiểm thử của `002` chỉ gọi adapter trong bộ nhớ. Bao phủ FR-001, FR-006, FR-007.

## Phase 3 — US1 Chọn model theo độ khó và policy

**Kiểm thử độc lập** — Gửi prompt `easy`, `medium`, `hard` và prompt thiếu ngữ cảnh với mọi provider giả lập trả thành công. Đối chiếu nhãn, model thực nhận và phiên bản policy.

- [x] T005 [P] [US1] Viết unit test rubric ba mức, nhãn an toàn P1/P3, prompt rỗng hoặc toàn khoảng trắng, quyền ứng dụng, giả mạo ngữ cảnh từ dữ liệu request, điều kiện ưu tiên và policy trống trong `tests/test_services/test_prompt_routing.py`. Bao phủ `T01`–`T04`, `T07`, `T11`, `T12` và FR-001–FR-003.
- [x] T006 [P] [US1] Viết integration test `T01`–`T04` và `T12` trong `tests/test_services/test_prompt_routing_integration.py`. Xác nhận một lần gọi model khi thành công, đúng response, đúng nhãn và policy trong trace. Kiểm tra P1/P2/P1, đồng thời xác nhận T04 gọi A2 ở P1 và B1 ở P3. Bao phủ FR-002, FR-003, FR-007, SC-001.
- [x] T007 [US1] Implement rubric phân loại cục bộ trong `src/services/prompt_routing.py`. Dùng `uncertain_difficulty` từ policy nếu kết quả không chắc chắn, giữ nhãn suốt request và chọn ứng viên đầu tiên hợp lệ từ tuyến của nhãn. Bao phủ FR-002–FR-003.
- [x] T008 [US1] Hoàn thiện `route_prompt` trong `src/services/prompt_routing.py` để xác nhận quyền trước khi phân loại hoặc gọi model, trả `invalid_prompt` cho prompt rỗng hoặc toàn khoảng trắng, chụp policy sau khi xác thực và ghi trace cho kết quả ưu tiên. Từ chối request ngoài quyền với 0 lượt gọi. Bao phủ FR-001, FR-003, FR-007 và chạy nhóm test US1.

## Phase 4 — US2 Fallback khi timeout trong ngân sách

**Kiểm thử độc lập** — Chạy request đơn giản với các kịch bản timeout, kết quả muộn, lỗi khác timeout và thay đổi ngân sách. So sánh thứ tự, số lượt, chi phí và kết quả cuối.

- [x] T009 [P] [US2] Viết unit test hạn mỗi lượt, deadline toàn request, chi phí đã dùng, điều kiện bằng hoặc thiếu 1 đơn vị, trạng thái ứng viên, trùng model và ứng viên bị loại sau khi chuẩn bị payload trong `tests/test_services/test_prompt_routing.py`. Bao phủ FR-004, FR-005 và các ca biên trong quickstart.
- [x] T010 [P] [US2] Viết integration test `T05`–`T08` và các ca deadline/chi phí trong `tests/test_services/test_prompt_routing_integration.py`. Đối chiếu A1 → B1 hoặc A1 → A2, chi phí lượt timeout, kết quả đến muộn, lỗi cuối và deadline đồng thời. Khi caller hủy chỉ ghi nhận lượt A1 và không kích hoạt fallback. Bao phủ FR-004, FR-005, FR-007, SC-002.
- [x] T011 [US2] Thêm `RequestBudget` và `RoutingAttempt` trong `src/models/routing.py`. Thời gian lấy từ clock đơn điệu và deadline tuyệt đối. Chi phí giảm khi dispatch, kể cả timeout. Chỉ tạo lượt khi dispatch, gồm số thứ tự, model, thời điểm, chi phí đã tính và kết quả được đóng một lần. Bao phủ FR-004, FR-005, FR-007.
- [x] T012 [US2] Implement vòng duyệt ứng viên trong `src/services/prompt_routing.py`. Bỏ model không đủ quyền, an toàn hoặc ngân sách trước khi gửi. Kiểm tra lại sau chuẩn bị payload. Cho phép chi phí và hạn lượt bằng phần còn lại khi thời gian còn dương. Hạch toán đúng một lần ở dispatch và dùng model chưa thử theo thứ tự policy. Bao phủ FR-004 và `T05`–`T07`.
- [x] T013 [US2] Chốt timeout và lỗi trong `src/services/prompt_routing.py`. Timeout của lượt cho phép fallback khi request còn hạn. Deadline toàn request thắng khi trùng mốc. Bỏ kết quả muộn, giữ đúng một trạng thái cuối, xử lý hủy từ caller và trả lỗi công khai khi hết tuyến hoặc provider lỗi. Ghi kết quả từng lượt trong trace. Bao phủ FR-004, FR-005, FR-007, SC-002 và chạy nhóm test US2.

## Phase 5 — US3 Bảo vệ dữ liệu và kiểm tra quyền trace

**Kiểm thử độc lập** — Thử danh tính ngoài quyền và prompt có PII tổng hợp. Kiểm tra payload thực nhận tại từng adapter, kết quả public và trace theo quyền.

- [x] T014 [P] [US3] Viết unit test che email tổng hợp, trường hợp thiếu quyền egress hoặc bộ che thất bại, lọc phản hồi nội bộ và metadata trace trong `tests/test_services/test_prompt_routing.py`. Bao phủ FR-001, FR-006, FR-007.
- [x] T015 [P] [US3] Viết integration test `T09`–`T11` trong `tests/test_services/test_prompt_routing_integration.py`. Kiểm tra payload riêng được xử lý ở cả lượt chính và fallback, fallback bị chặn riêng khi che thất bại, nhánh nội bộ được phép hoặc bị cấm, đọc trace ngoài quyền và không rò key/PII trong phản hồi, trace hoặc log. Bao phủ SC-003.
- [x] T016 [US3] Thêm `OutboundPayload` và `RoutingTrace` trong `src/models/routing.py`. Payload ngoài cần quyết định cho phép sau khi che PII. Trace chỉ chứa metadata được phép, gồm request, app, policy, nhãn, lượt gọi, lý do fallback và kết quả cuối. Bao phủ FR-006–FR-007.
- [x] T017 [US3] Áp dụng kiểm tra egress và che PII tại từng dispatch trong `src/services/prompt_routing.py`. Nếu quyền gửi hoặc khả năng che thất bại, chỉ xét model nội bộ hợp lệ. Với điều kiện cấm riêng một model, bỏ đúng model đó. Bao phủ FR-006, `T09`–`T10`.
- [x] T018 [US3] Hoàn thiện lọc phản hồi và `read_trace` trong `src/services/prompt_routing.py`. Kiểm tra deadline toàn request sau lọc. Khi từ chối quyền, dùng lỗi công khai nhất quán mà không xác nhận trace tồn tại. Ghi trace metadata đã lọc và kiểm tra mọi đường lỗi không lộ prompt, key hoặc nội dung exception. Bao phủ FR-001, FR-005, FR-007 và chạy nhóm test US3.

## Phase cuối — Nghiệm thu và bàn giao

- [x] T019 Chạy lint và toàn bộ pytest, rồi ghi kết quả `SC-001`–`SC-003` theo `specs/002-f01-prompt-routing/quickstart.md`. So sánh với baseline và đối chiếu các mục tích hợp còn lại trong `specs/002-f01-prompt-routing/spec.md`.

## Tích hợp G1

- [x] T020 Đăng ký `/v1/models` và `/v1/chat/completions`. Dùng key F02 để dựng phạm vi app, dùng cùng router với Playground và ghi trace F04 theo ID của completion. Kiểm thử ba model, key bị thu hồi, model chỉ định, lỗi schema, timeout và egress với provider tổng hợp.
- [x] T021 Chứng minh luồng local F05 → F03 → F01: evidence khớp ứng viên và Admin confirm mới làm request tiếp theo dùng phiên bản policy đã kích hoạt. Dùng fixture tách khỏi runtime mặc định.
- [x] T022 **Luồng thật local.** Sau F02 T023 và F03 T010, khởi tạo `Gateway` dùng chung trong `src/main.py`, nối adapter OpenAI, policy thử cho đúng app và kho trace PostgreSQL. Dùng cấu hình timeout, token, một lượt dispatch và ngân sách trong [plan demo local](plan.md#demo-local-với-một-model-thật). Thêm test dùng provider giả lập trong `tests/test_api/test_gateway.py` cho thành công, timeout, egress và thiếu cấu hình. Nghiệm thu với prompt tổng hợp sau khi xác nhận key/quota: Playground nhận phản hồi thật, trace PostgreSQL khớp request ID và policy version. Cùng F02 T024 kiểm tra API key hợp lệ, key thu hồi và app ngoài quyền.
- [ ] T023 **Nghiệm thu G1.** Active policy, LiteLLM và trace đã kiểm thử qua PostgreSQL. Lượt PhungAPP v2 live hoàn tất 120 request với 0 retry cùng model và số đo đầy đủ, nhưng router chọn cùng một model sinh cho cả 60 ca. Loopback fixture kiểm ba model, hai provider và fallback timeout. Còn chờ nghiệm thu ba model thật trên staging và chốt hiệu chuẩn classifier. [Hồ sơ T023](validation.md) · [Báo cáo F05](../../eval/results/report.md) · [Luồng nghiệm thu](../../docs/g1/acceptance.md)

## So sánh ba cách định tuyến

Mentor yêu cầu so LLM routing hiện tại với rule-based và embedding-based routing theo chất lượng, chi phí, độ trễ và tải đồng thời. Ba cách dùng chung `PromptRouter`, policy, ngưỡng tin cậy, che PII và kiểm tra egress. Chỉ bước gắn nhãn thay đổi. [R06](research.md#r06--so-sánh-rule-embedding-và-llm-routing)

- [x] T024 [P] Thêm `EmbeddingPromptClassifier` trong `src/services/embedding_classifier.py` theo giao diện `PromptClassifier`. Embed câu mẫu có nhãn một lần qua OpenAI Embeddings, rồi gắn `difficulty` và `task_type` bằng k láng giềng gần nhất. Trả `confidence` từ tỷ lệ phiếu, hạ về 0 khi câu mẫu gần nhất kém giống. Ghi usage của lượt embed. Unit test trong `tests/test_services/test_embedding_classifier.py` gồm bỏ phiếu, độ giống thấp, lỗi provider, output sai kích thước và router dùng tuyến an toàn khi confidence thấp. [Bằng chứng](comparison-report.md#7-bằng-chứng-theo-task).
- [ ] T025 Viết `eval/run_router_comparison.py`. Chạy rule, embedding và LLM qua cùng router trên 259 câu: 131 câu classifier (bộ A), 80 câu pilot test (bộ B) và 48 ca xác nhận (bộ C). Câu mẫu embedding lấy từ kho 636 câu bằng kiểm định chéo 5 phần, giữ mọi câu cùng mẫu câu pilot hoặc cùng ca trong một phần. Phát lại bộ C trên [ma trận model cố định](../../eval/handoff/evidence/pilot-fixed-matrix-48.json). Báo nhãn đúng, precision/recall/F1 từng mức, bảng nhầm lẫn, độ tin cậy, gửi thiếu và gửi thừa, chất lượng câu trả lời, chi phí, p50/p95/p99, độ ổn định qua 3 lượt, khoảng tin cậy 95% và kiểm định McNemar. Bản ghi ngày 25/11 còn thiếu precision/recall/F1 từng lớp, ma trận nhầm lẫn và bảng confidence. [Bằng chứng hiện có](comparison-report.md#7-bằng-chứng-theo-task).
- [ ] T026 Thêm chế độ tải đồng thời vào `eval/run_router_comparison.py`. Gửi 10, 25 và 50 request cùng lúc cho mỗi cách. Generator là bản giả lập để chỉ đo tác động của bước định tuyến. Báo p50/p95, request mỗi giây, số timeout, lỗi và lỗi 429. Lượt 25/11 đã chạy đủ mức, còn thiếu bảng kết quả cho từng mức 10, 25 và 50. [Bằng chứng hiện có](comparison-report.md#7-bằng-chứng-theo-task).
- [ ] T027 Chạy T025–T026 với provider thật. Ghi kết quả và đề xuất vào [R06](research.md#r06--so-sánh-rule-embedding-và-llm-routing) và [Hồ sơ nghiệm thu](validation.md). Chạy toàn bộ pytest và lint. Đã có biên bản lượt live 25/11. Còn thiếu các bảng bằng chứng của T025 và T026. [Báo cáo](comparison-report.md#7-bằng-chứng-theo-task).

## Phụ thuộc và thứ tự

- T001 → T002 → T003/T004 → US1 → US2 → US3 → T019. T003 và T004 có thể chia cho hai người sau khi thống nhất kiểu dữ liệu ở T002.
- Trong từng story, viết hai task test có `[P]` trên hai file khác nhau, sau đó triển khai theo thứ tự ID. Các thay đổi cùng file `src/services/prompt_routing.py` đi theo thứ tự để tránh xung đột.
- Ví dụ chia song song ở US1 là T005 viết unit test trong khi T006 viết integration test. US2 có T009/T010, US3 có T014/T015 theo cùng cách.

## Phạm vi demo theo từng bước

US1 là mốc demo đầu cho ba mức độ khó và lựa chọn model. US2 thêm bằng chứng fallback và ngân sách. US3 hoàn thành kiểm soát egress và quyền đọc trace. Chốt `002` sau khi đủ ba nhóm nghiệm thu. Các mục tiếp theo về Gateway API, classifier đầy đủ, LiteLLM và Playground/Trace nằm trong bảng đối chiếu PRD. [Spec F01](spec.md#đối-chiếu-yêu-cầu-f01-trong-g1)

## Đề xuất sau Demo Day

- [ ] **T028 · Bỏ lượt classifier khi mọi tuyến dùng cùng một chuỗi model.** Kiểm tra cả tuyến mặc định, tuyến theo task type và tuyến an toàn. Khi chuỗi primary và fallback theo thứ tự giống nhau, giữ nguyên egress, kiểm tra an toàn, giới hạn ngân sách, fallback và khả năng truy vết. Đo p95, phí và kết quả hồi quy trước khi áp dụng.
- [ ] **T029 · Tránh dùng GPT-5.4 nano v4 với ngưỡng 0,70 làm cấu hình mặc định cho policy mới.** Lượt held-out ghi nhận 51,7% ca rơi vào fallback theo số đo của runner, gồm tuyến an toàn do classifier không đủ confidence hoặc lỗi. Tổng phí bằng 101,2% Fixed-GPT-5.4. Khi app có lý do dùng router, đánh giá lại model, prompt và ngưỡng trên dev trước khi chốt cấu hình. [Báo cáo held-out](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md)
