# Prompt giao Codex: chuẩn bị Demo Day 06/12 trên EC2

Demo Day ngày 06/12/2026 trình bày trên EC2 production (stack `smartroute`, nginx, ba file `compose.yml`, `compose.public.yml`, `compose.https.yml`). Mục tiêu là trên EC2 demo được đủ yêu cầu cơ bản của AIP-01:

- đăng nhập hai vai trò;
- định tuyến ba mức qua ba model, có fallback;
- dashboard chi phí, độ trễ và chất lượng, có cảnh báo vượt ngân sách;
- kích hoạt policy qua cổng hồi quy F05 và xác nhận của Admin.

Làm theo thứ tự. Có bốn điểm dừng chờ Phụng (đánh dấu **DỪNG**). Không ghi IP, domain, account ID hay giá trị bí mật vào repo, PR hoặc báo cáo.

## Quyết định đã chốt

- **Deploy PR #116 trước Demo Day (Phụng chốt 05/12).** Claude đã review đạt toàn bộ PR, kể cả `01fae96` (A/B live theo request), `74adbd1` và `7465677`. Bước đầu tiên của phần 2 là merge #116 vào `develop` qua GitHub (merge commit, không `--admin`, không force). Nếu branch protection chặn thì dừng và báo.
- **Deploy `develop` sau khi #116 đã merge.** Bản này có migration `017`–`020`, sẽ chạy trên DB production lúc backend khởi động. DB production hiện ở `016`. Backup và kiểm bản backup là bắt buộc trước khi deploy.
- **Policy demo trên EC2 giống `policy_v23` của dev:**
  - easy: Gemini 3.5 Flash-Lite → dự phòng GPT-OSS 120B (Groq)
  - medium: GPT-OSS 120B → dự phòng GPT-5.4
  - hard: GPT-5.4 → dự phòng GPT-OSS 120B
  - không dùng Luna làm model sinh, `injection_action = flag`
  - các trường khác (`fallback_on`, ngưỡng, ngân sách) lấy đúng theo `policy_v23` trong DB dev (`p135-infra-postgres-1`, chỉ SELECT).

## Phần 1 — Khảo sát (chỉ đọc)

Trên EC2 không chạy `up`/`down`/`restart`/`build`, không sửa file, không đọc giá trị biến bí mật.

1. **Code backend đang chạy.** Image ghi commit `810c34fa8c4b`, nhưng commit này không có trên origin. So mã trong image với `origin/develop`: liệt kê file khác nhau trong `src/`, `prompts/`, `migrations/`. Đặc biệt kiểm image đã có các bản sửa sau chưa:
   - #103: không gửi `reasoning_effort="none"` cho Groq GPT-OSS. Thiếu bản này thì tuyến medium lỗi 400.
   - #114: classifier Luna.
   - #117: `groq_reasoning_effort` (GPT-OSS chạy `low`).
   - Cổng hồi quy và Global Policy của spec 009.
   Nếu image có mã không nằm trên origin, liệt kê để quyết giữ hay bỏ.
2. **Cấu hình F01 thật** (các biến không bí mật): `F01_CLASSIFIER_MODEL`, `F01_CLASSIFIER_PROVIDER_ID`, `F01_CLASSIFIER_PROMPT_VERSION`, `F01_CONFIDENCE_THRESHOLD`, `F01_CLASSIFIER_TIMEOUT_MS`, `F01_REQUEST_TIMEOUT_MS`, `F01_ATTEMPT_TIMEOUT_MS`, `F01_MAX_COST_USD`, `F01_MAX_OUTPUT_TOKENS`, `F01_GENERATOR_REASONING_EFFORT`, `F01_FAULT_INJECTION_APP_IDS`, `SAFETY_RULES_VERSION` (theo code). So với backend dev đang chạy policy_v23 (`p135-dev-backend-1`). Với biến bí mật, chỉ báo có hay không.
3. **Dữ liệu production** (chỉ SELECT):
   - app demo: tên, `allow_external_egress`, có nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` không;
   - tài khoản hai vai trò có tồn tại không (không đọc mật khẩu hay hash);
   - catalog có đủ Flash-Lite, GPT-OSS 120B, GPT-5.4 với giá đúng không, provider credential của Gemini/Groq/OpenAI có cấu hình không;
   - policy active (`policy_v18` cho app, `policy_v22` global) và lý do lệch fingerprint;
   - dataset và tiêu chí hồi quy F05 dùng cho app demo có trên production không;
   - ngưỡng cảnh báo F04 hiện có.
4. **Job F04/F05.** Sau #116, `python -m scripts.run_f04_jobs schedule --policy-optimization` đánh giá và gửi cảnh báo (mỗi 300 giây), dọn dữ liệu và chạy phân tích Policy Advisor. EC2 chưa có job này, nên dashboard production không bao giờ sinh cảnh báo vượt ngân sách. Kiểm cửa sổ đánh giá cảnh báo dài bao lâu, để biết sau khi vượt ngưỡng bao lâu thì cảnh báo hiện lên.
5. **Migration.** Đọc migration `017`–`020` và báo: bảng hoặc cột nào được thêm hay đổi, có lệnh nào khóa bảng lớn hoặc xóa dữ liệu không, thời gian chạy ước tính trên DB khoảng 14 MB.

## Phần 2 — Đưa cấu hình EC2 vào repo và thêm job

0. Merge PR #116 vào `develop` như mục "Quyết định đã chốt". Sau đó tạo nhánh `release/ec2-demo-jobs` từ `origin/develop` mới.

1. Chép ba file compose và cấu hình nginx đang dùng trên EC2 vào `deploy/ec2/`. Bỏ mọi giá trị bí mật, IP, domain và thay bằng `${BIẾN}`. Thêm `deploy/ec2/env.example` chỉ chứa tên biến.
2. Thêm service `jobs` vào bộ compose EC2:
   - dùng image backend cùng phiên bản, lệnh `["python", "-m", "scripts.run_f04_jobs", "schedule", "--policy-optimization"]`;
   - cùng env với backend: DB, Redis, provider, F01 và chín biến F04/F05 mới. `depends_on` backend healthy, để migration chạy xong trước. Không mở port. `restart: unless-stopped`;
   - job phải ra được internet để gửi SMTP/Slack. Nếu mạng compose trên EC2 là internal thì nối thêm mạng có đường ra.
3. Cập nhật `docs/deploy/https.md` (hoặc thêm `deploy/ec2/README.md`): cách deploy EC2 từ repo, service `jobs`, lệnh xem log.
4. `docker compose ... config --quiet` với env giả, rồi chạy `check_local.py`. Push, mở PR vào `develop`, không merge.

**DỪNG 1.** Báo cáo phần 1 và PR phần 2. Chờ Claude review.

## Phần 3 — Deploy develop lên EC2

**DỪNG 2.** Chỉ làm khi PR phần 2 đã merge và Phụng nhắn "deploy".

1. Backup trước: `pg_dump -Fc` ra `$HOME/smartroute-backups/`, kiểm bằng `pg_restore --list`. Ghi tag image backend và frontend hiện tại, cùng bản sao các file compose và env hiện tại (để ngoài thư mục phát hành, quyền 600), để rollback.
2. Build image từ commit develop đã merge, gắn tag theo commit.
3. Chỉnh biến F01 trên EC2 cho khớp backend dev đang chạy policy_v23, theo bảng so ở phần 1, mục 2. Chỉ đổi biến không bí mật. Liệt kê từng biến đổi trong báo cáo.
4. Thêm chín biến F04/F05 vào env EC2:
   - `F05_ROUTING_EXPERIMENT_LIVE_APPS` để trống, A/B live tắt cho tới khi Phụng chỉ định app;
   - `F04_ALERT_EMAIL_DESTINATIONS={}`, `F04_ALERT_SLACK_DESTINATIONS={}`;
   - SMTP để trống, `F04_ALERT_SMTP_PORT=465`;
   - `F04_ALERT_DASHBOARD_URL` là URL HTTPS của dashboard.

   Nếu Phụng muốn demo gửi email hoặc Slack, Phụng tự điền webhook, địa chỉ và mật khẩu SMTP vào file env trên EC2. Codex không nhận hay in các giá trị này.
5. `up -d --wait` backend, frontend, jobs. Kiểm:
   - `/health`;
   - migration mới nhất là `020_f05_routing_reservation_recovery.sql`;
   - log `jobs` đã chạy một lượt, không lỗi;
   - đăng nhập được hai vai trò;
   - màn Policies mở được Advisor cho app demo.
6. Đọc fingerprint runtime mới từ màn Policies hoặc API.
7. Rollback nếu lỗi:
   - dừng `jobs` và backend;
   - trả tag image, compose và env cũ;
   - nếu migration 017–020 đã chạy, khôi phục DB từ bản backup trước khi bật bản cũ, vì bản cũ chưa được kiểm với schema mới. Dữ liệu phát sinh sau thời điểm backup sẽ mất, nên phải báo Phụng trước khi khôi phục.

## Phần 4 — Policy demo trên production

**DỪNG 3.** Trước khi chạy hồi quy, báo ước tính chi phí (lượt dev của v23 tốn khoảng 0,095 USD gồm router và Fixed-GPT-5.4) và xin Phụng duyệt trần. Đề xuất trần 0,20 USD.

1. Tạo policy mới cho app demo theo đúng cấu hình ở mục "Quyết định đã chốt", rồi kiểm tra cấu hình hợp lệ.
2. Chạy hồi quy F05 trên runtime production mới (`src.manage_regression`), với cùng dataset và tiêu chí đã dùng cho v23 nếu có trên production. Nếu production thiếu dataset hoặc tiêu chí, dừng và báo, không tự tạo tiêu chí mới.
3. Báo run ID, gate ID, kết quả từng tiêu chí, chi phí router so với Fixed và hạn hiệu lực.
4. Global `policy_v22`: chỉ báo trạng thái lệch. Không chạy lại nếu Phụng chưa duyệt thêm trần.

**DỪNG 4.** Phụng tự kích hoạt policy trên dashboard (HITL). Codex không kích hoạt.

## Phần 5 — Diễn tập demo trên EC2

Sau khi Phụng báo đã kích hoạt:

1. Ba request Playground (easy, medium, hard). Ghi request ID, model được chọn, model thực gọi, latency, chi phí, `finish_reason`. Tuyến nào bị cắt `length` hoặc timeout thì ghi rõ.
2. Một ca fallback: dùng `F01_FAULT_INJECTION_APP_IDS` hoặc cơ chế mô phỏng có sẵn trong develop (MAN-05). Nếu phải đổi env để bật, nêu trước và chờ Phụng đồng ý.
3. Cảnh báo vượt ngân sách: đặt ngưỡng chi phí và độ trễ thấp cho app demo, gửi request, chờ job đánh giá rồi xác nhận cảnh báo hiện trên dashboard. Ghi thời gian chờ thực tế để dùng khi trình bày. Sau diễn tập, trả ngưỡng về giá trị cũ, trừ khi Phụng muốn giữ cho buổi demo.
4. Policy Advisor: chạy một lần `python -m src.manage_policy_optimization analyze --application-id <app demo>` trong container `jobs`, rồi xác nhận đề xuất hiện trên màn Policies. Ghi lại nếu app chưa đủ dữ liệu lịch sử để có đề xuất. Không duyệt đề xuất, không tạo draft, không bật A/B.
5. Viết `docs/g1/demo-day-runbook.md` trên một nhánh docs riêng: thứ tự thao tác demo, tài khoản theo vai trò (không ghi mật khẩu), request mẫu, thời gian chờ cảnh báo, và cách xử lý nếu provider lỗi 429/503 trong lúc demo. Mở PR, không merge.

## Báo cáo mỗi điểm dừng

- Lệnh đã chạy và kết quả, không lộ bí mật.
- Mọi chỗ lệch với prompt này và mọi chỗ phải tự quyết.
- Chi phí provider đã tiêu ở mỗi phần.
