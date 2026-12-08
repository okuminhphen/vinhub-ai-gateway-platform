# Thay thế câu bị loại — Phần A (`Kiến thức` & `Biến đổi`)

Tổng số câu cần thay: **32** (`Biến đổi/summarization`: 1, `Kiến thức/general`: 2, `Kiến thức/law`: 16, `Kiến thức/social`: 13).  
Tổng số câu thay được: **32/32** (thiếu: **0**). Không dùng lại các nguồn bị loại vì khuôn (`legalbench`, `vispider`, `mmlu_pro`).

| id cũ | id mới | nguồn | language | một câu mô tả request |
|---|---|---|---|---|
| nat_0118 | nat_0481 | dolly | en | Yêu cầu tóm tắt hoạt động và tính năng của LinkedIn dựa trên hai đoạn văn bản giới thiệu đi kèm. |
| nat_0161 | nat_0482 | sciq | en | Hỏi thuật ngữ công nghệ sinh học chỉ bản sao di truyền chính xác của một sinh vật. |
| nat_0163 | nat_0483 | sciq | en | Hỏi khả năng sinh học nào đã bị khoảng 1% loài thực vật đánh mất khiến chúng trở thành sinh vật tiêu thụ thay vì sinh vật sản xuất. |
| nat_0195 | nat_0484 | alqac | vi | Hỏi cơ quan chịu trách nhiệm báo cáo kết quả theo dõi, đánh giá quản lý và sử dụng đất đai theo Luật Đất đai. |
| nat_0197 | nat_0485 | alqac | vi | Hỏi thời hạn đại diện theo Bộ luật Dân sự 2015 khi hợp đồng không xác định rõ thời hạn và các bên không có thỏa thuận khác. |
| nat_0199 | nat_0486 | alqac | vi | Hỏi nguyên tắc giải thích hợp đồng giữa doanh nghiệp và người tiêu dùng khi hai bên hiểu nội dung theo hai cách khác nhau. |
| nat_0200 | nat_0487 | alqac | vi | Hỏi điều kiện để âm thanh được coi là dữ liệu điện tử theo Luật Giao dịch điện tử năm 2023. |
| nat_0233 | nat_0488 | villm_eval | vi | Hỏi tên Chủ tịch nước thứ hai và cuối cùng của Việt Nam Dân chủ Cộng hòa, đồng thời là Chủ tịch nước đầu tiên của CHXHCN Việt Nam. |
| nat_0236 | nat_0489 | villm_eval | vi | Hỏi tên tác giả của bộ sử Đại Việt Sử Ký Toàn Thư. |
| nat_0238 | nat_0490 | villm_eval | vi | Hỏi món ăn được bà cụ Tứ gọi là "chè khoán" trong tác phẩm "Vợ nhặt" của Kim Lân. |
| nat_0181 | nat_0491 | dolly | en | Hỏi sự khác biệt giữa hệ thống thông luật (common law) và dân luật (civil law). |
| nat_0182 | nat_0492 | dolly | en | Hỏi cách kê khai thuế bang California cho vợ/chồng ở nước ngoài thuộc khu vực tài sản chung (như Trung Quốc) để tối ưu thuế thu nhập tài sản chung. |
| nat_0183 | nat_0493 | dolly | en | Hỏi nội dung Tu chính án thứ nhất của Hiến pháp Hoa Kỳ. |
| nat_0184 | nat_0494 | dolly | en | Hỏi khái niệm trách nhiệm pháp lý kế thừa (successor liability) kèm ví dụ thực tế. |
| nat_0185 | nat_0495 | dolly | en | Hỏi cách phản hồi phù hợp đối với các đề xuất chỉnh sửa điều khoản trong hợp đồng. |
| nat_0186 | nat_0496 | dolly | en | Hỏi tên gọi chung của mười tu chính án đầu tiên trong Hiến pháp Hoa Kỳ. |
| nat_0187 | nat_0497 | dolly | en | Hỏi sự khác biệt pháp lý giữa nguyên tắc chậm trễ thực hiện quyền (laches) và từ bỏ quyền (waiver). |
| nat_0188 | nat_0498 | dolly | en | Hỏi liệu một bên có được quyền đơn phương thay đổi các điều khoản của hợp đồng hay không. |
| nat_0189 | nat_0499 | simpleqa | en | Hỏi ngày tháng năm Tòa án Tối cao Hàn Quốc hợp pháp hóa quyền từ chối nghĩa vụ quân sự vì lý do lương tâm. |
| nat_0190 | nat_0500 | simpleqa | en | Hỏi năm Hiệp hội Nghệ thuật Hoàng gia (RSA) công bố Hiến chương Adelphi về xây dựng luật sở hữu trí tuệ cân bằng. |
| nat_0191 | nat_0501 | hle | en | Hỏi đạo luật đầu tiên của Nhà nước Israel hiện đại đưa khái niệm "thiện chí" (good faith) vào văn bản luật. |
| nat_0192 | nat_0502 | hle | en | Hỏi các điều khoản cụ thể của Đạo luật Quyền Lao động Vương quốc Anh quy định thủ tục ban hành văn bản dưới luật sửa đổi mục 43FA(3)(c). |
| nat_0221 | nat_0503 | dolly | en | Hỏi tên triều đại hoàng gia hiện đang trị vì tại Thái Lan. |
| nat_0222 | nat_0504 | dolly | en | Hỏi nội dung triết lý chính trị của chủ nghĩa biệt lập (isolationism). |
| nat_0223 | nat_0505 | dolly | en | Hỏi tựa đề sáu tập trong bộ sách "The Second World War" của Winston Churchill. |
| nat_0224 | nat_0506 | dolly | en | Hỏi tên đế chế mà Augustus là người đứng đầu. |
| nat_0225 | nat_0507 | dolly | en | Hỏi tên gia tộc nổi tiếng về quyền lực tại Ý thời kỳ Phục Hưng. |
| nat_0226 | nat_0508 | simpleqa | en | Hỏi bức tượng yêu thích của Hoàng hậu Elisabeth nước Áo tại biệt thự Achilleion ở Corfu khắc họa nhân vật nào theo Karl Küchler. |
| nat_0227 | nat_0509 | simpleqa | en | Hỏi tàu ngụy trang Q-Ship "Salvia" trong Thế chiến I được cải tạo phần đuôi giả để giống loại tàu nào. |
| nat_0228 | nat_0510 | simpleqa | en | Hỏi tên quận ở Kashmir vốn có tên cũ là Panwangam. |
| nat_0229 | nat_0511 | simpleqa | en | Hỏi ngày tháng năm sinh của họa sĩ người Algeria Mohammed Racim. |
| nat_0230 | nat_0512 | hle | en | Hỏi cuốn sách phép lịch sự nào được lưu giữ chung bản thảo với tác phẩm văn học trung đại Sir Launfal. |
