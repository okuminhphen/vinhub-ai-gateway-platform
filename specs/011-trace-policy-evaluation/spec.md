# Đặc tả — Đánh giá và khoanh vùng lỗi từ trace Gateway

**Nhánh** `codex/011-trace-policy-evaluation`
**Ngày** 05/12/2026
**Trạng thái** Bản nháp chờ review
**Phạm vi** F04 và F05 nâng cao sau G1. [AIP-01 FR-010 và SC-006](../001-aip-01-gateway/spec.md)

## Kịch bản người dùng và kiểm thử

### US1 · Tự phát hiện và khoanh vùng lỗi theo app (P1)

Kỹ sư AI hoặc Admin nền tảng chọn app và khoảng thời gian. Báo cáo tự so với khoảng liền trước cùng độ dài. Người dùng thấy loại lỗi tăng, bước xử lý, provider hoặc model liên quan, số request ảnh hưởng và trace để đối chiếu.

**Kiểm thử độc lập** — Nạp fixture hai cửa sổ. Trong cửa sổ hiện tại có 8/20 lượt gọi Flash-Lite bị 429, cả tám request được Groq cứu qua fallback. Cửa sổ trước có 0/20 lỗi cùng nhóm. Báo cáo nhận diện mức tăng 40 điểm phần trăm, ghi tám request bị ảnh hưởng, tám được cứu và liên kết trace đúng app.

1. Khi lỗi provider tăng nhưng fallback vẫn trả kết quả, báo cáo giữ cả lỗi ở lượt gọi và kết quả thành công ở cấp request.
2. Khi có tín hiệu ở classifier, provider, bước fallback hoặc guardrail, báo cáo chỉ gắn bước có bằng chứng. Trace thiếu tín hiệu được ghi là chưa rõ vị trí.
3. Khi số mẫu thấp, trace đã hết thời gian lưu hoặc dữ liệu bị giới hạn, báo cáo nêu tình trạng độ phủ. Người dùng vẫn xem được số đếm quan sát hợp lệ.
4. Khi có cờ an toàn hoặc ca mô phỏng, người dùng phân biệt được chúng với sự cố provider. Người ngoài quyền app không thấy số đếm hay trace.

### US2 · Mô phỏng thay đổi policy từ metadata (P2)

Admin so policy gốc và một ứng viên trên cùng nhóm trace đã được phép đọc. Báo cáo nêu điều gì có thể tính từ lượt gọi đã quan sát, phần nào thiếu bằng chứng và ảnh hưởng dự kiến đến chi phí, độ trễ.

**Kiểm thử độc lập** — Dùng một tập có lượt chính thất bại, lượt fallback thành công và một model ứng viên chưa từng chạy. Mô phỏng bỏ fallback bằng dữ liệu đã ghi. Với ứng viên chọn model chưa có bằng chứng phù hợp, ca đó ghi thiếu dữ liệu.

1. Hai phương án dùng cùng nhóm request và báo riêng số ca đủ dữ liệu cho chi phí và p95. Khi không đủ dữ liệu trên toàn nhóm, số so sánh chỉ dùng giao các ca đủ điều kiện và ghi rõ mẫu số.
2. Chi phí tính cả classifier và các lượt sinh đủ điều kiện. Độ trễ ứng viên có nhãn ước tính và phương pháp tính. Giữ trạng thái `chưa đo` cho chất lượng khi chỉ có metadata.
3. Mỗi ca bị loại có lý do có thể đọc được, gồm tuyến chưa quan sát, thiếu usage hoặc thời gian, hoặc chính sách khác ở bước không thể mô phỏng.
4. Người dùng xem báo cáo mà không phát sinh gọi model, chỉnh policy hay chuyển traffic.

### US3 · So cả ba chỉ số trên cùng tập ca có nguồn gốc production (P3)

Admin dùng tập ca được cấp quyền, đã xử lý dữ liệu nhạy cảm và có liên kết truy vết được. Admin so ít nhất hai snapshot policy trên cùng tập đó và đọc đánh đổi giữa chi phí, chất lượng và p95.

**Kiểm thử độc lập** — Gắn hai báo cáo với cùng bộ ca đã duyệt và có trace nguồn. Khi đủ số đo, cả hai phương án có ba chỉ số và có kết quả Pareto. Khi đổi rubric hoặc dùng tập ca khác, phương án hiện là không tương thích.

1. Báo cáo ghi nguồn tập ca, snapshot, cách chấm, số ca dự kiến và số ca có số đo. Các ca suy thoái hoặc có tín hiệu an toàn có bằng chứng dẫn tới trace được quyền đọc.
2. Người dùng thu hồi quyền sử dụng tập ca hoặc mất quyền đọc app thì liên kết và kết quả được áp dụng lại quyền hiện hành.
3. Trước mọi lượt đánh giá gọi provider, áp dụng duyệt chi phí, quyền egress và quy tắc che PII hiện có. Việc đổi policy production đi qua cổng F05 và xác nhận Admin.

### Trường hợp biên

- Request có nhiều lượt lỗi, cache hit, client hủy, model chỉ định, lượt mô phỏng hoặc fallback thành công. Báo đúng mẫu số lượt gọi và request, không đếm trùng request trong cùng nhóm.
- Cùng tỷ lệ lỗi nhưng khác lưu lượng. Baseline có tỷ lệ 0, mẫu thấp, cửa sổ lệch quyền hoặc trace mất do retention.
- Model cùng tên nhưng khác provider, phiên bản model hoặc giá. Các bằng chứng không tương thích được đánh dấu.
- Thiếu điểm chấm hoặc không đủ ca có cost và latency. Không tạo điểm Pareto cho kết quả thiếu hoặc trộn số ước tính với kết quả đo.

## Yêu cầu

### Yêu cầu chức năng

- **FR-001** — Chẩn đoán theo app, hai cửa sổ không chồng lặp cùng độ dài, số mẫu, tỷ lệ lỗi, chênh lệch, mức độ phủ và nhóm lỗi có thể đối chiếu.
- **FR-002** — Khoanh vùng theo bước, provider, model và mã lỗi khi có bằng chứng. Hiển thị request ảnh hưởng, request được fallback cứu và tối đa 5 trace mẫu cho mỗi nhóm.
- **FR-003** — Tách sự cố provider, cờ an toàn và mô phỏng. Tách nhãn tăng lỗi, dưới ngưỡng, thiếu mẫu, thiếu dữ liệu và chưa có vị trí xác nhận.
- **FR-004** — Áp dụng quyền hiện hành của app cho dữ liệu, nhóm, báo cáo và từng trace. Chỉ hiển thị metadata được phép. Loại bỏ prompt/response thô và thông tin đăng nhập khỏi báo cáo.
- **FR-005** — So policy gốc và ứng viên trên cùng tập trace. Hiển thị nguồn, bối cảnh, phương pháp, chi phí, p95, độ phủ và lý do loại. Tách giá lịch sử khỏi giá giả định.
- **FR-006** — Metadata chỉ tạo số ước tính có bằng chứng. Kết quả đo chất lượng đến từ tập ca có chấm điểm và quyền sử dụng tương ứng. Không gọi provider trong mô phỏng metadata.
- **FR-007** — So hai snapshot khác nhau trên cùng tập ca production đã duyệt, với cùng cách chấm, điều kiện so sánh và ba chỉ số. Chỉ đưa điểm đủ điều kiện vào Pareto.
- **FR-008** — Ghim bằng chứng gồm tập ca, rubric và cấu hình so sánh. Liên kết ca suy thoái hoặc có tín hiệu an toàn với trace được quyền đọc. Khi thiếu bằng chứng, hiện lý do và dữ liệu cần bổ sung.
- **FR-009** — Các thao tác đánh giá dùng quyền F05, xử lý PII và phạm vi egress hiện có. Báo cáo và ước tính không kích hoạt hay thay đổi policy. Hồi quy và xác nhận Admin tiếp tục là điều kiện kích hoạt production.

### Thực thể chính

- **Nhóm tín hiệu lỗi** — Bước, model/provider, mã lỗi, hai mẫu số, độ phủ, số request và trace đại diện.
- **Tập trace so sánh** — App, cửa sổ, tập request được phép, số lượng và lý do loại.
- **Kết quả mô phỏng** — Hai snapshot, giả định, các số đo quan sát và ước tính với mẫu số riêng.
- **Bộ ca production đã duyệt** — Tập ca dùng lại, quyền còn hiệu lực, tham chiếu trace, rubric và liên kết báo cáo F05.

## Tiêu chí thành công

- **SC-001** — Fixture Gemini 429 chỉ ra đúng nhóm lỗi, 8/20 so với 0/20, tám request bị ảnh hưởng và tám request được cứu. Ca dành cho guardrail hoặc mô phỏng không nhập vào tổng lỗi provider.
- **SC-002** — Một báo cáo đủ dữ liệu cho phép người dùng đi từ nhóm lỗi tới trace trong tối đa hai thao tác. Các ca dưới ngưỡng hoặc thiếu mẫu có nhãn đúng.
- **SC-003** — Tất cả ca mẫu dự kiến đều có kết quả hoặc lý do loại. Số thay đổi chi phí và p95 khớp fixture tính tay. Chất lượng chưa đo vẫn trống. Không gọi provider ở US1 và US2.
- **SC-004** — Khi có tập ca production đã duyệt, báo cáo so ít nhất hai policy trên đúng cùng bộ ca bằng chi phí, điểm chất lượng và p95. Có liên kết bằng chứng cho ca suy thoái hoặc có tín hiệu an toàn.
- **SC-005** — Ca kiểm thử khác app, grant bị thu hồi, cờ mô phỏng và trace hết hạn không trả nội dung hoặc số liệu ngoài phạm vi được phép.

## Giả định và ranh giới

- Pilot một app. Đề xuất dùng PhungAPP sau khi xác nhận quyền trên dữ liệu. Admin và kỹ sư chỉ xem scope theo quyền hiện tại. Ngưỡng phát hiện là mặc định đề xuất trong kế hoạch, chờ review.
- US1 tự phân tích khi mở hoặc tải lại báo cáo. Gửi thông báo định kỳ chưa thuộc phạm vi này.
- US3 cần chủ dữ liệu phê duyệt tập ca, đối tượng sử dụng và thời hạn lưu. Chưa giả định production đã có tập như vậy. Luồng có thể nghiệm thu bằng fixture tổng hợp cho đến khi dữ liệu thật được duyệt.
- Báo cáo cung cấp tín hiệu quan sát được và bằng chứng để điều tra. Nguyên nhân gốc cần xác nhận thêm khi mã lỗi hoặc trace thiếu ngữ cảnh.
