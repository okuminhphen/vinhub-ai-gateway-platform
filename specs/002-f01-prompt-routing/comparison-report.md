# Báo cáo F01: so sánh 3 cách gắn nhãn độ khó

Đo ngày **25/11/2026** với LLM `gpt-4o-mini`, prompt v1 và ngưỡng confidence 0,60. Đây là nghiên cứu F01 lưu lại để đối chiếu phương pháp. Cấu hình production hiện tại dùng GPT-5.4 nano, prompt v4 và ngưỡng 0,70. Nhãn tham chiếu của bộ đo chưa được người kiểm tra lại. [R06](research.md#r06--so-sánh-rule-embedding-và-llm-routing)

## 1. Mục tiêu

Trước khi chọn model, Gateway gắn nhãn câu hỏi là dễ, trung bình hay khó. Báo cáo so 3 cách gắn nhãn theo **độ chính xác, chi phí và độ trễ**.

## 2. Ba cách

| Cách | Làm như nào | Dữ liệu dùng |
| --- | --- | --- |
| Rule | Dò từ khóa theo luật viết tay. Có từ 2 từ như "so sánh, đánh giá, phân tích" là khó. Có từ 2 từ như "tính, dịch, tóm tắt" là trung bình. Có 1 từ thao tác và số liệu rõ là dễ. Không khớp luật nào thì không chắc. | Không dùng. Luật viết tay. |
| Embedding | Đổi câu hỏi thành dãy số bằng OpenAI `text-embedding-3-small`. Tìm 7 câu mẫu giống nhất, lấy nhãn theo số đông. | 377 câu mẫu có sẵn nhãn |
| LLM | Hỏi `gpt-4o-mini` để gắn nhãn dễ, trung bình hoặc khó. | Chỉ có hướng dẫn trong prompt v1. |

Khi một cách không chắc, Gateway coi câu đó là khó.

## 3. Dữ liệu

Toàn bộ dữ liệu có sẵn trong repo của team, tổng 681 câu có nhãn từ 3 nguồn:

| Nguồn | Số câu | Là gì | Nhãn do đâu |
| --- | ---: | --- | --- |
| Pilot | 400 | Câu do máy sinh cho 2 app giả định IT Helpdesk và CSKH: mỗi app 40 phiếu yêu cầu giả, mỗi phiếu điền vào 5 khuôn câu. | Theo khuôn câu |
| Câu hỏi công việc | 131 | Câu hỏi thường ở 13 lĩnh vực, ví dụ "Viết tắt của API là gì?" | Ghi sẵn trong file |
| Câu hỏi có đáp án | 150 | Câu hỏi của 3 app IT, CSKH, Sales | Người soạn tự đoán |

Chia train và test:

| Nguồn | Tổng | Test | Train | Không dùng |
| --- | ---: | ---: | ---: | ---: |
| Pilot | 400 | 110 | 290 | 0 |
| Câu hỏi công việc | 131 | 131 | 0 | 0 |
| Câu hỏi có đáp án | 150 | 18 | 87 | 45 |
| **Tổng** | **681** | **259** | **377** | **45** |

- **Test 259 câu:** cả 3 cách gắn nhãn cho đúng 259 câu này, rồi so với nhãn có sẵn.
- **377 câu ngoài tập chấm:** chỉ Embedding dùng làm câu mẫu. Kho 636 câu dùng trong kiểm định chéo gồm 377 câu này và 259 câu chấm. Chỉ mục của từng phần loại các câu thuộc phần đang chấm, cùng mẫu hoặc trùng nội dung.
- **Không dùng 45 câu:** giữ riêng cho đợt đánh giá chính thức của team.
- Embedding không bao giờ thấy câu đang chấm, hoặc câu cùng khuôn với nó, trong câu mẫu.

## 4. Kết quả

| | Rule | Embedding | LLM |
| --- | ---: | ---: | ---: |
| **Độ chính xác:** gắn nhãn đúng trên 259 câu | 110 câu · 42% | 103 câu · 40% | **185 câu · 71%** |
| **Chi phí:** tiền gắn nhãn cho 1.000 câu | **$0** | $0,0014 | $0,075 |
| **Độ trễ:** thời gian gắn nhãn 1 câu | **~0 giây** | 0,26 giây | 0,9 giây |
| **Độ trễ khi 100 câu đến cùng lúc** | **0,006 giây** | 1,17 giây | 1,23 giây |
| Lỗi khi 100 câu đến cùng lúc | 0 | 0 | 2/300 quá hạn 4 giây |

Độ chính xác tách theo nguồn:

| Nhóm câu test | Rule | Embedding | LLM |
| --- | ---: | ---: | ---: |
| 131 câu hỏi công việc | 48 · 37% | 57 · 44% | 118 · 90% |
| 110 câu pilot | 55 · 50% | 41 · 37% | 54 · 49% |
| 18 câu hỏi có đáp án | 7 · 39% | 5 · 28% | 13 · 72% |
| **Tổng 259 câu** | **110 · 42%** | **103 · 40%** | **185 · 71%** |

## 5. Kết luận

- **LLM chính xác nhất (71%)** nhưng đắt nhất và chậm nhất (0,9 giây mỗi câu).
- **Rule miễn phí và nhanh nhất** nhưng chỉ đúng 42%.
- **Embedding** rẻ và nhanh hơn LLM nhưng chỉ đúng 40%.
- LLM có độ chính xác nhãn cao nhất trong phép đo này. Trên 48 ca có ma trận câu trả lời, Rule đạt 40/48, Embedding và LLM cùng đạt 41/48. [Số liệu nhóm C và kiểm định](research.md#r06--so-sánh-rule-embedding-và-llm-routing)

## 6. Hạn chế

- Nhãn của pilot theo khuôn câu, nhãn của câu hỏi có đáp án là đoán. Chưa có người kiểm tra lại.
- LLM gắn nhãn khác nhau ở 31/259 câu khi chạy lại 3 lần.
- Bước tiếp theo: kiểm tra lại nhãn và đo trên nhiều câu hơn.

## 7. Bằng chứng theo task

| Task | Bằng chứng lưu trong Git |
| --- | --- |
| T024 | Classifier embedding đã được đo với `text-embedding-3-small`, vector 512 chiều và 7 láng giềng. Test offline kiểm tra bỏ phiếu, độ giống thấp, usage, lỗi provider và tuyến an toàn. [Test classifier](../../tests/test_services/test_embedding_classifier.py) |
| T025 | Bảng trên và R06 có độ đúng nhãn, quality trên ma trận, chi phí, các phân vị, độ ổn định, KTC và McNemar. Chưa có bản lưu cho precision/recall/F1 từng lớp, toàn bộ ma trận nhầm lẫn và bảng confidence. |
| T026 | Biên bản ghi có chạy mức 10, 25 và 50, không gặp 429. Số liệu lưu chỉ tóm tắt timeout từ mức 25 trở lên và bảng cho mức 100. Còn thiếu bảng p50/p95, thông lượng và số lỗi cho từng mức bắt buộc. [Biên bản lượt đo](validation.md#t024t027--so-sánh-ba-cách-định-tuyến) |
| T027 | Lượt live ngày 25/11 có biên bản và đề xuất. JSON gốc chưa có trong Git để bổ sung các bảng còn thiếu của T025 và T026. |
