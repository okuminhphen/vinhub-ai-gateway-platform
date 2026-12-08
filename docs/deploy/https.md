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

## Mẫu triển khai Caddy trong repo

Các hướng dẫn còn lại áp dụng cho mẫu `deploy/https/compose.yml`.

### Kiến trúc

```
Internet ──443/80──▶ Caddy ──┬── /api/*, /v1/*, /health ──▶ backend:8000 ──▶ PostgreSQL, Redis (mạng data, internal)
                             └── mọi đường dẫn khác ───────▶ frontend:3000
```

- Chỉ Caddy mở cổng ra ngoài (80, 443 TCP và 443 UDP cho HTTP/3). Backend, dashboard, PostgreSQL và Redis chỉ nghe trong mạng của compose. Mạng `data` là `internal`, không có đường ra internet.
- Dashboard và API dùng chung một origin (`https://<domain>`), nên CORS chỉ cần đúng origin đó.
- Caddy tự xin và gia hạn chứng chỉ Let's Encrypt (miễn phí) khi domain trỏ về máy chủ và cổng 80/443 mở. Không cần mua chứng chỉ.

| File | Vai trò |
| --- | --- |
| `deploy/https/compose.yml` | Năm dịch vụ: caddy, backend, frontend, postgres, redis |
| `deploy/https/Caddyfile` | Định tuyến, TLS, HSTS và header bảo mật |
| `deploy/https/production.env.example` | Mẫu biến môi trường, chép thành `deploy/https/.env` |
| `client/Dockerfile` | Build dashboard với `NEXT_PUBLIC_API_BASE_URL=https://<domain>` và `ENABLE_HSTS=true` |
| `Dockerfile` | Backend (đã có) |

## Biến môi trường bắt buộc

Compose dừng ngay khi thiếu một trong các biến sau.

| Biến | Ghi chú |
| --- | --- |
| `P135_DOMAIN` | Domain công khai, ví dụ `gateway.example.org`. Dùng cho chứng chỉ, `CORS_ORIGINS` và URL API nhúng vào dashboard |
| `ACME_EMAIL` | Email nhận thông báo của Let's Encrypt |
| `AUTH_SECRET` | Tối thiểu 32 ký tự ngẫu nhiên. Backend production từ chối khởi động nếu ngắn hơn |
| `POSTGRES_PASSWORD`, `REDIS_PASSWORD` | Mật khẩu ngẫu nhiên, chỉ dùng trong mạng nội bộ |
| `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` | Fernet key mã hoá provider key lưu trong PostgreSQL. Lưu bản sao an toàn ngoài máy chủ |

Compose tự đặt `APP_ENV=production`, `CORS_ORIGINS=https://<domain>`, `GATEWAY_PUBLIC_BASE_URL=https://<domain>` (endpoint và mẫu `curl` ở tab Code của Playground, F02-05), `AUTH_TRUST_FORWARDED_FOR=true` (Caddy ghi đè `X-Forwarded-For` bằng IP kết nối thật) và `LIVE_DEMO_ENABLED=false`. Các biến khác (`F01_*`, `LANGFUSE_*`, ngưỡng đăng nhập) đọc từ `deploy/https/.env`.

Backend production còn tự kiểm tra lúc khởi động: `DATABASE_URL` phải là PostgreSQL, `AUTH_SECRET` đủ dài, `CORS_ORIGINS` không rỗng, không có `*` và không có origin `http://` công khai, `GATEWAY_PUBLIC_BASE_URL` (nếu đặt) phải là origin `https` không có path. Để trống biến này thì backend vẫn chạy nhưng ghi cảnh báo, và mẫu tích hợp suy ra URL từ request (thường là `http` sau proxy).

## Các bước khi đã có máy chủ và domain

1. Trỏ bản ghi DNS A (và AAAA nếu có IPv6) của domain về máy chủ.
2. Mở cổng 80 và 443 (TCP, thêm UDP 443 nếu muốn HTTP/3) ra internet. Giới hạn SSH (22) theo IP quản trị. Không mở 8000, 3000, 5432, 6379.
3. Trên máy chủ có Docker Compose v2:
   ```bash
   git clone https://github.com/AI20K-Build-Phase-Cohort-5/P-135.git && cd P-135
   cp deploy/https/production.env.example deploy/https/.env
   chmod 600 deploy/https/.env   # điền giá trị thật
   docker compose -f deploy/https/compose.yml --env-file deploy/https/.env up -d --build --wait
   ```
4. Tạo tài khoản quản trị (mật khẩu nhập từ terminal):
   ```bash
   docker compose -f deploy/https/compose.yml --env-file deploy/https/.env \
     exec backend python -m src.manage_user create --email admin@example.org --role platform_admin
   ```
5. Kiểm tra:
   ```bash
   curl -sI https://<domain>/ | grep -i strict-transport-security
   curl -s https://<domain>/health            # {"status":"ok","env":"production"}
   curl -s -o /dev/null -w "%{http_code}\n" http://<domain>/   # 308, chuyển sang HTTPS
   ```

## HSTS

- Caddy gửi `Strict-Transport-Security: max-age=31536000; includeSubDomains` trên mọi response HTTPS. Dashboard build với `ENABLE_HSTS=true` cũng gửi header này và thêm `upgrade-insecure-requests` vào CSP.
- HSTS buộc trình duyệt chỉ dùng HTTPS cho domain trong một năm. Chỉ bật khi chắc chắn domain và mọi subdomain đều phục vụ HTTPS. Nếu domain có subdomain chưa có HTTPS, bỏ `includeSubDomains` trong `Caddyfile`.
- Không thêm `preload` khi chưa có quyết định của Tech Lead: gỡ domain khỏi danh sách preload của trình duyệt mất nhiều tháng.

## Đổi domain

`NEXT_PUBLIC_API_BASE_URL` được nhúng vào dashboard lúc build. Đổi `P135_DOMAIN` thì phải build lại frontend (`up -d --build`) để CSP `connect-src` và URL API khớp domain mới.

## Sao lưu

- `postgres-data` chứa toàn bộ dữ liệu F02–F05. Sao lưu định kỳ bằng `pg_dump` ra ngoài máy chủ, ví dụ:
  ```bash
  docker compose -f deploy/https/compose.yml --env-file deploy/https/.env exec -T postgres \
    sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip > p135-$(date +%Y%m%d).sql.gz
  ```
- `caddy-data` chứa chứng chỉ và khoá ACME. Mất volume này thì Caddy xin lại chứng chỉ, nhưng xin lại quá nhiều lần có thể chạm giới hạn của Let's Encrypt.
- Lưu `PROVIDER_CREDENTIAL_ENCRYPTION_KEY` riêng với bản sao database.

## Kiểm tra mẫu Caddy

- `docker compose config --quiet` đã qua với biến môi trường mẫu. Chưa chạy stack Caddy hoặc thử cấp chứng chỉ thật với cấu hình này.
- `client/Dockerfile` dựa trên `ENABLE_HSTS` trong `client/next.config.ts` của PR bảo mật auth (`fix/security-auth-hardening`). Trước khi PR đó merge, biến này không có tác dụng ở dashboard; Caddy vẫn gửi HSTS.
