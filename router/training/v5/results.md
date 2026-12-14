# So sánh IRT V3, V4 và V5 trên máy thử

Ngày 14/12/2026. Dùng chế độ cân bằng, 12 model và giới hạn 24 giây mỗi lần gọi.
V5 dùng lại predictor của V4. Phần bổ sung học từ 3.560 câu và 31.763 lượt chấm
trong phân vùng train cũ. Các nhãn lĩnh vực và tác vụ của câu test chỉ dùng để đo.

| Phép đo | V3 | V4 | V5 |
|---|---:|---:|---:|
| Đạt theo kết quả lưu trữ | 294/304 | 294/304 | 294/304 |
| Tổng chi phí router dự đoán cho 304 câu, USD | 0,18553 | 0,17728 | 0,17728 |
| Lượt chọn Sol trên 120 phép tính qua Gateway | 55 | 0 | 0 |
| Đổi model khi thêm dấu hỏi vào 20 định nghĩa | 19 | 14 | 0 |
| Đổi model khi diễn đạt lại 20 định nghĩa | 19 | 19 | 5 |
| Chi phí dự đoán trên 40 prompt đa lĩnh vực, USD | 0,03754 | 0,02399 | 0,01983 |

## Chất lượng có nhãn

V4 và V5 chọn cùng model trên cả 304 câu. So với V3, V5 đổi 51 quyết định, có 2 câu
chuyển từ sai sang đúng và 2 câu từ đúng sang sai. V5 còn sai 10 câu, trong đó
7 câu có xác suất đúng dự đoán từ 95% trở lên. Ba lỗi gọi công cụ, ba lỗi soạn thảo,
hai lỗi đọc tài liệu, một lỗi trích xuất và một lỗi kiến thức.

| Lĩnh vực | V3 đạt | V4 đạt | V5 đạt | V5 nhận diện đúng lĩnh vực |
|---|---:|---:|---:|---:|
| Chung | 164/168 | 163/168 | 163/168 | 152/168 |
| Kỹ thuật | 42/45 | 42/45 | 42/45 | 40/45 |
| Tài chính ngân hàng | 34/34 | 34/34 | 34/34 | 30/34 |
| Nội bộ | 25/27 | 25/27 | 25/27 | 13/27 |
| Pháp lý | 21/21 | 21/21 | 21/21 | 17/21 |
| Y tế | 5/6 | 6/6 | 6/6 | 5/6 |
| Bất động sản | 2/2 | 2/2 | 2/2 | 0/2 |
| Ô tô | 1/1 | 1/1 | 1/1 | 1/1 |

V5 nhận diện đúng lĩnh vực 258/304 và tác vụ 259/304. Năm câu có tối đa 6 trong
12 model đạt được V5 xếp một câu trung bình, ba câu khó và một câu rất khó.
Chưa thể xác nhận khả năng nhận diện câu siêu khó. Không có câu nào mà dưới 4 model đạt.

## Phạm vi kết luận

Các câu định nghĩa được chuẩn hóa riêng trước khi tạo embedding. Khi chuyển từ
“X là gì?” sang “Giải thích ngắn gọn khái niệm X.”, V5 còn đổi model ở BMI,
lãi kép, huyết áp, sổ đỏ và quang hợp. Phép thử tập trung vào hai mẫu câu này.
Không suy rộng tỷ lệ trên cho mọi cách diễn đạt.

40 câu đa lĩnh vực và 120 phép tính chưa có nhãn chấm câu trả lời. Chi phí do
router ước tính theo số token và nhóm tác vụ. Provider trong Gateway được giả lập.
Không dùng số liệu này để khẳng định tiết kiệm trên hóa đơn thật.

Đã điều chỉnh trần chi phí nâng model sau khi xem kết quả lượt đầu trên 304 câu.
Đây là tập hồi quy đã được xem nhiều lần. Cần tập đánh giá độc lập có thêm câu
chuyên môn khó, ca nội bộ và nhãn rủi ro trước khi quyết định thay phiên bản mặc định.
