# Chọn classifier cho F01: chất lượng chọn tuyến và end-to-end (25/11/2026)

Dữ liệu và mã: `eval/run_route_quality.py` (48 ca xác nhận), `eval/run_heldout_e2e.py` (64 ca held-out), thêm profile model vào `eval/run_classifier_eval.py`. Kết quả thô ở `eval/results/f05-route-quality/` và `eval/results/f05-heldout-e2e/`.
Chính sách tuyến giữ nguyên handoff: nhãn easy/medium với confidence >= 0,6 đi GPT-OSS 120B, còn lại đi GPT-5.4 mini. Classifier prompt v1, timeout 4 s.

## Kết luận

**Chưa có ứng viên nào đạt mục tiêu trên 80% ở held-out.** Giữ GPT-5.4 nano v1 làm baseline vì không có lựa chọn nào tốt hơn, nhưng định tuyến chưa đủ tốt để đưa vào production.
- Trên 48 ca xác nhận (đã dùng trong pilot), nano 5.4 chọn được model có câu trả lời đạt ở 41/48 (85%) với chi phí thấp hơn Fixed-strong khoảng 15%.
- Trên 64 ca held-out chưa dùng để chỉnh, mọi cấu hình định tuyến chỉ đạt 42/64 (66%), thấp hơn Fixed-strong (GPT-5.4 mini) 55/64 (86%) một cách có ý nghĩa (khoảng tin cậy 95% của hiệu: -0,31 đến -0,09). Classifier gửi 57/64 ca sang model rẻ, bỏ lỡ 14 trong 15 ca chỉ model mạnh giải được.
- Qwen cho chất lượng bằng nano 5.4 (mỗi bên thắng riêng 1 ca) nhưng tổng chi phí cao gấp đôi. Gemini Flash-Lite chưa đủ dữ liệu.

## Cập nhật sau review (26/11/2026)

Runner đã đổi để gọi qua F01, giữ trước ngân sách và báo riêng dữ liệu thiếu. `report.json` ở hai thư mục được tính lại từ dòng kết quả đã lưu, không gọi API.
- **Số câu đúng không đổi** ở mọi chiến lược trên cả hai tập.
- **Tập 48: lỗi provider không còn tính là câu sai.** Hai ô của ma trận bị lỗi provider (`cs-228_guidance` với OSS 20B, `it-103_decision` với OSS 120B do 429). Số ca strong-only xác định được vì thế là 4 trên 47 ca đủ dữ liệu, trước đây ghi 5.
- **Chi phí chỉ cộng ca đủ dữ liệu.** Gemini còn 27/48 ca đủ cả phí classifier và generator, nên tổng của Gemini không so được với các dòng đủ 48 ca.
- **"Sai ca strong-only" nay đếm câu trả lời sai trên ca chỉ model mạnh đúng**, áp dụng cho cả Fixed-cheap.
- **Dòng đã lưu từ lượt 25/11 được sinh bằng runner cũ gọi thẳng provider.** Bộ phát hiện của F01 (email và key) không thấy mục nào trong 64 prompt held-out và 48 prompt xác nhận, nên payload của lượt đó trùng với payload đã che. Lượt đó không có sổ ngân sách.

## Nguyên nhân số liệu lệch handoff (đã xử lý)

Lượt đo đầu của mình dùng nhầm `gpt-5-nano-2025-08-07`. Baseline của handoff là `gpt-5.4-nano-2026-03-17` (đã xác nhận trong `pilot-classifier-comparison.json`). Sau khi đo lại bằng đúng model, số liệu khớp: 44/48 nhãn đủ confidence (handoff 43), chi phí classifier 0,00578 USD (handoff 0,00567), route pass 41/48. Các số "Nano" cũ của mình (36/48 ca confidence thấp, 42/48) thuộc về model sai và chỉ giữ như tham khảo ở bảng dưới.

## 1. 48 ca xác nhận, ma trận trả lời bàn giao dùng lại

| Cấu hình | Đúng / ca đã chấm | Lỗi provider | Sai ca strong-only (4 ca xác định được) | Tổng chi phí (USD) | Ca đủ chi phí |
| --- | --- | --- | --- | --- | --- |
| Fixed-cheap (OSS 20B) | 36/47 | 1 | 3 | 0,0052 | 48 |
| Chọn cheap của policy (OSS 120B) | 38/47 | 1 | 4 | 0,0115 | 47 |
| Rules-only | 40/47 | 1 | 2 | 0,0381 | 47 |
| Fixed-strong (GPT-5.4 mini) | 42/48 | 0 | 0 | 0,0504 | 48 |
| **Nano 5.4 v1** | **41/48** | 0 | 2 | **0,0427** | 48 |
| Qwen 3.8 27B | 40/47 | 1 | 2 | 0,0540 | 47 |
| Gemini 3.5 Flash-Lite (27 nhãn, 20 timeout, 1 lỗi 503, 21 ca fallback) | 41/48 | 0 | 1 | 0,0213 | 27 |
| GPT-5 nano 2025-08 (model nhầm) | 42/48 | 0 | 0 | 0,0495 | 48 |

So với Nano 5.4 theo cặp ca đã chấm ở cả hai phía: Qwen 47 cặp, không cặp nào khác nhau. Rules-only 47 cặp, mỗi bên thắng riêng 1. Fixed-strong 48 cặp, hiệu +0,021, khoảng tin cậy [-0,042; +0,104].

Nano 5.4: 48/48 nhãn hợp lệ, 44 đủ confidence, difficulty khớp 23/48, classifier p50 897 ms, p95 1.248 ms. Qwen: 48/48 nhãn, 45 đủ confidence, difficulty khớp 22/48, p50 272 ms, p95 458 ms. Gemini: p50 1.713 ms, p95 4.014 ms, vượt timeout 4 s ở 42% số ca. Gemini ở ca có nhãn thì sát nano (0 ca khác biệt trên 27 ca chung), nhưng 21 ca còn lại chỉ đạt nhờ fallback, nên không dùng được để xếp hạng.

## 2. End-to-end trên held-out (64 ca)

Gồm 48 ca text của `routing_pilot/*/test.jsonl` (32 IT Helpdesk, 32 CSKH tính cả ca bộ người dùng gửi) và 16 ca có đáp án tham chiếu của split heldout. Prompt và lineage không trùng dev. Chưa dùng để chỉnh prompt classifier. Chấm tự động (JSON có cấu trúc hoặc tham chiếu), bỏ ca rubric và ca tool.
Mỗi model trả lời một lần cho mỗi ca (reasoning effort low, tối đa 1.024 token đầu ra), mọi chiến lược dùng chung ma trận. Có 15 ca chỉ model mạnh giải được.

Cả 64 ca đều đủ câu trả lời của ba model và đủ dòng nhãn (một ca của Qwen lỗi 429 và đi model mạnh theo fallback).

| Chiến lược | Đạt /64 | Tỷ lệ | Sai ca strong-only (15 ca) | Gửi sang model rẻ | Tổng chi phí (USD) |
| --- | --- | --- | --- | --- | --- |
| Fixed-strong (GPT-5.4 mini) | 55 | 86% | 0 | 0 | 0,0289 |
| Rules-only | 44 | 69% | 11 | 31 | 0,0181 |
| Nano 5.4 v1 | 42 | 66% | 14 | 57 | 0,0164 |
| Qwen 3.8 27B | 42 | 66% | 14 | 59 | 0,0338 |
| Chọn cheap của policy (OSS 120B) | 41 | 64% | 15 | 64 | 0,0046 |
| Fixed-cheap (OSS 20B) | 39 | 61% | 11 | 0 | 0,0021 |

So sánh theo cặp (bootstrap 95%, 10.000 lần, 64 ca):

| So sánh | Chỉ bên trái đúng | Chỉ bên phải đúng | Hiệu | Khoảng tin cậy |
| --- | --- | --- | --- | --- |
| Nano 5.4 so với Fixed-strong | 1 | 14 | -0,203 | [-0,313; -0,094] |
| Qwen so với Fixed-strong | 1 | 14 | -0,203 | [-0,313; -0,094] |
| Qwen so với Nano 5.4 | 1 | 1 | 0,000 | [-0,047; +0,047] |
| Rules-only so với Nano 5.4 | 3 | 1 | +0,031 | [-0,031; +0,094] |

Theo miền: Fixed-strong đạt 28/32 ở IT Helpdesk và 27/32 ở CSKH. Nano 5.4 và Qwen đều 21/32 ở mỗi miền.

Latency end-to-end (classifier cộng generator): p50 của nano 5.4 là 1,55 s, Qwen 1,10 s, Fixed-strong 1,04 s. Số p95 của mọi chiến lược có đi qua model OSS (khoảng 21 s) không đáng tin vì ma trận OSS có chờ 20 giây sau lỗi 429 tính vào latency. Chỉ p95 của Fixed-strong (1,46 s) là sạch.

## Điểm cần lưu ý

- **Phân phối held-out khó hơn tập xác nhận.** Ca strong-only là 15/64 (23%) so với 4/47 (9%). Classifier quá tin vào nhãn easy/medium nên gửi gần hết ca sang model rẻ. Với tập này, ngưỡng confidence 0,6 là không đủ, đó là hướng chỉnh đáng thử (có thể kết hợp nhãn difficulty và độ tin cậy cao hơn, hoặc nâng ngưỡng).
- **Fixed-strong là đối chứng mạnh nhất về chất lượng** ở cả hai tập. Trên held-out nó đắt hơn nano 5.4 khoảng 1,8 lần nhưng nhiều hơn 13 ca đạt.
- **Cài đặt gọi model trả lời chưa trùng hoàn toàn với ma trận bàn giao.** Hiệu chỉnh trên 10 ca cohort: điểm đạt trùng ma trận 6–7/10 cho mỗi model, chi phí OSS của mình bằng 45–60% con số ma trận (GPT-5.4 mini là 1,12 lần). Chi phí OSS tuyệt đối có thể bị thấp hơn thực tế. Giá GPT-5.4 mini (0,75/4,50 USD mỗi triệu token) là ước tính.
- Giá nano 5.4 (0,20/1,25 USD) suy ra từ chi phí đo trong evidence và khớp trong 2%, nhưng cần đối chiếu bảng giá chính thức.
- Dữ liệu tổng hợp tiếng Việt, hai miền. Không ngoại suy sang miền khác, ca tool hay ca rubric. 16 ca tham chiếu của bộ người dùng gửi nhỏ, cần ghép thêm khi mở rộng.
- Tập 48 đã dùng trong pilot nên chỉ là bằng chứng phụ. Kết luận chính dựa vào held-out.

## 3. Draft `medium → ưu tiên model mạnh` (tính lại từ dữ liệu đã lưu)

Draft F03 trên app test `app_f05_medium_draft_test`, không validate và không kích hoạt. Easy đi OSS 120B, medium và hard đi GPT-5.4 mini, nhãn không chắc dùng `hard`. Policy cũ khác draft đúng ở tuyến medium. Nhãn lấy từ nano 5.4 đã lưu. **Đây là phép tính lại từ ma trận câu trả lời, không phải lượt chạy qua Gateway**, không mô phỏng fallback. Hai tập đã được xem trước khi viết draft nên không còn là held-out cho draft. [Số liệu](../f05-medium-draft/offline_report.json)

| Tập / nhóm (số câu đúng) | Policy cũ | Draft | Fixed-strong |
| --- | --- | --- | --- |
| 64 ca | 42/64 | 52/64 | 55/64 |
| 64 ca, nhãn chuẩn medium | 10/13 | 10/13 | 10/13 |
| 64 ca, classifier gắn medium | 17/31 | 27/31 | 27/31 |
| 64 ca, chỉ model mạnh đúng | 1/15 | 12/15 | 15/15 |
| 48 ca | 41/48 | 41/48 | 42/48 |
| 48 ca, nhãn chuẩn medium | 7/12 | 8/12 | 9/12 |
| 48 ca, classifier gắn medium | 20/21 | 20/21 | 20/21 |
| 48 ca, chỉ model mạnh đúng | 2/4 | 3/4 | 4/4 |
| Chi phí 64 ca (USD) | 0,0164 | 0,0311 | 0,0289 |
| Chi phí 48 ca (USD) | 0,0427 | 0,0507 | 0,0504 |

- Trên 64 ca, draft hơn policy cũ 10 ca (11 cặp thắng, 1 cặp thua; hiệu +0,156, khoảng tin cậy [+0,063; +0,266]) và kém Fixed-strong 3 ca (hiệu -0,047, khoảng tin cậy [-0,109; 0]). Phần cải thiện đến từ ca classifier gắn `medium`, nhiều hơn số ca có nhãn chuẩn medium (31 so với 13).
- Trên 48 ca, draft không đổi số câu đúng.
- **Draft đắt hơn Fixed-strong ở cả hai tập** vì cộng thêm phí classifier trong khi phần lớn ca vẫn đi model mạnh. Theo số đã lưu, Fixed-strong hơn draft về cả chất lượng lẫn chi phí.
- p95 của policy cũ và draft ở tập 64 ca vẫn mang 20 giây chờ 429 của ma trận OSS, không dùng để xếp hạng.

**Lượt live một ca (26/11/2026), chạy trực tiếp qua Gateway–LiteLLM.** Prompt `attached_cu-023`, trace lưu ở PostgreSQL test. Draft đi GPT-5.4 mini (`req_8fd783b52f1d41bfb063d0cf3a14b77e`), policy cũ đi GPT-OSS 120B (`req_11cefc2cd35848fb8e0b855fbe6b938d`), Fixed-strong đi GPT-5.4 mini (`req_2518320e9bf34cd69620bbf7f245d018`). Không fallback, không lỗi provider, tổng 0,0010233 USD. Cả ba câu không đạt theo chấm tham chiếu, nên lượt này chỉ xác nhận định tuyến và trace. [Chi tiết](../../../specs/006-f05-evaluation-optimization/validation.md) · [Báo cáo live](../f05-medium-draft/live_report.json)

## Đề xuất cho Admin

1. **Không đổi classifier production.** Không ứng viên nào vượt GPT-5.4 nano v1 về chất lượng, và Qwen đắt gấp đôi.
2. **Không đưa chiến lược định tuyến hiện tại vào production dựa trên bằng chứng này.** Trên held-out nó thua Fixed-strong 13 ca (66% so với 86%), dưới mục tiêu 80%. Cần chỉnh ngưỡng hoặc prompt classifier rồi chạy lại trên một tập held-out mới (tập này đã được xem).
3. **Chưa đề xuất kích hoạt draft medium.** Số tính lại cho thấy Fixed-strong vẫn hơn về chất lượng và chi phí. Lượt live mới có một ca; cần đo trên tập mới đủ lớn trước khi kết luận.
4. **Bằng chứng còn thiếu:** Gemini cần quota không bị chặn để đo đủ nhãn; ca rubric và ca tool; manifest public 300–500 ca (RouterBench, Arena) để sang vòng sau; đối chiếu giá model trả lời với bảng giá chính thức.

Chi phí API cả vòng khoảng 0,16 USD trên trần 5 USD.
