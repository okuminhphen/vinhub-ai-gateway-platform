# Prompt giao Codex: hoàn thiện tài liệu và cấu hình cho PR #116

Làm việc trong worktree `.worktrees/app-policy-recommendations`, nhánh `codex/app-policy-recommendations` (PR #116 vào `develop`). Không đổi logic trong `src/`, trừ khi một bước dưới đây yêu cầu rõ. Mỗi nhóm việc là một commit riêng. Push lên nhánh này, không force push, không push `develop`, không merge PR.

## 1. Đồng bộ với `develop`

`develop` đã đi thêm 7 commit, gồm #114 (classifier Luna) và #117 (Groq GPT-OSS reasoning low). Cả hai đều sửa `src/services/active_gateway.py`, file PR này cũng sửa. Thử merge trước cho thấy không có xung đột.

- Merge `origin/develop` vào nhánh, không rebase vì PR đã mở.
- Chạy lại toàn bộ test với PostgreSQL thật. CI trên GitHub đang không chạy vì lỗi billing Actions, nên kết quả local là bằng chứng duy nhất.

## 2. Khai báo biến môi trường mới

Code mới đọc các biến dưới đây, nhưng chưa có ở tài liệu và file mẫu nào:

- `F05_ROUTING_EXPERIMENT_LIVE_APPS`
- `F04_ALERT_EMAIL_DESTINATIONS`, `F04_ALERT_SLACK_DESTINATIONS` (JSON: ref → địa chỉ email hoặc webhook)
- `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT` (mặc định 465, chỉ SMTP SSL), `F04_ALERT_SMTP_FROM`, `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD`
- `F04_ALERT_DASHBOARD_URL` (chỉ nhận https)

Cập nhật cùng lúc các file sau:

- `.env.example` và `deploy/https/production.env.example`: dùng giá trị rỗng hoặc ví dụ giả. Không đưa webhook hay mật khẩu thật.
- Bảng biến môi trường trong `README.md` (và `docs/g2/README.md` nếu bảng ở đó vẫn dùng chung nội dung).
- `SECURITY.md`: ghi rằng `F04_ALERT_SMTP_PASSWORD` và URL webhook Slack trong `F04_ALERT_SLACK_DESTINATIONS` là bí mật, chỉ nằm ở server, không trả về client. API chỉ trả `destination_ref`.

## 3. Lịch chạy job ở môi trường deploy

- `render.yaml` chỉ có cron `evaluate-and-deliver` (mỗi 5 phút) và `purge-expired`. Phân tích policy mỗi 24 giờ (`analyze-policies` / `src.manage_policy_optimization analyze`) chỉ chạy trong `docker-compose.yml` local. Thêm một cron riêng cho Render, chạy một lần mỗi ngày. Khai báo các biến ở mục 2 cho các cron cần dùng.
- `deploy/https/compose.yml` không chạy `scripts.run_f04_jobs`. Kiểm tra xem điều này đã có từ trước trên `develop` hay không. Nếu đã có từ trước, chỉ ghi vào báo cáo, không tự thêm service.

## 4. Cập nhật `CLAUDE.md`, `ARCHITECTURE.md` và trạng thái spec

- `CLAUDE.md`:
  - Mục Kiến trúc: thêm `src/api/policy_optimization.py`, `src/api/routing_experiments.py`, `src/services/policy_optimization.py`, `policy_chat.py`, `routing_experiments.py`, `postgres_routing_experiments.py`, `alert_delivery.py`, `src/manage_policy_optimization.py` và `prompts/policy_advisor.md`.
  - Mục Current Invariants: thêm vài dòng ngắn:
    - Advisor chỉ đề xuất và tạo draft, không kích hoạt.
    - Chat chỉ chạy khi app có quyền egress, câu hỏi qua `redact_pii`, tool chỉ trả metadata.
    - A/B chỉ chạy live cho app trong `F05_ROUTING_EXPERIMENT_LIVE_APPS`. Request A/B bỏ qua cache. Đối soát chi phí chạy sau khi trace F04 đã commit.
    - Cảnh báo ngoài chỉ gửi metadata chi phí qua outbox.
- `ARCHITECTURE.md`: thêm luồng Advisor, A/B và outbox cảnh báo ở mức tương đương các tính năng hiện có.
- `specs/010-app-policy-optimization/spec.md`: đổi **Status** từ `Draft` sang trạng thái phản ánh đúng, ví dụ `Implemented (pilot)`.
- `tasks/policy-optimization/todo.md`: 15 việc T01–T15 vẫn chưa đánh dấu, trong khi `specs/010-.../tasks.md` đã đánh dấu xong. Đánh dấu cho khớp, hoặc xóa file nếu `specs/010-.../tasks.md` là nguồn chính. Ghi rõ đã chọn cách nào.

## Kiểm tra trước khi bàn giao

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
.\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với `P135_TEST_POSTGRES_URL` để các test PostgreSQL không bị bỏ qua.

## Báo cáo bàn giao

- Commit của từng mục 1–4.
- Số passed/skipped thực tế sau khi merge `develop`.
- Kết luận về `deploy/https/compose.yml` ở mục 3.
- Mọi chỗ bạn phải tự quyết.
