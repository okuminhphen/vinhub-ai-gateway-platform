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

## 8. Thử LLM nhỏ + vector search (cascade)

Câu hỏi: nếu lấy các prompt đã gán nhãn gần nhất trong pgvector rồi để LLM nhỏ (`gpt-4o-mini`, nhiệt độ 0, trả JSON `{"difficulty", "p_cheap_ok"}`) quyết định, có tốt hơn kNN thuần không? Mã: `cascade_eval.py`, số liệu: `cascade_result_gpt-4o-mini.json`.

Thiết lập: mỗi prompt validation/test (1000 + 1000) được gửi kèm 8 láng giềng gần nhất trong tập train (kèm nhãn). Các cách được so sánh với cùng chia tập; ngưỡng và băng cascade chọn trên validation, test đo một lần. JSON hợp lệ 2000/2000 lượt. Tổng cộng khoảng 2,77 triệu token vào (khoảng 0,45 USD).

Nhãn "model rẻ có đúng không" (test):

| Cách | AUC | Chất lượng | Chi phí / 1000 prompt |
| --- | --- | --- | --- |
| Luôn dùng gpt-4 | | 0,799 | 3,29 USD |
| kNN thuần (pgvector) | 0,690 | 0,783 | 1,95 USD |
| LLM nhỏ + 8 láng giềng | 0,608 | 0,799 | 3,29 USD (không cắt được chi phí) |
| Trung bình kNN và LLM | 0,666 | 0,788 | 2,55 USD |
| Cascade | 0,690 | 0,783 | 1,95 USD |

Nhãn 3 mức độ khó (test):

| Cách | Accuracy | Macro-F1 |
| --- | --- | --- |
| kNN bỏ phiếu | 0,574 | 0,500 |
| LLM nhỏ + láng giềng | 0,512 | 0,414 |
| Cascade (LLM khi kNN đồng thuận dưới 0,4) | 0,587 | 0,509 |

Đọc kết quả:

- LLM nhỏ **kém hơn** kNN ở cả hai nhãn. Với `cheap_ok`, LLM hầu như chỉ trả 0 hoặc 1 nên xếp hạng kém; ở validation không có ngưỡng nào cắt được chi phí mà giữ chất lượng trong 2 điểm.
- Trộn LLM vào kNN làm AUC giảm (0,666 so với 0,690).
- Cascade cho `cheap_ok` chọn băng 0 trên validation, nghĩa là không gọi LLM lần nào: kết quả trùng kNN thuần. Với nhãn 3 mức, cascade hơn kNN 1,3 điểm accuracy (0,587 so với 0,574), nằm trong sai số của 1000 mẫu.
- Chi phí mỗi request: embedding khoảng 0,00002 USD; thêm LLM nhỏ khoảng 1.400 token vào, khoảng 0,0002 USD (gấp khoảng 10 lần) và thêm một lượt gọi mạng.

Lưu ý: chỉ thử một LLM nhỏ (`gpt-4o-mini`), một mẫu lời nhắc, 8 láng giềng. Có thể cải thiện bằng lời nhắc khác, model khác hoặc few-shot nhiều hơn, nhưng chưa có bằng chứng cho thấy đáng đầu tư so với kNN.

## 9. Khuyến nghị chọn cách phân loại

1. **Chọn kNN trên pgvector với nhãn "model rẻ có đúng không"** (hoặc logistic regression trên cùng embedding; hai cách ngang nhau trong sai số). Rẻ, nhanh, giảm khoảng 37–41% chi phí trên test.
2. **Chưa thêm LLM nhỏ vào đường chạy.** Không cải thiện, tốn thêm tiền và độ trễ. Chỉ cân nhắc lại nếu thử lời nhắc hoặc model khác và thắng rõ trên validation.
3. Trước khi đưa vào gateway: kiểm tra lại trên prompt thật của dự án, vì kho vector hiện chỉ gồm câu trắc nghiệm công khai.

## 10. Kiểm tra trên prompt thật của dự án

Mục đích: xem bộ phân loại huấn luyện trên RouterBench (kho pgvector 8000 prompt train, logistic regression và kNN) có dự đoán được "model rẻ có đúng không" trên prompt của dự án hay không. Mã: `project_check.py`, số liệu: `project_check_result.json`.

Dữ liệu: kết quả có sẵn trong `eval/results` (không gọi thêm model sinh câu trả lời), nhãn `cheap_ok` là câu trả lời của model rẻ đạt (`answer_pass`). Embedding 104 prompt dự án bằng `text-embedding-3-small` (10.477 token, không đáng kể).

| Bộ | Cặp model (rẻ và mạnh) | Số ca | `cheap_ok` | AUC logistic regression | AUC kNN pgvector |
| --- | --- | --- | --- | --- | --- |
| Held-out 64 ca | gpt-oss-120b và gpt-5.4-mini | 64 | 64,1% | 0,382 | 0,456 |
| Clean dev | qwen3-27b và gpt-5.4-mini | 39 | 64,1% | 0,366 | 0,517 |
| Clean dev | gemini-flash-lite và gpt-5.4-mini | 40 | 70,0% | 0,417 | 0,536 |

AUC 0,5 là đoán ngẫu nhiên. Trên RouterBench test AUC là 0,69–0,71.

Đọc kết quả:

- **Không chuyển được.** AUC xoay quanh 0,5 (kNN 0,46–0,54) và logistic regression thấp hơn 0,5 (0,37–0,42). Với 39–64 ca, khoảng sai số khoảng ±0,15, nên đây chưa phải bằng chứng "dự đoán ngược" mà là "không có tín hiệu dùng được".
- **Lệch miền.** RouterBench là tiếng Anh, chủ yếu câu trắc nghiệm kiến thức; prompt dự án là tiếng Việt, tác vụ JSON và tra tool. Độ khó theo kiểu "model nào sai" không giống nhau giữa hai miền. Cặp model cũng khác (gpt-3.5 và gpt-4 so với gpt-oss-120b/qwen/gemini và gpt-5.4-mini).
- **Dư địa có thật:** gpt-5.4-mini đúng mà model rẻ sai ở 15/64 ca held-out (23%), nên định tuyến vẫn có giá trị nếu phân loại được.

Giới hạn: số ca nhỏ; mỗi bộ dùng cặp model khác nhau; không có mẫu đủ lớn để huấn luyện trong miền.

## 11. Khuyến nghị cập nhật

Mục 9 chỉ đúng trong miền RouterBench. Trên prompt dự án, **không dùng bộ phân loại huấn luyện từ RouterBench**. Bước hợp lý:

1. Tạo nhãn trong miền: chạy cặp model rẻ/mạnh thật của dự án trên một tập prompt tiếng Việt đủ lớn (vài trăm đến vài nghìn prompt, tách dev/held-out theo `lineage`) để có `cheap_ok` thật.
2. Embed các prompt đó, dùng pgvector và kNN/logistic regression như mục 2–4, đo AUC và chi phí định tuyến trên held-out.
3. Giữ bộ phân loại hiện có của repo (rules + LLM nhỏ) làm đối chứng cho tới khi bước 2 cho kết quả tốt hơn rõ rệt.

## 12. Kiểm tra trong miền với nhãn thật của gateway

Làm theo hướng của lead: dùng kNN trên pgvector, `confidence` là tỉ lệ có trọng số (theo độ tương đồng) các láng giềng mà model rẻ trả lời đúng; nếu không đủ láng giềng đủ gần thì dùng classifier hiện tại. Mã: `indomain_label.py`, `indomain_eval.py`, `ood_similarity.py`. Số liệu: `indomain_result.json`, `ood_similarity.json`.

**Nhãn thật.** Gán lại 294 ca text chấm tự động được của dự án (pilot IT Helpdesk và CSKH cùng bộ người dùng gửi) bằng cặp model của gateway: model rẻ gpt-oss-120b (Groq), model mạnh gpt-5.4-mini (OpenAI), cùng cấu hình `reasoning_effort=low` và 1024 token ra như `eval/run_heldout_e2e.py`, chấm bằng hàm chấm của repo. Classifier hiện tại là nano54 v1 (`route_label`). Tổng chi phí khoảng 0,03 USD cho hai model sinh và vài xu cho nano54.

Kiểm chứng cách chạy: gọi lại trên 64 ca held-out đã có kết quả lưu, kết quả chấm giống 55/64 ca (gpt-oss-120b) và 61/64 ca (gpt-5.4-mini). Phần lệch là do model sinh ngẫu nhiên.

**Giao thức.** Kho vector = 230 ca dev. Truy vấn held-out = 64 ca test và heldout, chỉ thấy kho dev. Tham số chọn trên dev bằng leave-one-lineage-out (loại các ca cùng `lineage` khỏi láng giềng): 10 láng giềng gần nhất, mức "đủ gần" 0,4, cần ít nhất 1 láng giềng đủ gần, ngưỡng P(model rẻ đúng) 0,5. Held-out chỉ đo một lần.

AUC dự đoán "model rẻ có đúng không": **0,857** trên dev (leave-one-lineage-out) và **0,836** trên held-out. Trên RouterBench AUC chỉ 0,69–0,71 và trên prompt dự án khi dùng kho RouterBench chỉ 0,37–0,54.

Held-out 64 ca:

| Chính sách | Chất lượng | Chi phí / 1000 ca |
| --- | --- | --- |
| Luôn dùng gpt-5.4-mini | 0,844 | 0,454 USD |
| Luôn dùng gpt-oss-120b | 0,625 | 0,069 USD |
| Classifier hiện tại (nano54 v1) | 0,688 | 0,270 USD |
| **kNN pgvector + dự phòng classifier** | **0,813** | **0,221 USD** |
| Oracle (biết trước) | 0,859 | 0,194 USD |

- So với luôn dùng model mạnh: chi phí giảm khoảng 51%, chất lượng thấp hơn 3,1 điểm (khoảng tin cậy 95% theo cặp từ −9,4 đến +3,1, nên chưa loại trừ được không chênh).
- So với classifier hiện tại: chất lượng cao hơn 12,5 điểm (từ +3,1 đến +21,9) và chi phí thấp hơn khoảng 18%.
- Trên dev (leave-one-lineage-out): kNN chất lượng 0,830 và chi phí 0,201 USD/1000, so với luôn dùng model mạnh 0,848 và 0,514, và classifier hiện tại 0,626 và 0,278.

**Dự phòng cho prompt lạ miền.** Độ tương đồng cosine tới láng giềng gần nhất trong kho dev:

| Nhóm | Số ca | Trung vị | p05 | p95 |
| --- | --- | --- | --- | --- |
| Held-out của dự án | 64 | 0,844 | 0,515 | 0,965 |
| RouterBench (lạ miền) | 300 | 0,206 | 0,121 | 0,274 |

Hai nhóm tách hẳn nhau: ngưỡng "đủ gần" 0,4 cho 100% held-out qua và 0% RouterBench qua. Vì vậy nhánh dự phòng sang classifier hiện tại sẽ chạy đúng cho prompt khác miền. Trong held-out của dự án nhánh này không được dùng lần nào (tham số chọn trên dev cho tỉ lệ dự phòng 0%).

**Giới hạn cần nói rõ.**
- Bộ pilot là dữ liệu tổng hợp theo mẫu, hai miền (IT Helpdesk, CSKH). Held-out tách khỏi dev theo `lineage` nhưng cùng mẫu câu, nên AUC 0,84 có thể lạc quan so với prompt người dùng thật.
- Held-out chỉ 64 ca. Chênh lệch chất lượng so với model mạnh có khoảng tin cậy rộng; mục tiêu "không tụt quá 2 điểm" chưa được xác nhận (điểm ước lượng −3,1).
- Sinh câu trả lời gọi trực tiếp qua SDK `openai` (Groq/OpenAI) chứ không qua `PromptRouter`/LiteLLM, vì LiteLLM bị Application Control chặn trên máy chạy. Prompt là dữ liệu tổng hợp nên không có PII, và kết quả khớp với kết quả đã lưu như nêu trên.
- Chưa tính chi phí embedding mỗi request (khoảng 0,00002 USD) và độ trễ thêm của lượt embedding và truy vấn pgvector.

## 13. Khuyến nghị cập nhật (thay mục 11)

1. **Đi theo hướng của lead.** kNN trên pgvector với kho nhãn trong miền, `confidence` là tỉ lệ có trọng số các láng giềng mà model rẻ trả lời đúng, dự phòng sang classifier hiện tại khi không đủ láng giềng gần (ngưỡng đề xuất 0,4–0,5; kiểm tra lại khi có dữ liệu thật).
2. **Trước khi tích hợp:** (a) thu và gán nhãn một mẫu prompt thật hoặc gần thật của từng app, vì kho hiện tại là dữ liệu tổng hợp; (b) tăng held-out lên vài trăm ca để thu hẹp khoảng tin cậy; (c) chạy lại qua `PromptRouter` trên máy không bị chặn LiteLLM để đối chiếu.
3. **Kho vector theo từng app.** Nhãn "model rẻ có đúng không" phụ thuộc cặp model; đổi cặp model trong policy thì phải gán nhãn lại. Cần lưu cặp model cùng phiên bản kho.
4. Mục 9 (RouterBench) không dùng để huấn luyện bộ phân loại cho gateway; chỉ dùng như kết quả tham khảo.
