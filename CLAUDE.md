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
- [Hiện trạng eval định tuyến](eval/handoff/README.md#hiện-trạng-04122026)

## Lệnh hay dùng (Windows PowerShell)

```powershell
.\.venv\Scripts\python.exe scripts/run_dev.py        # backend :8000 + dashboard :3000 (= make run)
docker compose -f infrastructure.yml up -d --wait    # PostgreSQL + Redis + router IRT local (= make infra)
.\.venv\Scripts\python.exe scripts/check_local.py    # cùng bộ kiểm tra với CI (= make check-local)
.\.venv\Scripts\python.exe scripts/check_local.py --only lint,tests
.\.venv\Scripts\python.exe -m pytest tests/ -v       # = make test
.\.venv\Scripts\python.exe -m src.manage_user --help # tạo tài khoản F02 (không truyền mật khẩu qua tham số)
make eval-strict                                   # hồi quy F05 offline bằng fixture
```

Chạy `scripts/check_local.py` trước khi push: GitHub Actions hiện không chạy nên đây là cổng kiểm trước khi merge. Bước `tests` chạy `tests/` cùng `eval/test_jev_public_benchmark.py` và in coverage của `src/` (báo cáo ở `coverage.xml`). Các bước và tùy chọn xem [CONTRIBUTING.md](CONTRIBUTING.md).

## Current Invariants (để không drift)

- **Hành vi hiện tại** — Xác minh trong code và test. Dùng spec chung và spec tính năng để xác định hành vi cần triển khai. [Spec chung](docs/team-spec.md)
- **Gateway (F01)** — Gateway và Playground dùng chung `src/services/gateway.py`. Lúc khởi động, `src/main.py` chọn `LocalDemoGateway` khi `LIVE_DEMO_ENABLED=true` (chỉ ở development), nếu không thì `ActivePolicyGateway`. Cả hai đều cần PostgreSQL; thiếu gateway thì `/v1` trả `503 NO_ROUTE`.
- **Trần input (F01/F03)** — Active Policy Gateway và Playground lấy mức nhỏ hơn giữa trần server và trần routing policy theo app. Dùng ước lượng byte UTF-8 gồm phần đóng gói và mức tăng do che PII. Vượt trần trả `400 INPUT_TOO_LARGE`.
- **Egress và PII** — App có quyền gửi ra provider ngoài nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`. Platform Admin bật hoặc tắt cờ trên Applications, có audit. Che PII trước mọi lượt gọi provider và router IRT, kể cả classifier, fallback và eval live. Key provider chỉ nằm ở server (`provider_credentials.py`), không trả về client.
- **Policy production (F03/F05)** — Platform Admin kích hoạt hoặc khôi phục trực tiếp với phiên bản hợp lệ, xác nhận và lý do audit. Policy dùng chung có thể công bố riêng hoặc áp dụng cho các app được chọn. Bằng chứng F05 được kiểm tra khi yêu cầu cung cấp `evaluation_run_id`. Fingerprint gồm cấu hình F01, prompt classifier khi có classifier và dấu vân tay luật an toàn. Lệch bằng chứng chỉ hiện cảnh báo khi bật kiểm tra runtime drift. [Spec 011](specs/011-split-routing-guardrail-policies/spec.md)
- **Global Policy (F03/F05)** — App chưa có policy riêng đang active dùng Global Policy. Hồi quy global cần `--eval-app-id` trỏ tới một app active có quyền egress.
- **Fallback (F01-07)** — Chỉ thử model dự phòng với loại lỗi trong `fallback_on` của policy (mặc định bật cả năm loại lỗi gồm timeout, 429, 5xx, lỗi kết nối và lỗi xác thực provider). Phản hồi rỗng (`OUTPUT_TOKEN_LIMIT`, `EMPTY_COMPLETION`) luôn thử model tiếp theo, không phụ thuộc `fallback_on`. Eval F05 phải dùng đúng `fallback_on` của ứng viên. Claude gọi qua endpoint tương thích OpenAI của Anthropic với `thinking: disabled` (suy nghĩ ẩn làm câu trả lời rỗng).
- **Router IRT (F01, bộ đoán v3 từ 2026-12-10)** — Request `model="auto"` do `IrtRouter` (`src/services/smart_routing/irt_router.py`) chọn qua dịch vụ router trong thư mục `router/` (`ROUTER_URL`, service `router` trong `infrastructure.yml` và `deploy/ec2/compose.yml`). Client đọc `GET /health` + `GET /models`, gửi hội thoại đã che PII tới `POST /route`. Chọn theo quy tắc P − λ×giá của router; chế độ lấy từ `ROUTER_MODE` hoặc chiến lược policy (cost_optimized → tiet_kiem, quality_optimized → dam_bao, còn lại can_bang). Chỉ chọn model của 5 provider `irt_*` (migration 027, gọi thẳng API từng hãng bằng key riêng) cùng tên API với sổ của router; catalog cũ bị xóa ở migration 028. Trang Models gắn nhãn model router chọn được qua `GET /api/v1/admin/router/models`; model Admin thêm mà router chưa đo năng lực (`router/docs/them_model_moi.md`) thì router không chọn. Router lỗi thì dùng `ROUTER_DEFAULT_MODEL`. Module Jev còn trong code nhưng không được nối vào Gateway; dashboard giữ nhãn Jev cho trace cũ (`isIrtDecision` trong `client/src/lib/routingReason.ts`). Thời gian chờ mặc định 25 s mỗi lượt, 60 s mỗi request vì model suy luận chậm; đã gọi model mà model còn lại bị bỏ vì hết giờ thì trả `504 GATEWAY_TIMEOUT`, không phải `NO_ROUTE`.
- **Rate limit** — Đếm chung trong Redis khi có `REDIS_URL`, Redis lỗi thì tạm đếm trong bộ nhớ.
- **Cache phản hồi (F01/F04)** — App bật cache theo policy F03 và key gắn lần kích hoạt, fingerprint runtime, hash của các Guardrail Policy đã áp dụng và nội dung sau xử lý guardrail. Cache hit có request ID mới, nguồn trace, usage rỗng và chi phí 0. Langfuse ghi root span cho hit.
- **Chi phí classifier (F04/F05)** — F01 ghi usage đã nhận vào trace kể cả khi schema sai. F04 và F05 dùng lượt phụ để tính phí classifier theo cấu hình runtime. Lượt phụ đứng ngoài chuỗi fallback. Thiếu usage thì chi phí request chưa đo.
- **Pareto (F05)** — Evaluation so sánh chi phí × p95 × quality từ báo cáo benchmark tương thích theo quyền đọc. Trace F04 chỉ có metadata, nên chưa phát lại được nội dung request.
- **Policy Advisor (F05)** — Advisor chỉ đề xuất. Platform Admin duyệt để tạo draft, rồi xác nhận riêng khi muốn kích hoạt qua F03. Worker dùng bản metrics theo app và không gọi LLM.
- **Chat Advisor** — Chat gửi câu hỏi ra model khi app có quyền egress và sau khi qua `redact_pii`. Tool chỉ trả metadata theo quyền app.
- **A/B routing (F01/F05)** — Live chỉ chạy cho app trong `F05_ROUTING_EXPERIMENT_LIVE_APPS` với xác nhận của Admin và ứng viên hợp lệ. Khi có `held_out_run_id`, hệ thống kiểm tra bằng chứng đã ghim. Request A/B bỏ qua cache. Đối soát chi phí bắt đầu sau khi trace F04 đã commit.
- **Cảnh báo ngoài (F04)** — Outbox chỉ giữ và gửi metadata cảnh báo chi phí qua các kênh đã được Admin bật theo app.
- **Schema** — Đổi schema PostgreSQL thì thêm file migration mới trong `migrations/`, không sửa file đã có.
- **Prompts** — Nằm ở `prompts/*.md` (file ngoài, `{{placeholder}}`), gồm cả prompt classifier. KHÔNG nhúng
  prompt dài trong Python string.
- **Guardrail Policy (F01/F03)** — Mỗi app có thể gắn nhiều Guardrail Policy. Gateway ghim các phiên bản đang áp dụng và dùng `guardrail_engine.py` để kiểm tra đầu vào, lọc egress/model và kiểm tra đầu ra. Một guardrail chặn thì yêu cầu bị chặn ở bước đó. Các quy tắc che PII được gộp. Khi app chưa gắn guardrail, luồng mặc định vẫn nhận diện prompt injection và che PII trước khi gọi provider.
- **Logging hooks** — `.claude/.cursor/.codex/.gemini/.github` tự ghi prompt vào `.ai-log/` trên máy. Không gửi log đi nữa (chủ repo quyết 24/12/2026): KHÔNG chạy `scripts/setup_hooks.*`.

## Kiến trúc

```
src/
  main.py                 # ghép router, chọn store và gateway lúc khởi động
  config.py, db.py        # Settings; kết nối PostgreSQL + chạy migration
  manage_user.py, manage_demo.py, manage_regression.py   # CLI vận hành
  manage_policy_optimization.py   # Phân tích Advisor theo kỳ UTC
  api/
    gateway.py            # F01: /v1/models, /v1/chat/completions
    f02_routes.py         # F02: auth, applications, keys, integration, playground
    admin_policy.py, admin_guardrail.py   # F03: catalog, routing và guardrail policy
    observability.py      # F04: metrics, requests (trace), alert-thresholds, alerts
    evaluations.py        # F05: datasets, runs, rubrics, criteria, reports
    policy_optimization.py, routing_experiments.py               # F05: Advisor và A/B
    trace_simulation.py   # mô phỏng request từ metadata trace
    deps.py, errors.py    # user hiện tại, quyền theo app, error contract
  services/
    gateway.py, active_gateway.py, live_gateway.py, prompt_routing.py,
    prompt_classifier.py, prompt_safety.py, safety_rules.py, rate_limit.py,
    litellm_provider.py, response_cache.py, smart_routing/                         # F01
    guardrail.py, guardrail_engine.py                                              # F01/F03
    applications.py, auth.py, playground.py                                        # F02
    catalog*.py, policy*.py, activation.py, provider_credentials.py, f03_evidence.py, runtime_drift.py  # F03
    observability*.py, langfuse_telemetry.py                                      # F04: traces, cache hit, chi phí classifier
    evaluation_*.py, live_evaluation.py                                         # F05: benchmark, gate, D08, Pareto
    policy_optimization.py, policy_chat.py                       # F05: tính và giải thích đề xuất
    routing_experiments.py, postgres_routing_experiments.py      # F05: phân nhánh và sổ dự trù
    alert_delivery.py                                           # F04: gửi qua outbox
    postgres_*.py         # store PostgreSQL tương ứng với store in-memory
  models/                 # Pydantic theo tính năng
migrations/               # SQL migration đánh số, chạy theo thứ tự
  009_f01_response_cache.sql    # trạng thái và nguồn cache của trace
  010_f04_auxiliary_calls.sql   # lưu lượt phụ và chi phí classifier
  025_guardrail_policy_assignments.sql   # nhiều guardrail policy trên mỗi app
client/src/
  app/(dashboard)/        # overview, requests, playground, applications, models, routing-policy, guardrail-policy, trace-simulation
  app/evaluations/        # component báo cáo F05 dùng tại đường dẫn báo cáo theo app
  lib/                    # api.ts, f02Api.ts, f03Api.ts, guardrailApi.ts, observability.ts, evaluations.ts
prompts/                  # prompt classifier và policy_advisor.md
eval/                     # runner eval, benchmark routing, handoff/ và results/
tests/                    # test_api, test_services, test_f02, postgres/, fixtures/
```

## Quyết định kỹ thuật (ADR ngắn)

- **Mock-first LLM** — Provider giả lập cho phép kiểm tra Gateway và F05 khi chạy offline.
- **External prompt files**: tách prompt khỏi code → mentor review được, diff rõ.
