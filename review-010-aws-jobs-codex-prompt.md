# Prompt giao Codex: job nền F04/F05 trên server EC2 cho PR #116

Làm việc trong worktree `.worktrees/app-policy-recommendations`, nhánh `codex/app-policy-recommendations` (PR #116 vào `develop`, đang ở `f666e3b`). Bạn đã có quyền SSH vào EC2 production của nhóm.

Việc gồm ba phần, làm theo thứ tự. **Phần A chỉ đọc. Phần C có điểm dừng bắt buộc.**

## Bối cảnh

Server production chạy trên AWS EC2, không chạy trên Render. Cron `p135-alerts`, `p135-retention` và `p135-policy-analysis` trong `render.yaml` không chạy trên EC2. Có hai cách chạy app bằng Docker trong repo:

- `deploy/https/compose.yml` (project `p135-prod`, Caddy + HTTPS) chỉ có năm service: caddy, backend, frontend, postgres, redis. Không có service nào chạy `scripts.run_f04_jobs`.
- `docker-compose.yml` ở gốc repo (project `p135-dev`) đã có service `jobs` chạy `python -m scripts.run_f04_jobs schedule --policy-optimization`. Lịch: alert mỗi 300 giây, dọn dữ liệu mỗi 86.400 giây, phân tích policy khi có cờ `--policy-optimization`.

PR #116 thêm migration 017–020. Deploy PR này lên EC2 sẽ chạy bốn migration đó trên DB production.

## Phần A — Khảo sát EC2 (chỉ đọc)

Trên EC2, chỉ chạy lệnh đọc. Không `up`, `down`, `restart`, `pull`, `build`. Không sửa file. Không đọc nội dung file `.env`.

1. `docker compose ls` và `docker ps --format "table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}"`.
2. Xác định thư mục repo trên EC2 và file compose đang dùng: label `com.docker.compose.project.config_files` và `com.docker.compose.project.working_dir` của container backend.
3. Commit và nhánh đang deploy: `git -C <repo> log -1 --oneline` và `git -C <repo> status -sb`.
4. Có container chạy `run_f04_jobs` không? Có cron của hệ điều hành (`crontab -l`, `/etc/cron.d`) hay systemd timer nào chạy job F04 không?
5. Danh sách **tên** biến trong file env mà compose dùng, không in giá trị: `grep -oE '^[A-Z0-9_]+=' <file env> | sort`. Đối chiếu với các biến F04/F05 mới: `F05_ROUTING_EXPERIMENT_LIVE_APPS`, `F04_ALERT_EMAIL_DESTINATIONS`, `F04_ALERT_SLACK_DESTINATIONS`, `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT`, `F04_ALERT_SMTP_FROM`, `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD`, `F04_ALERT_DASHBOARD_URL`.
6. Migration mới nhất đã áp trên DB production, chỉ dùng SELECT, theo bảng theo dõi migration mà `src/db.py` dùng.
7. Dung lượng đĩa trống (`df -h`), vì phần C cần backup DB.

Ghi kết quả vào báo cáo. Không ghi IP, domain, account ID hay giá trị bí mật vào repo hoặc PR.

## Phần B — Sửa repo theo kết quả phần A

Commit riêng từng mục. Push lên nhánh PR, không force push, không push `develop`, không merge PR.

1. **Service `jobs` cho compose mà EC2 đang dùng.**
   - EC2 dùng `deploy/https/compose.yml`: thêm service `jobs`, lấy service ở compose gốc làm mẫu.
     - Build từ `Dockerfile` backend. Lệnh: `["python", "-m", "scripts.run_f04_jobs", "schedule", "--policy-optimization"]`.
     - `env_file: [.env]`. Lặp lại các biến bắt buộc mà backend đang đặt trong `environment` và job thực sự đọc; đọc `scripts/run_f04_jobs.py` và `src/manage_policy_optimization.py` để xác định.
     - `depends_on: backend: condition: service_healthy`, để migration chạy xong trước khi job khởi động.
     - Nối mạng `data` (PostgreSQL, Redis) và `edge`. Mạng `data` là `internal`, nên phải có `edge` mới gửi được SMTP và webhook Slack. Ghi chú ngắn lý do trong file. Không mở port.
     - `restart: unless-stopped`. Healthcheck theo cách compose gốc đang làm.
   - EC2 dùng compose gốc: không sửa compose; chỉ ghi lại trong tài liệu deploy rằng service `jobs` đã có.
   - EC2 chạy theo cách khác: dừng mục này, báo lại, không tự bịa cấu hình.
2. **Tài liệu deploy.**
   - `docs/deploy/https.md` (hoặc tài liệu deploy tương ứng với cách EC2 đang chạy): đổi "Trạng thái: chuẩn bị, chưa triển khai" thành production chạy trên AWS EC2 bằng compose đó. Thêm mục "Job nền" gồm ba việc, lịch chạy, các biến F04 cần điền nếu muốn gửi email/Slack, và lệnh xem log `jobs`. Không ghi IP hay domain.
   - `render.yaml`: thêm comment đầu file, ghi file chỉ dùng khi deploy Render; production chạy trên EC2. Không xóa cron.
   - `README.md`: nếu mục deploy hoặc cron chỉ nhắc Render, thêm một câu về job nền trên EC2.
3. **Liên kết hỏng.** Trong `tasks/policy-optimization/plan.md` dòng 134, đổi `[checklist](todo.md)` thành `../../specs/010-app-policy-optimization/tasks.md`. Tìm toàn repo các liên kết khác còn trỏ tới `tasks/policy-optimization/todo.md`.

Kiểm tra local:

```powershell
.\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy `docker compose -f <compose đã sửa> config --quiet` với một file env tạm ngoài Git chứa giá trị giả, rồi xóa file tạm.

## Phần C — Deploy lên EC2: DỪNG, chờ Phụng duyệt

Không deploy trong lượt này. PR #116 chưa merge, và deploy sẽ chạy migration 017–020 trên DB production. Báo cáo kế hoạch rồi dừng:

1. Nhánh sẽ deploy: `develop` sau khi #116 merge. Không deploy nhánh PR.
2. Lệnh backup DB trước khi deploy (`pg_dump` từ container postgres ra file trên EC2, ngoài thư mục repo), kèm dung lượng ước tính.
3. Danh sách biến cần thêm vào file env trên EC2. Ghi tên và ý nghĩa, không ghi giá trị. Nêu rõ biến nào để trống thì tính năng tắt an toàn.
4. Thứ tự lệnh: `git pull` → `docker compose ... up -d --build --wait` → kiểm `/health` → kiểm log `jobs` → kiểm migration mới nhất.
5. Lệnh rollback: checkout commit cũ đã ghi ở phần A, `up -d --build`, khôi phục DB từ bản backup nếu migration lỗi.
6. Ảnh hưởng tới policy: build lại backend có làm đổi fingerprint runtime (cấu hình F01 từ env, prompt classifier, `SAFETY_RULES_VERSION`) so với bằng chứng của policy đang active trên production không? Nếu có, nói rõ: lệch fingerprint chỉ cảnh báo, không chặn traffic, nhưng muốn kích hoạt lại thì phải chạy hồi quy mới.

Chỉ thực hiện phần C khi Phụng nhắn rõ "deploy". Khi được duyệt, làm đúng thứ tự trên, backup trước, rồi báo lại kết quả từng bước.

## Báo cáo bàn giao

- Phần A: compose và commit đang chạy trên EC2, có job F04 hay chưa, tên biến còn thiếu, migration mới nhất trên production, dung lượng đĩa.
- Phần B: commit từng mục, kết quả `check_local.py` và `docker compose config`.
- Phần C: kế hoạch deploy, backup và rollback như trên, kèm đánh giá ảnh hưởng tới fingerprint.
- Mọi chỗ bạn phải tự quyết.
