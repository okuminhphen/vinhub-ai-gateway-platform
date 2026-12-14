# Bộ kiểm tra độc lập tiếng Việt 01

Chốt trước khi chạy. Dùng 120 yêu cầu gốc, hai câu cho mỗi tổ hợp 12 lĩnh vực và 5 mức. Mỗi câu gốc có một biến thể bỏ dấu kết câu cuối hoặc thêm dấu hỏi nếu chưa có. Câu đầu mỗi tổ hợp có thêm một bản diễn đạt lại bằng tay. Chỉ câu gốc tính vào chi phí và độ khó. Không dùng bộ này để huấn luyện hay điều chỉnh ba phiên bản trong lần so sánh này.

1. Dễ gồm tra cứu khái niệm, biến đổi trực tiếp hoặc một phép tính.
2. Trung bình cần nối ít bước hoặc giải thích một cơ chế.
3. Khó cần chọn phương pháp và phối hợp nhiều điều kiện.
4. Rất khó cần xử lý ràng buộc tương tác, phản ví dụ, tối ưu có chứng minh hoặc phân tích độ nhạy.
5. Siêu khó cần lập mô hình tổng quát, chứng minh giới hạn, xử lý nhiều trường hợp hoặc kiểm chứng bằng nhiều phương pháp.

Nhãn phản ánh độ khó dự kiến của người soạn, chưa có hội đồng chuyên gia hoặc kết quả trả lời. So sánh trên 12 model, chế độ cân bằng, giới hạn 24 giây cho mỗi lần gọi provider. Không gửi mức khó, lĩnh vực hay ID vào IRT.

Đo tương quan hạng Spearman giữa b và mức dự kiến, tỷ lệ chọn nửa đắt hơn của registry (hạng 7–12), chi phí router dự đoán, số lần đổi model giữa cặp và số model khác nhau giữa phiên bản. Riêng V5 đo thêm ma trận mức khó, tỷ lệ đúng mức và sai tối đa một mức. Hạng giá không đo chất lượng. Không suy ra độ chính xác câu trả lời từ điểm P. Chỉ chạy dịch vụ chọn model cục bộ, không phát sinh gọi provider.
