# Prompt giao Claude Code: mẫu code tích hợp dùng URL công khai HTTPS (F02, P1)

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh.

Mentor test live 07/12 ghi lỗi P1: tab Code của Playground hiện `curl -X POST http://<IP máy chủ>/v1/chat/completions`, tức địa chỉ IP trần và `http` không mã hóa, trong khi dashboard chạy ở một tên miền HTTPS. Ai chép mẫu sẽ gửi Gateway key qua kết nối không mã hóa. NFR trong PRD ghi "Web dùng HTTPS". Bạn là người triển khai: sửa code, viết test, sửa tài liệu và mở một PR vào `develop`.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md` và `CONTRIBUTING.md`. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c fix/f02-integration-public-url origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree bằng `git worktree add .worktrees/f02-integration-public-url -b fix/f02-integration-public-url origin/develop`. Trên Windows, không tạo junction `.venv` hay `client\node_modules` trong worktree.
3. Nếu trên GitHub có PR mở khác đang sửa `src/api/f02_routes.py`, `src/config.py` hoặc thư mục `deploy/`, nêu ra trước khi sửa.

## Bối cảnh

Số dòng theo `origin/develop` tại `b1de657` (sau PR #139 dọn cấu hình triển khai); tìm lại theo tên nếu đã lệch.

- `integration_guide` (`src/api/f02_routes.py:218`) dựng endpoint từ `request.base_url` (dòng 223) rồi trả `gateway_endpoint`, `models_endpoint` và mẫu `curl`. Kết quả phụ thuộc vào `Host` và scheme mà backend nhìn thấy.
- Backend chạy bằng `uvicorn src.main:app --host 0.0.0.0 --port …` (`Dockerfile:36`), không bật đọc header proxy. Sau reverse proxy, backend luôn thấy scheme `http`, dù nginx có gửi `X-Forwarded-Proto` (`deploy/ec2/nginx/public-https.conf.template`).
- `Settings` (`src/config.py`) chưa có biến nào cho URL công khai của Gateway. Có sẵn `cors_origins` và `app_env` (`development`, `production`, `test`).
- Client không tự dựng URL: tab Code (`client/src/app/(dashboard)/playground/page.tsx:304-310`) và trang Applications (`applications/page.tsx:292`) dùng nguyên `gateway_endpoint` backend trả. Sửa ở backend là đủ.
- Triển khai hiện chỉ còn một đường là EC2 với nginx, trong `deploy/ec2/`. PR #139 đã xóa `deploy/https/` (Caddy) và `render.yaml`; không tạo lại chúng.
- Backend trên EC2 nhận biến môi trường qua `env_file` của anchor `x-backend-runtime` trong `deploy/ec2/compose.yml` (file `${EC2_RUNTIME_ENV_FILE:-.env}`), dùng chung cho service `backend` và `jobs`. `deploy/ec2/env.example` liệt kê tên biến, đã có `P135_DOMAIN`, `APP_ENV`, `AUTH_TRUST_FORWARDED_FOR`, `CORS_ORIGINS`.
- Test hiện có: `tests/test_f02/test_keys.py:135` chỉ kiểm `gateway_endpoint` kết thúc bằng `/v1/chat/completions`.

## Việc cần làm

### 1. Biến cấu hình `GATEWAY_PUBLIC_BASE_URL`

- Thêm vào `Settings` một trường tùy chọn, mặc định rỗng. Giá trị là origin công khai của Gateway, ví dụ `https://gateway.example.com`.
- Chuẩn hóa: bỏ dấu `/` cuối. Chỉ nhận URL `http` hoặc `https` có host, không có path, query hay fragment. Giá trị sai định dạng thì báo lỗi cấu hình rõ ràng lúc khởi động.
- Khi `APP_ENV=production` và biến được đặt: chỉ nhận `https`. Giá trị `http://…` làm khởi động thất bại với thông báo nêu tên biến.
- Khi `APP_ENV=production` và biến để trống: không chặn khởi động, ghi một dòng cảnh báo lúc khởi động rằng mẫu tích hợp sẽ suy ra URL từ request.

### 2. `integration_guide` dùng biến này

- Biến có giá trị: `gateway_endpoint`, `models_endpoint` và mẫu `curl` đều dựng từ biến, không phụ thuộc `Host` hay scheme của request.
- Biến trống: giữ hành vi hiện tại (dựng từ `request.base_url`) để môi trường local không cần cấu hình thêm.
- Key trong mẫu vẫn là `gw_YOUR_GATEWAY_KEY`. Không bao giờ đưa key thật vào phản hồi.

### 3. Cấu hình triển khai

- Thêm biến (để trống) vào `.env.example` và `deploy/ec2/env.example`, đặt cạnh `CORS_ORIGINS`, kèm một dòng chú thích. Trên EC2 biến đi theo cùng đường với `CORS_ORIGINS`: người vận hành đặt giá trị trong file env của máy chủ, backend nhận qua `env_file`.
- Không bắt buộc sửa file compose. Chỉ thêm giá trị mặc định `https://${P135_DOMAIN}` vào compose nếu bạn xác nhận được hai điều trong `deploy/ec2/`: nginx phục vụ `/v1` của Gateway trên chính `P135_DOMAIN`, và giá trị trong file env của máy chủ vẫn ghi đè được mặc định đó. Không chắc một trong hai thì để nguyên compose và nêu trong báo cáo.

### 4. Phạm vi không đổi

- Không thêm `--proxy-headers` hay `--forwarded-allow-ips` cho uvicorn: thay đổi đó ảnh hưởng tới cách backend xác định IP cho rate limit và chống dò mật khẩu, cần xem xét riêng.
- Không sửa `client/`. Dữ liệu giả ở `client/src/lib/f02Api.ts` (chế độ mock) giữ nguyên.
- Không sửa `NEXT_PUBLIC_API_BASE_URL` hay cấu hình build của dashboard.
- Không đăng nhập máy chủ, không triển khai lại bản live. Việc đặt biến trên máy chủ và triển khai lại là bước thủ công của người phụ trách release sau khi PR merge; liệt kê các bước đó trong báo cáo.

### 5. Tài liệu

- `README.md`: thêm đúng một dòng cho `GATEWAY_PUBLIC_BASE_URL` vào bảng biến môi trường. Không sửa các phần khác của README (một PR tài liệu khác đang sửa chúng).
- `docs/deploy/https.md` và `deploy/ec2/README.md`: nêu biến mới và nhắc đặt nó khi triển khai.
- `docs/Contracts.md` và `specs/003-f02-application-integration/spec.md`: một hoặc hai câu về nguồn của `gateway_endpoint`, gắn mã F02-05.

## Test

Viết test trước, xác nhận đỏ, rồi mới sửa code. Đặt cạnh test hiện có trong `tests/test_f02/` và test cấu hình sẵn có.

- Biến đặt `https://gw.example.test`, request tới `GET /api/v1/applications/{id}/integration` với `Host` là một IP → `gateway_endpoint == "https://gw.example.test/v1/chat/completions"`, `models_endpoint` và mẫu `curl` cùng origin đó, không chứa IP.
- Biến có dấu `/` cuối → kết quả không có `//`.
- Biến trống → kết quả dựng từ URL của request như hiện nay (hồi quy).
- `Settings` với `APP_ENV=production` và giá trị `http://…` → lỗi cấu hình nêu tên biến.
- `Settings` với giá trị có path hoặc không phải URL → lỗi cấu hình.
- Người không có quyền đọc app vẫn nhận `403`/`404` như trước; mẫu luôn dùng key giả.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`):

```
python -m pytest tests/test_f02 -v --tb=short
python -m pytest tests/ -v --tb=short
python scripts/check_local.py
```

- Lần đầu trên máy, chạy `python scripts/check_local.py --infra` để bật PostgreSQL/Redis và tạo database test (xem `CONTRIBUTING.md`).
- Kiểm tay ở local: đặt `GATEWAY_PUBLIC_BASE_URL=https://example.test` trong `.env`, chạy app, mở Playground → tab Code và xác nhận cả ba mẫu (curl, Python, JavaScript) dùng URL đó. Chụp ảnh đính vào PR. Sau đó bỏ biến khỏi `.env`.
- Nếu có sửa file compose và máy có Docker: từ `deploy/ec2/`, chạy `docker compose -f compose.yml -f compose.public.yml -f compose.https.yml config --quiet` với một file env tạm chứa giá trị giả cho các biến bắt buộc, để xác nhận cấu hình hợp lệ. Xóa file env tạm sau khi chạy. Không chạy được thì ghi rõ.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`, gồm code, cấu hình triển khai, test và tài liệu.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: lỗi mentor nêu, biến mới và quy tắc kiểm, ảnh tab Code, danh sách test, kết quả các lệnh kiểm tra, và các bước thủ công cần làm trên máy chủ sau khi merge.
- GitHub Actions của repo hiện không chạy (tài khoản chưa bật billing), nên không có CI kiểm PR này. Kết quả `scripts/check_local.py` trên máy bạn là cổng kiểm duy nhất: test PostgreSQL phải chạy thật, không skip, và dán nguyên phần tóm tắt cuối của lệnh vào mô tả PR. Nếu có bước không chạy được, nêu ở đầu mô tả PR để người review chạy lại trước khi merge. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR, không tìm cách sửa nó.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Nơi đặt bước kiểm cấu hình (trong `Settings` hay lúc khởi động) và lý do.
- Số passed, skipped, failed thực tế của từng lệnh.
- Danh sách file triển khai đã sửa; có thêm mặc định vào compose hay không và vì sao.
- Các bước thủ công để bản live hiện đúng URL sau khi merge.
- Mọi chỗ bạn phải tự quyết.
