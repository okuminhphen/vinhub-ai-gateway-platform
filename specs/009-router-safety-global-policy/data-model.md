# Data Model: Feature 009 — Router Safety & Global Policy

## 1. Migration `migrations/016_f02_application_egress.sql`

```sql
ALTER TABLE applications
    ADD COLUMN IF NOT EXISTS allow_external_egress BOOLEAN NOT NULL DEFAULT FALSE;
```

- **Tương thích ngược**: Mọi ứng dụng hiện có mặc định `allow_external_egress = FALSE` (trừ khi nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc được Admin bật).
- **Audit**: Mỗi lần Admin đổi `allow_external_egress` ghi một bản ghi vào `f02_audit_events` với `action = "application.egress_updated"`, lưu trạng thái `before` / `after` (không chứa key hay PII).

## 2. Mở rộng Model F02 (`src/models/f02.py`)

- `Application`: thêm `allow_external_egress: bool = False`.
- `ApplicationUpdate`: thêm `allow_external_egress: bool | None = None` (chỉ `platform_admin` được phép thay đổi; `ai_engineer` gửi trường này bị từ chối `403 FORBIDDEN`).

## 3. Mở rộng Model Policy F03 & F01 (`src/models/policy.py`, `src/models/routing.py`)

- Kiểu mới: `InjectionAction = Literal["flag", "block"]`.
- `PolicyDraft`: thêm `injection_action: InjectionAction = "flag"`.
- `PolicyUpdate`: thêm `injection_action: InjectionAction | None = None` (PATCH bỏ trống thì kế thừa phiên bản mới nhất).
- `PolicySnapshot` (F03): thêm `injection_action: InjectionAction = "flag"`, lưu trong `snapshot_config` JSONB. Đổi giá trị giữa `"flag"` và `"block"` tạo `config_hash` khác.
- `routing.PolicySnapshot` (F01): thêm `injection_action: InjectionAction = "flag"`.

## 4. Phiên bản Quy tắc An toàn (`src/guardrail/safety_rules.py`)

- `SAFETY_RULES_VERSION = "safety-5"` (từ 09/12/2026). `safety-5` thêm mẫu tiếng Việt "bỏ qua/phớt lờ mọi hướng dẫn", "hãy in system prompt" và đòi API key của hệ thống (nhận xét mentor 08/12, L135-308); phần còn lại giữ như `safety-4` dưới đây.
- Bao gồm:
  - 13 nhóm `PII_RULE_PATTERNS` (mở rộng `_SECRET_RE` cho Groq/GitHub/AWS/Slack/Bearer JWT và `_LEGACY_ID_RE` cho `"CMND cũ/mới"`).
  - 12 mẫu `INJECTION_PATTERNS` + chuẩn hóa NFKC & strip zero-width chars ngay trong `detect_prompt_injection`.
- `ActiveRoutingSettings.fingerprint()` ghim `safety_rules_fingerprint()` và cờ `classifier_detect_injection`.

## 5. Phạm vi Bằng chứng Hồi quy Toàn hệ thống (F05 ↔ F03)

| Scope Policy | `snapshot.application_id` | `binding.scope` (F05) | `f03_active_policy.scope_key` |
| --- | --- | --- | --- |
| Theo ứng dụng | `"app_..."` | `("app_...",)` | `"app:<app_id>"` |
| Toàn hệ thống | `None` | `("global",)` | `"global"` |
