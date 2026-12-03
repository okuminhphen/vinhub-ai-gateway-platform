# Báo cáo Router v2 trên held-out

Lượt đánh giá dùng GPT-6 Luna và GPT-5.4, bảy chiến lược và oracle tính hậu nghiệm. Báo cáo dùng 116/160 ca chấm tự động. 44 ca rubric được bỏ qua. Cả bảy chiến lược hoàn tất và chấm đủ 116/116 ca, với 0 lỗi provider.

Nguồn số liệu là [report.json](report.json), bản tổng hợp đã publish. G-Core yêu cầu chất lượng cách Fixed-GPT-5.4 tối đa 5 điểm phần trăm và tổng phí sinh + router tối đa 70% chi phí của đối chứng đó.

Kết luận bổ sung cho các dòng thiếu usage nằm trong [phụ lục G-Core theo cận chi phí](G_CORE_BOUNDS.md).

## Kết quả trên ca tự động

| Chiến lược | Đúng/có điểm | Chi phí so với Fixed-GPT-5.4 | Gửi strong | Fallback | G-Core | Pareto | Bootstrap 95% với Fixed-Luna (đpt) | Bootstrap 95% với Fixed-GPT-5.4 (đpt) |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| Fixed-Luna | 105/116 | 3,8% | 0,0% | 0,0% | Đạt | Có | [0,0 đến 0,0] · 116 cặp | [−9,5 đến +2,6] · 116 cặp |
| Fixed-GPT-5.4 | 109/116 | 100,0% | 100,0% | 0,0% | Trượt | Không | [−2,6 đến +9,5] · 116 cặp | [0,0 đến 0,0] · 116 cặp |
| Rules-only | 106/116 | 62,5% | 55,2% | 0,0% | Đạt | Không | [−4,3 đến +6,0] · 116 cặp | [−6,9 đến +0,9] · 116 cặp |
| Classifier production | 106/116 | 101,2% | 62,1% | 51,7% | Trượt | Không | [−3,5 đến +5,2] · 116 cặp | [−6,9 đến +1,7] · 116 cặp |
| Rules best · logistic | 103/116 | 3,8% | 0,0% | 0,0% | Trượt | Không | [−6,9 đến +2,6] · 116 cặp | [−10,3 đến 0,0] · 116 cặp |
| LLM best · Luna v4 | 106/116 | 55,7% (phí 114/116 ca) | 30,2% | 6,0% | Thiếu dữ liệu | Thiếu dữ liệu | [−3,5 đến +5,2] · 116 cặp | [−6,9 đến +1,7] · 116 cặp |
| Embedding best · kNN | 103/116 | 7,8% | 6,0% | 0,0% | Trượt | Không | [−6,0 đến +2,6] · 116 cặp | [−11,2 đến 0,0] · 116 cặp |
| Oracle | 113/116 | 10,7% | — | — | — | Có | [+2,6 đến +12,1] · 116 cặp | [+0,9 đến +6,9] · 116 cặp |

Tỷ lệ strong là model được chọn ở lượt sinh đầu. Chỉ số fallback gộp ca classifier không đủ confidence, timeout hoặc lỗi với ca có nhiều hơn một lượt sinh trong cùng request. Oracle đúng khi ít nhất một đối chứng đúng. Mỗi chênh lệch ghép cặp với một đối chứng là 0 hoặc +1, và tổng số +1 bằng số câu đúng thêm. Khoảng bootstrap của oracle tính từ phân phối nhị thức chính xác của phép lấy mẫu lại với số +1 này. Tệp tổng hợp thiếu tỉ lệ gửi strong của oracle. Oracle là đối chiếu hậu nghiệm, với G-Core và fallback không áp dụng.

## Kết luận

- **Fixed-Luna đạt G-Core**, đúng **105/116**, dùng **3,8%** chi phí Fixed-GPT-5.4 và nằm trên biên Pareto. Không router nào vừa giảm chi phí vừa tăng số câu đúng so với Fixed-Luna. Rules-only đạt G-Core với 106/116, nhưng dùng 62,5% chi phí Fixed-GPT-5.4.
- **Độ không chắc chắn.** Luna − GPT-5.4 là **−3,4 điểm phần trăm**, KTC 95% **[−9,5 đến +2,6]** trên 116 cặp. Cỡ mẫu này chưa loại trừ khả năng Luna thấp hơn GPT-5.4 quá 5 điểm phần trăm. G-Core ở đây dùng chênh lệch điểm quan sát.
- **Classifier production** (GPT-5.4 nano, prompt v4, ngưỡng 0,70) ghi nhận fallback **51,7%** (60/116). Chỉ số gồm tuyến an toàn khi confidence thấp hoặc classifier lỗi/timeout. Báo cáo tổng hợp không tách riêng các nguyên nhân. Tổng phí bằng **101,2%** Fixed-GPT-5.4.
- **LLM best thiếu dữ liệu G-Core và Pareto.** Hai ca thiếu usage. Chất lượng đo được là 106/116. Chi phí có số đo là **0,04040110 USD trên 114/116 ca**, tương đương 55,7% tổng phí Fixed-GPT-5.4 trên 116 ca. JSON đã publish không có điểm tách riêng cho nhóm 114 ca có usage.

## Giới hạn

- Rubric nằm ngoài G-Core vì GPT-4o trượt hiệu chuẩn so với người chấm (48/60 phiếu khớp, κ Cohen 0,49). Rater-a là LLM.
- Scorer reference được ghim ở reference-v2. GPT-5.4 mini, Gemini Flash-Lite và GPT-OSS chỉ có số liệu dev cũ trong chương trình này.

## Tổng chi phí chương trình eval

Các giai đoạn dùng sổ riêng. Khoản dự phòng là chi phí tối đa đang giữ cho lượt chưa có usage. Tái sử dụng kết quả đã ghi trước đó không phát sinh phí lần hai.

| Giai đoạn | Đã quyết toán (USD) | Dự phòng (USD) | Tổng giữ ngân sách (USD) |
| --- | ---: | ---: | ---: |
| 01/12 · Ma trận, judge và embedding | 1,27787345 | 0,00510530 | 1,28297875 |
| D1–D4 · Đối chiếu model mạnh | 0,59767000 | 0,74129655 | 1,33896655 |
| F2–F6 · Scorer v2 và judge | 0,88771370 | 0,09392750 | 0,98164120 |
| H1–H4 · Judge v3, classifier và fit | 0,34853150 | 0,00387230 | 0,35240380 |
| Held-out · Bảy chiến lược | 0,24437861 | 0,00073150 | 0,24511011 |
| **Tổng** | **3,35616726** | **0,84493315** | **4,20110041** |

Riêng held-out có **1.298 lượt gọi** và **2 lượt thiếu usage**. Nguồn các giai đoạn trước là [biên bản dev](../../router-v2/DEV_REPORT.md) và [biên bản H1–H4](../../../router_heldout_final.md).
