# Feature Specification: F05 — Routing Evaluation & Optimization

**Created** 2026-11-16 · **Status** Bản dự thảo để team duyệt

Platform Admin đo hiệu quả định tuyến và kiểm chứng cấu hình mới trước khi áp dụng. AI Engineer xem báo cáo được chia sẻ trong phạm vi ứng dụng được cấp. [PRD G1](../../docs/g1/PRD.md#f05-routing-evaluation--optimization) · [Hợp đồng tích hợp](../001-aip-01-gateway/feature-map.md)

## User Scenarios & Testing

### Story 1 — Chạy benchmark có thể đối chiếu (P1)

Admin chọn một phiên bản dataset, một Fixed Model làm baseline và một cấu hình Intelligent Routing. Hệ thống đánh giá offline hai chiến lược trên cùng bộ prompt và điều kiện tương đương, dùng lượt chạy riêng cho benchmark. Kiểm thử riêng bằng tập fixture có nhãn và router cố định, đối chiếu ID case, rubric và cấu hình dùng ở hai phía. Case provider lỗi vẫn hiện trong báo cáo.

Khi mở form live, Admin chọn policy ứng viên trước khi gửi lượt chạy. Liên kết từ Policies giữ đúng phiên bản đã chọn. Nếu ứng dụng của lượt live chưa được phép gọi provider, màn Evaluation hiển thị lý do và lượt chạy không được tạo.

### Story 2 — Đọc báo cáo và tìm nhóm cần điều chỉnh (P2)

Admin mở lại báo cáo, xem quality, cost, latency, success rate và phân bố routing, rồi lọc tới nhóm tác vụ/model và ca lỗi để kiểm tra số liệu hỗ trợ. Engineer chỉ xem được báo cáo đã chia sẻ cho app được phép và không thể chạy benchmark. Kiểm thử độc lập bằng báo cáo mẫu cho hai app, gồm một nguồn benchmark thiếu latency.

### Story 3 — Kiểm tra ứng viên trước khi áp dụng (P1)

Admin chạy regression trên phiên bản held-out dành riêng và bộ tiêu chí đã chốt. F05 xuất kết quả gắn đúng ứng viên và gửi cho F03 dùng khi Admin xác nhận. Dùng fixture cho `PASS`, `FAIL`, chạy thiếu tiêu chí và hai ứng viên chỉ khác một phiên bản cấu hình. F03 phải từ chối dùng báo cáo của ứng viên cũ để kích hoạt ứng viên đã sửa.

### Edge Cases

- Khi thiếu usage, giá, thước đo chất lượng hợp lệ hoặc latency, hiển thị `N/A` và ghi rõ phạm vi dữ liệu. Nếu thiếu dữ liệu cho bất kỳ tiêu chí bắt buộc nào, gate không thể trả `PASS`.
- Báo cáo ghi riêng số ca lỗi thực thi theo mã lỗi. Ca được xác nhận chưa gọi provider, dispatch còn thiếu kết quả và phản hồi đã chấm sai giữ trạng thái riêng. Usage do provider trả được giữ cho classifier dù nhãn bị từ chối.
- Lưu kết quả theo run và version dataset, tiêu chí cùng cấu hình đã dùng để xem được lịch sử khi dataset, rubric hoặc policy đổi. Tập held-out giữ riêng khỏi dữ liệu phát triển và điều chỉnh classifier/router.
- Công bố điểm vào F04 yêu cầu grant đang hiệu lực của đúng báo cáo và app. Thu hồi grant ẩn điểm đã công bố. Chia sẻ lại cấp grant mới và cần công bố lại theo grant đó.
- Admin có thể công bố tường minh từ báo cáo benchmark development đã hoàn tất qua API Evaluation. F04 chọn điểm có nguồn và còn hiệu lực của model thực tế cho đúng app. Overview hiển thị nhãn nguồn hoặc `N/A`. Policy công bố production thuộc D08 và đang chờ duyệt. [Hợp đồng F04/F05](../../docs/Contracts.md#35-f05--evaluation)
- Mask/cắt dữ liệu nhạy cảm trong dữ liệu đánh giá, ca lỗi và báo cáo theo quy tắc AIP-01; luồng gọi provider qua F01 áp dụng bảo vệ dữ liệu như luồng Gateway.

## Requirements

| Mã PRD | Yêu cầu chức năng |
| --- | --- |
| `F05-01` | Admin quản lý dataset có phiên bản với prompt, đáp án hoặc tiêu chí tham chiếu, nhãn task/difficulty khi có, phân định rõ tập held-out. |
| `F05-02`, `F05-03` | Chạy Fixed Model và Intelligent Routing trên cùng request và cấu hình đánh giá tương đương, ghi danh tính model baseline và snapshot cấu hình ứng viên. |
| `F05-04`, `F05-05`, `F05-06` | Chấm theo đáp án, rubric hoặc judge đã hiệu chuẩn. Tính chi phí theo usage và giá hiệu lực; đo latency khi có phép đo, phân biệt nguồn đo hoặc dữ liệu benchmark. |
| `F05-07`, `F05-08` | Lưu báo cáo và các ca có liên quan, gồm quality/cost/latency, success rate, phân bố routing và nhóm cần xem xét có số đo hoặc trace hỗ trợ. Chỉ Admin quản lý/chạy; Engineer chỉ xem nội dung đã chia sẻ theo phạm vi. |
| `F05-09` | Chạy regression trên held-out, đối chiếu ngưỡng chất lượng, chi phí, độ trễ và an toàn đã chốt. Cung cấp bằng chứng gồm định danh cấu hình/version, dataset, tiêu chí, kết quả, thời điểm. Áp dụng cho thay đổi policy, prompt/model hoặc quy tắc bảo vệ ảnh hưởng cấu hình production. F03 kiểm tra bằng chứng và nhận xác nhận Admin khi kích hoạt. |

**Dữ liệu chính** gồm Dataset Version, Evaluation Case, Evaluation Run, Case Result, Evaluation Report, Regression Criteria và Gate Evidence.

### FR-011 sau G1 — Đề xuất fallback từ lịch sử của một app

Platform Admin chọn một app và xem tối đa một đề xuất cho policy riêng đang active. Hệ thống đọc tối đa 1.000 trace gần nhất của app trong 7 ngày mặc định (có thể chọn 1–30 ngày), chỉ dùng lượt Auto của đúng phiên bản. Kết quả mang khoảng thời gian, số trace đã quét và cờ cắt mẫu.

Tín hiệu đầu tiên là model chính gặp timeout thật, request kết thúc `NO_ROUTE` và chưa gọi fallback. Phép thử dùng giới hạn đầu vào F01 vì trace không giữ prompt. Hệ thống chỉ đề xuất khi fallback đầu đã cấu hình vượt phần ngân sách còn lại trong phép thử, còn một model khác provider trong snapshot có bằng chứng đã trả lời thành công cho app và đủ ngân sách lẫn thời gian. Số mẫu theo tuyến và lượt thành công của ứng viên được báo riêng. Bằng chứng của ứng viên ở tuyến khác chỉ dùng chọn model để thử.

Đề xuất xác định policy ID, phiên bản, hash, một rule và danh sách fallback trước/sau, kèm trace và số tiền đặt trước. Admin dùng diff trong luồng F03 để tạo draft. Cần thử ca timeout và đạt hồi quy held-out cho draft trước khi Admin xác nhận kích hoạt. Tiến trình phân tích chỉ đọc metadata F04 và catalog, không gọi provider.

## Success Criteria

- Hai chiến lược chạy cùng tập case; báo cáo có giá trị hoặc `N/A` kèm nguồn phù hợp cho quality/cost/latency, có ca lỗi và đọc lại được sau khi cấu hình thay đổi.
- Bộ nghiệm thu có ca đạt đủ ngưỡng, một chỉ tiêu bắt buộc không đạt, dữ liệu bắt buộc thiếu và kết quả không cùng cấu hình. Ca duy nhất đủ điều kiện để xác nhận ở F03 là kết quả gate hợp lệ cho đúng ứng viên.
- Admin truy về test case hoặc trace cho ít nhất một nhóm có dấu hiệu chi phí cao, chất lượng thấp hoặc chậm. Ca phân quyền xác nhận Engineer chỉ xem đúng báo cáo được chia sẻ cho app được cấp.

## Assumptions

- Team chốt benchmark, rubric, hiệu chuẩn judge, ngưỡng và hiệu lực kết quả trước khi dùng cho gate production. Trang chạy benchmark theo [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md); báo cáo được chia sẻ chỉ phục vụ xem theo quyền. G1 dùng số liệu để Admin ra quyết định tối ưu.

## Pilot development cho hai ứng dụng

- F05-01 có bộ synthetic IT Helpdesk và CSKH, mỗi app 200 case. Giữ 160 development và 40 held-out theo nhóm tình huống. Mỗi app có dữ liệu JSON riêng và 80 case kiểm tra đọc bằng tool, gồm hồ sơ không tồn tại và ca cần hai lượt đọc.
- F05-02 đến F05-06 dùng bốn cấu hình trên cùng câu và câu trả lời mong đợi. Baseline rẻ dùng Gemini Flash-Lite, baseline tham chiếu dùng Gemini Flash. So router dùng rule và router dùng Small LLM với cùng danh mục model và fallback. Runner pilot kiểm tra cấu trúc JSON và quan sát tool call trong môi trường thử cô lập. F05 live nhận tập development text từ pilot và giữ số đo provider theo nguồn hiện có.
- Kết quả smoke nguồn offline phục vụ kiểm tra cơ chế. Việc đo chất lượng, chi phí và độ trễ thực tế dùng provider live. Evidence production tiếp tục theo F05-09. [Dữ liệu và lệnh chạy](../../eval/README.md#pilot-it-helpdesk-và-cskh)

### Benchmark hợp nhất

- Pilot và dataset bổ sung giữ nguồn, mã câu và split. Chấm JSON theo cấu trúc, đáp án text theo chuẩn hóa giá trị và rubric theo đánh giá gắn với hash phản hồi. Ca thiếu đánh giá giữ quality chưa đo.
- Chẩn đoán classifier và ca biên dùng các tập riêng để điểm trả lời giữ cùng mẫu số. Ca biên trùng theo prompt chỉ chạy một lần.
- Benchmark live hợp nhất đọc draft F03 đúng app, version và fingerprint, validate catalog và kiểm tra quyền gọi provider của app. So sánh hai lượt live trên cùng dataset, giá, policy và execution settings. Chỉ gán nhãn model rẻ nhất khi có đủ evidence trên từng ca. [Lệnh chạy](../../eval/README.md#eval-hợp-nhất-với-ba-file-bổ-sung)
- Nhánh Small LLM của benchmark live hợp nhất cho phép chọn Qwen qua Groq bằng CLI. F01 tiếp tục kiểm tra egress và che PII trước bước phân loại. Báo cáo ghi định danh classifier và tính chi phí theo usage cùng giá niêm yết. Model sinh câu trả lời vẫn lấy từ draft F03.
- F05 có thể thử các phiên bản prompt Qwen trên cùng tập classifier development. Báo cáo ghim hash prompt và tập dữ liệu, ghi nhãn dự đoán, chi phí classifier và số ca đi mỗi nhóm tuyến theo policy pilot. Benchmark live hợp nhất ghim phiên bản và hash prompt vào snapshot ứng viên.
