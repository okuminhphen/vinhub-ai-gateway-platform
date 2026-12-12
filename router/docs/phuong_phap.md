# Phương pháp

Tài liệu này giải thích mô hình, các tham số, sáu nhóm hành vi, bộ đoán và cách huấn luyện của bản v3. Số liệu: [`reports/v3/ket_qua_v3.md`](../reports/v3/ket_qua_v3.md). Bản giải thích từng bước, có ví dụ tính tay, cho người mới làm quen IRT: [`irt_de_hieu.md`](irt_de_hieu.md).

## 1. Bài toán

Một gateway nhận request chat từ ứng dụng nội bộ và phải chọn một trong N model LLM để trả lời. Mục tiêu: **tốn ít tiền nhất mà xác suất trả lời đúng vẫn đạt mức yêu cầu**. Router không được gọi thử model nào (quá chậm, quá tốn), nên phải **đoán trước** từ nội dung request.

Cách thông thường là phân loại request theo chủ đề hoặc "độ khó" rồi gán cứng một model cho mỗi lớp. Cách đó có hai điểm yếu: (1) thêm model mới phải gán lại toàn bộ bảng; (2) "khó" không phải thuộc tính của riêng câu hỏi mà là quan hệ giữa câu hỏi và model. Lý thuyết đáp ứng câu hỏi (IRT) mô hình hóa đúng quan hệ đó.

## 2. Mô hình IRT 2PL đa chiều

> Bản v3: IRT 2PL đạt/trượt, fit trên 3.561 câu train của bộ viết lại đã sửa.

Với câu hỏi `i` và model `m`:

```
P(m đúng i) = σ( a_i · ( θ[m, g_i] − b_i ) ),        σ(x) = 1 / (1 + e^(−x))
θ[m, g]     = θ_chung[m] + δ[m, g]
```

| Ký hiệu | Tên | Thuộc về | Ý nghĩa | Khoảng giá trị trong dữ liệu |
|---|---|---|---|---|
| `b_i` | độ khó | câu hỏi | Mức năng lực mà tại đó model có 50 % cơ hội đúng. `b` càng lớn câu càng khó. | −1,1 … 5,6 (trung vị −0,6); câu dễ dồn ở cận dưới do prior `b ~ N(0, 2)` |
| `a_i` | độ phân biệt | câu hỏi | Độ dốc của đường cong: `a` lớn thì câu "phân loại" model rõ (model dưới `b` hầu như trượt, trên `b` hầu như đạt); `a` nhỏ thì đúng/sai gần như ngẫu nhiên với mọi model. | 0,4 … 1,8 (trung vị 1,15); prior `log a ~ N(0, 0,5)` |
| `g_i` | nhóm hành vi | câu hỏi | Một trong 6 nhóm ở mục 3. | |
| `θ_chung[m]` | năng lực chung | model | Năng lực tổng quát của model trên cùng thang với `b`. | Qwen 1,15 … Carbon 4,81 |
| `δ[m, g]` | lệch theo nhóm | model × nhóm | Model mạnh hơn hay yếu hơn mức chung của nó ở nhóm `g`. Prior `N(0, 0,5)` giữ `δ` nhỏ khi nhóm ít dữ liệu. | ví dụ Haiku: Kiến thức −1,5, Hành động +1,3 |
| `θ[m, g]` | năng lực theo nhóm | model × nhóm | Tổng hai thành phần trên; đây là số lưu trong sổ model. | |
| `P` | xác suất đúng | cặp (m, i) | Đầu ra dùng để quyết định. | 0 … 1 |
| `τ` | ngưỡng tin cậy | chế độ | Router chọn model rẻ nhất có `P ≥ τ`. | 0,50 … 0,98 (5 chế độ) |

Cách đọc một ví dụ: câu `b = 2,0`, `a = 1,5`, nhóm Suy luận. Haiku có `θ[Haiku, Suy luận] = 2,79` nên `P = σ(1,5 × 0,79) = 0,77`. Carbon có `θ = 5,05` nên `P = σ(1,5 × 3,05) = 0,99`. Ở chế độ `tiet_kiem` (τ = 0,80) Haiku không đạt, router đi tiếp theo thứ tự giá tới model đầu tiên có `P ≥ 0,80`.

Vì sao 2PL mà không phải 1PL (Rasch, `a = 1`) hay `a` theo loại con: kiểm tra chéo 10-fold giấu 10 % ô thật trên 29.767 ô train cho log-loss 0,2027 (`a` theo câu) so với 0,2042 (`a = 1`) và 0,2561 (`a` theo loại con); ECE 0,0055 so với 0,0067 và 0,0381. `a` theo câu thắng ở 10/10 fold.

Tiên nghiệm (MAP): `θ_chung ~ N(0,1)`, `δ ~ N(0, 0,5)`, `log a ~ N(0, 0,5)`, `b ~ N(0, 2)`. Tối ưu bằng L-BFGS trên toàn bộ ô. Sai số `θ` của 11 model chính từ bootstrap theo câu (B = 100): 0,05–0,14 cho trung bình 6 nhóm. Model thêm sau (Astra, và mọi model thêm bằng `add-model`) dùng xấp xỉ Laplace với `a, b` cố định.

## 3. Sáu nhóm hành vi

Nhóm không phải chủ đề (y tế, ô tô) mà là **kiểu việc model phải làm**. Một model giỏi gọi tool không nhất thiết giỏi suy luận toán, nên năng lực được tách theo nhóm. Nhóm được gán khi xây dữ liệu, theo nguồn và loại con của từng câu; bộ đoán học lại nhãn này từ nội dung request (đúng 98,99 % trên 5-fold).

| Nhóm | Model phải làm gì | Loại con (số câu) | Ví dụ request | Cách chấm chính |
|---|---|---|---|---|
| **Biến đổi** (543) | Đổi dạng của thông tin đã có, không thêm nội dung | structured 318 (văn bản → JSON theo schema), translation 171, summarization 54 | "Chuyển thông tin trong tài liệu sau thành JSON theo schema đã cho…" | json_schema, llm_judge |
| **Hành động** (615) | Quyết định gọi tool nào, với tham số gì, hay không gọi | parallel 192, single_many 138 (một lệnh, nhiều tool khả dụng), no_call 132, single_few 128, nested 25 | "Hiển thị chi tiết sản phẩm XYZ987." với danh sách tool kèm theo | tool_call (BFCL) |
| **Kiến thức** (491) | Trả lời từ kiến thức có sẵn, không có tài liệu kèm | general 212, social 164, law 115 | "Thanh niên là công dân Việt Nam từ đủ bao nhiêu tuổi…" | mcq, exact_match |
| **Suy luận** (586) | Tính toán, chứng minh, viết code, viết SQL | science_calculation 194, math 172, finance_calculation 92, coding 81, sql 47 | "Giả sử p là số nguyên tố nhỏ nhất sao cho…" | exact_match, code_tests, sql_exec |
| **Sáng tạo** (724) | Tạo văn bản mới theo yêu cầu và ràng buộc | constraints 329 (IFEval), literature 129, work_writing 116, marketing 97, conversation 53 | "Viết sơ yếu lý lịch cho một học sinh mới tốt nghiệp… đúng 3 đoạn, không dùng dấu phẩy" | ifeval, llm_judge |
| **Đọc** (906) | Tìm và dùng thông tin trong tài liệu kèm theo | rag 389, extraction 173, classification 156, finance_reading 95, legal_reading 93 | "Tài liệu: … Câu hỏi: …" | llm_judge, exact_match, mcq |

Năng lực theo nhóm cho thấy vì sao cần tách: trên bản fit cuối, Haiku có `θ` Hành động 3,96 (ngang Sonnet) nhưng Kiến thức chỉ 1,12 (thấp nhất trừ Qwen); Flash-Lite có Đọc 3,11 nhưng Suy luận 1,05; Sol đứng đầu Sáng tạo (4,99) nhưng thấp hơn Hydrogen ở Hành động. Một `θ` duy nhất cho mỗi model sẽ che mất các chênh lệch này.

Khi dự đoán, router không chốt cứng một nhóm mà trộn mềm:

```
P_raw[m] = Σ_g  p_group[g] · σ( a · (θ[m, g] − b) )
P[m]     = isotonic( P_raw[m] )
```

`p_group` là xác suất bộ đoán gán cho từng nhóm; `isotonic` là hàm hiệu chỉnh đơn điệu fit trên dữ liệu out-of-fold để `P` khớp tần suất đúng thực tế (ECE 0,0018).

## 4. Bộ đoán: từ request ra (a, b, nhóm)

Với request chưa từng thấy, không có đáp án của model nào, nên `(a, b, g)` phải được **đoán từ nội dung**.

```
request ─► văn bản B1 (system + user + tools + schema nối lại, cắt 512 token đầu)
        ─► multilingual-e5-small → vector 384 chiều (mean pooling, chuẩn hóa L2)
        ─► PCA-64
        ─► nối với 24 đặc trưng số đã chuẩn hóa
        ─► 3 LightGBM: p_group (6 lớp) · b · log a (clip ±2,5)
```

24 đặc trưng số, chỉ lấy từ nội dung request chuẩn OpenAI: độ dài ký tự/token/từ, phần vượt 512 token, số tool và tham số tool, tỉ lệ dấu tiếng Việt, code fence, LaTeX, tỉ lệ chữ số/chữ hoa/dấu câu, URL, ngoặc JSON, dấu hỏi, gạch đầu dòng. Không dùng metadata (`domain`, `use_case`): request thật không có các trường này.

Nhãn để train: `(a, b, g)` từ fit IRT **chỉ trên câu train**. Đánh giá OOF: 5 fold theo `group_id` (hai bản Việt/Anh của cùng nội dung luôn cùng fold), IRT fit riêng từng fold, đo trên 1.988 câu train có đủ 12 ô thật. Test 304 câu chỉ dùng để đo, không dùng để chọn cấu hình.

**Cấu hình v3**: e5-small, B1 512 token, 24 đặc trưng, LightGBM trên PCA-64, hiệu chỉnh isotonic. OOF: log-loss 0,280, ECE 0,003. Đúng nhóm: test 87,8 %, 480 câu tự nhiên 62,9 %.

## 5. Quy tắc chọn và 5 chế độ

1. Tính `P[m]` cho mọi model đang bật.
2. Loại model vi phạm ràng buộc cứng của request (hãng không cho phép, không có trong `candidates`, vượt trần tiền hoặc trễ).
3. Quy tắc mặc định **λ**: chọn model có `P[m] − λ × giá_ước_tính[m] / giá_tham_chiếu` lớn nhất. Giá ước tính theo từng câu = token vào × giá vào + token ra trung bình theo (model, nhóm) × giá ra. `dam_bao_cao` chỉ xét model có `P ≥ 0,975`.
4. Quy tắc **ngưỡng** (gửi `tau` hoặc `selection_rule: threshold`): model rẻ nhất có `P ≥ τ`; không có thì `P` cao nhất.
5. `fallback_chain`: các model còn lại, cho gateway thử tiếp khi gọi lỗi.

5 mức chọn trên OOF (`scripts/v3/chia_muc.py`): `sieu_tiet_kiem` tốn bằng model rẻ nhất (Haiku), `dam_bao_cao` đúng nhiều nhất trên OOF, 3 mức giữa chia đều tiền theo thang log; τ tốn bằng λ cùng chế độ. Kết quả qua dịch vụ trên 304 câu test, request không metadata (100 % tiền = dùng Carbon cho mọi câu; Haiku một mình 90,1 % / 1,7 %; Carbon 98,4 % / 100 %; Neon, Opus 98,7 % / 82–86 %):

| Chế độ | τ | λ | % đúng (test) | % tiền so với Carbon |
|---|---|---|---|---|
| sieu_tiet_kiem | 0,05 | 33,66 | 92,4 | 1,6 |
| tiet_kiem | 0,65 | 1,724 | 95,1 | 3,2 |
| can_bang | 0,815 | 0,4029 | 96,4 | 8,7 |
| dam_bao | 0,922 | 0,1260 | 96,7 | 17,8 |
| dam_bao_cao | 0,975 | 14,53 (sàn 0,975) | 98,4 | 46,7 |

Client vẫn đặt được `τ` bất kỳ.

## 6. Thêm model mới không train lại

Bộ đoán chỉ học về **câu hỏi**. Model mới chỉ cần một hàng `θ[m, ·]`, ước lượng bằng MAP với `a, b` cố định trên ~330 câu mốc trải đều 6 nhóm × độ khó. Đây chính là cách Astra được đưa vào (1.083 ô, SD 0,34) trước khi có đủ dữ liệu để fit chung. Quy trình và lệnh: [`them_model_moi.md`](them_model_moi.md).

## 7. Giới hạn của phương pháp

- Giả định IRT: mọi model có đường cong đáp ứng cùng dạng (đơn điệu theo `θ − b`). Model có hồ sơ lạ (giỏi câu khó, trượt câu dễ do định dạng) sẽ có SD `θ` cao; gate chặn ở 0,35.
- Bộ đoán nhìn 512 token đầu; tài liệu rất dài chỉ được phản ánh qua đặc trưng độ dài.
- Nhãn nhóm gán theo nguồn dữ liệu, không phải chú thích tay từng câu; bộ đoán học lại được 99 % nên nhiễu nhãn nhỏ.
- `θ` cố định theo thời gian; model hãng cập nhật âm thầm thì cần fit lại bằng `add-model` trên cùng câu mốc.

## 8. Báo cáo

| File | Nội dung |
|---|---|
| `reports/v3/ket_qua_v3.md` | Kết quả v3 |
| `reports/v3/fit_irt.md` | Fit IRT 2PL trên bộ viết lại |
| `reports/v3/soat_gia.md` | Soát giá 12 model |
| `reports/v3/soat_ban_viet_lai.md` | Soát và sửa bộ viết lại (bản 2 → bản 3) |
