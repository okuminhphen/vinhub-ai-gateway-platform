# IRT của router, giải thích từng bước

Dành cho người cần hiểu router chọn model thế nào nhưng chưa quen mô hình IRT. Tài liệu chỉ nói về mô hình: các con số θ, δ, a, b là gì, ghép thành xác suất ra sao, lấy từ dữ liệu thế nào, tin được tới đâu và router dùng chúng thế nào. Phần thu thập dữ liệu và chấm điểm xem [`du_lieu.md`](du_lieu.md) và [`bo_cham.md`](bo_cham.md); bản kỹ thuật gọn xem [`phuong_phap.md`](phuong_phap.md).

**Số liệu:** bản fit v3 đang chạy, `artifacts/predictor/v3/irt_params.json` (12 model, 3.561 câu train). Mọi bảng số tính bằng [`training/v3/so_lieu_irt_de_hieu.py`](../training/v3/so_lieu_irt_de_hieu.py); fit lại thì chạy lại script để cập nhật. Xác suất trong tài liệu là xác suất IRT gốc từ (a, b) đã fit của câu train. Khi chạy, router dùng (a, b, nhóm) do bộ đoán đoán từ nội dung rồi hiệu chỉnh thêm (Mục 9), nên con số có thể lệch đôi chút.

## 0. Đọc nhanh trong 2 phút

1. **Mục tiêu:** với một câu hỏi mới và một model, đoán xác suất model làm đúng. Router dùng xác suất này để chọn model rẻ mà vẫn đủ chắc làm đúng.
2. **Mỗi model có 7 con số:** 1 số θ chung (giỏi tổng thể cỡ nào) và 6 số δ (lệch thêm bao nhiêu ở từng nhóm việc). Năng lực ở một nhóm là `θ nhóm = θ chung + δ nhóm`. Ví dụ Claude Haiku 5.5: θ chung 2,61; ở nhóm Hành động δ = +1,35, nên θ Hành động = 3,95.
3. **Mỗi câu hỏi có 3 thứ:** nhóm việc g (Đọc, Biến đổi, …), độ khó b và độ phân biệt a.
4. **Công thức:** lấy θ của model ở đúng nhóm của câu, trừ b, nhân a, đưa qua hàm sigmoid: `P = σ(a · (θ − b))`. Khi θ = b thì P = 50%; θ lớn hơn b càng nhiều thì P càng gần 100%.
5. **Các con số được đo từ dữ liệu thật:** 12 model làm 3.561 câu, mỗi ô là đạt hoặc trượt. Máy tìm bộ θ, δ, a, b sao cho công thức khớp với các kết quả đó nhất.
6. **Lợi ích chính:** có model mới thì giữ nguyên a, b của mọi câu, chỉ đo 7 con số của model mới trên một tập câu mốc. Không gắn nhãn lại, không train lại bộ đoán.

## 1. Bài toán cần giải

Router nhận một request và có nhiều model để chọn: model rẻ thì yếu, model mạnh thì đắt. Muốn chọn khôn, router phải trả lời được: *"Model m làm câu i thì xác suất đúng là bao nhiêu?"* Có hai cái khó:

- Câu i là câu mới, chưa model nào làm.
- Model m có thể là model mới, chưa từng đo.

IRT (Item Response Theory, lý thuyết đáp ứng câu hỏi) giải quyết cả hai bằng cách tách bài toán làm hai phần độc lập:

- **Phần của model:** vài con số năng lực θ, đo một lần rồi lưu vào sổ.
- **Phần của câu hỏi:** vài con số mô tả (a, b). Với câu mới, bộ đoán đoán a, b từ nội dung câu.

Ghép hai phần bằng một công thức là ra xác suất.

## 2. Ý tưởng bằng ví dụ thi cử

IRT vốn sinh ra để chấm thi. Mỗi học sinh có một trình độ, mỗi câu hỏi có một độ khó, và **hai thứ đo trên cùng một cây thước**: nếu trình độ của An đúng bằng độ khó của câu thì An có khoảng 50% cơ hội làm đúng; giỏi hơn mức đó thì cao hơn 50%, kém hơn thì thấp hơn.

| Thi cử | Router |
|---|---|
| Học sinh | Model (Opus, Haiku, qwen-flash, …) |
| Câu hỏi trong đề | Câu trong bộ benchmark (3.561 câu train) |
| Trình độ của học sinh | θ (đọc "tê-ta") của model |
| Độ khó của câu | b của câu |
| Câu "lọc" rõ người giỏi và người kém | Câu có a (độ phân biệt) cao |
| Giỏi Văn nhưng yếu Toán | Giỏi nhóm Đọc nhưng yếu nhóm Suy luận → δ theo nhóm |

## 3. Các con số của một model: θ chung và δ riêng

### 3.1 Sáu nhóm việc

Mỗi câu thuộc đúng một trong sáu nhóm hành vi. Nhóm là **kiểu việc** model phải làm, không phải chủ đề. Mô tả và loại con của từng nhóm xem [`phuong_phap.md` mục 3](phuong_phap.md#3-sáu-nhóm-hành-vi).

| Nhóm | Model phải làm gì | Số câu train |
|---|---|---|
| Đọc | Tìm và dùng thông tin trong tài liệu kèm theo | 838 |
| Biến đổi | Đổi dạng thông tin đã có (sang JSON, dịch, tóm tắt) | 506 |
| Kiến thức | Trả lời bằng hiểu biết có sẵn, không có tài liệu | 453 |
| Suy luận | Tính toán, lập luận nhiều bước, viết code, SQL | 537 |
| Sáng tạo | Viết nội dung mới theo yêu cầu và ràng buộc | 667 |
| Hành động | Quyết định gọi tool nào, tham số gì, hay không gọi | 560 |

### 3.2 θ chung và δ

- **θ chung** (`theta[model]["chung"]`): một con số cho mỗi model, nói model giỏi tổng thể đến đâu. Số càng lớn càng giỏi. Bản thân con số không có đơn vị, không phải điểm hay tỉ lệ đúng; chỉ **khoảng cách** giữa các con số là có nghĩa (Mục 5.5).
- **δ** (đọc "đen-ta"): phần cộng thêm hoặc trừ bớt vào θ chung ở một nhóm. Mỗi model có 6 số δ. δ dương: ở nhóm này model giỏi hơn mức chung của nó; δ âm: kém hơn.

Năng lực dùng để tính xác suất là **θ của nhóm**:

```
θ[m, g] = θ_chung[m] + δ[m, g]
```

`irt_params.json` lưu sẵn θ chung và 6 giá trị θ nhóm; δ = θ nhóm − θ chung.

Ví dụ "thẻ năng lực" của Claude Opus 5.5 (θ chung 4,59):

| Nhóm | δ | θ nhóm | Đọc ra |
|---|---|---|---|
| Đọc | +0,90 | 5,49 | cao nhất của Opus |
| Biến đổi | +0,69 | 5,28 | cao hơn mức chung |
| Kiến thức | −0,59 | 4,00 | thấp nhất của Opus |
| Suy luận | +0,25 | 4,84 | hơi cao hơn mức chung |
| Sáng tạo | −0,15 | 4,44 | gần mức chung |
| Hành động | +0,06 | 4,65 | gần mức chung |

Gặp câu nhóm Đọc, công thức dùng 5,49; gặp câu Kiến thức thì dùng 4,00. θ chung không bao giờ được dùng thẳng để tính xác suất; nó chỉ là điểm xuất phát để cộng δ.

### 3.3 Bảng đầy đủ của 12 model

Mỗi ô ghi θ nhóm (δ). Cột "Sai số" là khoảng sai số bootstrap của θ nhóm (thấp nhất – cao nhất trong 6 nhóm, Mục 7.2).

| Model | θ chung | Đọc | Biến đổi | Kiến thức | Suy luận | Sáng tạo | Hành động | TB 6 nhóm | Sai số |
|---|---|---|---|---|---|---|---|---|---|
| Gemini 4 Carbon | 4,80 | 5,60 (+0,80) | 5,08 (+0,27) | 4,33 (−0,47) | 5,00 (+0,20) | 4,78 (−0,02) | 5,24 (+0,44) | 5,00 | 0,12–0,21 |
| Gemini 4 Neon | 4,77 | 5,46 (+0,70) | 5,15 (+0,38) | 4,14 (−0,63) | 5,05 (+0,28) | 4,69 (−0,08) | 5,31 (+0,54) | 4,97 | 0,15–0,21 |
| Claude Opus 5.5 | 4,59 | 5,49 (+0,90) | 5,28 (+0,69) | 4,00 (−0,59) | 4,84 (+0,25) | 4,44 (−0,15) | 4,65 (+0,06) | 4,78 | 0,08–0,24 |
| GPT-6.2 Sol | 4,47 | 5,04 (+0,58) | 4,88 (+0,42) | 3,68 (−0,78) | 4,94 (+0,47) | 4,99 (+0,52) | 4,38 (−0,09) | 4,65 | 0,18–0,25 |
| Gemini 4 Hydrogen | 4,32 | 5,22 (+0,89) | 4,75 (+0,43) | 3,94 (−0,38) | 4,58 (+0,26) | 3,61 (−0,71) | 4,92 (+0,60) | 4,50 | 0,15–0,22 |
| GPT-6.2 Astra | 4,27 | 5,07 (+0,80) | 4,89 (+0,62) | 3,63 (−0,64) | 4,72 (+0,45) | 4,16 (−0,11) | 4,22 (−0,05) | 4,45 | 0,14–0,23 |
| Claude Sonnet 5.5 | 3,95 | 4,57 (+0,62) | 4,84 (+0,89) | 2,86 (−1,09) | 4,43 (+0,48) | 3,61 (−0,34) | 4,37 (+0,42) | 4,11 | 0,11–0,25 |
| deepseek-v4-flash | 3,14 | 3,99 (+0,85) | 3,49 (+0,35) | 2,20 (−0,94) | 3,77 (+0,62) | 3,33 (+0,19) | 2,85 (−0,29) | 3,27 | 0,13–0,21 |
| gpt-5.6-luna | 3,00 | 3,49 (+0,50) | 3,69 (+0,70) | 2,31 (−0,69) | 3,01 (+0,01) | 2,93 (−0,07) | 3,30 (+0,30) | 3,12 | 0,14–0,19 |
| Claude Haiku 5.5 | 2,61 | 2,96 (+0,35) | 3,92 (+1,31) | 1,12 (−1,49) | 2,78 (+0,17) | 1,56 (−1,04) | 3,95 (+1,35) | 2,72 | 0,12–0,17 |
| gemini-3.1-flash-lite | 1,92 | 3,09 (+1,17) | 2,73 (+0,81) | 1,78 (−0,14) | 1,03 (−0,89) | 2,08 (+0,16) | 1,30 (−0,63) | 2,00 | 0,11–0,17 |
| qwen-flash | 1,14 | 1,60 (+0,46) | 0,99 (−0,15) | 0,87 (−0,27) | 0,82 (−0,32) | 1,29 (+0,16) | 1,54 (+0,41) | 1,19 | 0,09–0,13 |

Haiku là ví dụ rõ nhất vì sao cần δ: ở Hành động (3,95) và Biến đổi (3,92), Haiku vượt luna và deepseek; nhưng ở Kiến thức (1,12) và Sáng tạo (1,56), Haiku chỉ hơn qwen-flash. Một θ duy nhất cho Haiku sẽ đoán sai ở cả hai đầu.

### 3.4 Đọc δ cho đúng: tách "mặt bằng của nhóm" ra

Ở cột Đọc gần như mọi model có δ dương; ở cột Kiến thức gần như mọi model có δ âm. Vậy δ gồm hai phần:

```
δ[m, g] = mặt bằng của nhóm g (chung cho mọi model) + phần riêng của model m (điểm mạnh/yếu thật)
```

Mặt bằng của nhóm (trung bình δ của 12 model):

| Nhóm | Đọc | Biến đổi | Kiến thức | Suy luận | Sáng tạo | Hành động |
|---|---|---|---|---|---|---|
| Mặt bằng δ | +0,72 | +0,56 | −0,68 | +0,16 | −0,12 | +0,26 |

Vì sao có mặt bằng: mô hình không phân biệt được "ở nhóm Kiến thức mọi model đều kém hơn 0,68" với "câu Kiến thức khó hơn 0,68". Cộng cùng một số vào θ và b thì θ − b không đổi, nên xác suất không đổi. Mô hình chia phần này giữa δ và b theo tiên nghiệm (Mục 6.3). Với router không ảnh hưởng gì vì router chỉ dùng xác suất. Nhưng khi đọc δ để tìm điểm mạnh yếu, **phải so với mặt bằng của nhóm**, tức là so với các model khác ở cùng nhóm.

| Model, nhóm | δ | Mặt bằng | Phần riêng | Hạng trong nhóm (/12) | Kết luận |
|---|---|---|---|---|---|
| Opus, Kiến thức | −0,59 | −0,68 | +0,09 | 3 | δ âm nhưng không phải điểm yếu: mọi model đều thấp ở nhóm này |
| Haiku, Hành động | +1,35 | +0,26 | +1,09 | 8 | mạnh thật so với chính nó, dù vẫn đứng sau các model mạnh |
| Sol, Sáng tạo | +0,52 | −0,12 | +0,65 | 1 | điểm mạnh thật: Sol đứng đầu nhóm Sáng tạo |
| Hydrogen, Sáng tạo | −0,71 | −0,12 | −0,59 | 6 | điểm yếu thật: Hydrogen ngang Sonnet ở nhóm này |
| flash-lite, Suy luận | −0,89 | +0,16 | −1,06 | 11 | điểm yếu lớn nhất trong bảng |

**Quy tắc đọc an toàn:** so hai model trong cùng một nhóm (ví dụ Sol 4,99 và Hydrogen 3,61 ở Sáng tạo) là so sánh chắc chắn. So hai nhóm của cùng một model chỉ nên đọc qua thứ hạng hoặc phần riêng, không đọc thẳng con số.

### 3.5 Vì sao không đo thẳng 6 con số riêng cho mỗi nhóm?

1. **Nhóm ít dữ liệu sẽ cho số nhiễu.** Một model mới chỉ làm vài chục câu Kiến thức; ước lượng độc lập từ chừng đó câu có thể lệch xa.
2. **"Mượn" thông tin.** θ chung đo từ mọi câu của model, còn δ bị kéo nhẹ về 0 (tiên nghiệm δ có độ lệch chuẩn 0,5). Nhóm nhiều dữ liệu thì dữ liệu thắng lực kéo; nhóm ít dữ liệu thì δ co về 0, tức "chưa biết gì thêm thì đoán bằng mức chung".
3. **Có một con số tóm tắt** để xếp hạng tổng quát.

### 3.6 θ chung không phải trung bình 6 nhóm

Lực kéo về 0 tác động lên từng δ nhưng không ép tổng 6 số δ bằng 0, nên `TB 6 nhóm = θ chung + TB(δ)`. Ví dụ Opus: TB δ = +0,19, nên TB 6 nhóm = 4,78, khác θ chung 4,59. Ở bản v3 hai đại lượng lệch nhau 0,05–0,20 nhưng cho cùng thứ hạng. Khi trích số, ghi rõ đang dùng đại lượng nào.

## 4. Các con số của một câu hỏi: b và a

Mỗi câu i có nhóm g(i) (gán khi xây dữ liệu), độ khó b và độ phân biệt a (ước lượng từ dữ liệu). Trong file: `items["suyluan_0936"] = {"group": "Suy luận", "a": 1.58, "b": 3.42}`.

### 4.1 b: độ khó, đo trên cùng thước với θ

b là mức năng lực mà tại đó model có đúng 50% cơ hội làm đúng câu. θ (ở nhóm của câu) bằng b thì P = 50%; lớn hơn thì trên 50%; nhỏ hơn thì dưới 50%.

Ba câu Suy luận dùng làm ví dụ trong tài liệu:

| Câu | a | b | Nằm ở đâu trên thước Suy luận |
|---|---|---|---|
| `suyluan_0020` | 1,16 | 0,44 | bên trái mọi model, sát qwen-flash (0,82) |
| `suyluan_0936` | 1,58 | 3,42 | giữa nhóm rẻ và nhóm mạnh: deepseek (3,77) trở lên ở bên phải, luna (3,01) trở xuống ở bên trái |
| `suyluan_0678` | 0,52 | 4,44 | ngang nhóm model mạnh nhất (4,43–5,05) |

Phân bố b của 3.561 câu: trung vị −0,61; 25% câu khó nhất có b trên 0,64; 10% khó nhất có b trên 1,78; 56 câu có b trên 4. Trung vị âm vì nhiều câu mọi model đều đạt; các câu này dồn về đáy thang (b ≈ −1,12, có 252 câu).

### 4.2 a: độ phân biệt, câu "lọc" tốt đến đâu

- **a cao:** model dưới b gần như luôn trượt, model trên b gần như luôn đạt. Câu lọc rất sạch.
- **a thấp:** kết quả gần như ngẫu nhiên so với năng lực; model yếu đôi khi đạt, model mạnh đôi khi trượt. Mô hình tự hạ a của những câu cho kết quả ngược với năng lực (thường do đề hoặc đáp án gây tranh cãi), tức là tự học rằng câu đó ít đáng tin để phân biệt model.

Phân bố a: trung vị 1,15; 80% câu trong khoảng 0,96–1,24; thấp nhất 0,43, cao nhất 1,83. a luôn dương (trong code `a = exp(log_a)`), nên model giỏi hơn không bao giờ có xác suất thấp hơn trên cùng một câu.

## 5. Ghép lại: công thức tính xác suất

### 5.1 Công thức, từng bước

```
P(model m làm đúng câu i) = σ( a_i · (θ[m, g(i)] − b_i) ),    σ(z) = 1 / (1 + e^(−z))
```

| Bước | Làm gì | Ý nghĩa |
|---|---|---|
| 1 | Tra nhóm g của câu, lấy θ[m, g] | Năng lực của model ở đúng loại việc của câu |
| 2 | Tính θ − b | Model hơn (dương) hay kém (âm) độ khó của câu bao nhiêu |
| 3 | Nhân a: z = a(θ − b) | Câu phân biệt tốt thì khoảng hơn/kém đó được "phóng to" |
| 4 | Đưa qua sigmoid: P = σ(z) | Đổi z thành xác suất trong khoảng 0–1 |

Trong code (`src/irt_router/core/irt.py`): `prob_correct(a, theta, b) = 1 / (1 + exp(-a * (theta - b)))`.

### 5.2 Hàm sigmoid

| z | −4 | −3 | −2 | −1 | 0 | +1 | +2 | +3 | +4 |
|---|---|---|---|---|---|---|---|---|---|
| P = σ(z) | 1,8% | 4,7% | 11,9% | 26,9% | 50% | 73,1% | 88,1% | 95,3% | 98,2% |

z = 0 cho 50%; z dương thì trên 50%, âm thì dưới 50%. Hai đầu tiến sát 0 và 1 nhưng không chạm. Một cách hiểu khác: z là log-odds, tỉ số đúng/sai bằng e^z; z tăng 1 thì tỉ số đúng/sai nhân khoảng 2,72 lần.

### 5.3 Tính tay một ô

Claude Opus 5.5 làm câu `suyluan_0936` (a = 1,581; b = 3,418):

1. Câu thuộc nhóm Suy luận. θ Suy luận của Opus = θ chung + δ = 4,591 + 0,247 = 4,838.
2. θ − b = 4,838 − 3,418 = +1,420. Opus hơn độ khó của câu 1,42 đơn vị.
3. z = a × (θ − b) = 1,581 × 1,420 = 2,246.
4. P = 1 / (1 + e^(−2,246)) = 1 / (1 + 0,106) = 0,904.

Mô hình đoán Opus có khoảng 90% cơ hội làm đúng câu này.

### 5.4 Bảng 9 ô: 3 model × 3 câu

Ba model ở nhóm Suy luận: qwen-flash (θ = 0,82), Haiku 5.5 (θ = 2,78), Opus 5.5 (θ = 4,84).

| Câu | a | b | Model | θ − b | z | P |
|---|---|---|---|---|---|---|
| `suyluan_0020` (dễ) | 1,16 | 0,44 | qwen | +0,38 | +0,44 | 61% |
| | | | Haiku | +2,34 | +2,71 | 94% |
| | | | Opus | +4,40 | +5,10 | 99% |
| `suyluan_0936` (khó, a cao) | 1,58 | 3,42 | qwen | −2,60 | −4,12 | 2% |
| | | | Haiku | −0,64 | −1,01 | 27% |
| | | | Opus | +1,42 | +2,25 | 90% |
| `suyluan_0678` (khó, a thấp) | 0,52 | 4,44 | qwen | −3,63 | −1,90 | 13% |
| | | | Haiku | −1,67 | −0,87 | 29% |
| | | | Opus | +0,40 | +0,21 | 55% |

Đọc bảng:

- Cùng một model, câu khó hơn thì P thấp hơn: Haiku 94% → 27%.
- **a quyết định khoảng cách giữa model yếu và model mạnh.** Đi từ qwen lên Opus, câu a cao tăng từ 2% lên 90%; câu a thấp chỉ tăng từ 13% lên 55%.
- Mô hình cho xác suất, không cho kết luận chắc chắn. Với câu a thấp, model yếu đạt hay model mạnh trượt đều là chuyện bình thường.

### 5.5 Quy tắc nhẩm: chênh 1 đơn vị nghĩa là gì?

Với câu có a bằng trung vị (1,15), xác suất chỉ phụ thuộc θ − b:

| θ − b | −3 | −2 | −1 | −0,5 | 0 | +0,5 | +1 | +2 | +3 |
|---|---|---|---|---|---|---|---|---|---|
| P | 3% | 9% | 24% | 36% | 50% | 64% | 76% | 91% | 97% |

- Hơn độ khó 1 đơn vị: khoảng 3/4 cơ hội đúng. Hơn 2 đơn vị: khoảng 9/10. Hơn 3 đơn vị: gần như chắc chắn.
- Ở nhóm Suy luận, Opus (4,84) hơn Haiku (2,78) khoảng 2 đơn vị: với một câu mà Haiku có 50% cơ hội, Opus có khoảng 90%.
- Hai model cách nhau 0,1–0,2 đơn vị (ví dụ Carbon 5,00 và Neon 4,97 theo TB 6 nhóm) gần như không khác nhau trên thực tế.

### 5.6 Cùng một câu, đổi nhóm thì đổi kết quả

Câu giả định a = 1,2, b = 2,0, lần lượt đặt vào từng nhóm:

| Nếu câu thuộc nhóm | θ flash-lite | P flash-lite | θ Haiku | P Haiku | Model có P cao hơn |
|---|---|---|---|---|---|
| Đọc | 3,09 | 79% | 2,96 | 76% | flash-lite |
| Biến đổi | 2,73 | 71% | 3,92 | 91% | Haiku |
| Kiến thức | 1,78 | 43% | 1,12 | 26% | flash-lite |
| Suy luận | 1,03 | 24% | 2,78 | 72% | Haiku |
| Sáng tạo | 2,08 | 53% | 1,56 | 37% | flash-lite |
| Hành động | 1,30 | 30% | 3,95 | 91% | Haiku |

Theo θ chung, Haiku (2,61) hơn flash-lite (1,92), nhưng ở Đọc, Kiến thức và Sáng tạo flash-lite lại có P cao hơn. Đây là lý do router dùng θ theo nhóm chứ không dùng θ chung.

## 6. Các con số lấy từ đâu: ước lượng từ dữ liệu

### 6.1 Dữ liệu đầu vào

Một bảng lớn: dòng là câu, cột là model, mỗi ô là đạt hoặc trượt. Bản fit v3: 12 model × 3.561 câu train = 42.723 ô, gồm 31.775 ô chấm thật và 10.948 ô điền (Mục 6.5). Cần tìm 12 θ chung + 72 δ + 3.561 a + 3.561 b = 7.206 con số.

### 6.2 Nguyên tắc: tìm bộ số khớp dữ liệu nhất

Với mỗi bộ θ, δ, a, b thử nghiệm, công thức cho một P ở mỗi ô. Đem so với kết quả thật bằng log-loss (mức phạt khi đoán sai):

| Mô hình nói P(đúng) | Thực tế đạt: phạt −ln P | Thực tế trượt: phạt −ln(1 − P) |
|---|---|---|
| 0,9 | 0,11 (nhẹ) | 2,30 (nặng) |
| 0,5 | 0,69 | 0,69 |
| 0,1 | 2,30 (nặng) | 0,11 (nhẹ) |

Thuật toán L-BFGS (PyTorch, `fit_irt` trong `src/irt_router/core/irt.py`) chỉnh dần các con số để tổng mức phạt nhỏ nhất, tức là tìm bộ số khiến những gì đã xảy ra "ít bất ngờ" nhất. Trực giác:

- Model đạt nhiều câu mà model khác trượt → θ của nó bị đẩy lên.
- Câu mà nhiều model trượt → b bị đẩy lên.
- Câu có kết quả đi đúng thứ tự năng lực (mạnh đạt, yếu trượt) → a bị đẩy lên; kết quả lộn xộn → a bị kéo xuống.

Cả ba diễn ra cùng lúc: θ đo dựa trên b của các câu model đã làm, b đo dựa trên θ của các model đã làm câu đó.

### 6.3 Tiên nghiệm: lực kéo giữ các con số ở mức hợp lý

Ngoài mức phạt từ dữ liệu, mỗi con số còn bị phạt thêm nếu đi quá xa giá trị mặc định (cách ước lượng MAP). Hình dung mỗi con số bị buộc bằng dây chun về giá trị mặc định: dữ liệu càng nhiều thì kéo càng xa được.

| Con số | Mặc định | Độ chặt (độ lệch chuẩn) | Ước lượng được ở v3 |
|---|---|---|---|
| θ chung | 0 | 1 | 1,14 … 4,80 |
| δ | 0 | 0,5 | −1,49 … +1,35 |
| log a | 0 (a = 1) | 0,5 | a: 0,43 … 1,83 |
| b | 0 | 2 | −1,12 … 6,02 |

Tiên nghiệm dùng để:

1. **Chống con số chạy ra vô cực.** Câu mà mọi model đều đạt, nếu chỉ dùng dữ liệu thì b bị đẩy xuống mãi; có tiên nghiệm, b dừng ở đáy thang (−1,12). Câu mà mọi model đều trượt thì b dừng ở mức hữu hạn phía trên.
2. **Co ước lượng nhiễu:** δ có dây khá chặt nên nhóm ít dữ liệu không cho δ cực đoan.
3. **Cố định thang đo:** cộng cùng một số vào mọi θ và mọi b thì xác suất không đổi; tiên nghiệm có tâm 0 chọn ra một thang cụ thể.

Hệ quả của điểm 3: **giá trị tuyệt đối của θ không có nghĩa riêng.** θ chung của Opus là 4,59 không nói gì nếu đứng một mình; chỉ so sánh (Opus hơn Haiku 1,98) và khoảng cách θ − b là có nghĩa. Vì vậy θ của bản fit khác (ví dụ trước v3) không so trực tiếp với θ của v3 được.

### 6.4 Không cần mọi model làm mọi câu

Ô không có kết quả thì không đóng góp vào tổng mức phạt, nên IRT chạy được trên bảng có chỗ trống. Điều kiện: các model phải được nối với nhau qua những câu làm chung. Ở v3, cầu nối là các câu mà cả 12 model đều làm thật (1.988 câu train đủ 12 ô thật, dùng cả cho đánh giá OOF).

### 6.5 Ô điền: vì sao và ảnh hưởng gì

Thiết kế ai làm câu nào ([`du_lieu.md`](du_lieu.md)):

- 5 model rẻ (Haiku, qwen-flash, flash-lite, luna, deepseek) làm mọi câu.
- 7 model mạnh chỉ làm các câu train mà có model rẻ trượt, cộng toàn bộ câu test.
- Câu mà cả 5 model rẻ đều đúng thì model mạnh đúng 99,7% (kiểm trên các ô model mạnh làm thật).

Khi fit, ô "câu dễ × model mạnh" còn thiếu được điền là **đạt**, chỉ trong bộ nhớ. Nếu để trống, các câu dễ chỉ có kết quả của model rẻ, và θ của model mạnh chỉ được đo trên câu khó. Điền "đạt" đưa vào thông tin gần như chắc chắn đúng: model mạnh cũng làm được câu dễ.

Cần biết: khi đánh giá chỉ dùng ô thật. Ô điền luôn đạt nên rất dễ đoán; chỉ số tính cả ô điền sẽ đẹp hơn thực tế.

## 7. Mô hình có tin được không?

### 7.1 Kiểm tra chéo: giấu đi rồi đoán lại

Giấu một phần ô thật, fit trên phần còn lại, rồi xem mô hình đoán phần bị giấu tốt đến đâu. Hai chỉ số:

| Chỉ số | Đo gì | Tốt khi |
|---|---|---|
| Log-loss | Mức phạt trung bình (Mục 6.2) | thấp |
| ECE | Khi mô hình nói "80%", thực tế có đúng khoảng 80% không | thấp |

Số của v3 ([`phuong_phap.md`](phuong_phap.md)):

| Kiểm tra | Log-loss | ECE |
|---|---|---|
| Fit IRT, 10 phần, giấu 10% ô thật: a riêng từng câu (bản chính) | 0,2027 | 0,0055 |
| Như trên, a = 1 cho mọi câu (mô hình Rasch) | 0,2042 | 0,0067 |
| Như trên, a theo loại con | 0,2561 | 0,0381 |
| Bộ đoán (a, b, nhóm đoán từ nội dung), OOF 5 phần trên 1.988 câu đủ 12 ô thật | 0,280 | 0,003 |

Đọc bảng:

- a riêng từng câu chỉ tốt hơn a = 1 một chút nhưng thắng ở 10/10 phần, nên được chọn.
- **Số sát với lúc chạy thật là dòng cuối:** router không biết (a, b) thật của câu mới mà phải đoán từ nội dung, nên log-loss cao hơn fit. Sau hiệu chỉnh isotonic (Mục 9), ECE còn 0,0018.

### 7.2 Con số chắc đến đâu: sai số bootstrap

Bốc ngẫu nhiên có hoàn lại 3.561 câu, fit lại toàn bộ, lặp 100 lần; độ lệch chuẩn của 100 giá trị θ là sai số (`bootstrap.theta_se` trong `irt_params.json`, theo từng nhóm). Ở v3, sai số θ nhóm nằm trong khoảng 0,08–0,25 (cột "Sai số" ở Mục 3.3).

- Carbon (5,00), Neon (4,97) cách nhau 0,03 theo TB 6 nhóm, nhỏ hơn nhiều so với sai số: không phân biệt được. Không nên nói "Carbon giỏi nhất".
- Sonnet (4,11) và deepseek (3,27) cách nhau 0,84, gấp nhiều lần sai số: đây là khoảng trống chắc chắn giữa nhóm model mạnh và nhóm model rẻ.
- Hai model trong cùng một nhóm cần cách nhau khoảng 0,4–0,5 mới chắc chắn khác nhau.

## 8. Thêm model mới

Đây là lợi ích chính của IRT. Khi có model mới ([`them_model_moi.md`](them_model_moi.md)):

1. Giữ nguyên a, b của mọi câu.
2. Cho model mới làm một tập câu mốc (~330 câu trải đều 6 nhóm × độ khó).
3. Chỉ ước lượng 7 con số của model mới: 1 θ chung + 6 δ (`fit_new_model`), cách làm như Mục 6.2–6.3 nhưng a, b không đổi; kèm sai số Laplace để biết θ chắc đến đâu.

Bộ đoán (a, b) không phải train lại; sổ θ chỉ thêm một dòng. GPT-6.2 Astra từng được đưa vào đúng như vậy (1.083 ô, sai số 0,34) trước khi có đủ dữ liệu để vào bản fit chung; ở v3 Astra đã nằm trong fit chung với θ chung 4,27.

**Chọn câu nào cho model mới làm?** Một câu cho nhiều thông tin nhất về θ khi b gần θ của model (P gần 50%, chưa biết trước kết quả) và a cao. Đo bằng thông tin Fisher `I = a² · P · (1 − P)`. Ví dụ Opus ở nhóm Suy luận (θ = 4,84):

- Câu dễ nhất (a = 1,20; b = −1,12): P = 99,9%, I ≈ 0,001. Kết quả gần như biết trước, làm câu này gần như không học được gì.
- Câu giả định a = 1,6, b = 4,84: P = 50%, I = 1,6² × 0,25 = 0,64, gấp vài trăm lần.

## 9. Router dùng kết quả thế nào

```
request ─► bộ đoán ─► p_group (xác suất 6 nhóm), a, b
                          │
sổ θ (irt_params.json) ───┤  với mỗi model m:
                          ▼
           P_raw[m] = Σ_g p_group[g] · σ(a · (θ[m, g] − b))
           P[m]     = isotonic(P_raw[m])          hiệu chỉnh cho khớp tần suất đúng thực tế
                          │
                          ▼
           quy tắc chọn theo chế độ (λ mặc định, hoặc ngưỡng τ)
```

1. **Đoán thông số câu.** Bộ đoán (e5-small + LightGBM, [`phuong_phap.md` mục 4](phuong_phap.md#4-bộ-đoán-từ-request-ra-a-b-nhóm)) đọc nội dung request và trả về xác suất của từng nhóm, độ khó b và độ phân biệt a.
2. **Trộn mềm theo nhóm.** Router không chốt cứng một nhóm mà lấy trung bình xác suất của 6 nhóm, có trọng số theo `p_group`. Câu lưng chừng giữa hai nhóm sẽ có P nằm giữa.
3. **Hiệu chỉnh isotonic** để khi router nói 80% thì thực tế đúng khoảng 80%.
4. **Chọn model** (`src/irt_router/policy/engine.py`, cấu hình `configs/policies.yaml`):
   - **Quy tắc λ (mặc định):** chọn model có `P[m] − λ × giá_ước_tính[m] / giá_tham_chiếu` lớn nhất. λ lớn thì nặng về tiền, λ nhỏ thì nặng về chất lượng. Chế độ `dam_bao_cao` chỉ xét model có P ≥ 0,975.
   - **Quy tắc ngưỡng** (client gửi `tau` hoặc `selection_rule: threshold`): model rẻ nhất có P ≥ τ; không model nào đạt thì chọn model có P cao nhất.
   - 5 chế độ `sieu_tiet_kiem`, `tiet_kiem`, `can_bang` (mặc định), `dam_bao`, `dam_bao_cao`, mỗi chế độ có cả λ và τ. Kết quả đo của từng chế độ xem [`v3/ket_qua_v3.md`](v3/ket_qua_v3.md).
5. **Chuỗi dự phòng:** các model còn lại xếp sẵn để Gateway thử tiếp khi model được chọn gọi lỗi.

Ví dụ với ba câu ở Mục 5.4, đủ 12 model. Để dễ theo dõi, ví dụ dùng xác suất IRT gốc (không trộn nhóm, không isotonic) và giá trung bình mỗi request trong sổ (`artifacts/registry/models.json`); router thật ước tính giá theo số token của từng request.

| Câu | Chế độ | Quy tắc ngưỡng chọn | Quy tắc λ chọn |
|---|---|---|---|
| `suyluan_0020` (dễ) | `can_bang` (τ = 0,815; λ = 0,4029) | Haiku (P 94%) | deepseek (P 98%) |
| `suyluan_0936` (khó, a cao) | `can_bang` | Hydrogen (P 86%) | Sol (P 92%) |
| `suyluan_0678` (khó, a thấp) | `can_bang` | Neon (P 58%, không model nào đạt τ nên lấy P cao nhất) | Sol (P 56%) |

Hai quy tắc khác nhau ở chỗ: ngưỡng dừng ở model rẻ nhất vừa đủ τ, còn λ chịu trả thêm chút tiền nếu P tăng đáng kể (câu dễ: deepseek đắt hơn Haiku khoảng 0,0005 USD nhưng P tăng 4 điểm), và với câu không model nào chắc, λ không chọn model đắt nhất chỉ để hơn vài điểm phần trăm.

## 10. Những chỗ dễ hiểu nhầm

| Hiểu nhầm | Thực tế |
|---|---|
| θ = 4 nghĩa là được 4 điểm | θ không có đơn vị, không phải điểm. Chỉ khoảng cách giữa các θ, và giữa θ với b, là có nghĩa (Mục 6.3). |
| So θ của bản fit này với bản fit khác | Mỗi bản fit có thang riêng. Chỉ so các con số trong cùng một bản fit. |
| θ cao hơn nghĩa là tỉ lệ đúng cao hơn một mức cố định | Tỉ lệ đúng phụ thuộc làm câu nào: trên câu dễ cả hai gần 100%, trên câu khó khoảng cách lớn hơn nhiều. |
| b âm nghĩa là câu "âm điểm" | Gốc 0 của thang do tiên nghiệm chọn. b âm chỉ nghĩa là câu dễ hơn mức 0 của thang. |
| δ âm là điểm yếu của model | Phải so với mặt bằng nhóm. Opus có δ Kiến thức −0,59 nhưng mặt bằng nhóm là −0,68: Opus không yếu riêng ở nhóm này (Mục 3.4). |
| So θ Đọc với θ Hành động của cùng một model | Chỉ chắc khi so các model trong cùng nhóm; giữa hai nhóm, đọc qua thứ hạng hoặc phần riêng. |
| θ chung = trung bình 6 θ nhóm | Không. TB 6 nhóm = θ chung + TB δ (Mục 3.6). |
| P = 0,9 nghĩa là model chắc chắn làm đúng | Trong 10 câu như vậy, khoảng 9 câu đúng; vẫn có câu trượt. |
| Carbon đứng hạng 1 nên giỏi nhất | Carbon và Neon cách nhau nhỏ hơn sai số: không phân biệt được (Mục 7.2). |
| Chỉ số tính cả ô điền là độ chính xác của mô hình | Ô điền luôn đạt nên rất dễ đoán. Độ chính xác lấy trên ô thật (Mục 7.1). |

## 11. Từ điển thuật ngữ

| Thuật ngữ | Ký hiệu | Nghĩa ngắn gọn | Ví dụ (v3) |
|---|---|---|---|
| Nhóm hành vi | g | Một trong 6 loại việc của câu | Suy luận |
| Năng lực chung | θ_chung | Mức giỏi tổng thể của model | Opus 4,59 |
| Phần lệch theo nhóm | δ[m, g] | Cộng/trừ vào năng lực chung ở một nhóm | Opus, Suy luận: +0,25 |
| Năng lực ở nhóm | θ[m, g] | θ chung + δ; số dùng để tính xác suất | Opus, Suy luận: 4,84 |
| TB 6 nhóm | | Trung bình 6 θ nhóm, dùng để xếp hạng tổng quát | Opus 4,78 |
| Độ khó | b | Năng lực cần để có 50% cơ hội đúng | `suyluan_0936`: 3,42 |
| Độ phân biệt | a | Độ dốc: câu lọc model mạnh/yếu tốt đến đâu | `suyluan_0936`: 1,58 |
| Log-odds | z | a(θ − b), trước khi qua sigmoid | 2,25 |
| Sigmoid | σ | Hàm đổi z thành xác suất 0–1 | σ(2,25) = 0,90 |
| Xác suất đúng | P | Đầu ra của mô hình cho một cặp (model, câu) | 0,90 |
| Ngưỡng | τ | Xác suất tối thiểu của quy tắc ngưỡng | 0,815 (`can_bang`) |
| Hệ số tiền | λ | Mức phạt theo giá của quy tắc λ | 0,4029 (`can_bang`) |
| Ô thật / ô điền | | Ô có kết quả chấm thật / ô câu dễ của model mạnh, coi là đạt khi fit | 31.775 / 10.948 |
| Câu mốc | | Tập câu cho model mới làm để đo θ | ~330 câu |
| Tiên nghiệm, MAP | | Lực kéo mỗi con số về giá trị mặc định | δ kéo về 0, độ lệch chuẩn 0,5 |
| Kiểm tra chéo | | Giấu một phần ô, fit phần còn lại, đoán phần giấu | log-loss 0,2027 |
| Bootstrap | | Bốc lại bộ câu 100 lần, fit lại, đo θ dao động bao nhiêu | 0,08–0,25 |
| Thông tin Fisher | I | Một câu giúp đo θ được bao nhiêu: a² · P · (1 − P) | lớn nhất khi P ≈ 50% |
| Hiệu chỉnh isotonic | | Hàm đơn điệu sửa P cho khớp tần suất đúng thực tế | ECE 0,0018 |

## 12. Tra cứu

| Muốn xem | Ở đâu |
|---|---|
| Toàn bộ θ, a, b, tiên nghiệm, sai số bootstrap | `artifacts/predictor/v3/irt_params.json` (`theta`, `items`, `prior`, `bootstrap`) |
| Code mô hình | `src/irt_router/core/irt.py`: `prob_correct`, `fit_irt`, `fit_new_model` |
| Code fit bản v3 | `training/v3/fit_irt.py`, `training/v3/fit_irt_folds.py` |
| Quy tắc chọn và 5 chế độ | `src/irt_router/policy/engine.py`, `configs/policies.yaml` |
| Script tính số của tài liệu này | `training/v3/so_lieu_irt_de_hieu.py` |
| Bản kỹ thuật gọn | [`phuong_phap.md`](phuong_phap.md) |
| Kết quả đo v3 | [`v3/ket_qua_v3.md`](v3/ket_qua_v3.md) |
