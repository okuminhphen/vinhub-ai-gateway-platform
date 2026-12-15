# Benchmark hai máy Sydney · mock 15 giây, SLA đầu cuối 60 giây · 15/12/2026

**Mốc cao nhất đạt trong bảy nấc thử là burst 3.000 ở 80 req/s.** Lượt chậm nhất mất 54,84 giây. Tại 3.500, 1/3.500 lượt mất 60,027 giây dù p95 chỉ 57,68 giây. Tại 4.000, 498 lượt trễ. Mỗi nấc chỉ có một sóng, nên chưa xác định được ngưỡng chính xác giữa 3.000 và 3.500. Production vẫn dùng 1.500.

[JSON theo lượt và phút](system-benchmark-sla60-2026-12-15.json) · [Công cụ và cách tái lập](../../eval/sla60/README.md) · [Đối chứng 13–14/12](system-benchmark-2026-12-14.md)

## Số cho slide

Mũi tên thể hiện **cũ → mới**. Giá trị giống nhau ghi một lần. Dòng chưa có đối chứng ghi riêng kết quả mới. Lượt cũ dùng mock 2 giây, SLA 30 giây, client A/B 30/60 giây. Lượt mới dùng 15 giây, SLA 60 giây, client 75 giây. Latency trong bảng tính trên HTTP 200. IRT là tỷ lệ HTTP 200 có nguồn F04 `irt_router`. RPS thành công bằng số HTTP 200 chia thời gian từ đầu sóng đến khi client cuối kết thúc, gồm cả chờ mock và timeout.

### Slide 9 · Một sóng, gửi đúng bằng CCU

| Cấu hình · CCU | 200 | Timeout (A) / 429 (B) | IRT Auto | Req/s | p95 (s) |
|---|---:|---:|---:|---:|---:|
| A · 100 | 100 | 0 | 0,00% | 14,4 → 4,8 | 6,92 → 20,46 |
| B · 100 | 100 | 0 | 100,00% | 29,3 → 6,1 | 3,34 → 16,38 |
| A · 500 | 500 | 0 | 0,00% → 0,20% | 21,1 → 13,9 | 23,20 → 35,70 |
| B · 500 | 500 | 0 | 100,00% | 58,6 → 23,0 | 8,20 → 21,28 |
| A · 1.000 | 436 → 1.000 | 564 → 0 | 0,00% | 14,5 → 16,7 | 26,84 → 58,29 |
| B · 1.000 | 1.000 | 0 | 100,00% | 66,6 → 35,6 | 14,30 → 27,39 |
| A · 1.500 | 508 → 1.251 | 992 → 249 | 0,00% → 0,08% | 16,9 → 16,7 | 28,67 → 73,41 |
| B · 1.500 | 1.500 | 0 | 100,00% | 69,4 → 43,7 | 20,44 → 33,37 |
| A · 2.000 | 420 → 1.254 | 1.580 → 746 | 0,00% | 13,9 → 16,7 | 29,83 → 73,99 |
| B · 2.000 | 2.000 → 1.506 | 0 → 494 | 100,00% | 71,9 → 43,5 | 26,38 → 33,56 |
| A · 5.000 | 410 → 1.109 | 4.590 → 3.891 | 0,00% | 13,4 → 14,6 | 29,70 → 71,33 |
| B · 5.000 | 2.037 → 1.553 | 2.963 → 3.447 | 100,00% | 68,5 → 42,5 | 28,11 → 35,38 |

Ở A, client mới đợi lâu hơn nên nhận thêm 200, gồm cả phản hồi trễ. Tại 1.500 CCU, 436 lượt thành công sau 60 giây và 249 lượt timeout. Trong 10.100 trace A, 10.098 lần định tuyến dùng `deterministic_fallback` với lý do `IRT_DEADLINE_EXCEEDED`. Trả 200 không bảo đảm đã đi qua IRT.

Ở B, thời gian mock tăng 13 giây làm giảm RPS tính trên một sóng hữu hạn. B dùng burst live 1.500 thay cho 2.000 trong bảng cũ, nên 429 xuất hiện sớm hơn. Để so cùng burst 2.000, dùng hàng 2.000 của slide 10. A và B khác cả pacing, số replica, DB và IRT, do đó không thể quy toàn bộ chênh lệch cho một thay đổi.

### Slide 10 · Điểm gãy khi tăng burst, CCU bằng burst

| Burst | 200 | Req/s | p50 s | p95 s | p99 s | Trễ 30→60 s | EC2 TB % | GCP TB % | Max mới s | Mới |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1.000 | 1.000 | 35,54 | 21,74 | 27,42 | 27,90 | 0 | 44,2 | 39,0 | 28,03 | Đạt |
| 1.500 | 1.500 | 70,13 → 43,62 | 12,56 → 24,91 | 20,38 → 33,32 | 21,15 → 34,09 | 0 | 62,7 → 49,6 | 68,6 → 46,8 | 34,31 | Đạt |
| 2.000 | 2.000 | 71,96 → 47,77 | 15,14 → 28,29 | 26,47 → 40,89 | 27,45 → 41,49 | 0 | 62,3 → 51,5 | 75,4 → 49,9 | 41,65 | Đạt |
| 2.500 | 2.500 | 72,69 → 52,91 | 18,50 → 31,50 | 32,61 → 45,48 | 33,85 → 46,80 | 333 → 0 | 64,7 → 55,8 | 78,0 → 56,8 | 47,13 | Đạt |
| 3.000 | 3.000 | 73,69 → 54,56 | 21,71 → 34,79 | 38,64 → 51,80 | 40,18 → 54,45 | 863 → 0 | 65,8 → 60,0 | 76,6 → 58,4 | 54,84 | Đạt |
| 3.500 | 3.500 | 58,22 | 38,33 | 57,68 | 59,44 | 1 | 61,5 | 60,9 | 60,03 | Gãy |
| 4.000 | 4.000 | 59,79 | 41,73 | 65,01 | 66,31 | 498 | 63,3 | 61,7 | 66,67 | Gãy |

Cột trễ áp ngưỡng của từng đợt. 2.500 và 3.000 từng gãy với SLA 30 giây, nay đạt vì SLA tăng 30 giây trong khi mock tăng 13 giây. CPU trung bình tính cả thời gian chờ mô hình ở cuối sóng. CPU thấp hơn chưa đủ chứng minh chi phí xử lý trên mỗi request giảm.

### Slide 12 · Nginx pacing

| Thiết lập | Chờ lý thuyết cuối sóng (s) | Chờ Nginx p95 (s) | Upstream trừ mock p95 (s) | E2E p95 / max (s) | Trễ |
|---|---:|---:|---:|---:|---:|
| 1.000 @ 80/s | 12,50 | 11,83 | 0,28 | 27,42 / 28,03 | 0 |
| 1.500 @ 80/s | 18,75 | 17,75 | 0,26 | 33,32 / 34,31 | 0 |
| 2.000 @ 80/s | 25,00 | 23,63 | 1,82 | 40,89 / 41,65 | 0 |
| 2.500 @ 80/s | 31,25 | 29,57 | 0,26 | 45,48 / 47,13 | 0 |
| 3.000 @ 80/s | 37,50 | 35,49 | 0,52 | 51,80 / 54,84 | 0 |
| 3.500 @ 80/s | 43,75 | 41,38 | 1,13 | 57,68 / 60,03 | 1 |
| 4.000 @ 80/s | 50,00 | 47,33 | 1,66 | 65,01 / 66,67 | 498 |

Hàng đề xuất cho slide dùng `least_conn`, `keepalive 128`, 80 req/s, burst thử nghiệm 3.000 và 429 cho phần dư. Công thức 3.000/80 + 15 = 52,5 giây, thấp hơn max 54,84 giây. Ước tính sát 60 giây khi burst khoảng 3.600 nếu bỏ qua mọi overhead. Với 3.500, ngân sách dư chỉ 1,25 giây. Client còn phải tạo kết nối, gửi dữ liệu và đợi Gateway. Deadline Gateway bắt đầu sau hàng chờ Nginx.

#### Quá tải cùng tỷ lệ, burst cũ 2.000 → mới 3.000

| Hệ số | Gửi | 200 | 429 | Req/s | p95 s | Max s | p95 429 mới ms | Trễ mới | Kết quả |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,25× | 2.500 → 3.750 | 2.009 → 3.025 | 491 → 725 | 71,27 → 55,61 | 26,78 → 52,27 | 28,02 → 54,27 | 1720,2 | 0 | Tự vệ |
| 1,75× | 3.500 → 5.250 | 2.013 → 3.022 | 1.487 → 2.228 | 70,40 → 54,84 | 27,07 → 52,90 | 28,48 → 54,98 | 2498,4 | 0 | Tự vệ |
| 2,50× | 5.000 → 7.500 | 2.038 → 3.044 | 2.962 → 4.456 | 69,82 → 53,86 | 27,66 → 54,30 | 29,06 → 56,43 | 4437,8 | 0 | Tự vệ |

### Slide 18 · Phân vị và soak

| Burst | p50 cũ → mới (s) | p99 cũ → mới (s) |
|---|---:|---:|
| 1.000 | 21,74 | 27,90 |
| 1.500 | 12,56 → 24,91 | 21,15 → 34,09 |
| 2.000 | 15,14 → 28,29 | 27,45 → 41,49 |
| 2.500 | 18,50 → 31,50 | 33,85 → 46,80 |
| 3.000 | 21,71 → 34,79 | 40,18 → 54,45 |
| 3.500 | 38,33 | 59,44 |
| 4.000 | 41,73 | 66,31 |

Soak 15 phút cũ → mới có tốc độ đặt 65 → 31 req/s, HTTP 200 là 58.499/58.500 → 27.900/27.900, p95 đầu cuối 2,25 → 15,09 giây. IRT p95 cũ 164 ms, nay RPC 56,09 ms và số do router trả về 39,75 ms. Phạm vi hai đồng hồ khác nhau. Tốc độ mới là round(70% × 43,6522) theo B1500, sóng B nhận đủ nhanh nhất. Một sóng không xác định được trần bền vững. Không ngoại suy lượt này thành công suất tối đa theo giờ.

p50 / p95 / p99 toàn đợt là 15,05 / 15,09 / 15,20 giây. Chênh lệch p95 phút 15 trừ phút 1 là +48,7 ms. RAM trung bình EC2 và GCP đổi lần lượt +132,7 và +47,7 MiB. Khoảng 15 phút chưa đủ kết luận về rò bộ nhớ dài hạn. Không so độ trôi với bài 60 phút 30 req/s của đợt trước.

| Phút | 200 / gửi | p50 / p95 / p99 (s) | EC2 RAM TB MiB | GCP RAM TB MiB |
|---|---:|---:|---:|---:|
| 1 | 1860 / 1860 | 15,05 / 15,08 / 15,11 | 4534,5 | 4491,2 |
| 2 | 1860 / 1860 | 15,05 / 15,07 / 15,14 | 4549,7 | 4505,9 |
| 3 | 1860 / 1860 | 15,05 / 15,07 / 15,12 | 4561,9 | 4510,8 |
| 4 | 1860 / 1860 | 15,05 / 15,08 / 15,14 | 4572,0 | 4522,3 |
| 5 | 1860 / 1860 | 15,05 / 15,11 / 15,28 | 4587,2 | 4521,8 |
| 6 | 1860 / 1860 | 15,05 / 15,09 / 15,15 | 4586,3 | 4531,5 |
| 7 | 1860 / 1860 | 15,05 / 15,10 / 15,25 | 4591,9 | 4533,2 |
| 8 | 1860 / 1860 | 15,05 / 15,09 / 15,17 | 4600,2 | 4535,3 |
| 9 | 1860 / 1860 | 15,05 / 15,09 / 15,20 | 4608,6 | 4534,4 |
| 10 | 1860 / 1860 | 15,05 / 15,09 / 15,15 | 4609,4 | 4532,2 |
| 11 | 1860 / 1860 | 15,05 / 15,11 / 15,31 | 4623,9 | 4532,5 |
| 12 | 1860 / 1860 | 15,05 / 15,08 / 15,13 | 4631,5 | 4537,9 |
| 13 | 1860 / 1860 | 15,05 / 15,09 / 15,14 | 4646,8 | 4536,8 |
| 14 | 1860 / 1860 | 15,05 / 15,09 / 15,21 | 4652,5 | 4537,8 |
| 15 | 1860 / 1860 | 15,05 / 15,13 / 15,32 | 4667,2 | 4539,0 |

## Bão hòa và kiểm tra cơ chế bảo vệ

Trong ba lượt quá tải, Nginx ghi thời gian xử lý 429 tối đa 0,000 giây ở độ phân giải log 1 ms. Client vẫn mất tới 4,44 giây ở p95 để nhận 429 tại 7.500 CCU, gồm cả chi phí phát tải và kết nối. Nginx phục hồi hạn mức khi các kết nối lần lượt tới, nên có thể nhận hơn 3.000. Burst giới hạn lượng dồn vượt tốc độ, không phải giới hạn cứng số kết nối.

**Tắt pacing, đặt 100 req/s × 60 giây.** Client gửi đủ 6.000 trong cửa sổ, 200 giảm 6.000 → 5.998, 502 tăng 0 → 2, RPS thành công 68,71 → 71,81, p95 41,43 → 28,04 giây. Cũ có 759 lượt quá 30 giây, mới 0 lượt quá 60 giây. Khác cấu hình DB, tải nền, ngưỡng, tỷ lệ fallback và lần đo, chưa đủ tách riêng nguyên nhân p95 giảm. Hai 502 có thời gian Nginx 16 và 28 ms, không có bản ghi kết thúc Gateway hoặc mock tương ứng. Chưa xác định được nguyên nhân sâu hơn. Tỷ lệ 0,033% dưới 0,1% nhưng xếp gãy theo điều kiện có 5xx.

- Trong 60 giây phát, CPU EC2 TB/đỉnh 99,6/100% cũ → 93,26/100% mới, GCP TB 64,5 → 69,71% (đỉnh mới 90,98%). RAM đỉnh mới 4.541 / 4.568 MiB. Dòng Saturation trong bảng tài nguyên tính cả lúc xử lý nốt. Tồn ở giây 60 tăng 2.032 → 2.289, đỉnh mới 2.309. Chuỗi tồn mỗi 10 giây là 1.000, 1.528, 1.658, 1.733, 2.018, 2.289. Đây là tất cả lượt client chưa kết thúc, bao gồm chờ model. Riêng mock có tối đa 1.639 lượt song song.
- **EC2 là giới hạn thấy trước** với CPU trung vị 100% trong cửa sổ phát. PG active đỉnh vẫn 4/100. GCP còn dư CPU trung bình, nhưng 810/5.998 trace rơi về định tuyến mặc định do quá hạn IRT. RPC p95 3.452 ms trong khi thời gian router báo trên lượt có kết quả p95 585 ms. Hai tập mẫu khác nhau, không lấy hiệu làm thời gian chờ. Ưu tiên giữ pacing, thử tách máy phát tải và thêm Gateway trên máy khác trước khi kết luận cần tăng DB hay IRT.

## Chi tiết 25 lượt

Chốt trước khi đo, đạt khi không trễ và 5xx ≤ 0,1%, tự vệ khi có 429 và phần nhận an toàn. Điều kiện gãy có ưu tiên nếu bất kỳ lượt được nhận nào vượt 60 giây, có 5xx, timeout, lỗi truyền hoặc OOM. JSON giữ thêm `threshold_001` để nhận diện phần chồng lấn. Cột trễ gồm timeout, không cộng hai cột. Phân vị nearest rank trên HTTP 200, trừ các chỉ số riêng ghi khác. Dấu — là không áp dụng hoặc không thu được. A/B là một sóng, S là sweep, O là quá tải tính theo % burst 3.000.

| Lượt | Gửi | 200 | 429 | TO | 5xx | >60s | IRT/200 | Req/s | E2E p50 / p95 / p99 s | F04 p95 s | Upstream trừ mock p95 s | Chờ p95 s | Loại |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A100 | 100 | 100 | 0 | 0 | 0 | 0 | 0,00% | 4,82 | 19,64 / 20,46 / 20,69 | 3,183 | — | — | Đạt |
| B100 | 100 | 100 | 0 | 0 | 0 | 0 | 100,00% | 6,08 | 15,84 / 16,38 / 16,44 | 0,201 | 0,206 | 1,173 | Đạt |
| A500 | 500 | 500 | 0 | 0 | 0 | 0 | 0,20% | 13,86 | 30,10 / 35,70 / 35,91 | 7,042 | — | — | Đạt |
| B500 | 500 | 500 | 0 | 0 | 0 | 0 | 100,00% | 23,04 | 18,47 / 21,28 / 21,58 | 0,194 | 0,201 | 5,914 | Đạt |
| A1000 | 1.000 | 1.000 | 0 | 0 | 0 | 0 | 0,00% | 16,65 | 41,33 / 58,29 / 59,87 | 7,746 | — | — | Đạt |
| B1000 | 1.000 | 1.000 | 0 | 0 | 0 | 0 | 100,00% | 35,64 | 21,77 / 27,39 / 27,88 | 0,236 | 0,371 | 11,801 | Đạt |
| A1500 | 1.500 | 1.251 | 0 | 249 | 0 | 685 | 0,08% | 16,65 | 50,48 / 73,41 / 74,37 | 12,790 | — | — | Gãy |
| B1500 | 1.500 | 1.500 | 0 | 0 | 0 | 0 | 100,00% | 43,65 | 24,88 / 33,37 / 34,11 | 0,226 | 0,272 | 17,747 | Đạt |
| A2000 | 2.000 | 1.254 | 0 | 746 | 0 | 1112 | 0,00% | 16,67 | 49,77 / 73,99 / 74,10 | 12,029 | — | — | Gãy |
| B2000 | 2.000 | 1.506 | 494 | 0 | 0 | 0 | 100,00% | 43,47 | 25,05 / 33,56 / 34,32 | 0,220 | 0,259 | 17,832 | Tự vệ |
| A5000 | 5.000 | 1.109 | 0 | 3891 | 0 | 4309 | 0,00% | 14,64 | 48,32 / 71,33 / 74,23 | 12,337 | — | — | Gãy |
| B5000 | 5.000 | 1.553 | 3.447 | 0 | 0 | 0 | 100,00% | 42,54 | 26,48 / 35,38 / 36,21 | 0,211 | 0,241 | 18,349 | Tự vệ |
| S1000 | 1.000 | 1.000 | 0 | 0 | 0 | 0 | 100,00% | 35,54 | 21,74 / 27,42 / 27,90 | 0,237 | 0,279 | 11,831 | Đạt |
| S1500 | 1.500 | 1.500 | 0 | 0 | 0 | 0 | 100,00% | 43,62 | 24,91 / 33,32 / 34,09 | 0,216 | 0,260 | 17,750 | Đạt |
| S2000 | 2.000 | 2.000 | 0 | 0 | 0 | 0 | 99,95% | 47,77 | 28,29 / 40,89 / 41,49 | 1,103 | 1,825 | 23,626 | Đạt |
| S2500 | 2.500 | 2.500 | 0 | 0 | 0 | 0 | 100,00% | 52,91 | 31,50 / 45,48 / 46,80 | 0,214 | 0,256 | 29,573 | Đạt |
| S3000 | 3.000 | 3.000 | 0 | 0 | 0 | 0 | 100,00% | 54,56 | 34,79 / 51,80 / 54,45 | 0,315 | 0,525 | 35,494 | Đạt |
| S3500 | 3.500 | 3.500 | 0 | 0 | 0 | 1 | 99,94% | 58,22 | 38,33 / 57,68 / 59,44 | 0,743 | 1,132 | 41,380 | Gãy |
| S4000 | 4.000 | 4.000 | 0 | 0 | 0 | 498 | 99,90% | 59,79 | 41,73 / 65,01 / 66,31 | 0,977 | 1,661 | 47,334 | Gãy |
| O125 | 3.750 | 3.025 | 725 | 0 | 0 | 0 | 100,00% | 55,61 | 35,28 / 52,27 / 53,62 | 0,276 | 0,414 | 35,691 | Tự vệ |
| O175 | 5.250 | 3.022 | 2.228 | 0 | 0 | 0 | 100,00% | 54,84 | 35,76 / 52,90 / 54,30 | 0,295 | 0,474 | 35,730 | Tự vệ |
| O250 | 7.500 | 3.044 | 4.456 | 0 | 0 | 0 | 100,00% | 53,86 | 37,06 / 54,30 / 55,78 | 0,514 | 0,975 | 35,986 | Tự vệ |
| Saturation | 6.000 | 5.998 | 0 | 0 | 2 | 0 | 86,50% | 71,81 | 18,34 / 28,04 / 28,90 | 4,537 | 13,039 | 0,001 | Gãy |
| Soak | 27.900 | 27.900 | 0 | 0 | 0 | 0 | 100,00% | 30,49 | 15,05 / 15,09 / 15,20 | 0,069 | 0,084 | 0,001 | Đạt |
| Variable | 304 | 304 | 0 | 0 | 0 | 0 | 100,00% | 16,48 | 8,25 / 11,41 / 14,33 | 0,182 | 0,195 | 3,593 | Đạt |

Tính từng ID rồi mới lấy phân vị. F04 dùng requests.latency_ms/1000 trừ tổng thời gian thực ngủ trong mock, kể cả lượt thử dở. Upstream dùng $upstream_response_time trừ cùng tổng đó. Chờ Nginx ước lượng bằng $request_time − $upstream_response_time, gồm cả I/O ngoài upstream. F04 và Nginx đo hai đoạn khác nhau. Không cộng các p95. A gọi trực tiếp. Client phát tải trong cùng EC2, nên kết quả bao gồm tranh chấp tài nguyên với driver, chưa tính đường truyền Internet của người dùng.

## CPU, RAM và hàng đợi

| Lượt | EC2 CPU TB/đỉnh % | GCP CPU TB/đỉnh % | RAM đỉnh EC2/GCP MiB | Tồn client đỉnh | Mock đồng thời | IRT RPC / service p95 ms | IRT đang gọi đỉnh | PG active/idle đỉnh | Pool đợi p95 ms | Stream/spool đỉnh | OOM |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A100 | 35,6/99,5 | 5,9/20,5 | 3050/5145 | 100 | 100 | 1512,2 / — | 77 | 3/4 | — | 0/0 | 0 |
| B100 | 20,5/64,2 | 8,2/61,1 | 3961/4486 | 100 | 100 | 193,1 / 176,9 | 16 | 0/8 | 0,42 | 87/0 | 0 |
| A500 | 65,3/100,0 | 3,3/18,0 | 3142/5159 | 500 | 499 | 926,7 / — | 44 | 3/12 | — | 0/0 | 0 |
| B500 | 32,2/78,8 | 26,9/86,1 | 4014/4500 | 500 | 500 | 189,6 / 173,2 | 15 | 0/8 | 2,07 | 173/0 | 0 |
| A1000 | 73,9/100,0 | 2,3/14,5 | 3297/5198 | 1000 | 465 | — / — | — | 6/15 | — | 0/0 | 0 |
| B1000 | 46,6/95,2 | 38,6/86,7 | 4089/4512 | 1000 | 1000 | 217,2 / 190,2 | 27 | 1/15 | 2,84 | 185/0 | 0 |
| A1500 | 84,6/100,0 | 2,2/13,5 | 3385/5167 | 1500 | 502 | 4982,0 / — | 222 | 4/14 | — | 0/0 | 0 |
| B1500 | 47,3/90,7 | 46,6/87,4 | 4163/4511 | 1500 | 1206 | 216,9 / 193,9 | 23 | 1/20 | 1,69 | 314/0 | 0 |
| A2000 | 90,8/100,0 | 2,2/15,0 | 3458/5142 | 2000 | 536 | — / — | — | 5/18 | — | 0/0 | 0 |
| B2000 | 49,0/97,0 | 47,9/86,2 | 4195/4536 | 2000 | 1206 | 210,3 / 187,7 | 24 | 0/21 | 2,71 | 325/0 | 0 |
| A5000 | 90,7/100,0 | 2,1/15,1 | 3653/5160 | 5000 | 543 | — / — | — | 6/18 | — | 0/0 | 0 |
| B5000 | 51,3/86,9 | 46,6/87,0 | 4309/4563 | 5000 | 1210 | 200,9 / 183,8 | 26 | 1/21 | 2,17 | 387/0 | 0 |
| S1000 | 44,2/95,1 | 39,0/86,1 | 4223/4546 | 1000 | 1000 | 230,5 / 200,1 | 26 | 0/22 | 2,23 | 362/0 | 0 |
| S1500 | 49,6/100,0 | 46,8/86,8 | 4249/4557 | 1500 | 1205 | 204,7 / 186,4 | 21 | 1/22 | 2,38 | 386/0 | 0 |
| S2000 | 51,5/100,0 | 49,9/86,9 | 4311/4546 | 2000 | 1209 | 920,4 / 262,1 | 120 | 2/29 | 16,02 | 525/0 | 0 |
| S2500 | 55,8/100,0 | 56,8/86,4 | 4317/4562 | 2500 | 1215 | 203,9 / 183,6 | 22 | 1/29 | 2,39 | 390/0 | 0 |
| S3000 | 60,0/100,0 | 58,4/86,7 | 4373/4561 | 3000 | 1226 | 261,7 / 191,7 | 36 | 2/31 | 6,07 | 416/0 | 0 |
| S3500 | 61,5/100,0 | 60,9/88,2 | 4413/4553 | 3500 | 1226 | 644,7 / 282,0 | 99 | 1/32 | 9,58 | 491/0 | 0 |
| S4000 | 63,3/100,0 | 61,7/87,7 | 4444/4565 | 4000 | 1300 | 799,8 / 255,1 | 83 | 1/34 | 14,68 | 467/0 | 0 |
| O125 | 60,3/100,0 | 58,9/86,9 | 4460/4553 | 3750 | 1233 | 232,3 / 194,9 | 37 | 2/34 | 4,99 | 371/0 | 0 |
| O175 | 61,3/100,0 | 57,9/86,1 | 4531/4556 | 5250 | 1245 | 244,5 / 187,4 | 45 | 1/34 | 4,89 | 396/0 | 0 |
| O250 | 64,9/100,0 | 55,2/87,3 | 4621/4563 | 7500 | 1286 | 420,3 / 258,6 | 86 | 1/34 | 8,80 | 436/0 | 0 |
| Saturation | 82,2/100,0 | 57,3/91,0 | 4619/4568 | 2309 | 1639 | 3452,3 / 584,8 | 324 | 4/40 | 37,70 | 402/0 | 0 |
| Soak | 40,9/100,0 | 30,0/49,8 | 4710/4564 | 476 | 474 | 56,1 / 39,8 | 8 | 2/40 | 0,74 | 193/0 | 0 |
| Variable | 31,9/78,4 | 20,0/86,1 | 4543/4502 | 304 | 304 | 175,4 / 154,8 | 15 | 1/40 | 1,23 | 130/0 | 0 |

Mẫu host mỗi giây, PG/Redis/spool khoảng 0,5 giây. Active và idle lấy đỉnh riêng, bỏ kết nối lấy mẫu. CPU host tính theo toàn máy, CPU container trong JSON theo một lõi. RAM host là tổng trừ MemAvailable. Đỉnh có thể rơi giữa hai mẫu. JSON ghi FD và socket từng Gateway, Nginx và CPU/RAM từng container đo, kể cả router.

IRT đang gọi là số khoảng RPC chồng nhau quan sát tại Gateway. Không đo được độ sâu hàng đợi nội bộ IRT qua endpoint hiện có. Một số yêu cầu quá hạn ngay trước hoặc trong RPC, nhất là A, không có thời gian RPC hoặc service. Chỉ tính p95 trên phần có mẫu, xem n trong JSON. Không coi mẫu thiếu là 0. Nginx giữ tối đa 128 kết nối upstream rỗi mỗi worker theo cấu hình. Biến $connection_requests chỉ đo tái sử dụng ở phía client, chưa có số hit upstream thực tế.

| Container EC2 · bão hòa | CPU TB/đỉnh % lõi | RAM đỉnh MiB | FD đỉnh | Socket đỉnh |
|---|---:|---:|---:|---:|
| vhzero-sla-backend-1 | 26,3/53,4 | 329 | 677 | 667 |
| vhzero-sla-backend-2 | 24,6/86,5 | 329 | 597 | 587 |
| vhzero-sla-backend-3 | 25,5/64,0 | 332 | 726 | 716 |
| vhzero-sla-backend-4 | 26,7/59,5 | 328 | 700 | 690 |
| vhzero-sla-db-1 | 8,5/43,5 | 507 | — | — |
| vhzero-sla-driver-1 | 7,3/70,9 | 129 | — | — |
| vhzero-sla-nginx-1 | 1,6/2,7 | 54 | 4668 | 4644 |
| vhzero-sla-redis-1 | 2,3/3,8 | 10 | — | — |

**Gateway có giữ kết nối PG suốt 15 giây không?** Không thấy ở B. Đo trực tiếp từ getconn đến putconn, lần giữ dài nhất trong các lượt mock 15 giây là 4,959 giây, 0 lần giữ từ 15 giây. Khi bão hòa, đợi mượn p95 37,70 ms, giữ p95 88,1 ms. Kết nối idle thuộc pool không đồng nghĩa với request giữ DB. A không có pool, đỉnh tổng PG chỉ 42 dù có tới 543 mock đồng thời. Bằng chứng của A là lấy mẫu, không theo dõi vòng đời từng kết nối.

## Rủi ro thật với model chậm

**Đo qua IRT thật.** 304/304 lựa chọn trùng model được mock lần đầu. 304/304 thành công. Không có lần thử nào chạm 24 hay 25 giây, không có lần gọi dự phòng. Bộ 304 yêu cầu dùng 16 mẫu tổng hợp với hậu tố duy nhất do không có tập test gốc trong checkout. Không thể dùng tỷ lệ 0/304 để đại diện phân bố trong [kết quả IRT v3](../../router/docs/v3/ket_qua_v3.md), nơi DeepSeek chiếm 127/304.

[Gateway](../../src/services/active_gateway.py) lấy `min(attempt_timeout_ms, max(1, request_ms * 2 // 5))`. Với 60.000 ms, ngân sách thực là 24.000 ms dù cấu hình 25.000 ms. Mock ghi nhận đúng 24 giây. Fallback dưới đây là gọi model lần hai, khác với định tuyến mặc định lúc IRT không kịp trả lời.

| Model đầu | Lượt | Dự kiến ≥25s | Chạm trần thực | Gọi dự phòng | Tỷ lệ | 200 |
|---|---:|---:|---:|---:|---:|---:|
| gpt-5.6-luna | 191 | 0 | 0 | 0 | 0,00% | 191 |
| gpt-6.2-sol | 96 | 0 | 0 | 0 | 0,00% | 96 |
| gemini-4-hydrogen | 9 | 0 | 0 | 0 | 0,00% | 9 |
| claude-haiku-5-5 | 8 | 0 | 0 | 0 | 0,00% | 8 |

**Kịch bản tính riêng, không phát thêm request.** Mỗi model giả định được chọn ở cả 304 vị trí. Dùng [độ trễ công khai](../../router/artifacts/cost_latency/latency_public.json), thời gian tới token đầu + số token đầu ra / tốc độ. Số token lấy trung bình train trong [bảng chi phí](../../router/artifacts/cost_latency/cost_latency_table.json), riêng DeepSeek giả định 1.993 token để mô phỏng khoảng 39 giây. Áp cùng dao động ±20% xác định theo model, vị trí và lần gọi. Đây là rủi ro chạm hạn theo giả định, không phải fallback đo trực tiếp.

| Model giả định | Cơ sở (s) | ≥24s / 304 | ≥25s / 304 |
|---|---:|---:|---:|
| claude-opus-5-5 | 18,03 | 0 | 0 |
| claude-sonnet-5-5 | 6,11 | 0 | 0 |
| claude-haiku-5-5 | 9,96 | 0 | 0 |
| gpt-6.2-sol | 6,56 | 0 | 0 |
| gpt-6.2-astra | 8,47 | 0 | 0 |
| gpt-5.6-luna | 5,55 | 0 | 0 |
| gemini-4-neon | 27,55 | 254 | 218 |
| gemini-4-carbon | 38,67 | 304 | 304 |
| gemini-4-hydrogen | 12,17 | 0 | 0 |
| gemini-3.1-flash-lite | 10,84 | 0 | 0 |
| deepseek-v4-flash | 39,00 | 304 | 304 |
| qwen-flash | 6,12 | 0 | 0 |

Nếu cơ cấu 127 DeepSeek/304 lặp lại với giả định trên, riêng DeepSeek đã có thể khiến 41,8% lượt cần xử lý quá hạn. Carbon cũng vượt 25 giây ngay cả ở −20%. Ưu tiên kiểm tra ngân sách còn lại lúc định tuyến và lọc model theo độ trễ dự đoán. Chỉ tăng cấu hình attempt trên 25 giây vẫn vướng giới hạn 40%. Nếu thử thay công thức, cần giữ thời gian cho fallback và trừ cả thời gian xếp hàng khỏi ngân sách đầu cuối. Chưa thay đổi production.

## Cách ly và đối chiếu

Hai máy tại Sydney, EC2 2 vCPU và GCP 6 vCPU, WireGuard. Dùng image Gateway `db-hardened-prod`. A dùng một Gateway khởi động lại giữa các sóng, PG17 mặc định, không pool, không cache policy, trace đồng bộ, một IRT cũ 1 vCPU cổng 8091, timeout IRT 2 giây. B dùng bốn Gateway, pool 10 mỗi bản, policy cache 5 giây, ghi trace bất đồng bộ, PG17 shared_buffers 512 MiB, work_mem 8 MiB, wal_buffers 16 MiB, max_connections 100, Redis 7.4 AOF everysec, IRT 5 worker microbatch 4/5 ms cổng 8090, timeout IRT 3 giây. Mỗi cấu hình có DB zero riêng. Nginx chỉ đổi burst hoặc tắt pacing trong project đo.

Mock nội bộ thay acompletion, trả usage giả 40/20 để ghi giá quy đổi. Socket Gateway giới hạn trong PG, Redis và địa chỉ IRT cho phép. Kết thúc chỉ xuất dữ liệu khi không có cờ chặn kết nối. Lượt thực tế điều phối qua SSH theo từng giai đoạn. Sau đo đã đóng gói thành run.py và rút ngắn chờ đối soát khi Nginx trả 502. Chưa chạy lại toàn bộ tải bằng lệnh đóng gói. Không nạp khóa provider. Bypass response cache. Chỉ số chi phí dưới đây áp dụng cho LLM của bài đo, không tính chi phí hạ tầng hoặc lưu lượng người dùng khác.

| Stack | ID DB | ID mock | Lượt gọi mock | Hoàn tất | Có giá | Thiếu / thừa | 429 Nginx | OOM Docker |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 10.100 | 10.100 | 10.100 | 10.100 | 10.100 | 0 / 0 | 0 | 0 |
| B | 66.952 | 66.952 | 66.952 | 66.952 | 66.952 | 0 / 0 | 11.350 | 0 |

Đối chiếu tập ID sau khi xả hàng đợi, SHA-256 trong JSON. Timeout client ở A không hủy ngay công việc phía server. Hai lỗi 502 trong bài bão hòa không đi đến mock. Tổng 88.404 yêu cầu, 72.166 HTTP 200. Cache hit 0, external_llm_calls 0, chi phí LLM thực $0.00.

Health production 3.256/3.256 lần HTTP 200. GCP gián đoạn lấy mẫu 128,73 giây giữa hai cửa sổ phát tải A và B, bắt đầu khi client A5000 đã kết thúc và Gateway còn xử lý nốt. Trong các cửa sổ client, khoảng cách mẫu GCP lớn nhất 1,21 giây. Đồng hồ F04 và mock gồm cả các trace xả muộn khi đối soát tổng số, còn CPU và RAM từng lượt tính trong cửa sổ client.

Hậu kiểm hai máy không còn container, network hay volume vhzero. Cổng 8091 đóng. EC2 còn 11 container, 4/4 backend healthy, bảng requests production 82 dòng trước và sau. GCP 5/5 IRT healthy. WireGuard RX/TX drops 0 cả hai đầu. Health công khai và IRT qua WireGuard trả 200. Timer chuyển log active và lần chạy gần nhất thành công. Stream B cuối kỳ còn 0 dòng và 0 pending. Không đổi cấu hình production.
