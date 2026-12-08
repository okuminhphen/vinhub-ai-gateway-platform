# Danh sách thay thế phần C (`Sáng tạo` & `Đọc`)

- **Tổng số câu cần thay**: 48 (25 `Sáng tạo`, 23 `Đọc`)
- **Tổng số câu đã thay**: 48 (thiếu: 0)
- **ID mới**: `nat_0581` – `nat_0628`
- **Ghi chú ngôn ngữ**: 45/48 câu giữ đúng ngôn ngữ gốc; 3 câu `Đọc/classification` (`nat_0013` mixed, `nat_0015` vi, `nat_0016` vi) chuyển sang tiếng Anh (`dolly`) do `data/raw/` không còn câu phân loại tiếng Việt/trộn Việt–Anh có lời yêu cầu rõ ràng ngoài nguồn khuôn (`viwikifc`, `legalbench`, `villm_eval_exams`, `benchmax`) và 1 câu tiếng Việt tìm được (`nat_0626`, `wildchat_vi`).

| id cũ | id mới | nguồn | language | một câu mô tả request |
|---|---|---|---|---|
| `nat_0001` | `nat_0613` | `infobench` | `en` | Phân loại sắc thái cảm xúc (Positive/Negative/Neutral) của dòng tweet đánh giá tài liệu đi kèm. |
| `nat_0002` | `nat_0614` | `infobench` | `en` | Phân loại tiêu đề email đi kèm có phải thư rác (spam) hay không. |
| `nat_0003` | `nat_0615` | `dolly` | `en` | Phân loại cảm xúc (Positive/Neutral/Mixed/Negative) cho 6 bình luận người dùng về ứng dụng. |
| `nat_0004` | `nat_0616` | `dolly` | `en` | Phân loại sắc thái cảm xúc (neutral/positive/negative/angry) cho danh sách 10 câu tiếng Anh. |
| `nat_0005` | `nat_0617` | `dolly` | `en` | Phân loại 3 phát biểu đi kèm là đúng (true) hay sai (false). |
| `nat_0006` | `nat_0618` | `dolly` | `en` | Phân loại 17 ứng dụng App Store vào 5 nhóm (Business, Developer Tools, Education, Games, Music). |
| `nat_0007` | `nat_0619` | `dolly` | `en` | Phân loại 12 mục hồ sơ/vật dụng đi kèm là 'hữu ích' hay 'không hữu ích' khi nộp đơn đại học. |
| `nat_0008` | `nat_0620` | `dolly` | `en` | Phân loại 8 mẫu xe ô tô đi kèm thuộc phân khúc compact hay midsized. |
| `nat_0009` | `nat_0621` | `dolly` | `en` | Phân loại 10 mẫu phương tiện bay đi kèm là máy bay cánh bằng hay trực thăng. |
| `nat_0010` | `nat_0622` | `dolly` | `en` | Phân loại 12 dòng máy bay thương mại đi kèm theo hãng sản xuất. |
| `nat_0011` | `nat_0623` | `dolly` | `en` | Phân loại 14 sự vật đi kèm theo khả năng xuất hiện trong rừng rậm (Yes / Maybe / No Way). |
| `nat_0012` | `nat_0624` | `dolly` | `en` | Phân loại 9 khái niệm xã hội đi kèm vào nhóm tích cực hay tiêu cực. |
| `nat_0013` | `nat_0625` | `dolly` | `en` | Phân loại 8 môn thể thao đi kèm vào các nhóm team, individual, water, extreme. |
| `nat_0014` | `nat_0626` | `wildchat_vi` | `vi` | Phân loại và gọi tên danh sách 12 hợp chất oxide hóa học đi kèm. |
| `nat_0015` | `nat_0627` | `dolly` | `en` | Phân loại 10 bộ lắp ráp Lego đi kèm vào 5 chủ đề tương ứng. |
| `nat_0016` | `nat_0628` | `dolly` | `en` | Phân loại 10 nhân vật truyện tranh đi kèm thuộc vũ trụ Marvel hay DC Comics. |
| `nat_0018` | `nat_0607` | `viquad2` | `vi` | Trích xuất tên người tuân lệnh Hoàng đế Napoléon III chiếm hữu Nouvelle-Calédonie từ đoạn tư liệu lịch sử. |
| `nat_0020` | `nat_0610` | `viquad2` | `mixed` | Trích xuất tên người soạn kịch cho tác phẩm 'Bóng ma trong nhà hát' từ đoạn văn văn hóa – nghệ thuật. |
| `nat_0023` | `nat_0611` | `dolly` | `en` | Trích xuất toàn bộ các mốc ngày tháng trong đoạn tiểu sử Daniel Leavitt theo dạng gạch đầu dòng. |
| `nat_0025` | `nat_0612` | `dolly` | `en` | Trích xuất tên album phòng thu thứ hai của Taylor Swift từ đoạn văn tiểu sử âm nhạc đi kèm. |
| `nat_0030` | `nat_0608` | `viquad2` | `vi` | Trích xuất tên nhà khoa học đầu tiên nêu giả thuyết nguồn gốc muối trong nước biển từ đoạn văn khoa học. |
| `nat_0031` | `nat_0609` | `viquad2` | `vi` | Trích xuất tên cộng đồng dân cư đầu tiên sinh sống tại lãnh thổ Puerto Rico từ đoạn văn lịch sử. |
| `nat_0040` | `nat_0606` | `vifinbench` | `vi` | Tra cứu doanh thu thuần về bán hàng và cung cấp dịch vụ năm 2021 từ trang báo cáo tài chính Khoáng sản Á Châu. |
| `nat_0321` | `nat_0581` | `ifeval` | `en` | Viết lịch trình du lịch Nhật Bản theo phong cách Shakespeare, không dùng dấu phẩy. |
| `nat_0322` | `nat_0582` | `ifeval` | `en` | Viết CV cho Matthias Algiers có dùng từ viết hoa toàn bộ (<10 lần) và bọc toàn bộ trong ngoặc kép. |
| `nat_0325` | `nat_0583` | `ifeval` | `en` | Viết mẫu email mời họp dài ≥500 từ, chứa từ khóa bắt buộc và không dùng dấu phẩy. |
| `nat_0333` | `nat_0584` | `ifbench` | `en` | Viết lời giới thiệu bìa sách tiểu thuyết trinh thám du hành thời gian kèm đúng 13 con số. |
| `nat_0337` | `nat_0585` | `cs_qa` | `vi` | Tin nhắn khách hàng báo lỗi không nhận được tin nhắn và yêu cầu hỗ trợ CSKH. |
| `nat_0360` | `nat_0586` | `mt_bench` | `en` | Viết một đoạn văn miêu tả khu chợ nhộn nhịp giàu chi tiết giác quan. |
| `nat_0361` | `nat_0587` | `writingbench` | `en` | Viết bài tản văn ~2.000 từ tả cảnh nhà ga thập niên 1980 kết thúc bằng chuyện người rời quê. |
| `nat_0362` | `nat_0588` | `writingbench` | `en` | Lập dàn ý tiểu thuyết khoa học viễn tưởng hậu tận thế về người giao hàng kiên cường. |
| `nat_0363` | `nat_0589` | `writingbench` | `en` | Viết đoạn độc thoại nội tâm 1.500 từ của nữ sinh chuyển trường trong lễ khai giảng. |
| `nat_0365` | `nat_0590` | `writingbench` | `en` | Thiết kế cốt truyện trinh thám hiện đại logic kiểu Higashino Keigo cho thám tử tư. |
| `nat_0366` | `nat_0591` | `dolly` | `en` | Viết truyện ngắn về người phát hiện căn phòng bí mật trong nhà kèm cú ngoặt và kết thúc rõ ràng. |
| `nat_0367` | `nat_0592` | `dolly` | `en` | Sáng tác bài thơ haiku bày tỏ niềm yêu thích món dưa muối. |
| `nat_0368` | `nat_0593` | `dolly` | `en` | Viết truyện ngắn về cô bé kết bạn với con rồng có phép thuật đưa sang vũ trụ khác. |
| `nat_0369` | `nat_0594` | `writingbench` | `en` | Sáng tác bộ khẩu hiệu quảng cáo (chính, phụ, dịch vụ, cam kết) cho tiệm chăm sóc thú cưng. |
| `nat_0370` | `nat_0595` | `dolly` | `en` | Viết quảng cáo ngắn cho nhà nghỉ cho thuê ven hồ trên núi nhắm tới khách lớn tuổi ưa yên tĩnh. |
| `nat_0371` | `nat_0596` | `wildchat_vi` | `vi` | Viết bài đăng Facebook quảng bá sản phẩm tương tự bài mẫu về gạo Cỏ May. |
| `nat_0372` | `nat_0597` | `wildchat_vi` | `vi` | Viết bài PR 2.000 từ giới thiệu Quỹ Đầu tư Khởi nghiệp Quốc gia (VNSIF) đăng báo Vietnamnet. |
| `nat_0373` | `nat_0598` | `wildchat_vi` | `vi` | Viết bài đăng nhóm Facebook chia sẻ tài liệu ôn thi THCS/THPT kèm emoji đầu câu. |
| `nat_0377` | `nat_0599` | `wildchat_vi` | `vi` | Soạn bài đăng nhóm Facebook giọng học sinh chia sẻ mẹo giải toán nâng cao trên máy tính Casio 880. |
| `nat_0379` | `nat_0600` | `wildchat_vi` | `vi` | Soạn bài đăng nhóm Facebook chia sẻ phương pháp tự học ghi nhớ nhanh kèm emoji và hashtag. |
| `nat_0385` | `nat_0601` | `writingbench` | `en` | Lập dàn ý chi tiết bài báo khoa học về điều khiển tiết kiệm năng lượng điều hòa tòa nhà gửi tạp chí Building and Environment. |
| `nat_0388` | `nat_0602` | `wildchat_vi` | `vi` | Lập kế hoạch ngắn hạn cho dự án bán gốm sứ thủ công mỹ nghệ trên sàn thương mại điện tử C2C. |
| `nat_0389` | `nat_0603` | `wildchat_vi` | `vi` | Soạn thông báo ban hành quy trình và nội quy xuất kho sản phẩm nước hoa Amited. |
| `nat_0390` | `nat_0604` | `wildchat_vi` | `vi` | Lập biên bản họp chi đoàn thanh niên tháng 5/2023 về kế hoạch đối thoại giữa Đoàn khối và đoàn viên. |
| `nat_0391` | `nat_0605` | `wildchat_vi` | `vi` | Lập báo cáo số liệu đoàn viên chi đoàn Công ty Bảo Việt An Giang gửi Đoàn khối doanh nghiệp tỉnh. |
