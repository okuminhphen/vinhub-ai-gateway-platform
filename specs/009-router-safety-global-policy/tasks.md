# Tasks: Feature 009 — Router Safety, Application Egress & Global Policy

**Feature Directory**: `specs/009-router-safety-global-policy`  
**Branch**: `feature/f01-safety-4-hardening`

## Phase 1: Guardrail & Safety Hardening (Chặng 1)

- [x] T001 Mở rộng `_SECRET_RE` (Groq, GitHub PAT, AWS `AKIA`, Slack `xox*`, Bearer JWT) và `_LEGACY_ID_RE` (`CMND cũ/mới`) trong `src/services/prompt_routing.py`
- [x] T002 Thêm chuẩn hóa NFKC + strip zero-width chars và 5 mẫu injection độ chính xác cao trong `src/services/prompt_safety.py`
- [x] T003 Tăng `SAFETY_RULES_VERSION = "safety-4"` trong `src/services/safety_rules.py` và cập nhật `PINNED_RULES` + unit test trong `tests/test_services/test_safety_rules.py` và `tests/test_services/test_prompt_safety.py`
- [x] T004 Thêm `injection_action: Literal["flag", "block"] = "flag"` vào `src/models/policy.py`, `src/models/routing.py`, `src/services/policy.py`, `src/api/admin_policy.py` và `src/services/active_gateway.py`
- [x] T005 Thực thi hành động `block` (trả lỗi `400 SAFETY_BLOCKED`, không gọi provider ngoài, ghi trace an toàn) trong `src/services/gateway.py`
- [x] T006 Thêm tùy chọn `F01_CLASSIFIER_DETECT_INJECTION` và trường `injection_risk` trong `src/services/prompt_classifier.py` và `src/services/active_gateway.py` (ghim vào `fingerprint()` khi bật)
- [x] T007 Viết unit/integration test cho `injection_action="block"`, `config_hash` policy, và `classifier_detect_injection`

## Phase 2: Application Egress & Global Policy Gate (Chặng 2)

- [x] T008 Tạo migration `migrations/016_f02_application_egress.sql` thêm cột `allow_external_egress BOOLEAN NOT NULL DEFAULT FALSE` vào `applications`
- [x] T009 Cập nhật `src/models/f02.py`, `src/services/applications.py`, `src/services/postgres_applications.py`, `src/api/f02_routes.py` hỗ trợ `allow_external_egress` (Admin-only, `F02_DEFAULT_EXTERNAL_EGRESS`, audit event)
- [x] T010 Cập nhật `src/services/active_gateway.py` đọc `allow_external_egress` từ DB (hợp nhất với `F01_EXTERNAL_EGRESS_APP_IDS`)
- [x] T011 Mở hỗ trợ Global Policy (`application_id=None`, `scope=("global",)`) trong `src/manage_regression.py` (`--eval-app-id`) và `src/services/f03_evidence.py`
- [x] T012 Cập nhật Frontend (`client/src/lib/f02Api.ts`, `f03Api.ts`, `applications/page.tsx`, `policies/policy-editor.tsx`) cho `allow_external_egress` và `injection_action`
- [x] T013 Viết unit/integration test cho Application Egress (phân quyền Admin/Engineer, runtime gateway) và Global Policy F05 gate

## Phase 3: Independent Security Benchmark & Verification (Chặng 3)

- [x] T014 Xây dựng `eval/safety/run_router_security_benchmark.py` đo Direct Injection, PII/Secret Redaction, Egress Guard và Guardrail Latency Overhead (`p50`/`p95 ms`)
- [x] T015 Chạy kiểm thử toàn bộ (`ruff check`, `python -m pytest tests/`, `scripts/check_local.py --only docs`) và xuất kết quả benchmark

## Sau Demo Day

- [ ] T016 Nối `LLMClassification.injection_risk` vào `safety_flags` và hành động `flag`/`block` trong một PR riêng. Kiểm thử với provider giả lập và giữ cờ `F01_CLASSIFIER_DETECT_INJECTION` mặc định tắt. Trước khi bật, đánh giá theo hồ sơ nghiệm thu 009, chạy hồi quy F05 cho fingerprint mới và lấy xác nhận của Admin. [Validation 009](validation.md)
