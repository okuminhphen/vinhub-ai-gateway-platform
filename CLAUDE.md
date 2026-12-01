# CLAUDE.md — Project context cho Claude Code (C4/C5)

@AGENTS.md

> Inspire team 001 (PROJECT_CONTEXT Quick Rehydrate) + team 008 (CLAUDE.md structure).

## Quick Rehydrate (≤ 60s)

Đọc nhanh khi mất context:
- **Dự án** — P-135 làm đề AIP-01, gateway định tuyến model đa nhà cung cấp, chia thành F01–F05. [README](README.md) · [Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Bảng F01–F05](specs/001-aip-01-gateway/feature-map.md) · [Contracts](docs/Contracts.md)
- **Stack** — Next.js/TypeScript trong `client/` (hướng dẫn riêng nạp qua `client/CLAUDE.md`), FastAPI/Pydantic trong `src/`, gọi provider qua LiteLLM, lưu trữ PostgreSQL. CI dùng Python 3.11.
- **Hai API** — Gateway OpenAI-compatible ở `/v1` (`/v1/models`, `/v1/chat/completions`, xác thực bằng Gateway key). Management API cho dashboard ở `/api/v1` (access token người dùng).
- **Lưu trữ** — `DATABASE_URL` là PostgreSQL thì backend tự chạy `migrations/*.sql` lúc khởi động. Không có PostgreSQL thì dữ liệu nằm trong bộ nhớ từ `seed_store()` và mất khi restart; production bắt buộc PostgreSQL.
- **Mock-first** — Test dùng fixture LLM ở `tests/conftest.py` và `tests/fixtures/`. Test PostgreSQL ở `tests/postgres/`, bị bỏ qua khi thiếu `P135_TEST_POSTGRES_URL`.
- **Tiếp quản eval định tuyến AIP-01** — [Hiện trạng và bằng chứng](eval/handoff/README.md) · [Prompt giao việc](eval/handoff/CLAUDE_PROMPT.md)

## Lệnh hay dùng (Windows PowerShell)

```powershell
.\.venv\Scripts\python.exe scripts/run_dev.py        # backend :8000 + dashboard :3000 (= make run)
docker compose -f infrastructure.yml up -d --wait    # PostgreSQL + Redis local (= make infra)
.\.venv\Scripts\python.exe scripts/check_local.py    # cùng bộ kiểm tra với CI (= make check-local)
.\.venv\Scripts\python.exe scripts/check_local.py --only lint,tests
.\.venv\Scripts\python.exe -m pytest tests/ -v       # = make test
.\.venv\Scripts\python.exe -m src.manage_user --help # tạo tài khoản F02 (không truyền mật khẩu qua tham số)
.\.venv\Scripts\python.exe eval/run_eval.py          # make eval gọi python3, có thể lỗi trên Windows
```

Chạy `scripts/check_local.py` trước khi push. Các bước và tùy chọn xem [CONTRIBUTING.md](CONTRIBUTING.md).

## Current Invariants (để không drift)

- **Hành vi hiện tại** — Xác minh trong code và test. Dùng spec chung và spec tính năng để xác định hành vi cần triển khai. [Spec chung](docs/team-spec.md)
- **Gateway (F01)** — Gateway và Playground dùng chung `src/services/gateway.py`. Lúc khởi động, `src/main.py` chọn `LocalDemoGateway` khi `LIVE_DEMO_ENABLED=true` (chỉ ở development), nếu không thì `ActivePolicyGateway`. Cả hai đều cần PostgreSQL; thiếu gateway thì `/v1` trả `503 NO_ROUTE`.
- **Egress và PII** — Chỉ app trong `F01_EXTERNAL_EGRESS_APP_IDS` được gửi dữ liệu ra provider ngoài. Che PII trước mọi lượt gọi provider, kể cả classifier, fallback và eval live. Key provider chỉ nằm ở server (`provider_credentials.py`), không trả về client.
- **Policy production (F03/F05)** — Kích hoạt hoặc khôi phục policy cần bằng chứng hồi quy F05 đạt, đúng snapshot ứng viên và đúng fingerprint runtime, cùng xác nhận của Admin. Fingerprint gồm cấu hình F01 từ env, prompt classifier và `SAFETY_RULES_VERSION`; đổi một trong số đó làm bằng chứng cũ hết khớp. Lệch chỉ cảnh báo trên màn Policies, không chặn traffic.
- **Fallback (F01-07)** — Chỉ thử model dự phòng với loại lỗi trong `fallback_on` của policy (mặc định cả bốn: timeout, 429, 5xx, kết nối). Eval F05 phải dùng đúng `fallback_on` của ứng viên.
- **Rate limit** — Đếm chung trong Redis khi có `REDIS_URL`, Redis lỗi thì tạm đếm trong bộ nhớ.
- **Cache phản hồi (F01/F04)** — App bật cache theo policy F03 và key gắn lần kích hoạt, fingerprint runtime và nội dung đã che PII. Cache hit có request ID mới, nguồn trace, usage rỗng và chi phí 0. Langfuse ghi root span cho hit.
- **Chi phí classifier (F04/F05)** — F01 ghi usage đã nhận vào trace kể cả khi schema sai. F04 và F05 dùng lượt phụ để tính phí classifier theo cấu hình runtime. Lượt phụ đứng ngoài chuỗi fallback. Thiếu usage thì chi phí request chưa đo.
- **Pareto (F05)** — Evaluation so sánh chi phí × p95 × quality từ báo cáo benchmark tương thích theo quyền đọc. Trace F04 chỉ có metadata, nên chưa phát lại được nội dung request.
- **Schema** — Đổi schema PostgreSQL thì thêm file migration mới trong `migrations/`, không sửa file đã có.
- **Agent graph (chat prototype)** — `src/agents/graph.py` chạy ReAct loop: guardrail → reason → act
  (HITL interrupt cho risky tools) → assess → finalize (escape hatch max-iterations). Pipeline thay thế
  safety → retrieve → synthesize → validate nằm trong `nodes/`. Đừng thêm node mà không cập nhật state schema.
- **Prompts** — Nằm ở `prompts/*.md` (file ngoài, `{{placeholder}}`), gồm cả prompt classifier. KHÔNG nhúng
  prompt dài trong Python string.
- **Safety guardrail** — DANGER_KEYWORDS ở `src/agents/nodes/safety_node.py` cho agent; phát hiện prompt injection
  của Gateway ở `src/services/prompt_safety.py`.
- **Logging hooks** — `.claude/.cursor/.codex/.gemini/.github` tự ghi prompt vào
  `.ai-log/`. KHÔNG disable, KHÔNG bypass `--no-verify`.

## Kiến trúc

```
src/
  main.py                 # ghép router, chọn store và gateway lúc khởi động
  config.py, db.py        # Settings; kết nối PostgreSQL + chạy migration
  manage_user.py, manage_demo.py, manage_regression.py   # CLI vận hành
  api/
    gateway.py            # F01: /v1/models, /v1/chat/completions
    f02_routes.py         # F02: auth, applications, keys, integration, playground
    admin_policy.py       # F03: providers, models, routing-policies, activate
    observability.py      # F04: metrics, requests (trace), alert-thresholds, alerts
    evaluations.py        # F05: datasets, runs, rubrics, criteria, reports
    routes.py             # chat prototype: /chat, /chat/resume, /status
    deps.py, errors.py    # user hiện tại, quyền theo app, error contract
  services/
    gateway.py, active_gateway.py, live_gateway.py, prompt_routing.py,
    prompt_classifier.py, prompt_safety.py, safety_rules.py, rate_limit.py,
    litellm_provider.py, response_cache.py                                         # F01
    applications.py, auth.py, playground.py                                        # F02
    catalog*.py, policy*.py, activation.py, provider_credentials.py, f03_evidence.py, runtime_drift.py  # F03
    observability*.py, langfuse_telemetry.py                                      # F04: traces, cache hit, chi phí classifier
    evaluation_*.py, live_evaluation.py                                         # F05: benchmark, gate, D08, Pareto
    postgres_*.py         # store PostgreSQL tương ứng với store in-memory
  models/                 # Pydantic theo tính năng
  agents/                 # LangGraph của chat prototype (graph, nodes, tools)
migrations/               # SQL migration đánh số, chạy theo thứ tự
  009_f01_response_cache.sql    # trạng thái và nguồn cache của trace
  010_f04_auxiliary_calls.sql   # lưu lượt phụ và chi phí classifier
client/src/
  app/(dashboard)/        # overview, requests, playground, applications, models, policies, evaluations
  lib/                    # api.ts, f02Api.ts, f03Api.ts, observability.ts, evaluations.ts
prompts/                  # system prompt, safeguards, citation rules, prompt classifier
eval/                     # runner eval, benchmark routing, handoff/ và results/
tests/                    # test_api, test_services, test_f02, test_agents, postgres/, fixtures/
```

## Quyết định kỹ thuật (ADR ngắn)

- **Mock-first LLM** — Fixture test cho phép kiểm tra graph khi chưa cấu hình provider.
- **External prompt files**: tách prompt khỏi code → mentor review được, diff rõ.
- **Defence-in-depth safety**: guardrail ở cả prompt (safeguards.md) LẪN code
  (safety_node) → chống jailbreak bỏ qua 1 lớp.
- **Retry loop trong graph**: dùng conditional edge thay vì try/except đệ quy.
