# Báo cáo F01: so sánh 3 cách gắn nhãn độ khó

Đo ngày 25/11/2026. Chi tiết kỹ thuật ở [R06](research.md#r06--so-sánh-rule-embedding-và-llm-routing).

## 1. Mục tiêu

Trước khi chọn model, Gateway gắn nhãn câu hỏi là dễ, trung bình hay khó. Báo cáo so 3 cách gắn nhãn theo **độ chính xác, chi phí và độ trễ**.

## 2. Ba cách

| Cách | Làm như nào | Dữ liệu dùng |
| --- | --- | --- |
| Rule | Dò từ khóa theo luật viết tay. Có từ 2 từ như "so sánh, đánh giá, phân tích" là khó. Có từ 2 từ như "tính, dịch, tóm tắt" là trung bình. Có 1 từ thao tác và số liệu rõ là dễ. Không khớp luật nào thì không chắc. | Không dùng. Luật viết tay. |
| Embedding | Đổi câu hỏi thành dãy số bằng OpenAI `text-embedding-3-small`. Tìm 7 câu mẫu giống nhất, lấy nhãn theo số đông. | 377 câu mẫu có sẵn nhãn |
| LLM | Hỏi model nhỏ `gpt-4o-mini`: câu này dễ, trung bình hay khó. Đây là cách đang dùng. | Không dùng. Chỉ có hướng dẫn viết sẵn. |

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
- **Train 377 câu:** chỉ Embedding dùng làm câu mẫu. Rule và LLM không cần train.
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
- **Chọn LLM**, vì gắn nhãn sai thì Gateway chọn sai model.

## 6. Hạn chế

- Nhãn của pilot theo khuôn câu, nhãn của câu hỏi có đáp án là đoán. Chưa có người kiểm tra lại.
- LLM gắn nhãn khác nhau ở 31/259 câu khi chạy lại 3 lần.
- Bước tiếp theo: kiểm tra lại nhãn và đo trên nhiều câu hơn.
