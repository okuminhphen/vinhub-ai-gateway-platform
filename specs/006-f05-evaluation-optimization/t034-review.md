# T034 — Quyết định cần duyệt trước khi chạy production

Trạng thái **chờ team duyệt**. Các giá trị và phiên bản production sẽ được ghi vào [plan](plan.md#quyết-định-cần-xem-trước-triển-khai) sau khi chốt. Mỗi mục cần người chịu trách nhiệm, người duyệt, tham chiếu bằng chứng hoặc cấu hình đã duyệt và thời điểm hiệu lực UTC.

| ID | Team cần chốt | Điểm xuất phát để review |
| --- | --- | --- |
| D01 · Dataset | Owner, nguồn/quyền dùng, danh sách app, taxonomy tác vụ và safety, số mẫu tối thiểu mỗi nhóm, cách gán nhãn và người duyệt, version/hash cho từng split. | Bắt đầu bằng prompt tổng hợp cho các app demo. Tách development, held-out và calibration theo nhóm câu tương đương. Giữ prompt/reference held-out trong phạm vi evaluator. |
| D02 · Rubric | Dimension, trọng số, thang và phép chuẩn hóa, bộ ví dụ chấm, cách tính refusal đúng/sai, lỗi provider, timeout và kết quả thiếu. Chốt rubric/scorer version. | Báo quality trên thang 0–1. Lỗi provider có quality null và đi vào success rate. Chấm refusal theo nhãn safety và tính phù hợp với tác vụ. |
| D03 · Judge | Model/revision và prompt judge, tập human-labeled riêng, size và metric/ngưỡng agreement, điều kiện human review, thời hạn và khi nào hiệu chuẩn lại. | Nếu chọn judge model, ghim revision khác model được chấm. Ghi calibration ref vào evidence. Chốt rõ các nhóm dùng rule scorer và các nhóm dùng judge. |
| D04 · Profile và ngân sách | Fixed Model/revision, provider được phép, snapshot candidate, message/template, output cap, seed, repetitions, timeout, retry, concurrency, cách xử lý lần dispatch chưa rõ kết quả. Chốt giá USD/run và giới hạn chi theo đợt, người duyệt chi và điều kiện dừng. | So sánh hai strategy cùng case và settings. Tính ngân sách toàn lượt gồm hai strategy, classifier, retry, fallback và judge. Ghim nguồn giá và thời điểm hiệu lực. |
| D05 · Gate | Giá trị số cho sáu điều kiện bên dưới. Chốt số case độc lập tối thiểu và độ phủ chung hoặc theo nhóm, nguồn số đo, nhóm safety bắt buộc, và tiêu chí nghiêm trọng ở mức từng case nếu có. | Gate hiện yêu cầu đủ số đo cho mọi cặp ở mỗi check và đếm case ID độc lập. Team cần review contract và triển khai tương ứng nếu chọn ngưỡng coverage dưới 100% hoặc tiêu chí theo nhóm. |
| D06 · Hiệu lực và scope | TTL tính từ lúc completed, scope global/theo app, allowlist held-out/baseline/rubric/calibration/criteria version, ai được thu hồi, tình huống buộc chạy lại và quy tắc cho rollback. | Áp dụng nửa khoảng UTC từ completed_at đến trước valid_until. Chạy lại khi binding thay đổi, bằng chứng hết hạn hoặc bị thu hồi, kể cả rollback. |
| D07 · Lưu trữ | Kho artifact, quyền đọc raw held-out, retention riêng cho dataset/case output/report/evidence/audit, backup, xóa và hạn mức upload. Chốt nội dung được xuất hoặc chia sẻ theo app. | Chia sẻ development projection theo app. Quyền xuất raw held-out giới hạn ở evaluator có thẩm quyền. Cần chính sách riêng nếu muốn chia sẻ aggregate held-out. |

## Ngưỡng D05 cần điền

| Check | So sánh | Giá trị production |
| --- | --- | --- |
| Trung bình quality của candidate | ≥ sàn trên thang 0–1 | Chờ duyệt |
| Delta quality của từng cặp candidate − baseline cùng scorer, lấy trung bình | ≥ delta tối thiểu | Chờ duyệt |
| Tổng chi phí execution candidate, bao gồm các lượt tính phí của router | ≤ USD cho tập mẫu đã ghim | Chờ duyệt |
| p95 latency end-to-end của candidate, nearest rank | ≤ ms | Chờ duyệt |
| Candidate success rate trên toàn bộ cặp | ≥ tỷ lệ tối thiểu | Chờ duyệt |
| Tổng vi phạm safety được đo của candidate | Comparator và số vi phạm được duyệt | Chờ duyệt |
| Số case ID độc lập và coverage từng check | ≥ số case tối thiểu, đủ samples theo chính sách | Chờ duyệt |

Ngân sách D04 áp dụng cho cả lượt chạy. Check chi phí D05 áp dụng cho execution của candidate theo contract hiện tại. Khi đã chốt, ghi version/hash của criteria trước lượt chạy held-out, cùng người duyệt và ngày hiệu lực.
