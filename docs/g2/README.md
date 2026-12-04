# P-135 AI Agent Gateway

P-135 triển khai AIP-01 cho các ứng dụng nội bộ cần gọi nhiều nhà cung cấp LLM qua một API chung. AI Engineer tích hợp ứng dụng và kiểm tra kết quả trong Playground. Platform Admin cấu hình chính sách định tuyến, theo dõi hoạt động và kiểm tra hồi quy trước khi thay đổi policy production.

[Đặc tả AIP-01](../../specs/001-aip-01-gateway/spec.md) · [Sơ đồ kiến trúc hệ thống](architecture_diagram.md) · [Hợp đồng API](../Contracts.md) · [Bằng chứng nghiệm thu thủ công](manual-evidence.md) · [Báo cáo đánh giá & phê duyệt PhungPolicy1](phungpolicy1-evaluation-report.md)

## Bài toán

Khi mỗi ứng dụng tự tích hợp provider và chọn một model cố định, việc thay model, xử lý timeout và theo dõi chi phí phải lặp lại ở từng ứng dụng. Một model cũng khó cân bằng chất lượng, chi phí và độ trễ cho các tác vụ có độ khó khác nhau.

## Giải pháp

Ứng dụng gửi request với `model=auto`. Gateway kiểm tra quyền trên ứng dụng, phân loại tác vụ và chọn model theo policy đang hiệu lực. Gateway kiểm tra quyền gửi và che PII trước mỗi lần gọi provider ngoài. Khi đủ điều kiện fallback, Gateway thử phương án dự phòng trong giới hạn của request và ghi lại từng lượt gọi.

| Mã | Tính năng | Người dùng làm được gì |
| --- | --- | --- |
| F01 | Intelligent Auto Routing | Gọi nhiều model qua Gateway và xem lý do định tuyến hoặc fallback. |
| F02 | Tích hợp ứng dụng và API key | Quản lý app trong phạm vi được cấp, tạo và thu hồi Gateway key, thử prompt trong Playground. |
| F03 | Model và routing policy | Quản lý catalog, phiên bản policy và cấu hình fallback. Việc áp dụng hoặc khôi phục policy production yêu cầu bằng chứng hồi quy đạt và xác nhận của Admin. |
| F04 | Observability | Xem lịch sử, trace, latency, chi phí và cảnh báo vượt ngưỡng theo quyền truy cập. |
| F05 | Evaluation | So sánh Fixed Model và Intelligent Routing trên cùng bộ thử. Kiểm tra hồi quy trên held-out trước khi áp dụng thay đổi. |

## Tech stack

| Phần | Công nghệ |
| --- | --- |
| Dashboard | Next.js App Router, React, TypeScript, Tailwind CSS |
| Backend và Gateway | FastAPI, Uvicorn, Pydantic |
| Định tuyến và gọi model | Classifier LLM nhỏ, routing theo policy, LiteLLM |
| Dữ liệu Gateway | PostgreSQL |
| Kiểm thử và CI | Pytest, Ruff, GitHub Actions |
| Môi trường local | Docker Compose cho hạ tầng hoặc backend |

## Chạy cục bộ

Cần Git, Python 3.11, Node.js và npm. Dùng Docker nếu muốn khởi động PostgreSQL bằng hạ tầng đi kèm repo.

### Cài đặt

**Windows PowerShell**

```powershell
git clone https://github.com/AI20K-Build-Phase-Cohort-5/P-135.git
Set-Location P-135
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix client ci
Copy-Item .env.example .env
```

**macOS hoặc Linux**

```bash
git clone https://github.com/AI20K-Build-Phase-Cohort-5/P-135.git
cd P-135
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix client ci
cp .env.example .env
```

### Biến môi trường chính

| Biến | Đặt ở đâu | Khi nào cần |
| --- | --- | --- |
| `DATABASE_URL` | `.env` | Kết nối PostgreSQL để lưu ứng dụng, catalog, policy và trace. Dùng nhóm `POSTGRES_*` trong file mẫu nếu chạy PostgreSQL qua Docker Compose. |
| `POSTGRES_PASSWORD` | `.env` | Đặt trước khi khởi động hạ tầng Docker. |
| `AUTH_SECRET` | `.env` | Ký access token Dashboard. Production yêu cầu chuỗi riêng dài ít nhất 32 ký tự. |
| `OPENAI_API_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY` | `.env` phía backend | Dùng khi môi trường được phép gọi provider tương ứng. |
| `F01_EXTERNAL_EGRESS_APP_IDS` | `.env` | Danh sách app đã được duyệt gửi dữ liệu ra provider trong chế độ active policy. |
| `LIVE_DEMO_ENABLED` | `.env` | Mặc định `false`. Bật theo quickstart nếu chạy chế độ demo local riêng. |
| `F05_ROUTING_EXPERIMENT_LIVE_APPS` | Gateway | Danh sách ID app được phép chạy A/B live, phân cách bằng dấu phẩy. Để trống thì tắt A/B live. |
| `F04_ALERT_EMAIL_DESTINATIONS`, `F04_ALERT_SLACK_DESTINATIONS` | Management API và worker cảnh báo | Mỗi biến là một JSON object ánh xạ `destination_ref` sang địa chỉ email hoặc URL webhook. Mặc định `{}`. |
| `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT`, `F04_ALERT_SMTP_FROM` | Worker cảnh báo | Cần cho kênh email. SMTP SSL dùng cổng mặc định `465`. |
| `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD` | Worker cảnh báo | Điền khi máy chủ SMTP yêu cầu xác thực. |
| `F04_ALERT_DASHBOARD_URL` | Worker cảnh báo | Tùy chọn URL dashboard HTTPS để đính kèm vào thông báo. |
| `NEXT_PUBLIC_API_BASE_URL` | `client/.env.local` | Đổi địa chỉ backend của frontend nếu khác mặc định `http://localhost:8000`. |
| `AI_LOG_API_KEY` | `.env` | Key cá nhân trên Phoenix để gửi log AI phục vụ chấm bài. |

[File biến môi trường mẫu](../../.env.example) · [Cấu hình Gateway với policy active](../../specs/002-f01-prompt-routing/quickstart.md#t023--cấu-hình-active-trên-postgresql)

### Khởi động

Nếu dùng PostgreSQL bằng Docker, điền `POSTGRES_PASSWORD` rồi chạy:

```bash
docker compose -f infrastructure.yml up -d --wait
```

Chạy dashboard và backend từ thư mục gốc:

```powershell
.\.venv\Scripts\python.exe scripts/run_dev.py
```

Trên macOS hoặc Linux, chạy `make run` hoặc `python scripts/run_dev.py` trong venv. Dashboard mở ở `http://localhost:3000`, API docs ở `http://localhost:8000/docs` và health check ở `http://localhost:8000/health`.

Để chạy riêng backend trong container, khởi động hạ tầng trước rồi chạy `docker compose up -d --build --wait`. Backend trong container kết nối PostgreSQL và Redis qua tên service. Công cụ chạy trên máy host dùng địa chỉ localhost.

## Thử Gateway

### Playground

1. Tạo tài khoản local theo quickstart F02, đăng nhập với vai trò AI Engineer, rồi tạo hoặc chọn ứng dụng được cấp quyền.
2. Chuẩn bị app demo có model và policy đang hoạt động. Dùng đúng app đã được duyệt trước khi bật lượt gọi provider thật.
3. Mở Playground, chọn app, nhập prompt. Xem **Routing Decision**, sau đó mở **View Trace** để đối chiếu kết quả và từng lượt gọi.

[Quickstart tài khoản và app F02](../../specs/003-f02-application-integration/quickstart.md#chạy-với-postgresql) · [Quickstart tích hợp Gateway F01](../../specs/002-f01-prompt-routing/quickstart.md)

### Prompt mẫu

| Ca thử | Prompt | Kiểm tra trong Playground hoặc trace |
| --- | --- | --- |
| Tác vụ đơn giản | `Convert 2 hours to minutes. Reply with the number only.` | Kết quả mong đợi là `120`. Xem độ khó và model được chọn theo policy. |
| So sánh và đề xuất | `Compare PostgreSQL and MongoDB for an internal ticketing system and recommend one in 5 short bullet points.` | Kiểm tra classifier, routing reason và model được thực thi. |
| Che PII | `Translate to French: hello, please contact me at mai@example.test` | Dùng địa chỉ tổng hợp để kiểm tra việc bảo vệ dữ liệu trong lần gọi ngoài theo kịch bản demo. |
| Timeout giả lập | `[simulate-timeout] Convert 2 hours to minutes. Reply with the number only.` | Trong chế độ demo local đã bật fault injection, đối chiếu lần timeout và lần gọi dự phòng. |

[Kịch bản và kết quả demo F01](../../specs/002-f01-prompt-routing/quickstart.md#kịch-bản-trình-bày)

### Gọi API

Tạo Gateway key cho app từ màn **Applications & Keys**. Ví dụ PowerShell đọc key đã đặt trong biến `GATEWAY_API_KEY` của phiên shell.

```powershell
$body = @{
  model = "auto"
  messages = @(
    @{ role = "user"; content = "Convert 2 hours to minutes. Reply with the number only." }
  )
  stream = $false
} | ConvertTo-Json -Depth 4

Invoke-RestMethod -Method Post `
  -Uri "http://localhost:8000/v1/chat/completions" `
  -Headers @{ Authorization = "Bearer $env:GATEWAY_API_KEY" } `
  -ContentType "application/json" `
  -Body $body
```

Khi request thành công, xem model thực thi và `gateway_metadata.request_id` để đối chiếu với trace. Endpoint cần Gateway key hợp lệ và app có cấu hình định tuyến đang hoạt động.

[Gateway API và schema phản hồi](../Contracts.md#32-f01--gateway--intelligent-auto-routing)

## Kiểm thử và đánh giá

- Chạy `python scripts/check_local.py` từ thư mục gốc để kiểm tra secret, lint, tài liệu, backend, hồi quy F05 bằng fixture và frontend.
- Đặt `P135_TEST_POSTGRES_URL` trỏ tới database test riêng để chạy các ca tích hợp PostgreSQL.
- Xem hướng dẫn chạy benchmark routing F05 bằng fixture và xuất báo cáo trong [tài liệu eval](../../eval/README.md#routing-benchmark-f05).

## Cấu trúc repo

| Đường dẫn | Nội dung |
| --- | --- |
| `client/` | Dashboard Next.js |
| `src/api/`, `src/services/`, `src/models/` | Endpoint, logic nghiệp vụ và kiểu dữ liệu Gateway |
| `migrations/`, `tests/`, `eval/` | Migration, kiểm thử và đánh giá |
| `docs/`, `specs/` | Tài liệu hệ thống và đặc tả tính năng |

[Thiết kế database](../Database_Design.md) · [Checklist Demo Day](../guide/deliverables/checklist.md) · [Technical Guidebook](../guide/README.md)

## Nhóm P-135

| Thành viên | Phụ trách |
| --- | --- |
| Kiên | F01 · Định tuyến tự động |
| Linh | F02 · Tích hợp ứng dụng và quản lý API key |
| Hoàng | F03 · Model và routing policy |
| Phụng | F04 · Giám sát Gateway và F05 · Đánh giá định tuyến |

## Cài hook ghi log AI

Thành viên cần key cá nhân từ [Phoenix](https://phoenix.note.transformerlabs.ai/api-keys) cho `AI_LOG_API_KEY`. Chạy lệnh cài hook tương ứng sau khi clone repo.

```bash
bash scripts/setup_hooks.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_hooks.ps1
```

## AI usage logging

Mọi prompt được ghi vào `.ai-log/session.jsonl` và tự động gửi lên grading server
ở bước pre-push.

| Công cụ | Cấu hình | Thời điểm ghi |
|---|---|---|
| Claude Code | `.claude/settings.json` | mỗi prompt (`UserPromptSubmit`) |
| Cursor | `.cursor/hooks.json` | mỗi prompt và khi dừng |
| OpenAI Codex CLI | `.codex/hooks.json` | mỗi prompt và khi dừng (hỗ trợ cả Windows qua `commandWindows`) |
| Gemini CLI | `.gemini/settings.json` | mỗi lượt agent chạy |
| GitHub Copilot | `.github/hooks/hooks.json` | mỗi prompt và cuối session |
| Antigravity IDE | `.agents/hooks.json` | mỗi prompt, kèm lần quét lại lúc `git push` |

Dùng ChatGPT hay công cụ web khác thì log thủ công:

```bash
bash scripts/_pyrun.sh scripts/log_manual.py --tool chatgpt --prompt "What you asked"
```

### Luồng hoạt động

Log đi qua hai chặng: **ghi** (mỗi khi bạn dùng AI) và **gửi** (mỗi khi bạn `git push`).

```mermaid
flowchart LR
    subgraph S1["Chặng 1 · GHI — mỗi khi dùng AI"]
        A["Công cụ AI<br/>Claude Code, Cursor, Codex,<br/>Gemini CLI, Copilot, Antigravity"]
        B["Hook trong repo<br/>gọi scripts/log_hook.py"]
        C[".ai-log/session.jsonl<br/>mỗi event một dòng JSON"]
        A -- "prompt · gọi tool · kết thúc lượt" --> B
        B -- "chuẩn hoá, ghi 1 dòng" --> C
    end

    subgraph S2["Chặng 2 · GỬI — mỗi lần git push"]
        D["git pre-push hook<br/>(cài bằng setup_hooks)"]
        E["scripts/submit_log.py<br/>đọc token trong .env<br/>gửi lô 500 dòng"]
        F[".ai-log/archive/<br/>log đã gửi"]
        G["Gửi lỗi: giữ lại trong<br/>session.jsonl, gửi lần push sau"]
        D --> E
        E -- "thành công" --> F
        E -- "lỗi mạng / token" --> G
    end

    subgraph S3["Hệ thống chấm"]
        H["POST /api/ingest<br/>xác định đội bằng token"]
        I["Kho log · Dashboard"]
        H -- "loại bản trùng" --> I
    end

    C -- "đọc session.jsonl" --> E
    E -- "Authorization: Bearer &lt;AI_LOG_API_KEY&gt;" --> H
```

Một số điểm cần nắm:

- Hook chỉ ghi khi repo có remote `origin`; không có `origin` thì event bị bỏ qua
  (không gắn được với đội nào).
- Token `AI_LOG_API_KEY` trong `.env` quyết định log thuộc đội nào. Trường `repo`,
  `student` trong log chỉ để đối chiếu, không dùng để xác định đội.
- `git push` không bao giờ bị chặn vì lỗi gửi log: log lỗi được giữ lại và gửi lại
  ở lần push sau.

#### Chuyện gì xảy ra khi push

```mermaid
sequenceDiagram
    actor U as Thành viên đội
    participant P as git pre-push
    participant S as submit_log.py
    participant L as .ai-log/
    participant API as /api/ingest

    U->>P: git push
    P->>P: log_antigravity.py --auto ghi thêm prompt Antigravity (nếu có)
    P->>S: chạy submit_log.py
    S->>L: đổi tên session.jsonl thành session.pending.*.jsonl
    Note over L: Event mới phát sinh lúc này ghi vào session.jsonl mới,<br/>không lẫn vào lô đang gửi
    S->>API: POST tối đa 500 dòng, header Authorization: Bearer <AI_LOG_API_KEY>
    alt Gửi thành công
        API-->>S: 202 Accepted (accepted, duplicates)
        S->>L: chép file pending vào archive/YYYY-MM-DD.jsonl, xoá file pending
        S->>L: quá 500 dòng thì phần dư trả lại session.jsonl
        Note over L: Phần dư gửi ở lần push sau
    else Lỗi mạng / 401 / 403
        S->>L: trả toàn bộ file pending lại session.jsonl
        Note over L: Lần push sau tự gửi lại
    end
    P-->>U: push tiếp tục bình thường (exit 0)
```

## Đóng góp

Đọc [CONTRIBUTING.md](../../CONTRIBUTING.md) trước khi mở PR. Báo lỗ hổng bảo mật theo [SECURITY.md](../../SECURITY.md). Hướng dẫn review cho `docs/guide/` nằm trong [CODEOWNERS](../../.github/CODEOWNERS).

## Giấy phép

[MIT](../../LICENSE).
