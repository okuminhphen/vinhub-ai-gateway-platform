# Implementation Plan: Nâng cấp Guardrail Định tuyến, Quyền Egress theo Ứng dụng & Chính sách Toàn hệ thống

**Branch**: `feature/f01-safety-4-hardening` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/009-router-safety-global-policy/spec.md`

## Summary

Triển khai theo 3 chặng độc lập, kiểm chứng được từng phần nhằm:
1. **Chặng 1 (Safety & Guardrail — `safety-4`)**: Mở rộng che bí mật (`_SECRET_RE`) & giấy tờ cũ (`_LEGACY_ID_RE`), chuẩn hóa NFKC/zero-width và bổ sung mẫu prompt injection trong `prompt_safety.py`, thêm thuộc tính `injection_action: "flag" | "block"` vào Policy snapshot & Gateway, và hỗ trợ tín hiệu phát hiện indirect prompt injection ngay trong `OpenAIPromptClassifier` (tắt mặc định để tương thích ngược, bật qua cấu hình).
2. **Chặng 2 (Application Egress + Global Policy Gate)**: Thêm migration `016_f02_application_egress.sql` lưu `allow_external_egress` trên `applications`, cập nhật `ActivePolicyGateway` đọc quyền egress từ DB (hợp nhất với `F01_EXTERNAL_EGRESS_APP_IDS` để tương thích ngược), và mở hỗ trợ `application_id=None` (scope `global`) trong `manage_regression.py` & `F05GateProvider`.
3. **Chặng 3 (Security Benchmark chuẩn Held-out độc lập)**: Xây dựng bộ benchmark bảo mật độc lập (Garak/Direct Injection + BIPIA + ≥500 mẫu benign + Classifier Hijacking + đo độ trễ p50/p95 của lớp guardrail) chạy được offline/live và xuất báo cáo sạch không lộ dữ liệu nhạy cảm.

## Technical Context

**Language/Version**: Python 3.12 (Backend & Eval), TypeScript / Next.js 16 (Frontend `client/`)

**Primary Dependencies**: FastAPI, Pydantic v2, `pydantic-settings`, `psycopg` (PostgreSQL 17), Redis, LiteLLM, OpenAI Python SDK, `pytest`, `ruff`, ESLint

**Storage**: PostgreSQL 17 (migration mới `migrations/016_f02_application_egress.sql`; `injection_action` lưu trong `snapshot_config` JSONB của `routing_policy_versions` nên không cần migration riêng cho policy)

**Testing**: `python -m pytest tests/ -v`, `ruff check src tests`, `npm --prefix client run lint && npm --prefix client run build`, `tests/postgres/` khi có `P135_TEST_POSTGRES_URL`

**Target Platform**: Linux Docker (production server `smartroute`) và Windows/Linux (dev local)

**Project Type**: Web service (FastAPI backend + Next.js dashboard + CLI vận hành/eval)

**Performance Goals**: Lớp guardrail cục bộ (che PII/bí mật + chuẩn hóa + phát hiện injection) đạt p50 < 5 ms, p95 < 20 ms; tín hiệu indirect injection gộp trong classifier không tăng thêm vòng gọi mạng

**Constraints**: Tuân thủ tuyệt đối `AIP-01 FR-005`, `FR-006`, `FR-009` — mọi thay đổi quy tắc an toàn, cấu hình classifier hoặc `injection_action` phải phản ánh vào `config_hash` / `f01_runtime_hash`, không bypass cổng hồi quy F05 + HITL

**Scale/Scope**: Toàn bộ ứng dụng nội bộ trên AIP-01 Gateway (scope `application` và `global`), 2 vai trò `ai_engineer` và `platform_admin`

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I. Spec dẫn dắt thay đổi**: Đạt — đã có [spec.md](spec.md) với kịch bản kiểm thử và tiêu chí đo lường rõ ràng; các quyết định mặc định ghi rõ ở `Assumptions` và `research.md`.
- **II. Trách nhiệm rõ giữa FE, BE và AI**: Đạt — Backend sở hữu validation, DB migration, guardrail, egress và cổng hồi quy; Frontend (`client/`) chỉ hiển thị và gọi API `Applications` / `Policies`; contract giữa các tầng được chốt trong [contracts/api-and-cli.md](contracts/api-and-cli.md).
- **III. Người dùng duyệt hành động rủi ro (HITL & F05 Gate)**: Đạt — kích hoạt/khôi phục Global Policy và đổi `injection_action` đều đi qua bằng chứng hồi quy F05 `PASS` trên tập held-out + xác nhận Admin (`confirm=true`); đổi quy tắc an toàn tăng `SAFETY_RULES_VERSION` lên `safety-4` và đổi `f01_runtime_hash`.
- **IV. Kiểm tra được bằng dữ liệu thử**: Đạt — mọi logic mới có unit test + integration test với LLM giả lập và test PostgreSQL cho migration `016`.
- **V. Cấu hình và dữ liệu vận hành**: Đạt — không lưu secret hay PII thô trong log, trace hay báo cáo benchmark; che PII trước mọi lượt gọi nhà cung cấp ngoài.

*Post-Phase 1 re-check*: Không có vi phạm nguyên tắc nào; không cần ngoại lệ ở `Complexity Tracking`.

## Project Structure

### Documentation (this feature)

```text
specs/009-router-safety-global-policy/
├── spec.md                    # Đặc tả tính năng
├── plan.md                    # Kế hoạch triển khai (file này)
├── research.md                # Quyết định kỹ thuật & phân tích phương án
├── data-model.md              # Schema DB, migration 016 và model snapshot
├── quickstart.md              # Kịch bản kiểm chứng end-to-end
├── contracts/
│   └── api-and-cli.md         # Hợp đồng REST API, Policy schema & CLI hồi quy
└── checklists/
    └── requirements.md        # Checklist chất lượng spec
```

### Source Code (repository root)

```text
migrations/
└── 016_f02_application_egress.sql      # Cột allow_external_egress trên applications

src/
├── models/
│   ├── f02.py                          # Thêm allow_external_egress vào Application / Update
│   ├── policy.py                       # Thêm injection_action vào PolicyDraft / PolicyUpdate / PolicySnapshot
│   └── routing.py                      # Thêm injection_action vào routing.PolicySnapshot
├── services/
│   ├── prompt_routing.py               # _SECRET_RE, _LEGACY_ID_RE, xử lý block khi injection_action="block"
│   ├── prompt_safety.py                # Chuẩn hóa NFKC/zero-width + 5 mẫu injection mới
│   ├── safety_rules.py                 # SAFETY_RULES_VERSION = "safety-4"
│   ├── prompt_classifier.py            # Tùy chọn tín hiệu indirect injection trong classifier
│   ├── active_gateway.py               # Đọc allow_external_egress từ DB + env fallback, truyền injection_action
│   ├── applications.py                 # Quản lý allow_external_egress + audit log
│   ├── postgres_applications.py        # Đọc/ghi allow_external_egress trong PostgreSQL
│   ├── f03_evidence.py                 # Hỗ trợ xác thực bằng chứng F05 cho scope="global"
│   └── evaluation_gate.py              # Khớp binding scope=("global",) cho global policy
├── api/
│   ├── f02_routes.py                   # Cho Admin cập nhật allow_external_egress trên /applications/{id}
│   └── admin_policy.py                 # Trả injection_action trong response policy
└── manage_regression.py                # Hỗ trợ --eval-app-id khi chạy hồi quy cho Global Policy

client/src/
├── lib/
│   ├── f02Api.ts                       # Kiểu allow_external_egress
│   └── f03Api.ts                       # Kiểu injection_action
└── app/(dashboard)/
    ├── applications/page.tsx           # Nút bật/tắt egress cho Admin
    └── policies/
        ├── policy-editor.tsx           # Chọn injection_action (flag / block)
        └── policies-panel.tsx          # Hiển thị injection_action & nhãn Khôi phục cho bản cũ

eval/safety/
└── run_router_security_benchmark.py    # Benchmark held-out độc lập + đo latency overhead

tests/
├── test_services/
│   ├── test_safety_rules.py
│   ├── test_prompt_safety.py
│   ├── test_prompt_routing.py
│   └── test_policy_f03.py
├── test_f02/
│   └── test_applications_egress.py
└── postgres/
    └── test_global_policy_regression.py
```

**Structure Decision**: Bám sát cấu trúc monorepo hiện tại (`src/`, `migrations/`, `client/src/`, `eval/`, `tests/`) để không phát sinh tầng mới và giữ nguyên chuỗi kiểm thử `scripts/check_local.py`.

## Complexity Tracking

Không có vi phạm Constitution cần biện minh.
