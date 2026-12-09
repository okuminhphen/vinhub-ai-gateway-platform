# Plan thử nghiệm: chọn lõi định tuyến (Jev, Jev cải tiến, hay dự đoán P(đúng)/IRT)

Soạn 07/12/2026. Trạng thái: chờ Phụng đọc và chốt các mục ở phần 7 trước khi chạy.

## 1. Câu hỏi cần trả lời

Trên cùng một tập câu hỏi và cùng nhóm model, lõi định tuyến nào chọn model tốt hơn random ở cùng mức chi phí?

Ba ứng viên:

- **Jev hiện tại** (`develop`): LLM ngoài chọn zero-shot từ mô tả model.
- **Jev cải tiến**: cùng dịch vụ, đổi dữ liệu đưa vào và câu hỏi.
- **Dự đoán P(đúng) theo từng model**: bản tối thiểu là logistic trên embedding; bản đầy đủ là IRT router v1 của Kiên (`origin/feature/irt-router-v1`).

Không nằm trong đợt này: request có tool. Gateway chưa nhận trường `tools`, nên phần đó cần một đợt riêng (mục 8).

## 2. Số nền đã có (đo 07/12, không tốn tiền)

Nguồn: các file `fixed_cheap.jsonl`, `fixed_strong.jsonl`, `jev_balanced.jsonl` trong worktree
`C:\Users\FPT\.gemini\antigravity\worktrees\P-135\dynamic_jev_benchmark_architecture\eval\results\jev-public-benchmark`.
Các file này chưa được commit; chỉ `REPORT.md`, `report.json`, `profile.json` có trên `develop`.

Cặp model: Flash-Lite 3.5 (rẻ) và GPT-5.4 low (mạnh).

| Tập | Số ca | Rẻ đúng | Mạnh đúng | Rẻ sai | Chỉ mạnh cứu được | AUC Jev (rẻ sai) | AUC Jev (mạnh cứu được) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| MMLU-Pro dev | 120 | 97 | 104 | 23 | 7 | 0,60 | 0,64 |
| MMLU-Pro public-test | 300 | 241 | 255 | 59 | 26 | 0,49 | 0,58 |
| MATH-500 dev | 100 | 81 | 83 | 19 | 6 | 0,62 | 0,52 |
| HumanEval+ dev | 44 | 42 | 42 | 2 | 0 | 0,36 | không tính được |
| HumanEval+ public-test | 120 | 105 | 109 | 15 | 6 | 0,68 | 0,60 |
| **Gộp** | **684** | **566** | **593** | **118** | **45** | **0,52** | **0,56** |

AUC ở đây đo việc điểm "xác suất chọn model mạnh" của Jev có xếp các ca cần model mạnh lên trên hay không; 0,50 là ngang đoán mò.

Ba điều rút ra:

- **Điểm của Jev gần như không mang tín hiệu.** AUC gộp 0,52 và 0,56. Với 45 ca dương, sai số chuẩn khoảng 0,045, nên 0,56 chưa khác 0,50 một cách có ý nghĩa.
- **Chỉ chỉnh ngưỡng trên điểm hiện tại sẽ không giúp gì.** Muốn Jev tốt hơn phải đổi chính điểm số, tức đổi dữ liệu đưa vào hoặc câu hỏi.
- **Dư địa của cặp model này nhỏ.** Chỉ 45/684 ca (6,6%) là model mạnh cứu được. Router hoàn hảo cũng chỉ thêm 6,6 điểm, nên phép đo yếu về mặt thống kê.

MATH-500 public-test (400 ca) đã chạy dở: 134 ca có đủ hai model, trong đó 56 lượt lỗi provider, phần lớn ở model rẻ. Chưa dùng được.

## 3. Chỉ số và luật quyết định (chốt trước khi chạy)

Chia tập: dev = 264 ca (44 ca rẻ sai, 13 ca mạnh cứu được); test = 420 ca public-test (74 và 32).

- **M1, xếp hạng (chỉ số chính):** AUC của điểm router so với nhãn "model rẻ sai", tính trong từng tập rồi lấy trung bình theo số ca, kèm khoảng tin cậy bootstrap 95%. Đạt khi cận dưới > 0,50 trên test.
- **M2, quyết định:** chọn ngưỡng trên dev, áp một lần trên test. Lấy số ca đúng của router trừ số ca đúng kỳ vọng của random có cùng tỷ lệ gọi model mạnh, bootstrap theo cặp. Đạt khi cận dưới > 0.
- **M3, vận hành:** đường cong chi phí–chất lượng khi quét ngưỡng, tổng chi phí gồm cả phí router, p50/p95 độ trễ.
- **Đối chứng bắt buộc:** luôn rẻ, luôn mạnh, random, oracle, và một router "ngây thơ" chỉ biết tên tập/chủ đề (để biết phần AUC nào chỉ do tỷ lệ sai khác nhau giữa các tập).

Luật chốt:

1. Ứng viên đạt cả M1 và M2 thì đủ điều kiện làm mặc định.
2. Nhiều ứng viên đạt: chọn M3 tốt hơn; nếu chênh nằm trong khoảng tin cậy thì chọn cái vận hành đơn giản hơn.
3. Không ứng viên nào đạt: kết luận "luôn dùng model rẻ" cho cặp này, ghi rõ là "chưa chứng minh được" chứ không phải "chắc chắn vô dụng", vì test chỉ có 32 ca model mạnh cứu được.

## 4. Các bước

### Bước 1 — Bản tối thiểu của "dự đoán P(đúng)" trên dữ liệu sẵn có

- Việc: embedding 684 câu hỏi (`text-embedding-3-small`), huấn luyện logistic dự đoán "model rẻ sai" trên dev, chấm trên test. Thêm một lượt kiểm tra chéo 5 phần trên cả 684 ca để giảm nhiễu do dev nhỏ.
- Chi phí: dưới 0,01 USD. Không gọi model sinh, không gọi Jev.
- Kết quả cần có: M1, M2, M3 của logistic và của router "ngây thơ", đặt cạnh số nền của Jev ở mục 2.
- Ý nghĩa: nếu logistic trên 264 ca đã vượt Jev thì hướng học từ dữ liệu có cơ sở trên chính cặp model của nhóm.

### Bước 2 — Ba biến thể Jev

- **J1, thêm số đo thật:** ghi tỷ lệ đúng theo chủ đề của từng model vào phần mô tả gửi cho Jev. Số này chỉ lấy từ dev, không lấy từ test.
- **J2, đổi câu hỏi:** hỏi nhị phân "model rẻ có trả lời đúng câu này không?", lấy xác suất làm điểm.
- **J3:** J1 và J2 cùng lúc.
- Cách chạy: phát lại trên ma trận đã có, chỉ gọi Jev. Chạy cả ba trên dev, chọn biến thể có M1 cao nhất, rồi chạy một lần trên test.
- Chi phí: 264 × 3 + 420 = 1.212 lượt Jev, khoảng 0,06 USD theo đơn giá đã đo (0,0000523 USD/lượt).
- Cần sửa: runner `eval/run_jev_public_benchmark.py` và `decision_builder.py` phải nhận biến thể qua tham số, không đổi hành vi mặc định của gateway.

### Bước 3 — IRT router v1 của Kiên

Không phát lại được trên ma trận hiện có, vì IRT chỉ biết 10 model của nó và không có Flash-Lite 3.5 hay GPT-5.4. Cần Kiên cung cấp:

1. Ma trận câu trả lời (model × câu hỏi) đã dùng để ước lượng θ, và nguồn dữ liệu.
2. Cách chia train/test; tập nào dịch vụ router chưa từng thấy.
3. Mã và dữ liệu huấn luyện của `router-v1-deploy`, đặc biệt phần đoán độ khó cho câu hỏi mới.
4. Dịch vụ router chạy được ở máy thử (cổng 8090).

Khi có đủ: gọi `/route` trên tập test của Kiên, quét τ, tính M1–M3 cùng các nhánh đối chứng. Chạy Jev (bản tốt nhất ở bước 2) trên cùng tập và cùng 10 model để so trực tiếp. Chi phí chỉ gồm phí Jev nếu ma trận đã có.

Nếu Kiên không có tập test tách riêng: phải thu câu trả lời mới của vài model trong nhóm 10 trên 684 ca của nhóm. Việc này cần key `LLM_GATEWAY` và ngân sách riêng, ước tính sau khi biết giá thật.

### Bước 4 — Bảng tổng hợp và chốt

Một bảng duy nhất: mỗi dòng một router, các cột M1, M2, tổng chi phí, p50/p95, kèm khoảng tin cậy. Áp luật ở mục 3.

## 5. Ngân sách đề xuất

| Hạng mục | Ước tính | Trần đề xuất |
| --- | ---: | ---: |
| Bước 1 (embedding) | < 0,01 USD | 0,02 USD |
| Bước 2 (Jev) | ~0,06 USD | 0,15 USD |
| Bước 3 (IRT) | chưa rõ, chờ Kiên | chốt sau |
| **Bước 1 + 2** | **~0,07 USD** | **0,20 USD** |

Tùy chọn, chưa khuyến nghị: chạy nốt MATH-500 public-test để có tập test mới hoàn toàn. Theo giá của 100 ca dev (1,02 USD cho hai model), 400 ca tốn khoảng 4 USD.

## 6. Rủi ro của phép đo

- **Ít ca dương.** Test có 32 ca model mạnh cứu được. Chỉ phát hiện được router tốt rõ rệt; hai router gần nhau sẽ không phân biệt được.
- **Tập test không còn mới với Jev.** Jev zero-shot đã chạy trên public-test một lần. Vì không ai chỉnh Jev theo tập đó nên chấp nhận được, nhưng phải ghi rõ trong báo cáo.
- **Benchmark là hỏi đáp một lượt.** Kết quả không nói gì về request có tool hay hội thoại nhiều lượt.
- **Hai nhóm model khác nhau.** Bước 1–2 chạy trên cặp cũ, bước 3 trên 10 model mới. Chỉ so trực tiếp Jev với IRT ở bước 3.

## 7. Cần Phụng chốt trước khi bắt đầu

1. Duyệt trần 0,20 USD cho bước 1 và 2.
2. Ai viết script: Claude tự làm phần phân tích chỉ đọc (bước 1), hay vẫn soạn prompt giao Codex như mọi khi. Bước 2 có sửa runner nên theo quy ước hiện tại là việc của Codex.
3. Nhắn Kiên bốn yêu cầu ở bước 3.
4. Có giữ luật chốt ở mục 3 không, hay muốn thêm điều kiện G-Core.
5. Có commit các file `.jsonl` ở mục 2 vào repo không. Hiện chúng chỉ nằm trong một worktree, mất worktree là mất dữ liệu nền.

## 8. Việc để sau

- Gateway nhận và chuyển tiếp `tools`, `tool_choice`, `response_format`; router nhận cả request thay vì message cuối.
- Bộ dữ liệu tool-calling chấm theo tên tool và tham số (BFCL, τ-bench, Spider/BIRD, cộng các ca tool trong `eval/datasets/routing_pilot`).
- Thử kiểu "gọi model rẻ trước, kiểm tra, sai mới gọi model mạnh" cho request có tool.
