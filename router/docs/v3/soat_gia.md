# Soát giá 12 model (chuẩn bị v3)

Ngày 2026-12-09. Chỉ đọc dữ liệu có sẵn, không sửa file nào. Số liệu đầy đủ (máy đọc được): `artifacts/cost_latency/price_audit_v3.json`.

Nguồn đã đối chiếu: `artifacts/registry/models.json` (sổ), `artifacts/cost_latency/cost_latency_table.json`, `artifacts/cost_latency/vendor_models.yaml`, `E:\Work_Space\router-benchmark\data\router\models.yaml`, `data/benchmark/cell_cost_latency.npz` (split đã chốt: 3.561 train, 304 test), và `matrix.jsonl` gốc của router-benchmark để kiểm token.

Đơn vị chi phí: m$ = 0,001 USD mỗi câu. Tập X là 1.988 câu train có đủ 12 ô thật.

## 1. Đơn giá (USD/1M token)

- 11/12 model có đơn giá khớp ở cả 4 nguồn. Hai file yaml giống nhau từng byte.
- **chat-gemini-4-neon**: model này (`gemini-4-neon`) không có trong file yaml nào. Sổ ghi 4,0/20,0, nhưng đó là giá mượn của gemini-4-carbon; `cost_latency_table` có ghi rõ điều này trong `price_note`, còn sổ thì không. Cần tra giá thật.
- **deepseek-v4-flash** đang dùng giá giờ cao điểm 0,30/1,20. Giờ thấp điểm là 0,15/0,60 nhưng chưa được mô hình hoá.
- **haiku**: giá 0,1/0,5 chỉ áp dụng khi prompt ≤100K token. Bậc giá trên 100K không ảnh hưởng tới benchmark.

## 2. Kiểm tra cost_usd_mat

- Công thức `cost = in_tok·price_in/1e6 + out_tok·price_out/1e6` đúng trên **100 % ô thật**, không ô nào lệch quá 1 %. Điều này đúng cho cả ô có token API và ô quy đổi.
- `out_tok` là `completion_tokens` và **đã gồm token suy luận**: khoảng 79 % ở deepseek, khoảng 38 % ở gpt-5.6-luna. Dữ liệu không có giá cache.
- So với `matrix.jsonl` gốc, khoảng 99 % ô API khớp cả token lẫn chi phí. Phần lệch nhỏ đến từ các câu có nhiều bản ghi do chạy lại.
- Nhưng ô chat-* là ô quy đổi từ số ký tự **của câu trả lời chat**, nên **không có token suy luận ẩn**: ở Kiến thức và Suy luận, trung vị token ra chỉ khoảng 1. Có 248 câu đã chạy haiku qua API để đối chiếu. Trên các câu này, token ra API gấp 2,74 lần token quy đổi và chi phí gấp 2,13 lần. Lý do chính là câu trả lời API dài gấp 2,46 lần tính theo ký tự; hệ số ký tự/token quy đổi (≈3,33) cũng lạc quan hơn tokenizer thật. Vì vậy chi phí chat-* nhiều khả năng **thấp hơn thực tế** nếu v3 gọi các model này qua API.

## 3. Bảng theo model (train, chỉ ô thật)

Bảng xếp theo thứ tự của sổ. Đơn giá ghi theo dạng in/out. Cột "chuẩn hoá nhóm" tính lại chi phí theo đúng tỉ lệ nhóm của toàn bộ train. Ba cột MAE là sai số tuyệt đối trung bình chia cho chi phí trung bình:
- "giá cố định": dùng một giá trung bình cho mọi câu;
- "theo câu (mean)": ước tính theo câu, số token ra lấy trung bình theo (model, nhóm);
- "theo câu (median)": như trên nhưng lấy trung vị; trong ngoặc là độ lệch của tổng chi phí.

| Model | Đơn giá | Số ô train | Sổ | TB train | TB trên X | Chuẩn hoá nhóm | Token ra (trung vị / TB) | MAE giá cố định | MAE theo câu (mean) | MAE theo câu (median) |
|---|---|---|---|---|---|---|---|---|---|---|
| chat-claude-haiku-5-5 | 0.1/0.5 | 3561 | 0.114 | 0.114 | 0.127 | 0.114 | 36 / 121 | 0.85 | 0.44 | 0.39 (-23%) |
| qwen-flash | 0.05/0.4 | 3560 | 0.183 | 0.183 | 0.212 | 0.184 | 90 / 388 | 1.04 | 0.80 | 0.70 (-45%) |
| gemini-3.1-flash-lite | 0.25/1.5 | 3560 | 0.510 | 0.510 | 0.559 | 0.509 | 77 / 247 | 0.87 | 0.57 | 0.54 (-27%) |
| gpt-5.6-luna | 0.2/1.2 | 3561 | 0.615 | 0.615 | 0.714 | 0.615 | 95 / 430 | 1.08 | 0.86 | 0.72 (-51%) |
| deepseek-v4-flash | 0.3/1.2 | 3555 | 1.926 | 1.926 | **2.361** | 1.927 | 404 / 1459 | 1.05 | 0.86 | 0.70 (-49%) |
| chat-gemini-4-hydrogen | 1.5/7.5 | 1997 | 2.368 | 2.367 | **2.370** | 2.288 | 39 / 201 | 0.95 | 0.56 | 0.49 (-31%) |
| chat-gpt-6.2-sol | 2.0/10.0 | 1997 | 3.135 | 3.134 | 3.137 | 3.024 | 34 / 198 | 1.01 | 0.66 | 0.54 (-41%) |
| chat-claude-sonnet-5-5 | 2.0/10.0 | 1997 | 3.354 | 3.352 | 3.350 | 3.240 | 44 / 220 | 0.96 | 0.57 | 0.50 (-33%) |
| chat-gemini-4-neon | 4.0/20.0* | 1997 | 7.592 | 7.589 | 7.595 | 7.326 | 41 / 264 | 1.03 | 0.66 | 0.56 (-38%) |
| chat-claude-opus-5-5 | 4.0/20.0 | 1996 | 8.159 | 8.155 | 8.158 | 7.869 | 45 / 292 | 1.04 | 0.66 | 0.56 (-39%) |
| chat-gemini-4-carbon | 4.0/20.0 | 1997 | 8.730 | 8.726 | 8.731 | 8.423 | 46 / 320 | 1.06 | 0.68 | 0.58 (-40%) |
| chat-gpt-6.2-astra | 8.0/40.0 | 1997 | 10.641 | 10.637 | 10.656 | 10.352 | 32 / 159 | 0.96 | 0.59 | 0.48 (-34%) |

\* giá mượn của gemini-4-carbon.

Bảng token ra theo (model, nhóm), cả trung vị và trung bình, nằm trong `price_audit_v3.json` → `models.<tên>.out_tok_by_group`.

## 4. Thứ tự rẻ → đắt và chỗ xếp sai

- Thứ tự theo sổ, theo trung bình train, theo tập X và theo chuẩn hoá nhóm **trùng nhau**: haiku < qwen < flash-lite < luna < deepseek < hydrogen < sol < sonnet < neon < opus < carbon < astra.
- **Sổ lại so trung bình trên các tập câu khác nhau.** Bốn model API và haiku được tính trên khoảng 3.560 câu. Bảy model chat-* còn lại chỉ có khoảng 1.997 câu, gần trùng với X. Tập X lại đắt hơn phần train còn lại: deepseek 2,36 so với 1,37; luna 0,71 so với 0,49; qwen 0,21 so với 0,15. Kết quả là sổ làm model rẻ trông rẻ hơn thực tế khi đặt cạnh các model chat-*.
- **DeepSeek so với Hydrogen**: trong sổ, deepseek (1,93) rẻ hơn hydrogen (2,37) khoảng 23 %. Trên cùng tập X thì 2,361 so với 2,370, chỉ chênh 0,4 %, coi như ngang giá. Xét từng nhóm trên X: hydrogen rẻ hơn deepseek ở Kiến thức và Suy luận; ở Kiến thức, hydrogen, sol, sonnet và neon còn rẻ hơn cả luna, vì các ô chat-* gần như không có token ra. Deepseek rẻ hơn ở Biến đổi, Hành động, Sáng tạo và Đọc. Nếu tính thêm token suy luận ẩn mà hydrogen sẽ tốn khi gọi qua API (mục 2), hydrogen gần như chắc chắn đắt hơn mức hiện tại.
- Sổ và bảng cost_latency được tính trên split cũ: haiku có 3.560 ô thay vì 3.561, chat-* có 1.995–1.996 thay vì 1.996–1.997. Lệch dưới 0,2 %.

## 5. Đề xuất cho v3

1. **(a)** Đặt `cost_per_request_usd` = trung bình chi phí thật trên train (cột "TB train"). Giá trị này gần như không đổi so với sổ. Tuy nhiên, **không nên dùng nó để so model với nhau**: muốn xếp rẻ → đắt thì so trên cùng tập câu (`cost_mean_X`) hoặc dùng ước tính theo câu.
2. **(b)** Để ước tính giá theo từng câu, dùng số token ra **trung bình** theo (model, nhóm). Trung vị làm tổng chi phí thấp đi 23–51 %, vì phân phối token ra lệch phải. Dùng trung bình thì tổng chi phí lệch không quá 2,6 %. Nên đặt sàn ≥1 token cho các ô quy đổi.
3. **(c)** Ước tính theo câu (`req_est_in_tok × price_in + mean_out(model, nhóm) × price_out`) đưa MAE tương đối trung bình trên 12 model từ **0,99 xuống 0,66** (bản dùng trung vị đạt 0,56 nhưng lệch nặng). Kết quả này là in-sample trên train, cần kiểm lại trên test. `req_est_in_tok` thấp hơn in_tok thật khoảng 7 %; nếu thay bằng in_tok thật thì MAE chỉ cải thiện thêm khoảng 0,02.
4. Tra giá thật của gemini-4-neon.
5. Hiệu chỉnh chi phí chat-*: đo lại qua API, hoặc tối thiểu nhân thêm hệ số cho token suy luận ẩn. Mẫu 248 câu haiku gợi ý chi phí API có thể gấp khoảng 2 lần chi phí quy đổi.
6. Cân nhắc giá thấp điểm của deepseek nếu router chạy vào giờ thấp điểm.
