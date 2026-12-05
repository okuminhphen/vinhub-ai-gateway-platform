# Bộ câu demo PhungAPP v23

## Kiểm tra môi trường ngày 05/12/2026

Docker Desktop đang chạy. Backend dev trả `/health` HTTP 200 trên image `p135-dev-backend:pr116-01fae96`, revision `01fae96d1a35f3090a03a8763f8ee2165f0ccdfb`. PostgreSQL và Management API xác nhận PhungAPP active `policy_v23` ở lượt kích hoạt 8, global active `policy_v22`. PhungAPP có 0 thử nghiệm trạng thái `running` trong `f05_routing_experiments`, kể cả khi kiểm lại trước các lượt gọi. Runtime báo `match` với fingerprint `22a87e063e59ea46603784e59f40aaf510be395c6686743bcf7e75c31f6e25ea`. Gate của lượt kích hoạt là `gate_1d24305389354e1f84efe2078a39f00b`, còn hiệu lực đến 17:22:02 ngày 11/12/2026 (UTC+7).

## Ba câu đã chọn

**Easy · easy-1**

> Một ổ đĩa báo còn trống 2 GB. Theo quy ước 1 GB bằng 1.024 MB, ổ còn trống bao nhiêu MB? Chỉ trả lời số và đơn vị.

**Medium · medium-3**

> Hướng dẫn cách quên một mạng Wi-Fi đã lưu rồi kết nối lại trên Windows 11. Ghi bằng danh sách, không quá năm bước.

**Hard · hard-2**

> Sau khi thay một máy chủ in, người dùng ở một tầng vẫn gửi lệnh được nhưng ở hai tầng khác lệnh nằm trong hàng đợi. Chỉ được đổi một cấu hình mỗi lần. Nêu hai phép kiểm phân biệt lỗi ánh xạ máy in với lỗi kết nối, rồi chọn thứ tự xử lý có thể hoàn tác. Tối đa 100 từ.

## Sàng classifier

Tất cả câu là tình huống tổng hợp tiếng Việt, miền IT helpdesk. Mỗi câu gọi classifier một lần qua bước phân loại F01 với kiểm tra egress và che PII, dùng GPT-6 Luna, prompt v2, ngưỡng runtime 0,60 và timeout classifier 4.000 ms. Không có lượt sinh trong bước sàng. Chọn câu có nhãn đúng và confidence từ 0,80, ưu tiên confidence cao nhất. Nếu bằng nhau, giữ thứ tự ứng viên. Cả ba mức có câu đạt ngay ở vòng đầu.

| Mã | Nội dung | Mức dự kiến | Nhãn Luna | Confidence | Độ trễ (ms) | Token vào / ra | Chi phí catalog (USD) |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| **easy-1** | Đổi 2 GB sang MB | easy | easy | 0,99 | 2.555 | 596 / 24 | 0,00007160 |
| easy-2 | Phím tắt mở Trình quản lý tác vụ | easy | easy | 0,99 | 1.508 | 577 / 26 | 0,00007070 |
| medium-1 | Đổi máy in mặc định | medium | easy | 0,99 | 1.965 | 579 / 26 | 0,00007090 |
| medium-2 | Cập nhật ứng dụng và hệ điều hành | medium | easy | 0,99 | 971 | 589 / 26 | 0,00007190 |
| **medium-3** | Quên mạng Wi-Fi rồi kết nối lại | medium | medium | 0,98 | 1.966 | 583 / 26 | 0,00007130 |
| hard-1 | Phân biệt lỗi chuỗi tin cậy và lỗi tuyến proxy | hard | hard | 0,98 | 1.119 | 629 / 25 | 0,00007540 |
| **hard-2** | Khoanh vùng sự cố sau khi thay máy chủ in | hard | hard | 0,99 | 1.161 | 628 / 25 | 0,00007530 |
| hard-3 | VPN kết nối được, ứng dụng chỉ mở được theo IP | hard | hard | 0,99 | 830 | 626 / 25 | 0,00007510 |

## Kết quả Playground

Gửi đúng ba lượt Auto routing theo thứ tự easy, medium, hard với cache bypass. Mỗi request trả HTTP 200, trace ghi `policy_v23`, model thực thi đúng tuyến, `fallback_used=false` và `finish_reason=stop`. Hai ca đạt ngưỡng độ trễ. Easy vượt ngưỡng 8.000 ms do lượt Gemini mất 9.417 ms. Không chạy lại vì lượt easy không gặp lỗi provider hoặc lệch tuyến.

| Ca | Request ID | Nhãn / confidence | Model chính → thực thi | HTTP / finish reason | Completion token | Classifier (ms) | Lượt sinh (ms) | Tổng (ms) | Phí catalog (USD) | Kết luận |
| --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| easy-1 | `req_3a14e027ff2c43299c1a79ab725614cc` | easy / 1,00 | Gemini 3.5 Flash-Lite → Gemini 3.5 Flash-Lite | 200 / `stop` | 5 | 2.846 | 9.417 | 12.379 | 0,00007780 | Vượt 8.000 ms |
| medium-3 | `req_6149d67e690a4a5d8a2c115d668b9190` | medium / 0,98 | GPT-OSS 120B → GPT-OSS 120B | 200 / `stop` | 399 | 1.755 | 1.452 | 3.254 | 0,00032615 | Đạt ≤ 8.000 ms |
| hard-2 | `req_003222c88a6648f9b90766a8f5ec5d57` | hard / 0,99 | GPT-5.4 → GPT-5.4 | 200 / `stop` | 192 | 1.852 | 4.719 | 6.650 | 0,00316280 | Đạt ≤ 15.000 ms |

Thời gian classifier lấy từ `request_auxiliary_calls` và thời gian lượt sinh từ `request_attempts`, qua API trace chi tiết. Classifier dùng lần lượt 24, 26 và 25 completion token, với phí 0,00007160, 0,00007130 và 0,00007530 USD. Các lượt sinh tốn lần lượt 0,00000620, 0,00025485 và 0,00308750 USD. Cả ba request có đủ usage.

Sàng classifier tốn **0,00058220 USD**. Ba request Playground tốn **0,00356675 USD**. Dự tính trước từng request Playground lần lượt là 0,00271060, 0,00520130 và 0,01124430 USD, dựa trên biên đầu vào và số token đầu ra ước tính cho câu ngắn. Tổng thực đo đợt này là **0,00414895 USD / 0,02 USD**. Sổ lũy kế theo catalog tăng từ **0,35174946 USD** lên **0,35589841 USD**.

## Vì sao câu dài hỏng

Trace `req_aa548d588acd457ea3396b6a4cc4ad1a` ghi lượt GPT-5.4 có 314 completion token trong 7.348 ms, tương đương khoảng 43 token/giây. Ngoại suy từ lượt đó, sinh đủ 1.536 token mất khoảng 36 giây. Runtime tính `attempt_ms = min(F01_ATTEMPT_TIMEOUT_MS, F01_REQUEST_TIMEOUT_MS * 2 // 5)`. Với 24.000 ms và 60.000 ms hiện tại, mỗi lượt có tối đa **24.000 ms**. Ca hard của Đợt 3 đã chạm mốc này. Các ca hard của hồi quy có đáp án ngắn và lượt GPT-5.4 chậm nhất khoảng 10,4 giây.

Trần catalog là **1.536** completion token cho GPT-5.4 và **1.024** cho GPT-OSS 120B và Gemini 3.5 Flash-Lite. GPT-OSS có thể chạm trần dù đã đặt `reasoning_effort=low`. Ca hard Đợt 3 là ví dụ với `finish_reason=length` ở 1.024 token. Bộ câu demo giới hạn độ dài câu trả lời để giảm khả năng chạm trần hoặc timeout.

## Kịch bản trình diễn

1. Bật Docker Desktop trước giờ demo. Kiểm tra backend healthy và PhungAPP active v23. Đăng nhập lại dashboard trước khi trình diễn vì phiên kéo dài 60 phút.
2. Mở Playground, chọn PhungAPP và **Auto routing**. Gửi từng câu nguyên văn theo thứ tự easy → medium → hard trong lượt mới. Giữ yêu cầu độ dài trong từng câu. Tránh dán câu yêu cầu phản hồi dài.
3. Easy dự kiến trả **2.048 MB** qua Gemini 3.5 Flash-Lite. Nếu Flash-Lite chậm, mở trace để chỉ ra thời gian classifier và lượt sinh. Nếu Flash-Lite trả 429, giải thích policy được phép fallback sang GPT-OSS 120B và kiểm tra trace ghi cả lỗi provider và model thực thi.
4. Medium dự kiến đưa các bước quên và kết nối lại Wi-Fi qua GPT-OSS 120B. Hard dự kiến đưa kế hoạch khoanh vùng ngắn qua GPT-5.4. Trên màn Requests, mở lần lượt ba request, chỉ ra nhãn và confidence, model chính và thực thi, phiên bản v23, độ trễ và từng lượt gọi. Nếu nhãn đổi ở lần diễn, trình bày nhãn thực tế trên trace.
