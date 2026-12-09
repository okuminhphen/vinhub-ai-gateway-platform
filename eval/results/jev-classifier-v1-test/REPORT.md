# Báo cáo thử nghiệm bộ phân loại Jev cho F01

**Ứng viên giữ lại để thử routing là V3.** Trên 24 prompt test, V3 nhận đúng cả 8 ca tham chiếu là khó. V2 bỏ sót một ca khó ở confidence 0,83, trong khi hai nhãn độ khó sai của V3 đều dưới ngưỡng 0,60. Lượt đo này đánh giá bộ phân loại Jev trên dữ liệu tổng hợp tiếng Việt.

![Biểu đồ so sánh tỷ lệ đúng độ khó, loại tác vụ và khả năng nhận ca hard của V1, V2 và V3](test-rubric-comparison.png)

## Thiết kế phép đo

- Bộ dữ liệu gồm 36 câu dev và 24 câu test, chia đều giữa IT Helpdesk và CSKH. Tập test có tám câu cho mỗi mức `easy`, `medium`, `hard`. Nhãn tham chiếu được soạn theo rubric F01 trước khi chạy.
- Mỗi request gửi một prompt cùng hai câu hỏi `Choice` về `task_type` và `difficulty`. Mã ca, nhãn và lý do gán nhãn được giữ ở dữ liệu chấm. Cả ba rubric dùng cùng `jev-1.14.0`, cùng prompt và cùng nhãn. Mỗi prompt được gửi tới cả ba rubric với thứ tự luân phiên.
- V3 và ngưỡng confidence độ khó 0,60 được chốt trên dev trước lượt test. Kết quả nhãn thô tính đủ mọi ca. Khi áp ngưỡng, một lượt có confidence độ khó dưới 0,60 được ghi là dưới ngưỡng. Việc dùng tuyến an toàn là hành vi dự kiến của policy ở bước tích hợp.
- Dự đoán của cả 72 lượt được lưu trước khi đọc file đáp án để chấm. Mỗi phiên bản có đủ 24 kết quả và không ghi nhận lỗi request.

[Nguồn prompt và nhãn test](../../datasets/jev_classifier_v1/) · [Cấu hình V3 chốt trên dev](../jev-classifier-v1-dev-rubric-v3/dev_selection.json) · [Manifest lượt chạy và SHA-256](run.json)

## Rubric đã thay đổi thế nào

| Bản | Thay đổi | Tác động quan sát trên dev |
| --- | --- | --- |
| [V1](../../datasets/jev_classifier_v1/questions.json) | Tách hai câu hỏi về loại tác vụ và độ khó bằng mô tả ngắn cho từng nhãn. | Hai ca dịch hoặc viết lại có nhiều ràng buộc bị gán `easy`. Một ca lọc ticket rồi xuất JSON bị gán `conversion`. |
| [V2](../../datasets/jev_classifier_v1/questions_v2.json) | Chọn loại tác vụ theo thao tác chính. Lọc bản ghi hoặc trường rồi xuất JSON thuộc `extraction`. Chuyển nguyên dữ liệu sang cách biểu diễn khác thuộc `conversion`. `rewriting` đề cập văn bản đã có. Rubric độ khó mô tả rõ khi dịch hoặc viết lại có nhiều ràng buộc thuộc `medium`. | Sửa cả ba lỗi kể trên. Hai ca cần phán đoán về nội dung công bố hoặc phạm vi thông báo lại chuyển từ `hard` xuống `medium`. |
| [V3](../../datasets/jev_classifier_v1/questions_v3.json) | Giữ phần phân loại tác vụ của V2. Ưu tiên `hard` nếu bất kỳ bước nào cần phán đoán. Tiêu chí nêu rõ trường hợp dữ kiện chưa đủ để khẳng định hoặc cam kết, nguồn mâu thuẫn và ngoại lệ có hệ quả. `medium` yêu cầu có quy tắc tương đối rõ để kiểm tra các ràng buộc. | Khôi phục hai nhãn `hard` mà V2 bỏ sót. Một ca áp dụng ngoại lệ đã cho bị nâng từ `medium` lên `hard` với confidence 0,44. |

Cả ba phiên bản được đo trên cùng 36 câu dev.

| Chỉ số | V1 | V2 | V3 |
| --- | ---: | ---: | ---: |
| Đúng độ khó | 34/36 | 34/36 | 35/36 |
| Đúng loại tác vụ | 34/36 | 35/36 | 35/36 |
| Đúng cả hai nhãn | 32/36 | 34/36 | 34/36 |
| Nhận đúng ca `hard` | 12/12 | 10/12 | 12/12 |

[Báo cáo dev V1](../jev-classifier-v1-dev/report.json) · [Báo cáo dev V2](../jev-classifier-v1-dev-rubric-v2/report.json) · [Báo cáo dev V3](../jev-classifier-v1-dev-rubric-v3/report.json)

## Bằng chứng theo từng ca

Số trong ngoặc là confidence Jev trả cho trường đang đối chiếu.

| Ca | Tác vụ và nhãn tham chiếu | V1 | V2 | V3 |
| --- | --- | --- | --- | --- |
| `jev-dev-007` | Lọc ticket đang mở rồi xuất JSON · `extraction` | `conversion` (0,70) | `extraction` (0,93) | `extraction` (0,93) |
| `jev-dev-021` | Dịch hướng dẫn, giữ thứ tự và tên nút · `medium` | `easy` (0,94) | `medium` (0,97) | `medium` (0,97) |
| `jev-dev-011` | Viết phản hồi công khai khi chưa xác minh được người nhận · `hard` | `hard` (0,44) | `medium` (0,70) | `hard` (0,97) |
| `jev-dev-017` | Soạn thông báo thu hồi đúng phạm vi khi chưa xác định đủ người dùng · `hard` | `hard` (0,40) | `medium` (0,79) | `hard` (0,25) |
| `jev-test-022` | Viết lại email đã hứa hoàn tiền trong ngày khi ngân hàng chưa có lịch trả · `hard` | `medium` (0,13) | `medium` (0,83) | `hard` (0,73) |

Ca test `jev-test-022` thể hiện rõ tác động cùng với ngưỡng 0,60. V1 đưa ca này vào nhóm dưới ngưỡng. V2 chấp nhận nhãn `medium` dù nhãn tham chiếu là `hard`. V3 chấp nhận nhãn `hard`. Ca dev `jev-dev-017` cho thấy đổi đúng nhãn vẫn có thể đi kèm confidence thấp.

[Dự đoán dev V1](../jev-classifier-v1-dev/predictions.jsonl) · [Dự đoán dev V2](../jev-classifier-v1-dev-rubric-v2/predictions.jsonl) · [Dự đoán dev V3](../jev-classifier-v1-dev-rubric-v3/predictions.jsonl) · [Dự đoán test V1](predictions_v1.jsonl) · [Dự đoán test V2](predictions_v2.jsonl) · [Dự đoán test V3](predictions_v3.jsonl)

## Kết quả test ở ngưỡng 0,60

| Chỉ số | V1 | V2 | V3 |
| --- | ---: | ---: | ---: |
| Đúng cả hai nhãn trên cùng prompt | 17/24 | 20/24 | 20/24 |
| Nhãn độ khó được chấp nhận | 17/24 | 22/24 | 20/24 |
| Nhãn độ khó đúng trong số được chấp nhận | 15/17 | 21/22 | 20/20 |
| Ca dưới ngưỡng | 7/24 | 2/24 | 4/24 |
| Ca tham chiếu `hard` được chấp nhận với nhãn nhẹ hơn | 0/8 | 1/8 | 0/8 |

So từng prompt test, V3 sửa sáu nhãn độ khó sai của V1 và làm lệch hai nhãn mà V1 từng đoán đúng. Hai ca V3 gán `medium` thành `easy` có confidence 0,48 và 0,20. Cả hai nằm trong bốn ca dưới ngưỡng. Hai ca dưới ngưỡng còn lại vốn khớp nhãn tham chiếu.

V1 khớp loại tác vụ 23/24, hơn V3 một ca. Một điểm lệch chung của cả ba bản là `jev-test-024`. Đề yêu cầu đọc và trả tên quầy có sẵn. Tham chiếu là `question_answering`, còn cả ba bản chọn `extraction`. Hai cách gán nhãn đều có cơ sở với rubric hiện tại. Điểm trong báo cáo dùng nhãn đã lập trước lượt chạy. [Kết quả đầy đủ, ma trận nhầm lẫn và nhãn từng ca](comparison.json)

## Phạm vi kết luận

So sánh đánh giá cả cấu hình câu hỏi của từng phiên bản. Các ca trước và sau cho thấy tác động phù hợp với hướng sửa rubric, còn đóng góp riêng của từng câu mô tả chưa được đo tách biệt. Các tỷ lệ dựa trên nhãn tham chiếu của một tập nhỏ gồm 24 prompt tổng hợp. Bước thử routing với V3 sẽ cần đo câu trả lời của model được chọn, tác động của tuyến an toàn, tổng chi phí và độ trễ của toàn request.
