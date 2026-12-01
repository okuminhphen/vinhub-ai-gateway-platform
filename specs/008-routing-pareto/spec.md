# Đặc tả — So sánh Pareto cho định tuyến

- **Nhánh dự kiến** `feature/f05-pareto`
- **Ngày lập** 29/11/2026
- **Trạng thái** Đã duyệt ngày 29/11/2026
- **Đầu vào** Báo cáo benchmark F05 và yêu cầu phân tích chi phí × độ trễ × chất lượng. G1 đã duyệt phần đọc báo cáo trên Evaluation. Phần tối ưu và điều phối tự động tiếp tục theo giới hạn PRD. [PRD G1](../../docs/g1/PRD.md#5-phạm-vi-và-ưu-tiên) · [Đặc tả F05](../006-f05-evaluation-optimization/spec.md)

## Kịch bản người dùng và kiểm thử

### Câu chuyện 1 — Admin so sánh cấu hình trên cùng benchmark (P1)

Admin chọn nhóm báo cáo F05 có điều kiện tương đương, rồi xem tập cấu hình không bị cấu hình khác lấn át đồng thời về chi phí, độ trễ và chất lượng. Admin truy được báo cáo và snapshot đứng sau mỗi điểm.

**Lý do ưu tiên** — Admin cần biết chi phí và độ trễ thay đổi ra sao khi chọn một mức chất lượng.

**Kiểm thử độc lập** — Dùng bốn cấu hình trên cùng bộ ca và rubric, gồm hai điểm đánh đổi, một điểm bị lấn át và một điểm trùng. Xác minh kết quả và đường dẫn nguồn trên từng điểm.

1. Khi A có chi phí thấp hơn B, độ trễ bằng B và chất lượng cao hơn B, B bị lấn át và có thể truy ra A.
2. Khi A rẻ hơn nhưng chậm hơn B và có cùng chất lượng, cả hai có thể nằm trên biên. Khi hai cấu hình có ba số đo bằng nhau, giữ cả hai định danh.

### Câu chuyện 2 — Admin kiểm tra tính so sánh được (P2)

Admin xem lý do một báo cáo thiếu số đo, có lỗi provider hoặc dùng điều kiện khác. Engineer chỉ thấy dữ liệu từ báo cáo đã chia sẻ trong phạm vi ứng dụng được cấp.

**Lý do ưu tiên** — Mẫu đo, cách chấm và phép đo độ trễ có thể làm thay đổi biên Pareto.

**Kiểm thử độc lập** — Dùng báo cáo khác hash dataset, một báo cáo thiếu phí và một báo cáo thuộc app ngoài quyền. Xác minh báo cáo có quyền nhưng thiếu điều kiện có lý do rõ, và báo cáo ngoài quyền không xuất hiện.

### Tình huống biên

- Với giá bằng 0, sử dụng giá trị 0 nếu dữ liệu giá và usage đầy đủ. Khi thiếu một trong ba số đo, hiển thị `N/A` và bỏ điểm khỏi phép tính biên.
- Hiển thị số ca, độ phủ, nguồn đo và lỗi provider với từng điểm. Khoảng tin cậy chồng lấn làm giảm độ chắc chắn của nhận định và cần hiển thị khi có.
- Trace F04 chỉ lưu metadata. Hiện chưa thể phát lại trace thật vì thiếu nội dung request, phản hồi và trạng thái tool. Phép tính dựa trên báo cáo benchmark F05 đã lưu. [Hợp đồng F04/F05](../../docs/Contracts.md#34-f04--monitoring--trace)

## Yêu cầu

### Yêu cầu chức năng

- **FR-001** — Nhóm báo cáo theo đúng app, tập case và split, phiên bản dataset, rubric/scorer và điều kiện chạy tương đương. Kiểm tra tương thích của nguồn latency, chế độ thực thi, giá và cách ghi chi phí trước khi đặt hai điểm lên cùng biên.
- **FR-002** — Tính lấn át bằng cách giảm chi phí, giảm độ trễ và tăng quality trên ba số đo đã thống nhất. Một điểm lấn át điểm khác khi tốt hơn ít nhất một chiều và bằng hoặc tốt hơn ở hai chiều còn lại.
- **FR-003** — Giữ nguồn của mỗi điểm gồm run, strategy, snapshot, thời điểm đo, giá, coverage, số ca và trạng thái lỗi. Chỉ dùng số đo được báo cáo hợp lệ.
- **FR-004** — Áp dụng quyền đọc F05 trước khi tính hoặc hiển thị điểm. Thu hồi quyền chia sẻ loại bỏ báo cáo khỏi phép tính của Engineer.
- **FR-005** — Phân tích có mục đích hỗ trợ quyết định. Việc áp dụng policy tiếp tục qua hồi quy F05 và xác nhận Admin của F03.

### Thực thể

- **Nhóm báo cáo so sánh** — Tập báo cáo F05 có cùng điều kiện so sánh và phạm vi app.
- **Điểm Pareto** — Một strategy/snapshot, ba số đo, phạm vi ca và nguồn bằng chứng.
- **Biên Pareto** — Tập điểm hợp lệ không bị điểm nào trong nhóm lấn át.

## Tiêu chí thành công

- **SC-001** — Bộ nghiệm thu xác định đúng 100% quan hệ lấn át, đánh đổi và trùng điểm trong các ca có kết quả biết trước.
- **SC-002** — Mọi điểm hiện đủ ba số đo và truy về đúng báo cáo. Mọi điểm thiếu số đo hoặc khác điều kiện có quyền xem đều nêu lý do bị loại khỏi biên.
- **SC-003** — Kiểm thử hai app chứng minh quyền đọc và thu hồi grant áp dụng cho cả điểm đầu vào lẫn kết quả biên.

## Giả định

- Benchmark F05 là nguồn dữ liệu. Việc thu thập dữ liệu để replay, thay đổi đường đi traffic và tự động đề xuất hoặc áp dụng policy nằm ngoài đặc tả này.

## Quyết định đã duyệt ngày 29/11/2026

- So sánh tổng chi phí USD, độ trễ P95 tính theo ms và quality 0–1 từ số đo đã lưu của từng chiến lược benchmark. Giữ chi phí 0 có số đo, các điểm trùng và dấu vết nguồn. Dùng cùng phạm vi app, hash dataset và split, rubric/scorer, chế độ, profile, settings, số lần lặp và phiên bản bảng giá dùng chung cho phép so sánh.
- Báo cáo có quyền xem nhưng thiếu số đo, độ phủ đầy đủ hoặc điều kiện tương đương được liệt kê kèm lý do. Báo cáo ngoài quyền không xuất hiện. Admin xem theo luồng quản lý báo cáo và Engineer xem theo chia sẻ theo app.
- Hiển thị trên màn Evaluation trong G1. Trace F04 chỉ lưu metadata, nên lượt này không phát lại trace thật hoặc chạy thêm provider.


## Hợp đồng đọc

Admin đọc **GET /api/v1/admin/evaluations/runs/{run_id}/pareto**. Engineer đọc **GET /api/v1/applications/{application_id}/evaluation-reports/{report_id}/pareto** nếu có quyền app và grant còn hiệu lực. Cả hai nhận tối đa tám mã báo cáo bổ sung qua tham số lặp **compare**. Báo cáo đang mở là mốc đối chiếu. Báo cáo bổ sung ngoài quyền hoặc không tồn tại không xuất hiện. Endpoint hồ sơ không làm mới benchmark.

Mỗi điểm gồm ID báo cáo và lượt chạy, strategy, model baseline hoặc phiên bản policy ứng viên, hash snapshot, giờ hoàn tất, số đo tổng hợp và trạng thái **frontier**, **dominated** hoặc **excluded**. Điểm bị trội có tham chiếu đến điểm lấn át. Điểm bị loại nêu mã lý do gồm **INCOMPATIBLE_BENCHMARK**, **MISSING_METRIC**, **INCOMPLETE_COVERAGE** hoặc **EXECUTION_ERROR**. Chỉ tính điểm đủ ba số đo và đủ độ phủ ca/lượt gọi. Chi phí là tổng phí provider, gồm classifier và fallback theo kỳ đo. Chi phí judge đã có trường riêng trong báo cáo nguồn. Màn Evaluation giữ bảng Pareto cố định theo toàn benchmark được quyền đọc, độc lập với bộ lọc trong bảng case.


## Duyệt giao diện ngày 30/11/2026

Người giao việc chọn **Duyệt, tiếp tục** khi xem lại PR #34. Preview chạy bản Next.js production build với API mẫu và phiên Engineer được chia sẻ báo cáo. Đã kiểm tra cả desktop 1.440 px và mobile 390 px.

- Pareto hiển thị một điểm trên biên, một điểm bị trội kèm báo cáo lấn át và một điểm bị loại vì thiếu số đo hoặc độ phủ. Trên mobile, cuộn bảng ngang để đọc cột kết luận.
- Overview hiển thị Hit 12, Miss 8, Bypass 4 và tỷ lệ hit 60%. Khi phản hồi API mẫu thiếu trường cache, cả ba ô hiển thị N/A. Số liệu preview dùng fixture.
