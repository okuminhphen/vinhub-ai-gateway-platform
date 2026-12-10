# Vì sao nhóm đổi cách định tuyến hai lần: classifier LLM → Jev → router IRT

> Tài liệu cho giám khảo và mentor. Đọc mục 1 trong 30 giây; các mục sau là bằng chứng chi tiết. Mọi số liệu đều có link tới báo cáo gốc trong repo.

## 1. Tóm tắt

| Giai đoạn | Cách chọn model cho `model=auto` | Vì sao bỏ / vì sao giữ |
| --- | --- | --- |
| **① Classifier LLM** (đến 05/12/2026) | Gọi một LLM nhỏ (GPT-5.4 nano) để gắn nhãn độ khó easy/medium/hard, rồi luật policy đổi nhãn thành model | **Bỏ.** Trên held-out, không cách nào vừa rẻ hơn vừa đúng hơn việc luôn dùng một model rẻ tốt. Classifier phải đi tuyến an toàn ở 52% ca và thêm một lượt gọi LLM vào mỗi request. |
| **② Jev** (06/12 – 09/12) | Gửi hội thoại sang API Jev của TypeSafe (bên thứ ba), nhận xác suất phù hợp của từng model | **Bỏ.** Qua cổng G-Core 5/5 tập, nhưng trên 684 câu chỉ đúng hơn luôn dùng Flash-Lite **2 câu** mà tốn **1,8 lần** tiền. Prompt rời hạ tầng của nhóm, quyết định là hộp đen của bên ngoài. |
| **③ Router IRT v3** (từ 10/12, đang chạy) | Dịch vụ router nhóm tự huấn luyện, chạy trong hạ tầng của nhóm, đoán xác suất từng model trả lời đúng rồi cân với giá | **Giữ.** Ở cùng mức tiền, router đúng hơn model rẻ nhất (Haiku) **7/304 câu** và hơn DeepSeek **6/304 câu**. Chế độ mặc định đúng **96,4%** với **8,7%** chi phí model mạnh. Prompt không ra ngoài ở bước chọn model. |

**Bài học chính:** "qua cổng G-Core" chưa đủ. Câu hỏi đúng là *router có hơn việc luôn dùng model rẻ, ở cùng mức tiền, không*. Hai giai đoạn đầu trả lời "không"; router IRT trả lời "có".

## 2. Cách đọc số liệu

| Thuật ngữ | Nghĩa |
| --- | --- |
| **Fixed-cheap / Fixed-strong** | Luôn dùng một model rẻ / một model mạnh cho mọi câu. Đây là hai mốc router phải vượt. |
| **Random cùng tỷ lệ** | Gửi ngẫu nhiên sang model mạnh với đúng tỷ lệ router đã gửi. Router không hơn random thì router không "biết" câu nào khó. |
| **Oracle** | Biết trước đáp án nên luôn chọn model rẻ nhất làm đúng. Trần lý thuyết, không đạt được. |
| **G-Core** | Ngưỡng của đề: chất lượng giảm tối đa 5 điểm và chi phí tối đa 70% so với model mạnh. |
| **% chi phí** | Tổng tiền của chiến lược chia cho tổng tiền khi luôn dùng model mạnh (giai đoạn ③ lấy Gemini 4 Carbon làm mốc). |

Ba giai đoạn đo trên **ba bộ dữ liệu khác nhau**, nên không so trực tiếp con số % đúng giữa các giai đoạn. So **trong từng giai đoạn**: router so với model rẻ và random trên cùng bộ câu.

## 3. Giai đoạn ①: classifier LLM theo độ khó

**Cách làm.** Mỗi request gọi GPT-5.4 nano với prompt classifier để nhận `difficulty` và `confidence`. Easy/medium đi model rẻ, hard hoặc confidence dưới 0,70 đi model mạnh (tuyến an toàn).

**Phép đo.** Dữ liệu IT Helpdesk và CSKH tự xây, so 7 chiến lược trên held-out đã niêm phong (khóa cấu hình bằng SHA-256 trước khi chạy).

**Lượt 1: GPT-6 Luna (rẻ) / GPT-5.4 (mạnh), 116 câu** · [báo cáo gốc](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md)

| Chiến lược | Đúng | % chi phí so với GPT-5.4 | Ghi chú |
| --- | ---: | ---: | --- |
| **Luôn dùng Luna** | **105/116** | **3,8%** | Rẻ nhất, nằm trên biên Pareto |
| Luôn dùng GPT-5.4 | 109/116 | 100% | |
| Luật cố định (rules) | 106/116 | 62,5% | Hơn Luna 1 câu, tốn gấp 16 lần |
| **Classifier production (nano)** | **106/116** | **101,2%** | Đi tuyến an toàn **51,7%** ca, đắt hơn cả luôn dùng GPT-5.4 |
| Classifier tốt nhất (Luna v4) | 106/116 | 55,7% | Thiếu số đo phí ở 2 ca |
| kNN trên embedding | 103/116 | 7,8% | Kém Luna |
| Oracle | 113/116 | 10,7% | Trần lý thuyết |

**Lượt 2: Gemini Flash-Lite (rẻ) / GPT-5.4 (mạnh), 100 câu** · [báo cáo gốc](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md)

| Chiến lược | Đúng | % chi phí | p95 (ms) | Kết quả G-Core |
| --- | ---: | ---: | ---: | --- |
| Luôn dùng Flash-Lite | 70/100 | 14,5% | 1.719 | Trượt (chất lượng) |
| Luôn dùng GPT-5.4 | 88/100 | 100% | 3.843 | Mốc |
| Luật cố định | 87/100 | 79,8% | 3.843 | Trượt (chi phí) |
| **Classifier production** | **87/100** | thiếu số đo 1 ca | **6.062** | Không kết luận được |
| kNN trên embedding | 76/100 | 35,8% | 4.984 | Trượt |
| Oracle | 91/100 | 54,7% | 6.265 | Đạt |

**Vì sao bỏ**
- **Không hơn model rẻ tốt.** Với Luna, không router nào vừa rẻ hơn vừa đúng hơn luôn dùng Luna (105/116 với 3,8% phí).
- **Classifier không chắc chắn.** Bản production phải đi tuyến an toàn ở hơn nửa số ca, nên tốn bằng luôn dùng model mạnh. Ở lượt pilot 48 câu, nhãn độ khó chỉ khớp nhãn thật **23–25/48** câu. [Bằng chứng](../../eval/handoff/README.md#kết-quả-đã-có)
- **Thêm một lượt gọi LLM vào mỗi request.** p95 của classifier là 6.062 ms, chậm hơn cả luôn dùng GPT-5.4 (3.843 ms). Lượt phụ này còn tốn phí và có thể lỗi 429.
- **Chưa có router nào đạt G-Core** ở lượt 2.

## 4. Giai đoạn ②: Jev (API của TypeSafe)

**Vì sao thử.** Jev là router đã huấn luyện sẵn: không phải tự gắn nhãn độ khó, không gọi thêm LLM, độ trễ thấp (p50 203 ms), phí khoảng 0,05 USD cho 1.000 request.

**Phép đo.** Ba bộ công khai MMLU-Pro, MATH-500, HumanEval+, chạy live 684 câu, model rẻ Gemini 3.5 Flash-Lite, model mạnh GPT-5.4. [Báo cáo gốc](../../eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) · [tổng hợp](evaluation-metrics.md#lịch-sử-router-jev-0607122026-không-còn-chạy)

| Tập | Số câu | Luôn Flash-Lite | Jev | Random cùng tỷ lệ | Luôn GPT-5.4 | Phí Jev / phí Flash-Lite | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| MMLU-Pro dev | 120 | 80,8% | 81,7% (**+1 câu**) | 81,1% | 86,7% | 1,75× | Đạt |
| MMLU-Pro public-test | 300 | 80,3% | 81,0% (**+2 câu**) | 80,5% | 85,0% | 1,90× | Đạt |
| MATH-500 dev | 100 | 81,0% | 80,0% (**−1 câu**) | 81,3% | 83,0% | 2,24× | Đạt |
| HumanEval+ dev | 44 | 95,5% | 95,5% (**0**) | 95,5% | 95,5% | 1,33× | Đạt |
| HumanEval+ public-test | 120 | 87,5% | 87,5% (**0**) | 87,5% | 90,8% | 1,18× | Đạt |
| **Cộng** | **684** | **566 câu** | **568 câu (+2)** | | **593 câu** | **1,82×** | **5/5** |

**Vì sao bỏ**
- **Qua G-Core nhưng không đáng tiền.** Cộng cả 684 câu, Jev đúng hơn luôn dùng Flash-Lite đúng **2 câu** mà tốn **1,82 lần** tiền. Trên MATH-500, Jev còn kém Flash-Lite 1 câu. Mentor chỉ ra điểm này ngày 07/12 (L135-4).
- **Gần như không khác random.** Trên MMLU-Pro public-test, Jev chỉ gửi 3,7% câu sang GPT-5.4; random với cùng tỷ lệ đúng 80,5% so với 81,0% của Jev. Jev bỏ sót 23/300 câu mà chỉ GPT-5.4 làm đúng.
- **Prompt rời hạ tầng của nhóm.** Bước chọn model gửi hội thoại sang TypeSafe, kể cả với app đã tắt quyền gửi ra ngoài. Lỗi P0 mentor nêu (L135-1) đã sửa bằng che PII (PR #136), nhưng nội dung vẫn đi ra bên thứ ba.
- **Phần AI cốt lõi là hộp đen của bên ngoài.** Nhóm không giải thích hay sửa được vì sao Jev chọn một model, và dễ bị xem là lớp bọc quanh API (L135-8).
- **Chỉ đo trên đề học thuật**, chưa có dữ liệu giống ứng dụng doanh nghiệp (L135-12).

## 5. Giai đoạn ③: router IRT v3 (đang chạy)

**Cách làm.** Dịch vụ trong thư mục [`router/`](../../router/README.md), chạy cạnh backend:
1. Nhúng câu hỏi bằng `multilingual-e5-small` (chạy trên CPU, không gọi API).
2. LightGBM đoán nhóm câu, độ khó và độ phân biệt; ghép với năng lực từng model theo nhóm bằng mô hình IRT 2PL, ra **P = xác suất model trả lời đúng**.
3. Chọn model có **P − λ × giá** lớn nhất. λ lớn thì tiết kiệm, λ nhỏ thì ưu tiên chất lượng; Routing Policy chọn chế độ.

**Phép đo.** 3.865 request dạng ứng dụng doanh nghiệp (có system prompt, tài liệu RAG, gọi tool, JSON), 69% tiếng Việt, theo ngành y tế, ô tô, bất động sản và CSKH. Cả 12 model đều trả lời và được chấm mọi câu. Đo trên 304 câu test qua chính dịch vụ router. [Báo cáo gốc](../../router/docs/v3/ket_qua_v3.md) · [bảng đầy đủ](../../router/docs/v3/bang_ket_qua.html) · [chi tiết](evaluation-metrics.md#router-irt-v3-đang-chạy)

**5 chế độ của router**

| Chế độ | Đúng | % chi phí so với Carbon |
| --- | ---: | ---: |
| Siêu tiết kiệm | 92,4% | 1,6% |
| Tiết kiệm | 95,1% | 3,2% |
| **Cân bằng (mặc định)** | **96,4%** | **8,7%** |
| Đảm bảo | 96,7% | 17,8% |
| Đảm bảo cao | 98,4% | 46,7% |

**So với luôn dùng một model, ở cùng mức tiền** (câu hỏi mà Jev không trả lời được)

| Luôn dùng model | Model đúng | % chi phí | Router đúng ở cùng mức tiền | Chênh |
| --- | ---: | ---: | ---: | ---: |
| Claude Haiku 5.5 (rẻ nhất) | 90,1% | 1,7% | 92,4% | **+2,3 điểm (+7 câu)** |
| GPT-5.6 Luna | 92,8% | 5,1% | 96,1% | **+3,3 điểm** |
| Gemini 3.1 Flash-Lite | 84,9% | 7,7% | 96,4% | **+11,5 điểm** |
| DeepSeek V4 Flash | 94,4% | 8,4% | 96,4% | **+2,0 điểm (+6 câu)** |
| Claude Sonnet 5.5 | 95,7% | 39,9% | 98,4% | +2,6 điểm |
| Gemini 4 Hydrogen | 97,7% | 28,9% | 97,4% | −0,3 điểm (ngang) |
| Gemini 4 Carbon (mốc) | 98,4% | 100% | 98,4% | 0 |

**Vì sao giữ**
- **Hơn model rẻ ở cùng mức tiền.** Ở vùng rẻ, router đúng hơn mọi model đơn cùng giá; ở vùng đắt, router ngang model mạnh nhưng không hơn.
- **Đạt G-Core thoải mái.** Chế độ cân bằng giảm 2,0 điểm so với Carbon và chỉ tốn 8,7% chi phí.
- **Prompt không rời hạ tầng ở bước chọn model.** Gateway vẫn che PII trước khi gửi router, phòng khi router chạy ở máy khác.
- **Không tốn phí API cho bước chọn model.** Router chạy trên CPU, không gọi LLM.
- **Nhóm làm chủ và giải thích được.** Dữ liệu, huấn luyện, hiệu chỉnh và dịch vụ đều nằm trong repo. Mỗi quyết định có xác suất đúng của từng model và giá, ghi vào trace.

## 6. Ba giai đoạn cạnh nhau

| Tiêu chí | ① Classifier LLM | ② Jev | ③ Router IRT v3 |
| --- | --- | --- | --- |
| Hơn model rẻ ở cùng mức tiền? | Không (Luna 105/116 với 3,8% phí) | Không (+2/684 câu với 1,82× phí) | **Có** (+7/304 so với Haiku, +6/304 so với DeepSeek) |
| Đạt G-Core? | Chưa có lượt đạt | Đạt 5/5 tập | Đạt (−2,0 điểm, 8,7% phí) |
| Prompt ra bên thứ ba ở bước chọn model? | Có (gọi LLM của hãng) | Có (TypeSafe) | **Không** |
| Thêm gì vào mỗi request | Một lượt gọi LLM, p95 tới 6 s | Một lượt gọi API, p50 203 ms | Một lượt gọi dịch vụ nội bộ trên CPU |
| Phí bước chọn model | Phí token của classifier | ~0,05 USD / 1.000 request | 0 USD phí API (tốn máy chủ ~2 GB RAM) |
| Dữ liệu đo | IT Helpdesk, CSKH (216 câu held-out) | Đề học thuật công khai (684 câu) | Request dạng doanh nghiệp, 69% tiếng Việt (304 câu test) |
| Ai làm chủ quyết định | Prompt của nhóm, nhãn do LLM ngoài gán | Bên thứ ba (hộp đen) | **Nhóm** |

## 7. Giới hạn, nói thẳng

- **Ba giai đoạn đo trên ba bộ dữ liệu khác nhau.** Không nên đọc "IRT 96,4% > Jev 81%"; chỉ so router với model rẻ trong cùng bộ.
- **Tập test của router IRT cùng nguồn với tập huấn luyện** và chỉ giữ câu có ít nhất một model làm đúng, nên % đúng cao hơn lưu lượng thật.
- **Router phân nhóm câu hỏi tự nhiên kém hơn** câu trong bộ dữ liệu: 62,9% so với 87,8%. Độ khó đoán được tương quan 0,43 với độ khó thật; câu khó hay bị đoán dễ hơn.
- **Chưa có khoảng tin cậy** cho các chênh của router IRT. Với 304 câu, mỗi câu là 0,33 điểm; chênh dưới 1 điểm nằm trong sai số. Chênh +7 câu so với Haiku là tín hiệu, chưa phải kết luận thống kê chắc chắn.
- **Chưa đo đầu cuối trên lưu lượng thật** và chưa đo độ trễ bước chọn model của router IRT trong báo cáo.
- **Router không tự học thêm.** Thêm model mới phải đo năng lực model đó rồi đăng ký vào router ([hướng dẫn](../../router/docs/them_model_moi.md)).

## 8. Câu hỏi giám khảo hay hỏi

**Sao không đo cả ba trên cùng một bộ?** Mỗi lần đổi, nhóm xây bộ đo sát hơn với bài toán: từ helpdesk tự soạn, sang đề công khai để so được với bên ngoài, rồi sang request doanh nghiệp tiếng Việt có tool và RAG. Nhóm chưa chạy Jev trên bộ request doanh nghiệp mới; đây là khoảng trống của phép so sánh, nên tài liệu chỉ so router với model rẻ trong từng bộ.

**Router IRT hỏng thì sao?** Gateway chờ tối đa 2 giây. Router lỗi hoặc trả model lạ thì Gateway dùng `ROUTER_DEFAULT_MODEL`, rồi xếp các model còn lại theo giá và độ trễ; request không bị chặn. Model được chọn lỗi khi gọi thì Gateway thử model kế tiếp trong chuỗi của router.

**Vì sao không dùng luôn một model rẻ cho đơn giản?** Ở giai đoạn ① đó đúng là lựa chọn tốt nhất (Luna). Với 12 model và request doanh nghiệp, router IRT đúng hơn mọi model rẻ ở cùng mức tiền, nên router mới đáng dùng.

**Ai quyết định chế độ?** Platform Admin chọn chiến lược trong Routing Policy của từng app (tiết kiệm, cân bằng, ưu tiên chất lượng), có lý do và audit khi kích hoạt.

## Nguồn

- Giai đoạn ①: [held-out lượt 1](../../eval/results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md) · [held-out lượt 2](../../eval/results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [bàn giao eval](../../eval/handoff/README.md)
- Giai đoạn ②: [5 báo cáo Jev](../../eval/results/jev-public-benchmark/) · [Evaluation Metrics, phần lịch sử](evaluation-metrics.md#lịch-sử-router-jev-0607122026-không-còn-chạy)
- Giai đoạn ③: [kết quả router v3](../../router/docs/v3/ket_qua_v3.md) · [dữ liệu](../../router/docs/du_lieu.md) · [phương pháp](../../router/docs/phuong_phap.md)
- Quyết định: [ADR 001](../adr/001-irt-router-thay-jev.md) · [lịch sử thay đổi định tuyến](../ROUTING_MIGRATION.md) · [kiến trúc định tuyến](../architecture_diagram.md#định-tuyến-bằng-router-irt)
