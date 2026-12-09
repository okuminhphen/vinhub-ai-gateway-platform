# Triển khai P-135 sau HTTPS

**Trạng thái production.** P-135 chạy trên AWS EC2 với nginx và project Docker Compose `smartroute`. Từ thư mục triển khai, dùng ba file `compose.yml`, `compose.public.yml` và `compose.https.yml` theo đúng thứ tự. Backend và frontend dùng image gắn với commit phát hành. Chứng chỉ HTTPS được gia hạn bằng systemd timer trên EC2.

## Job nền trên EC2

Bộ Compose trong [deploy/ec2](../../deploy/ec2/README.md) định nghĩa service `jobs` cho bản phát hành kế tiếp. Worker chạy `python -m scripts.run_f04_jobs schedule --policy-optimization` bằng image backend cùng phiên bản, dùng PostgreSQL của hệ thống và khởi động sau khi backend báo healthy.

| Job | Lịch mặc định |
| --- | --- |
| Đánh giá cảnh báo F04 và gửi thông báo đang chờ | Mỗi 300 giây |
| Dọn trace và cảnh báo hết hạn theo cấu hình retention | Mỗi 86.400 giây |
| Phân tích policy F05 cho app đã bật lịch | Rà soát mỗi 900 giây, với một kỳ phân tích theo ngày UTC |

Worker thực hiện một lượt khi khởi động. Phân tích policy dựa trên dữ liệu đã ghi và không gọi model. Dùng cùng cấu hình F01 với backend để dự trù chi phí theo cùng ngân sách, token và timeout. Bật live A/B riêng cho các app được duyệt qua `F05_ROUTING_EXPERIMENT_LIVE_APPS`. Để trống để tắt live A/B.

| Biến | Mục đích |
| --- | --- |
| `F04_ALERT_EMAIL_DESTINATIONS` | Ánh xạ JSON từ mã đích đến địa chỉ email. Để trống hoặc dùng object rỗng để tắt đích email. |
| `F04_ALERT_SLACK_DESTINATIONS` | Ánh xạ JSON từ mã đích đến Slack webhook. Để trống hoặc dùng object rỗng để tắt đích Slack. |
| `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT`, `F04_ALERT_SMTP_FROM` | Máy chủ, cổng SMTP TLS và địa chỉ gửi. Cổng mặc định là 465. Cần máy chủ và địa chỉ gửi để bật SMTP. |
| `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD` | Thông tin xác thực nếu máy chủ SMTP yêu cầu. |
| `F04_ALERT_DASHBOARD_URL` | URL HTTPS dùng trong thông báo. Có thể để trống. |

Dùng cùng danh sách đích ở backend và worker. Worker cần kết nối ra ngoài để gửi SMTP hoặc Slack khi đã cấu hình. Sau khi service `jobs` được thêm vào bộ Compose trên EC2, xem log bằng lệnh sau từ thư mục triển khai.

```bash
sudo docker compose -f compose.yml -f compose.public.yml -f compose.https.yml logs --tail 100 jobs
```

## HTTPS và đổi domain trên EC2

Reverse proxy public dùng nginx và gắn chứng chỉ từ `EC2_CERT_DIR`. Mẫu nginx cho HTTPS nằm trong `deploy/ec2/nginx/public-https.conf.template`. Khi đổi domain, cập nhật `P135_DOMAIN`, chứng chỉ, URL Gateway public và origin dashboard. Build lại dashboard với `NEXT_PUBLIC_API_BASE_URL` tương ứng để URL API và CSP `connect-src` khớp domain. `compose.https.yml` đặt `GATEWAY_PUBLIC_BASE_URL=https://<P135_DOMAIN>` cho backend, nên endpoint và mẫu `curl` ở tab Code của Playground dùng domain HTTPS thay vì IP và `http` (F02-05). Khi chạy không có lớp HTTPS, đặt biến này trong file env. Backend production chỉ nhận giá trị `https` không có path. [Chuẩn bị bản phát hành EC2](../../deploy/ec2/README.md#chuẩn-bị-bản-phát-hành)
