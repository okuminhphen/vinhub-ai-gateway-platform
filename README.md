# AI20K Agent Template

Template chính thức cho học viên VinUni AI20K Build Phase: cấu trúc dự án, code
mẫu và hướng dẫn kỹ thuật để xây dựng một AI Agent hoàn chỉnh — từ kiến trúc,
code, test cho đến deploy và nộp bài Demo Day.

Technical Guidebook: <https://phoenix.note.transformerlabs.ai/technical-book>

P-135 triển khai đề AIP-01, AI Agent Gateway định tuyến model đa nhà cung cấp. Team dùng đặc tả nghiệp vụ và hợp đồng kỹ thuật chung khi làm frontend, backend và AI. [Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Spec kỹ thuật](docs/team-spec.md)

## Template có sẵn những gì

- **Cấu trúc thư mục tách lớp** — `agents/`, `api/`, `services/`, `models/` đã
  chia sẵn, không phải bàn lại từ đầu.
- **Code mẫu chạy được** — LangGraph agent (state, node, tool), FastAPI routes,
  Pydantic settings, schema.
- **Docker và CI** — Dockerfile multi-stage, `docker-compose.yml`, workflow
  GitHub Actions chạy `ruff` + `pytest` khi push lên `main`/`develop` và khi mở
  pull request vào `main`.
- **Technical Guidebook 10 chương** trong `docs/guide/`, đồng thời đọc được
  online.
- **Checklist 10 deliverables** của Demo Day.
- **AI usage logging** — hook cài sẵn cho 6 công cụ AI, log tự động gửi lên
  grading server mỗi lần `git push`.

## Yêu cầu

- Python 3.11 (phiên bản CI đang dùng)
- Git
- Node.js và npm nếu chạy frontend
- Docker — tuỳ chọn, chỉ cần nếu chạy `docker compose`

## Bắt đầu

### 1. Clone repo của đội

Khi đội được chốt, hệ thống tự sinh repo cho đội từ template này, nằm trong org
GitHub của khoá bạn đang học và đặt tên theo mã đội. Copy URL ở trang đội trên
Phoenix rồi clone về:

```bash
git clone https://github.com/<ORG-CỦA-KHOÁ>/<MÃ-ĐỘI>.git
cd <MÃ-ĐỘI>
```

Không cần `rm -rf .git`, `git init` hay `git remote add`: repo sinh từ template
đã bắt đầu bằng lịch sử riêng của đội và remote trỏ sẵn đúng chỗ. Chưa thấy repo
của đội thì báo BTC — repo tự tạo nằm ngoài org sẽ không được chấm.

### 2. Cài môi trường

```bash
python3.11 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Cấu hình biến môi trường

```bash
cp .env.example .env
```

Mở `.env` và điền `OPENAI_API_KEY`. Riêng `AI_LOG_API_KEY`, mỗi thành viên tự
tạo key riêng tại [dashboard Phoenix](https://phoenix.note.transformerlabs.ai/api-keys)
rồi thay vào chỗ `<get-your-api-key-from-dashboard-phoenix>` — giá trị trong
`.env.example` chỉ là placeholder, để nguyên thì log không vào được hệ thống chấm.

### 4. Cài hook ghi log AI

```bash
bash scripts/setup_hooks.sh                                      # Linux / macOS / Git Bash
powershell -ExecutionPolicy Bypass -File scripts\setup_hooks.ps1 # Windows PowerShell
```

Chạy một lần sau khi clone. Hook ghi lại prompt khi bạn dùng Claude Code, Cursor,
Codex CLI, Gemini CLI, Antigravity hoặc GitHub Copilot, và cài pre-push hook để
đẩy log lên server.

### 5. Chạy frontend và backend trên máy local

```bash
npm --prefix client ci
make run
```

Chạy `npm ci` lần đầu và sau khi đổi lockfile. Trên Windows nếu chưa cài Make, chạy `python scripts/run_dev.py` trong môi trường Python đã kích hoạt. Frontend ở <http://localhost:3000>, backend ở <http://localhost:8000/docs>. Nhấn Ctrl+C trong terminal để dừng cả hai. Dùng `make run-backend` hoặc `make run-frontend` khi chỉ cần mở một bên.

Nếu cần PostgreSQL và Redis, chạy `make infra` trước `make run`. Trên Windows chưa có Make, lệnh tương đương là `docker compose -f infrastructure.yml up -d --wait`. Backend local đọc `DATABASE_URL` và `REDIS_URL` từ `.env`, với hostname `127.0.0.1` và cổng đã publish. Nếu `.env` có trước khi thêm infra, lấy mẫu nhóm biến **Local infrastructure** từ `.env.example`, giữ các giá trị ứng dụng đang dùng và điền mật khẩu PostgreSQL. Prototype chat hiện giữ state trong bộ nhớ. Schema nghiệp vụ G1 cần migration khi các module lưu trữ được triển khai.

Xem `Makefile` để chạy `make test`, `make lint` hoặc `make eval`.

### Chạy hạ tầng và backend bằng Docker Compose

Từ thư mục gốc, điền `POSTGRES_PASSWORD` trong `.env`. Dùng mật khẩu chỉ gồm ký tự an toàn cho URL, ví dụ tạo bằng `python -c "import secrets; print(secrets.token_hex(24))"`. Nếu `.env` đã có từ trước, thêm biến này vào file hiện tại.

```bash
docker compose -f infrastructure.yml up -d --wait
docker compose up -d --build --wait
```

`infrastructure.yml` chạy PostgreSQL và Redis, tạo mạng `p135-dev` và lưu dữ liệu trong các volume có tên. PostgreSQL bật extension `vector` khi khởi tạo volume lần đầu. Cổng dữ liệu chỉ mở trên `127.0.0.1`. Đổi `POSTGRES_PORT` hoặc `REDIS_PORT` trong `.env` nếu máy đã dùng các cổng mặc định.

`docker-compose.yml` chạy backend trên mạng đó. Backend trong container dùng `postgres:5432` và `redis:6379`; công cụ chạy trên máy host dùng cổng localhost. Swagger ở <http://localhost:8000/docs>.

Để dừng hoặc build lại riêng backend, dùng `docker compose down` rồi `docker compose up -d --build`. PostgreSQL và Redis vẫn chạy. Khi muốn dừng cả hai nhóm, dừng backend trước rồi chạy `docker compose -f infrastructure.yml down`. Lệnh `down` giữ lại các volume dữ liệu.

## Cấu trúc thư mục

```
src/
  agents/            LangGraph agent
    graph.py         State graph (nodes + edges)
    state.py         State schema (TypedDict)
    nodes/           Node functions
    tools/           Agent tools (@tool)
  api/routes.py      FastAPI endpoints
  models/schemas.py  Pydantic schemas
  services/llm.py    LLM client
  config.py          Pydantic Settings
  main.py            App entry point
tests/               pytest suite
scripts/             Hook ghi log AI + installer
docs/
  guide/             Technical Guidebook (nguồn của bản online)
  architecture_diagram.md
eval/                Kết quả evaluation
presentation/        Slide và video Demo Day
.claude/ .codex/ .cursor/ .gemini/ .agents/ .github/hooks/
                     Config hook cho từng công cụ
.github/workflows/   CI
Dockerfile           Multi-stage build
docker-compose.yml   Chạy service backend bằng Docker
infrastructure.yml   Chạy PostgreSQL + pgvector và Redis
README_boilerplate.md  Khung README cho dự án của đội
```

## Technical Guidebook

| Chương | Nội dung | Thời gian |
|---|---|---|
| 1 | Lời mở đầu — mục tiêu, cách sử dụng | 15 phút |
| 2 | Khởi tạo dự án — clone, setup, git workflow | 4 giờ |
| 3 | Thiết kế kiến trúc — 3-tier, diagram, ADR | 6 giờ |
| 4 | LangGraph Agent — state, node, edge, tool, RAG | 8 giờ |
| 5 | FastAPI — routes, validation, error handling, streaming | 6 giờ |
| 6 | Giao diện — Next.js và Streamlit | 6 giờ |
| 7 | DevOps — Docker, CI/CD, deploy, logging | 6 giờ |
| 8 | Kiểm thử — unit test, integration test, RAGAS | 4 giờ |
| 9 | Demo Day — 10 deliverables, checklist | 2 giờ |
| 10 | Tài nguyên — khoá học, tài liệu, BMAD method | tham khảo |

Đọc online tại <https://phoenix.note.transformerlabs.ai/technical-book>: đăng
nhập bằng GitHub (đúng account đã được BTC mời vào org của khoá), chọn tab
**Technical Book** ở sidebar trái. Bản offline nằm trong `docs/guide/`, mở được
bằng bất kỳ markdown viewer nào.

## 10 deliverables cho Demo Day

| # | Deliverable | Vị trí | Template lo tới đâu |
|---|---|---|---|
| 1 | Source code | `src/` | Khung sẵn |
| 2 | README | copy `README_boilerplate.md` thành `README.md` | Khung sẵn |
| 3 | Architecture diagram | `docs/architecture_diagram.md` | Khung sẵn |
| 4 | AI logs | LangSmith (3 biến môi trường) + auto AI usage logging | Cấu hình sẵn |
| 5 | Live URL | deploy lên Render/Vercel | CI/CD sẵn |
| 6 | Video demo | `presentation/` | Đội tự làm |
| 7 | Pitch deck | `presentation/` | Đội tự làm |
| 8 | Development journal | `JOURNAL.md` | Khung sẵn |
| 9 | Worklog | `WORKLOG.md` | Khung sẵn |
| 10 | Evaluation evidence | `eval/` | Đội tự làm |

## Tech stack

| Lớp | Công nghệ |
|---|---|
| Agent | LangGraph + LangChain 0.3 |
| Backend | FastAPI 0.115 + Uvicorn |
| LLM | OpenAI, mặc định `gpt-4o-mini` (đổi trong `src/config.py`) |
| Giao diện | Next.js hoặc Streamlit (đội tự chọn, hướng dẫn ở chương 6) |
| Lint / test | ruff + pytest 8 |
| DevOps | Docker + GitHub Actions |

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

Repo này là open source. Đọc [CONTRIBUTING.md](CONTRIBUTING.md) trước khi mở PR.

Nội dung trong `docs/guide/` là nguồn của Technical Book và được đồng bộ lên bản
online, nên mọi thay đổi ở đó cần review của
[@AI20K-Build-Phase/book-maintainers](https://github.com/orgs/AI20K-Build-Phase/teams/book-maintainers)
— xem [.github/CODEOWNERS](.github/CODEOWNERS).

Báo lỗ hổng bảo mật theo [SECURITY.md](SECURITY.md), đừng mở public issue.

## License

[MIT](LICENSE) — dùng tự do cho mục đích giáo dục.
