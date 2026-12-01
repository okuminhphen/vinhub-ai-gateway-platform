# Triển khai P-135 sau HTTPS

**Trạng thái: chuẩn bị, chưa triển khai.** Nơi deploy và domain do Tech Lead chốt. Tài liệu và file trong `deploy/https/` chỉ mô tả cách chạy production sau HTTPS. Chưa có máy chủ hay domain nào được cấu hình theo hướng dẫn này, và cấu hình chưa được chạy thử với Docker.

## Kiến trúc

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

Compose tự đặt `APP_ENV=production`, `CORS_ORIGINS=https://<domain>`, `AUTH_TRUST_FORWARDED_FOR=true` (Caddy ghi đè `X-Forwarded-For` bằng IP kết nối thật) và `LIVE_DEMO_ENABLED=false`. Các biến khác (`F01_*`, `LANGFUSE_*`, ngưỡng đăng nhập) đọc từ `deploy/https/.env`.

Backend production còn tự kiểm tra lúc khởi động: `DATABASE_URL` phải là PostgreSQL, `AUTH_SECRET` đủ dài, `CORS_ORIGINS` không rỗng, không có `*` và không có origin `http://` công khai.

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

## Chưa xác minh

- Chưa chạy `docker compose config` hay `up` với cấu hình này (máy soạn không có Docker). YAML đã được kiểm tra cú pháp và không có khoá trùng.
- Chưa thử xin chứng chỉ thật vì chưa có domain.
- `client/Dockerfile` dựa trên `ENABLE_HSTS` trong `client/next.config.ts` của PR bảo mật auth (`fix/security-auth-hardening`). Trước khi PR đó merge, biến này không có tác dụng ở dashboard; Caddy vẫn gửi HSTS.
