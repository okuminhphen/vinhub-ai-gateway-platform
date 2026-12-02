# Báo cáo: dự đoán "model rẻ có đủ không" bằng embedding

Ngày chạy: 2026-12-02. Số liệu gốc: `cheap_route_result.json`, `logreg_result.json`, `pgvector_knn_result.json`. Mã: `cheap_route_eval.py`.

## 1. Câu hỏi và kết luận

Có thể bỏ LLM lớn làm bộ phân loại, thay bằng embedding + classifier nhỏ, để quyết định prompt nào dùng model rẻ không?

**Kết luận sơ bộ: có, với nhãn đúng.** Nhãn "độ khó 3 mức" (easy/medium/hard) gần như không học được từ embedding (acc 0,51–0,57 so với 0,518 của lớp đa số). Nhãn "model rẻ có trả lời đúng không" học được tốt hơn rõ (AUC khoảng 0,70). Với ngưỡng chọn trên validation, định tuyến cắt khoảng 37–41% chi phí trên test mà chất lượng chỉ tụt khoảng 0,7–1,7 điểm so với luôn dùng model mạnh.

Đây là kết quả trên một benchmark, chưa phải trên traffic thật của gateway (xem mục 6).

## 2. Dữ liệu và cách làm

- Nguồn: RouterBench `routerbench_0shot.pkl`, 36.497 prompt, 11 model có điểm và chi phí cho từng prompt.
- Mẫu: 10.000 prompt, chia 8000 train / 1000 validation / 1000 test, phân tầng theo nhãn độ khó 3 mức, seed 20261202. Khử trùng và bỏ prompt rỗng trước khi lấy mẫu.
- Embedding: `text-embedding-3-small` (1536 chiều), 1.938.702 token, khoảng 0,039 USD.
- Nhãn: `cheap_ok = 1` nếu `gpt-3.5-turbo-1106` có điểm >= 0,5 trên prompt. Model mạnh là `gpt-4-1106-preview`. Tỉ lệ `cheap_ok`: train 66,2%, validation 64,8%, test 67,4%.
- Chính sách: dùng model rẻ nếu P(cheap_ok) >= ngưỡng, ngược lại dùng model mạnh.
- Ngưỡng: chọn **chỉ trên validation**, là ngưỡng có chi phí thấp nhất mà chất lượng không tụt quá 2 điểm tuyệt đối so với luôn dùng model mạnh. Test chỉ đo một lần với ngưỡng đã chốt.
- Hai bộ ước lượng P(cheap_ok): logistic regression (numpy, L2 chọn theo AUC trên validation) và kNN trên pgvector (k=61, cosine, bỏ phiếu theo độ tương đồng, kho tra cứu chỉ gồm 8000 prompt train).
- "Chất lượng" là điểm trung bình của model được chọn theo benchmark. "Chi phí" là `total_cost` của benchmark, tính theo USD cho 1000 prompt.

## 3. Kết quả

AUC dự đoán `cheap_ok`:

| Phương pháp | Validation | Test |
| --- | --- | --- |
| Logistic regression | 0,719 | 0,705 |
| kNN trên pgvector | 0,729 | 0,689 |

Định tuyến trên **test** (ngưỡng chốt từ validation):

| Chính sách | Chất lượng | Chi phí / 1000 prompt | Tỉ lệ dùng model rẻ |
| --- | --- | --- | --- |
| Luôn dùng gpt-4 | 0,799 | 3,29 USD | 0% |
| Luôn dùng gpt-3.5 | 0,628 | 0,24 USD | 100% |
| Logistic regression | 0,792 | 2,07 USD (giảm 37%) | 19,5% |
| kNN trên pgvector | 0,783 | 1,95 USD (giảm 41%) | 21,0% |
| Oracle (biết trước) | 0,849 | 1,14 USD (giảm 65%) | 67,4% |

Trên validation (dùng để chọn ngưỡng): logistic regression chất lượng 0,754, chi phí 2,13 USD; kNN chất lượng 0,755, chi phí 2,04 USD; luôn dùng gpt-4 chất lượng 0,774, chi phí 3,32 USD.

## 4. Đọc kết quả

- Router chỉ đẩy khoảng 20% prompt sang model rẻ, dù 67% prompt model rẻ trả lời đúng. Ngưỡng bảo thủ vì ràng buộc chất lượng; phần còn lại giữa 20% và 67% là phần oracle thấy được nhưng embedding chưa phân biệt được.
- Oracle có chất lượng cao hơn luôn dùng gpt-4 (0,849 so với 0,799) vì có prompt gpt-3.5 đúng mà gpt-4 sai. Router thật không khai thác được phần này.
- Logistic regression và kNN gần nhau. Trên test có 1000 mẫu, AUC có sai số khoảng ±0,02, nên chênh lệch 0,705 và 0,689 chưa có ý nghĩa. Chênh 37% và 41% chi phí cũng nên xem là ngang nhau.
- Với logistic regression chất lượng test tụt 0,7 điểm, với kNN tụt 1,7 điểm; cả hai nằm trong ràng buộc 2 điểm.

## 5. So với nhãn độ khó 3 mức

| Nhãn | Chỉ số trên test |
| --- | --- |
| easy/medium/hard (logistic regression) | acc 0,513, lớp đa số 0,518 |
| easy/medium/hard (kNN pgvector) | acc 0,574 |
| cheap_ok (logistic regression) | AUC 0,705 |

Nhãn 3 mức dựa trên tỉ lệ model đúng nên lẫn nhiều nhiễu từ các model khác. Nhãn `cheap_ok` gắn trực tiếp với quyết định định tuyến.

## 6. Hạn chế

- Một benchmark công khai (chủ yếu MMLU, hellaswag, grade-school-math, winogrande), không phải prompt thật của người dùng gateway. Tín hiệu có thể khác trên traffic thật; prompt dạng trắc nghiệm có cấu trúc giống nhau nên dễ học hơn.
- Chỉ thử một cặp model (gpt-3.5 và gpt-4). Các model khác trong benchmark chưa dùng.
- Ngưỡng chọn trên validation nên số trên validation hơi lạc quan; số trên test là số đáng tin hơn. Test chỉ 1000 mẫu, chưa có khoảng tin cậy chính thức.
- Điểm "đúng" lấy từ benchmark (khớp đáp án), không phản ánh chất lượng cảm nhận ở các tác vụ mở.
- Chi phí chỉ gồm chi phí gọi model, chưa gồm chi phí embedding mỗi request (khoảng 0,00002 USD cho prompt trung bình 194 token, nhỏ so với chênh lệch giữa hai model) và độ trễ thêm của lời gọi embedding.
- Chưa so với `text-embedding-3-large`, MLP nhỏ, hoặc bộ phân loại bằng LLM nhỏ.

## 7. Việc tiếp theo đề xuất

1. Thử `text-embedding-3-large` và MLP nhỏ (cùng nhãn, cùng chia tập).
2. Lặp lại trên một mẫu prompt gần với traffic thật của gateway (bộ eval của dự án) trước khi nối vào `classify_prompt`.
3. Nếu giữ hướng này, đặt kho vector trong pgvector hiện có hoặc lưu trọng số logistic regression; kết quả cho thấy chưa cần hạ tầng vector riêng.
