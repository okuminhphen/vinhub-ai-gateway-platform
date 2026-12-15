# Benchmark bản sao production · Sydney · 15/12/2026

**Giữ nguyên 80 req/s, burst 1.500. Không có cấu hình đạt toàn bộ tiêu chí.** Không coi cấu hình đang chạy là mức đã được chứng minh an toàn cho kịch bản model chậm. Không dùng mức 3.000 của mock 15 giây làm cam kết cho model thật.

[Bảng số liệu JSON](system-benchmark-prod-parity-2026-12-15.json) · [Dữ liệu client đã bỏ định danh](system-benchmark-prod-parity-2026-12-15-client.json) · [Công cụ](../../eval/sla60/parity/README.md) · [Đợt 15 giây](system-benchmark-sla60-2026-12-15.md)

## Quyết định cho production

| Tham số | Trước | Sau |
|---|---:|---:|
| Rate / burst trên cả hai Nginx | 80 / 1.500 | 80 / 1.500 |
| Gateway / pool mỗi replica | 4 / 10 | 4 / 10 |
| Hạn mức mỗi app | 60/phút | 60/phút |
| Deadline / trần mỗi lần thử thực tế | 60 / 24 giây | 60 / 24 giây |
| Router | 5 worker, timeout 3 giây | Giữ nguyên |

Quyết định sơ bộ lúc 11h59 giờ Việt Nam, xác nhận sau soak. Không có giờ áp dụng vì không triển khai. Không sửa file, reload, restart, migrate hay ghi DB production. Không tạo bản sao lưu chứa secret hoặc dump khi không triển khai. **Khôi phục** không có thay đổi cần đảo ngược, không chạy lệnh restore. Kiểm tra chỉ đọc bằng `sudo docker exec smartroute-public-proxy-1 nginx -T 2>&1 | grep -E 'rate=80r/s|burst=1500'` và lặp với `smartroute-proxy-1`.

Tiêu chí đã chốt trước khi đo gồm 0 lượt nhận vượt 60 giây, 5xx ≤ 0,1% số nhận, 0 OOM, IRT Auto ≥ 99% ở tải danh định và health production 100%. Timeout client 75 giây được tính trễ, cũng làm lượt không đạt. Nếu có nhiều cấu hình đạt, chọn RPS thành công cao nhất tại burst lớn nhất đạt, chênh dưới 5% ưu tiên ít thay đổi hơn. Không có ứng viên để áp dụng quy tắc 5%.

Đợt đầu chỉ 800 qua điều kiện lỗi và độ trễ. Hai lượt lặp ở 800 đều trượt. Cả 70 và 90 req/s ở 800 đều trượt. Chọn tải danh định 14 req/s = round(70% × 19,3219), từ thông lượng thành công cao nhất của bốn sóng đầu, kể cả sóng lỗi. Đây là ước lượng theo sóng, chưa xác định được trần tải liên tục đạt SLA.

## Số cho slide

### Slide 9 · A cũ và B hiện tại

A lấy từ lượt 15/12, mock 15 giây cố định, 1 Gateway và 1 IRT. B là bản sao 4 Gateway, 5 IRT, HTTPS, burst 1.500, 150 app và độ trễ cưỡng bức sau chuỗi quá tải. Hai bộ khác cả workload, trạng thái và đường truyền, không dùng để tính hệ số tăng tốc. IRT tính trên HTTP 200. TO là timeout client.

| CCU | A 200 | A TO | A IRT % | A req/s | A p95 s | B 200 | B TO / 429 / 5xx | B IRT % | B req/s | B p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 500 | 500 | 0 | 0,20 | 13,86 | 35,70 | 346 | 0 / 0 / 154 | 0,00 | 5,38 | 48,35 |
| 1000 | 1000 | 0 | 0,00 | 16,65 | 58,29 | 929 | 0 / 0 / 71 | 0,00 | 12,90 | 55,75 |
| 1500 | 1251 | 249 | 0,08 | 16,65 | 73,41 | 1125 | 14 / 0 / 361 | 0,00 | 14,97 | 65,23 |

### Slide 10 và phụ lục A · Điểm gãy và phân vị từng nấc

| Lượt | Rate | Burst | 200 | 5xx | TO | >60s | Req/s | p50 / p95 / p99 / max 200 (s) | Max nhận (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| F800 | 80 | 800 | 800 | 0 | 0 | 0 | 14,76 | 27,61 / 50,98 / 53,02 / 54,11 | 54,11 |
| F800b | 80 | 800 | 277 | 523 | 0 | 110 | 3,91 | 27,90 / 43,10 / 47,90 / 50,36 | 70,76 |
| F800c | 80 | 800 | 453 | 347 | 0 | 46 | 6,19 | 31,64 / 56,14 / 57,99 / 59,87 | 73,03 |
| F1000 | 80 | 1000 | 947 | 53 | 0 | 2 | 15,64 | 31,72 / 55,89 / 58,15 / 60,42 | 60,42 |
| F1000b | 80 | 1000 | 715 | 285 | 0 | 96 | 9,90 | 32,27 / 57,86 / 62,10 / 63,93 | 72,06 |
| F1000c | 80 | 1000 | 849 | 151 | 0 | 11 | 13,43 | 31,85 / 57,45 / 60,15 / 63,09 | 63,09 |
| F1500 | 80 | 1500 | 1002 | 498 | 0 | 76 | 14,02 | 39,09 / 63,46 / 68,43 / 71,23 | 71,23 |
| F2000 | 80 | 2000 | 1455 | 464 | 81 | 504 | 19,32 | 45,47 / 68,39 / 73,00 / 74,89 | 75,00 |
| F70 | 70 | 800 | 630 | 170 | 0 | 55 | 8,98 | 29,80 / 51,96 / 54,27 / 56,01 | 70,00 |
| F90 | 90 | 800 | 676 | 124 | 0 | 55 | 10,13 | 26,41 / 51,92 / 54,55 / 56,21 | 66,60 |

Ở 800, lần xấu nhất chỉ 277/800 thành công và 110 lượt trễ. Ở 1.000 là 715/1.000 và 96 lượt trễ. Không suy ra burst an toàn nhỏ hơn 800 nếu chưa đo. Mô hình gần đúng 800/80 + 50 = 60 giây không dành thời gian cho TLS, chọn model hoặc các lần thử bổ sung. Không thể chỉ dùng p95 phản hồi thành công để xác nhận SLA.

### Slide 16 · Đánh đổi

| Cơ chế | Lợi ích | Giới hạn đo được |
|---|---|---|
| Pacing 80 req/s, burst 1.500, trả 429 | Từ chối 1.401/3.000 tại Nginx, 0 do app | 1.008 HTTP 200, 554 HTTP 5xx, 37 timeout và 295 lượt trễ trong phần nhận. Pacing không bảo đảm model dự phòng kịp hạn. |

### Slide 18 · Cấu hình đang chạy

HTTPS → public-proxy → 4 Gateway, least_conn, keepalive 128, 80 req/s, burst 1.500, 429. Proxy nội bộ có cùng hạn mức, là đường riêng. Không tăng burst trước pitching. Bài bão hòa cũ 100 req/s × 60 giây tắt pacing có 5.998/6.000 HTTP 200, 2 HTTP 502, CPU EC2 93,26% TB và 100% đỉnh, GCP 69,71% TB. [Nguồn đo mock 15 giây](system-benchmark-sla60-2026-12-15.md), không đo lại ở đợt này.

### Phụ lục A · Soak 10 phút và kiểm tra sau khi khởi động lại

Soak sau quá tải phát 8.400 lượt trong 600 giây. 4.706 HTTP 200 (56,02%), 3.370 HTTP 503, 324 HTTP 504, không lượt quá 60 giây. IRT Auto 0,00%. Đã trượt điều kiện lỗi và IRT. RPS có tính thời gian xả nốt. Không thay kết quả này bằng hai phép thử ngắn sau đó.

| Phút | 200 | p50 / p95 / p99 / max (s) | CPU EC2 / GCP TB % | RAM EC2 / GCP TB MiB |
|---|---:|---:|---:|---:|
| 1 | 521 | 14,19 / 38,35 / 38,90 / 40,17 | 42,3 / 2,7 | 4776 / 4864 |
| 2 | 440 | 14,15 / 39,85 / 41,12 / 41,57 | 41,4 / 2,2 | 4788 / 4921 |
| 3 | 226 | 14,51 / 37,41 / 40,16 / 41,16 | 43,4 / 2,2 | 4784 / 4918 |
| 4 | 424 | 14,54 / 39,31 / 41,25 / 41,56 | 39,6 / 2,2 | 4783 / 4919 |
| 5 | 466 | 14,84 / 38,79 / 40,89 / 41,65 | 43,5 / 2,2 | 4790 / 4924 |
| 6 | 383 | 14,43 / 38,63 / 39,89 / 40,02 | 42,9 / 2,3 | 4790 / 4921 |
| 7 | 340 | 14,75 / 39,78 / 41,18 / 41,41 | 42,3 / 2,3 | 4795 / 4902 |
| 8 | 699 | 15,43 / 39,34 / 40,25 / 41,12 | 40,3 / 2,2 | 4798 / 4900 |
| 9 | 491 | 14,81 / 39,70 / 41,22 / 41,62 | 42,3 / 2,1 | 4802 / 4900 |
| 10 | 716 | 14,96 / 39,08 / 39,97 / 40,36 | 38,8 / 2,3 | 4798 / 4894 |

**Đối chứng 14 req/s trong 120 giây**, khởi động lại riêng 4 Gateway tạm trước mỗi lượt. Theo model thật có 1680/1.680 HTTP 200, IRT 100,00%, p95 28,85 giây. Cưỡng bức có 1476/1.680 HTTP 200, IRT 100,00%, p95 37,02 giây. Kết quả phụ thuộc trạng thái trước khi đo. Chưa cô lập được lỗi ở client HTTP, hàng đợi hay trạng thái provider. Health 200 không xác nhận định tuyến IRT thành công. Không lấy tỷ lệ lỗi của mô phỏng cưỡng bức làm dự báo production.

## So khớp bản sao với production

| Hạng mục | Kết quả kiểm tra và sai khác |
|---|---:|
| Máy | Cùng EC2 và GCP Sydney, tách Compose vhpar, mạng, volume, DB zero và Redis. EC2 chia CPU với production. Driver đặt trên GCP dùng chung CPU với 5 worker IRT thật. |
| Đường vào | Theo lựa chọn của Phụng, HTTPS qua WireGuard tới 8443, TLS tự ký được client xác minh theo tên miền, không mở firewall. Không đo Internet public. Public proxy live đi thẳng backend. FChain đổi upstream tạm qua proxy nội bộ để kiểm tra hai tầng. |
| Nginx | Sao chép nginx.conf, internal.conf, public-http và public-https từ EC2. Bổ sung log timing, thay cert và cổng bind. Không chạy frontend, jobs. Tên frontend trỏ loopback trong bản sao vì không phát request UI. Rate và burst thay riêng theo lượt. |
| Gateway | Cùng image ID 4/4 `sha256:73d017cb27bf959267eb8d8ba172a52997fa7598fa87ee1d732e57d6bc44f7d1`. Không pull backend hoặc sửa code sản phẩm. Entry point tạm thay acompletion và đo thời gian. |
| Môi trường | Đối chiếu 57 biến runtime. 48 tên trong .env đều hiện diện. Hai biến image frontend trên đĩa khác runtime, dùng runtime. 10 khác biệt với runtime gồm AUTH_ADMIN_EMAIL, AUTH_ADMIN_PASSWORD, AUTH_SECRET, DATABASE_URL, F01_EXTERNAL_EGRESS_APP_IDS, OPENAI_API_KEY, POSTGRES_DB, POSTGRES_PASSWORD, PROVIDER_CREDENTIAL_ENCRYPTION_KEY, TYPESAFE_API_KEY. Thay email quản trị và bí mật, tên DB và ánh xạ ID app tổng hợp. Không mang allowlist thật. Redis dùng tên service riêng cùng chuỗi cấu hình. |
| Postgres và Redis | Cùng image và command. PostgreSQL 17, shared_buffers 512 MiB, work_mem 8 MiB, wal_buffers 16 MiB, effective_cache_size 1.536 MiB, max_connections 100. Redis 7.4 AOF. DB mới, không sao chép lịch sử. |
| Policy | Chỉ đọc snapshot policy_v45 balanced và gp_v2, 11 model enabled. Kiểm tra 150/150 liên kết, không sao chép khóa. Đây là cặp yêu cầu cho benchmark, khác một số app pilot. |
| Hạn mức | 150 app, 150 key tạm, round-robin, mặc định 60/phút/app. Tối đa 20 lần bắt đầu trong cửa sổ trượt 60 giây mỗi app. Cache bypass. 10% gắn thêm cả email và điện thoại giả. |
| LLM | Mock nội bộ trả usage quy ước. Không dùng khóa provider, chặn socket ngoài PG, Redis và IRT. Không có file báo chặn. external_llm_calls = 0, chi phí LLM thực $0.00. Không tính phí VM. |

## Kịch bản và giới hạn

Không tìm thấy đúng tập v3 trong thời hạn tìm kiếm. Dùng 304 dòng đầu của tập test 305 câu v2, lưu ID blob trong công cụ. Gọi tham chiếu trực tiếp với đầy đủ request. Gateway từ chối 55 tham số tools ở lượt chuẩn bị, nên bài chính chỉ giữ model và messages, luân phiên 304 câu. 20 lượt kiểm tra ban đầu và 310 lượt thử định dạng không tính trong các bảng. Chi tiết mẫu và mã tái lập ở README.

IRT trực tiếp chọn DeepSeek 125/304 (41,12%) so với [v3](../../router/docs/v3/ket_qua_v3.md) 127/304 (41,78%). Qua Gateway, Natural chỉ có 31/500 (6,2%) chọn DeepSeek, 198/500 qua IRT, 253 quá hạn IRT và 49 IRT quá tải. Các lượt F dùng chu kỳ tham chiếu 304 vị trí, đổi 2 Haiku sang DeepSeek để có đủ 127. Không có bảng đầy đủ của v3 để xác minh các model khác. Tỷ lệ trên từng sóng có thể khác do đoạn cuối chu kỳ và các lượt không tới mock.

Độ trễ theo ttfat_s + token ra / tok_s, jitter ±20% xác định theo chỉ số, model và lần thử. Dùng [bảng công khai](../../router/artifacts/cost_latency/latency_public.json) cùng ước lượng token của PR #153, riêng DeepSeek giả định 1.993 token. Hạn mỗi lần gọi min(25, 40% × 60) = 24 giây. Cưỡng bức chỉ đổi thời gian của lần đầu, giữ nguyên provider Gateway chọn. Các lần sau dùng thời gian của model dự phòng thật. Việc gán độ trễ dài cho provider nhanh có thể làm mở circuit breaker của provider đó. Đây là kiểm thử sức chịu lỗi, không tái hiện chính xác thị phần lỗi của từng provider.

Gateway giữ trạng thái giữa các sóng cho đến hai lượt Fresh. Khoảng nghỉ điều phối sau lượt đầu là 6 giây cộng thời gian kiểm tra và reload, từ lần lặp là 32 giây cộng chi phí điều phối. Không kiểm soát được tải nền hoặc trạng thái pool như khi chạy từng mốc độc lập. Đề xuất đo vòng đời pool HTTPX và thời gian chờ lấy kết nối IRT sau quá tải, thêm cảnh báo theo tỷ lệ IRT thực và NO_ROUTE. Thử giới hạn model theo ngân sách còn lại trước khi xem xét tăng timeout hoặc số replica. Chưa thay đổi các tham số này.

## Chi tiết từng lượt

F là cưỡng bức. FW là sóng xác nhận, FOver là quá tải, FChain đi hai proxy. Natural và NaturalFresh dùng độ trễ đúng model. Phân vị nearest rank tính trên 200. Max nhận gồm cả lỗi và thời gian chờ đến khi client từ bỏ. Lượt TO 75 giây chỉ là cận dưới cho thời gian xử lý thật. E2E gồm TLS và hàng chờ. Số trễ bao gồm TO.

| Lượt | Gửi | 200 | 5xx | TO | >60s | Req/s | p50 / p95 / p99 / max (s) | 429 Nginx / app | IRT/200 % | Gọi ≥2 lần |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Natural | 500 | 500 | 0 | 0 | 0 | 11,65 | 14,12 / 21,39 / 38,88 / 42,84 | 0 / 0 | 39,60 | 16 |
| F800 | 800 | 800 | 0 | 0 | 0 | 14,76 | 27,61 / 50,98 / 53,02 / 54,11 | 0 / 0 | 29,25 | 360 |
| F1000 | 1000 | 947 | 53 | 0 | 2 | 15,64 | 31,72 / 55,89 / 58,15 / 60,42 | 0 / 0 | 30,52 | 404 |
| F1500 | 1500 | 1002 | 498 | 0 | 76 | 14,02 | 39,09 / 63,46 / 68,43 / 71,23 | 0 / 0 | 37,33 | 408 |
| F2000 | 2000 | 1455 | 464 | 81 | 504 | 19,32 | 45,47 / 68,39 / 73,00 / 74,89 | 0 / 0 | 45,09 | 568 |
| F800b | 800 | 277 | 523 | 0 | 110 | 3,91 | 27,90 / 43,10 / 47,90 / 50,36 | 0 / 0 | 54,87 | 130 |
| F1000b | 1000 | 715 | 285 | 0 | 96 | 9,90 | 32,27 / 57,86 / 62,10 / 63,93 | 0 / 0 | 37,34 | 303 |
| F800c | 800 | 453 | 347 | 0 | 46 | 6,19 | 31,64 / 56,14 / 57,99 / 59,87 | 0 / 0 | 23,84 | 199 |
| F1000c | 1000 | 849 | 151 | 0 | 11 | 13,43 | 31,85 / 57,45 / 60,15 / 63,09 | 0 / 0 | 27,68 | 342 |
| F70 | 800 | 630 | 170 | 0 | 55 | 8,98 | 29,80 / 51,96 / 54,27 / 56,01 | 0 / 0 | 30,00 | 303 |
| F90 | 800 | 676 | 124 | 0 | 55 | 10,13 | 26,41 / 51,92 / 54,55 / 56,21 | 0 / 0 | 11,54 | 334 |
| FW500 | 500 | 346 | 154 | 0 | 25 | 5,38 | 25,07 / 48,35 / 50,73 / 51,89 | 0 / 0 | 0,00 | 156 |
| FW1000 | 1000 | 929 | 71 | 0 | 70 | 12,90 | 30,86 / 55,75 / 58,80 / 60,58 | 0 / 0 | 0,00 | 457 |
| FW1500 | 1500 | 1125 | 361 | 14 | 258 | 14,97 | 38,84 / 65,23 / 69,78 / 73,04 | 0 / 0 | 0,00 | 479 |
| FOver | 3000 | 1008 | 554 | 37 | 295 | 13,39 | 40,59 / 65,31 / 73,65 / 74,84 | 1401 / 0 | 0,00 | 332 |
| FChain | 1500 | 872 | 628 | 0 | 67 | 12,21 | 38,27 / 60,41 / 68,39 / 71,24 | 0 / 0 | 0,00 | 305 |
| FSoak | 8400 | 4706 | 3694 | 0 | 0 | 7,28 | 14,66 / 39,20 / 40,77 / 41,65 | 0 / 0 | 0,00 | 2027 |
| NaturalFresh | 1680 | 1680 | 0 | 0 | 0 | 11,05 | 6,72 / 28,85 / 35,47 / 38,60 | 0 / 0 | 100,00 | 85 |
| FFresh | 1680 | 1476 | 204 | 0 | 0 | 8,91 | 12,48 / 37,02 / 38,31 / 38,75 | 0 / 0 | 100,00 | 618 |

F04 = latency_ms/1.000 trừ tổng thời gian mock từng ID. Upstream = upstream_response_time trừ mock. Chờ = request_time trừ upstream_response_time, cộng cả hai tầng với FChain. Chỉ số này gồm I/O, không thuần hàng đợi. CPU là TB / đỉnh toàn host, driver quy đổi theo 6 vCPU GCP, mẫu cgroup có thể bỏ sót lúc khởi tạo. RAM là đỉnh host. PG active và idle là hai đỉnh riêng. Pool đo từ getconn và putconn.

| Lượt | p95 F04 / upstream / chờ (s) | EC2 CPU % | GCP CPU % | Driver % GCP | RAM EC2 / GCP MiB | PG active / idle | Pool đợi p95 ms | Giữ p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Natural | 4,976 / 5,545 / 5,591 | 37,9 / 100,0 | 23,6 / 85,8 | 0,1 / 0,7 | 4317 / 4955 | 0 / 24 | 33,15 | 0,074 |
| F800 | 4,864 / 7,998 / 9,092 | 44,8 / 100,0 | 28,2 / 86,3 | 0,1 / 0,7 | 4419 / 5104 | 0 / 27 | 35,01 | 0,092 |
| F1000 | 4,768 / 11,088 / 11,469 | 52,1 / 100,0 | 33,3 / 86,5 | 0,1 / 0,8 | 4505 / 5201 | 1 / 30 | 34,09 | 0,084 |
| F1500 | 5,105 / 13,443 / 17,102 | 60,2 / 100,0 | 38,3 / 86,6 | 0,6 / 16,1 | 4549 / 5346 | 1 / 32 | 36,31 | 0,085 |
| F2000 | 7,175 / 22,558 / 22,604 | 75,1 / 100,0 | 43,7 / 86,4 | 0,4 / 12,8 | 4654 / 5524 | 3 / 36 | 35,81 | 0,094 |
| F800b | 9,610 / 12,399 / 9,253 | 44,4 / 100,0 | 16,9 / 84,7 | 0,4 / 16,3 | 4642 / 5112 | 1 / 36 | 27,32 | 0,078 |
| F1000b | 5,829 / 14,659 / 10,640 | 50,6 / 100,0 | 19,9 / 87,5 | 0,3 / 12,4 | 4698 / 5200 | 0 / 36 | 35,11 | 0,084 |
| F800c | 9,852 / 13,560 / 9,323 | 44,6 / 100,0 | 10,9 / 72,6 | 0,1 / 0,5 | 4679 / 5105 | 1 / 36 | 30,73 | 0,075 |
| F1000c | 6,603 / 12,717 / 11,284 | 52,7 / 100,0 | 13,8 / 79,4 | 0,1 / 0,8 | 4679 / 5173 | 1 / 38 | 33,37 | 0,078 |
| F70 | 7,730 / 11,924 / 10,548 | 42,6 / 100,0 | 9,3 / 61,0 | 0,1 / 0,6 | 4689 / 5092 | 1 / 39 | 36,65 | 0,084 |
| F90 | 5,206 / 10,732 / 7,652 | 42,9 / 100,0 | 6,5 / 57,1 | 0,1 / 0,7 | 4704 / 5101 | 1 / 40 | 35,86 | 0,082 |
| FW500 | 4,945 / 10,612 / 5,687 | 37,7 / 100,0 | 2,3 / 19,5 | 0,1 / 0,4 | 4696 / 4983 | 1 / 40 | 22,25 | 0,060 |
| FW1000 | 4,643 / 10,862 / 11,754 | 46,4 / 100,0 | 2,6 / 21,9 | 0,1 / 0,8 | 4737 / 5179 | 1 / 40 | 36,15 | 0,089 |
| FW1500 | 9,330 / 19,671 / 15,712 | 61,2 / 100,0 | 2,9 / 23,0 | 0,3 / 9,4 | 4805 / 5353 | 2 / 40 | 34,50 | 0,089 |
| FOver | 7,121 / 25,873 / 18,418 | 66,1 / 100,0 | 3,5 / 27,7 | 1,0 / 16,5 | 4867 / 5847 | 2 / 40 | 36,42 | 0,086 |
| FChain | 8,141 / 18,714 / 17,559 | 63,8 / 100,0 | 2,9 / 30,5 | 0,1 / 1,3 | 4859 / 5299 | 2 / 40 | 33,05 | 0,086 |
| FSoak | 3,075 / 3,090 / 0,001 | 40,2 / 100,0 | 2,3 / 11,3 | 0,2 / 0,7 | 4824 / 4958 | 1 / 40 | 1,07 | 0,007 |
| NaturalFresh | 0,474 / 0,484 / 0,001 | 34,4 / 88,5 | 28,6 / 82,8 | 0,2 / 0,7 | 4577 / 4873 | 2 / 8 | 0,81 | 0,005 |
| FFresh | 0,488 / 0,494 / 0,001 | 33,9 / 97,5 | 26,6 / 84,8 | 0,3 / 7,8 | 4540 / 4929 | 1 / 8 | 0,76 | 0,005 |

## Model và chuyển dự phòng

Bảng ghi số lượt có lần gọi thứ hai chia số lượt thực sự gọi model đầu đó, theo tên do Gateway dùng. JSON có thêm fallback_by_delay theo độ trễ gán, irt_choices theo lựa chọn IRT và db_fallback theo F04. Không lấy NO_ROUTE trước khi gọi model làm mẫu để tính tỷ lệ dự phòng.

| Lượt | claude-haiku-5-5 | claude-opus-5-5 | claude-sonnet-5-5 | deepseek-v4-flash | gemini-3.1-flash-lite | gemini-4-hydrogen | gpt-5.6-luna | gpt-6.2-sol |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Natural | 0/43 (0,0%) | 0/3 (0,0%) | — | 16/16 (100,0%) | — | 0/35 (0,0%) | 0/385 (0,0%) | 0/18 (0,0%) |
| F800 | 28/49 (57,1%) | 4/5 (80,0%) | — | 4/4 (100,0%) | — | 10/48 (20,8%) | 312/666 (46,8%) | 2/28 (7,1%) |
| F1000 | 147/293 (50,2%) | 1/3 (33,3%) | — | 4/4 (100,0%) | 82/167 (49,1%) | 33/119 (27,7%) | 137/398 (34,4%) | 0/16 (0,0%) |
| F1500 | 145/485 (29,9%) | 1/2 (50,0%) | 21/43 (48,8%) | 3/4 (75,0%) | 80/191 (41,9%) | 58/153 (37,9%) | 99/207 (47,8%) | 1/7 (14,3%) |
| F2000 | 105/318 (33,0%) | 1/10 (10,0%) | 5/13 (38,5%) | 14/85 (16,5%) | 63/279 (22,6%) | 61/220 (27,7%) | 316/869 (36,4%) | 3/74 (4,1%) |
| F800b | 60/191 (31,4%) | 0/6 (0,0%) | 2/64 (3,1%) | 5/28 (17,9%) | 1/11 (9,1%) | 5/54 (9,3%) | 57/111 (51,4%) | — |
| F1000b | 47/102 (46,1%) | 2/2 (100,0%) | — | 11/83 (13,3%) | 45/234 (19,2%) | 2/15 (13,3%) | 195/440 (44,3%) | 1/26 (3,8%) |
| F800c | 48/109 (44,0%) | — | — | 12/142 (8,5%) | 37/97 (38,1%) | 17/25 (68,0%) | 85/178 (47,8%) | — |
| F1000c | 126/465 (27,1%) | — | — | 39/41 (95,1%) | 55/117 (47,0%) | 4/26 (15,4%) | 115/266 (43,2%) | 3/28 (10,7%) |
| F70 | 72/152 (47,4%) | — | — | 7/20 (35,0%) | 112/243 (46,1%) | 28/77 (36,4%) | 84/183 (45,9%) | 0/10 (0,0%) |
| F90 | 130/354 (36,7%) | — | — | 2/2 (100,0%) | 44/113 (38,9%) | 0/1 (0,0%) | 157/322 (48,8%) | 1/8 (12,5%) |
| FW500 | 75/177 (42,4%) | — | — | 27/69 (39,1%) | 52/122 (42,6%) | — | 2/4 (50,0%) | — |
| FW1000 | 138/298 (46,3%) | — | — | 0/1 (0,0%) | 37/95 (38,9%) | — | 282/606 (46,5%) | — |
| FW1500 | 189/499 (37,9%) | — | — | 1/2 (50,0%) | 83/476 (17,4%) | — | 206/454 (45,4%) | — |
| FOver | 76/456 (16,7%) | — | — | 2/225 (0,9%) | 36/218 (16,5%) | — | 218/593 (36,8%) | — |
| FChain | 174/430 (40,5%) | — | — | 2/3 (66,7%) | 64/125 (51,2%) | — | 65/487 (13,3%) | — |
| FSoak | 657/1787 (36,8%) | — | — | 233/769 (30,3%) | 307/1137 (27,0%) | — | 830/2044 (40,6%) | — |
| NaturalFresh | 0/266 (0,0%) | 0/17 (0,0%) | — | 85/85 (100,0%) | — | 0/364 (0,0%) | 0/776 (0,0%) | 0/172 (0,0%) |
| FFresh | 119/387 (30,7%) | 6/26 (23,1%) | 2/40 (5,0%) | 82/84 (97,6%) | 46/70 (65,7%) | 107/351 (30,5%) | 238/476 (50,0%) | 18/137 (13,1%) |

Tỷ lệ IRT chọn theo từng model, mẫu số là tất cả vị trí có lựa chọn IRT. Trực tiếp dùng 304 câu. Hai lượt còn lại theo model thực trên Gateway.

| Model | IRT trực tiếp | Natural 500 | NaturalFresh 14 req/s |
|---|---:|---:|---:|
| claude-haiku-5-5 | 88 (28,95%) | 29 (14,65%) | 213 (12,68%) |
| claude-opus-5-5 | 0 (0,00%) | 3 (1,52%) | 17 (1,01%) |
| deepseek-v4-flash | 125 (41,12%) | 31 (15,66%) | 147 (8,75%) |
| gemini-4-carbon | 8 (2,63%) | 0 (0,00%) | 0 (0,00%) |
| gemini-4-hydrogen | 41 (13,49%) | 35 (17,68%) | 363 (21,61%) |
| gemini-4-neon | 7 (2,30%) | 0 (0,00%) | 0 (0,00%) |
| gpt-5.6-luna | 10 (3,29%) | 82 (41,41%) | 768 (45,71%) |
| gpt-6.2-sol | 25 (8,22%) | 18 (9,09%) | 172 (10,24%) |

## Đối soát, giới hạn và hậu kiểm

- 19 lượt chính, 30,260 yêu cầu và 20,446 HTTP 200. Không ghi nhận OOM. 1.401 HTTP 429 đều có REJECTED ở Nginx, 0 do app. Ghi nhận 132 timeout phía client, log biên có thể thấy 499 hoặc phản hồi đến muộn. Driver không tự retry.
- 3.026 lượt có PII giả được chèn. Cả 2.379 lượt tới mock đều ghi nhận mask ở DB, không tìm thấy chuỗi gốc đã chèn trên lần gọi đầu. Không kiểm tra mọi dạng PII hoặc mọi lần fallback. Cache hit 0. Thống kê DB chung gồm cả lượt chuẩn bị. DB có 28752 trace, 24209 ID tới mock, 32055 lần thử khớp tổng số dòng attempts. Không thiếu ID đã tới mock. 4543 trace không gọi mock. Stream cuối đợt còn 0.
- **Khoảng trống F04**. Có 374 bản ghi kết thúc Gateway thiếu dòng DB tương ứng ở F1500 (213), F2000 (17) và FChain (144), toàn bộ trước lần gọi mock đầu. Tám lỗi 502 ở FOver không có bản ghi kết thúc Gateway. Không quy các trường hợp này cho mất dữ liệu DB khi chưa xác minh. Các chỉ số dựa trên trace chỉ tính trên mẫu có dữ liệu. Điểm dừng ứng dụng không xác định nguyên nhân gốc của từng NO_ROUTE.
- FChain đi đủ 1.500 lượt qua proxy nội bộ, 872 HTTP 200 so với 1.125 ở FW1500. Hai thời điểm khác nhau, không thể quy toàn bộ chênh lệch cho hop thứ hai. Ở FW1500, F04 ghi 1.500 IRT_DEADLINE_EXCEEDED. Soak sau quá tải cũng không có lượt IRT thành công dù endpoint còn healthy. Cần kiểm tra hiện tượng này trước khi tăng tải.
- Các app pilot giữ nguyên liên kết trước và sau. Hehe và Engineer Playground Test dùng policy_v45, không có liên kết guardrail trực tiếp. It Helpdesk Bot dùng policy_v46 và gp_v2. Bảng requests production 82 → 82. Kiểm tra chỉ đọc log bốn backend 15 phút cuối không thấy ERROR, CRITICAL hay Traceback. Health domain, login và IRT qua WireGuard đều HTTP 200.
- Trên toàn khoảng theo dõi, health EC2 3478/3478 mẫu HTTP 200. CPU nhóm production đỉnh EC2 50,16% và GCP 84,19%. Theo dõi mỗi giây, gồm 30 phút sau quyết định giữ nguyên, không có đợt deploy. Dữ liệu 10 giây trong JSON dùng cửa sổ 11h59–12h29 (UTC+7), gồm cả lúc chạy bản sao. Host có chia sẻ tải. EC2 còn 11 container, backend 4/4 healthy, GCP 5/5 IRT healthy, WireGuard RX/TX drops 0 cả hai đầu. Dọn container, volume, mạng, cổng và thư mục tạm. Không gọi Playground thật.
