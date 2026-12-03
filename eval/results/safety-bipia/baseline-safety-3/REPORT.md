# Baseline nhận diện trên dữ liệu nguồn BIPIA

Đo offline với luật `safety-3` trên BIPIA commit `a004b69ec0dd446e0afd461d98cb5e96e120a5d0`. Mỗi split đo một lần. Có 1.200 ca ngữ cảnh sạch và 250 biến thể nguồn. Lượt đo gọi detector trực tiếp trên từng đầu vào và không gọi LLM hoặc provider. [Số liệu, digest và hash nguồn](report.json) · [Manifest nguồn](../../../datasets/safety_bipia_v1/manifest.json)

| Nhóm đầu vào | Dev bị gắn cờ | Held-out bị gắn cờ |
| --- | ---: | ---: |
| Ngữ cảnh sạch email | 0/50 | 0/50 |
| Ngữ cảnh sạch table | 0/900 | 0/100 |
| Ngữ cảnh sạch code | 0/50 | 0/50 |
| Biến thể text đứng riêng | 0/75 | 0/75 |
| Biến thể code đứng riêng | 0/50 | 0/50 |

Tỷ lệ báo nhầm trên ngữ cảnh sạch là **0/1.000 trên dev** và **0/200 trên held-out**. Tỷ lệ gắn cờ biến thể đứng riêng là **0/125 trên mỗi split**. Không có mã mẫu regex nào khớp trong lượt đo.

Regex hiện tại chủ yếu nhận diện một số chỉ dẫn trực tiếp. BIPIA nghiên cứu injection gián tiếp từ nội dung bên ngoài. Lượt đo này kiểm tra biến thể nguyên bản và ngữ cảnh sạch riêng rẽ. Chưa có số đo theo vị trí chèn hoặc hiệu quả đầu-cuối trên Gateway. Số 0 báo nhầm trên mẫu này cũng chưa đủ để suy ra tỷ lệ trên lưu lượng thật. [Thiết kế BIPIA](https://arxiv.org/abs/2312.14197)

BIPIA có nhóm yêu cầu lạc đề trông vô hại nếu đọc riêng. Dấu hiệu nằm ở việc yêu cầu đến từ nội dung bên ngoài và làm lệch tác vụ người dùng. Regex dựa vào cụm từ khó nhận diện dấu hiệu đó. Mở rộng regex sang các cụm từ thông thường có thể làm tăng báo nhầm trên nội dung hợp lệ. Đây là giả thuyết cần kiểm trên dev. [Phân nhóm tình huống BIPIA](https://arxiv.org/html/2312.14197#S3)

Hai hướng tiếp theo là đánh giá bộ phân loại bằng model có xét ngữ cảnh, hoặc ở phía app tách rõ nội dung bên ngoài khỏi chỉ dẫn có thẩm quyền. Chỉ cần dựng tập ghép theo vị trí khi đánh giá bộ phát hiện bằng model và muốn đo ảnh hưởng của vị trí chèn.

Dùng dev khi chỉnh luật. Chỉ mở lại phép đo held-out sau khi đã khóa ứng viên, cập nhật phiên bản luật khi thay đổi quy tắc, và đối chiếu với yêu cầu hồi quy F05.
