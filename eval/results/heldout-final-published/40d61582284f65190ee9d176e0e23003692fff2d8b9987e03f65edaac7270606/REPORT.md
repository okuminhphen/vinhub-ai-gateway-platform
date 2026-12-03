# Held-out lượt 2 · Pair 2

Attempt **2** hoàn tất **700/700 lượt đo** trên **100 ca tự động**. Báo cáo ghi 3 kết quả `provider_error`. Lỗi provider tính vào mẫu số accuracy. Dùng scorer `reference-v2`, judge tắt và bỏ ca rubric.

[Báo cáo JSON đã công bố](report.json).

Kết luận bổ sung cho các dòng thiếu usage nằm trong [phụ lục G-Core theo cận chi phí](G_CORE_BOUNDS.md).

## Kết quả

G-Core yêu cầu chất lượng giảm tối đa 5 điểm phần trăm và chi phí tối đa 70% so với Fixed GPT-5.4, với đủ số đo chi phí trên toàn bộ cohort.

| Chiến lược | Đúng / tổng (accuracy) | Chi phí so với Fixed GPT-5.4 | p50 / p95 (ms) | Gửi strong | Δ so random cùng tỷ lệ [KTC 95%] (đpt) | G-Core |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Fixed Flash-Lite | 70/100 (70,00%) | 14,45% | 625 / 1719 | 0,00% | — | Trượt |
| Fixed GPT-5.4 | 88/100 (88,00%) | 100,00% | 1625 / 3843 | 100,00% | — | Trượt |
| Rules-only | 87/100 (87,00%) | 79,82% | 1578 / 3843 | 70,00% | +4,40 [+0,40 đến +8,10] | Trượt |
| Classifier production | 87/100 (87,00%) | — | 3157 / 6062 | 52,00% | +7,64 [+3,24 đến +12,04] | Thiếu usage |
| Logistic khóa | 78/100 (78,00%) | 49,81% | 875 / 3843 | 31,00% | +2,42 [−2,34 đến +7,35] | Trượt |
| Luna v4 | 82/100 (82,00%) | — | 2845 / 7000 | 24,00% | +7,68 [+2,40 đến +13,28] | Thiếu usage |
| Embedding khóa | 76/100 (76,00%) | 35,80% | 1733 / 4984 | 8,00% | +4,56 [+0,64 đến +9,24] | Trượt |
| Random 50% | 79/100 (79,00%) | 57,22% | 1390 / 3796 | 50,00% | — | Trượt |
| Oracle | 91/100 (91,00%) | 54,71% | 750 / 6265 | 21,00% | — | Đạt |

**Pair 2 chưa có router nào chứng minh đạt G-Core.** Rules-only đúng 87/100 so với 88/100 của Fixed GPT-5.4, nhưng chi phí bằng 79,82%, vượt trần 70%. Oracle đạt 91/100 với 54,71% chi phí. Oracle dùng kết quả chấm để chọn model sau khi đã có đáp án.

Rules-only, Classifier production, Luna v4, Embedding khóa có cận dưới KTC 95% lớn hơn 0 so với random cùng tỷ lệ gửi strong. Random 50% và random cùng tỷ lệ dùng kỳ vọng từ hai kết quả fixed trên cùng ca. Độ trễ random lấy từ phân phối có trọng số của hai baseline.

## Độ phủ chi phí classifier

- **Classifier production** thiếu usage classifier ở **1 ca**. Chi phí đã biết **0,0571890 USD** trên **99/100 ca** có đủ chi phí. Tỷ lệ chi phí và G-Core để trống.
- **Luna v4** thiếu usage classifier ở **9 ca**. Chi phí đã biết **0,0325413 USD** trên **91/100 ca** có đủ chi phí. Tỷ lệ chi phí và G-Core để trống.

## Cách chạy và biên bản void

- SHA-256 tập thử `40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606`. SHA-256 lock Pair 2 `9520c58d85bfd89c51ad178c82b378492791199f6de8443d40ccb086c436ff3f`.
- Attempt 1 đã void. Gemini trả 429 hàng loạt và sổ cũ giữ khoản dự phòng của các lượt 429. Lượt dừng vì ngân sách ở **555/700 lượt đo**. Sổ ghi **0,10874052 USD** đã quyết toán và **0,87891110 USD** dự phòng treo. Vị trí biên bản gốc nằm trong trường `void_record` của báo cáo JSON.
- Attempt 2 dùng `shared_per_case_model`. Cùng ca, model và payload đã che dùng chung kết quả sinh, usage và độ trễ. Mỗi router vẫn thực hiện bước chọn tuyến riêng. Chi phí trong bảng phân bổ phí sinh cho từng chiến lược sử dụng kết quả. Sổ chỉ ghi các lượt gọi thật. Độ trễ cộng thời gian router với thời gian sinh đã đo.
- Lượt thật có **103** cuộc gọi Flash-Lite và **118** cuộc gọi GPT-5.4 để sinh, trong tổng **521** cuộc gọi. Đã quyết toán **0,08401478 USD**. Còn dự phòng **0,0035796 USD** trong **10** lượt thiếu usage.
- Giá Flash-Lite ghim trong lock Pair 2 là **0,30/2,50 USD** mỗi triệu token đầu vào/đầu ra.

## Lượt 1 · Tham chiếu Fixed-Luna

Fixed-Luna ở lượt 1 đạt **105/116** và dùng **3,8%** phí Fixed GPT-5.4 (109/116). Lượt 1 có tập ca và cặp model riêng, nên số liệu chỉ dùng làm tham chiếu. [Báo cáo lượt 1](../11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md).
