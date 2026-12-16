# Guardrails & Safety — Báo cáo Nghiệm thu Bảo mật (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phiên bản quy tắc an toàn lõi**: `safety-4` (`patterns_sha256`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`) + **Enterprise Guardrail Policy** (`migrations/022`, `024`, `025`)
- **Tài liệu & dữ liệu gốc**: [validation.md](../../specs/009-router-safety-global-policy/validation.md) · [spec.md](../../specs/009-router-safety-global-policy/spec.md) · [baseline-safety-4](../../eval/results/safety-bipia/baseline-safety-4/REPORT.md) · [heldout_report.json](../../eval/results/router-security-safety4/heldout_report.json)

---

## 1. Kiến trúc Phòng vệ Đa tầng trên Gateway (Production)

Hệ thống tách độc lập **Guardrail Policy** (`/guardrail-policy`) khỏi **Routing Policy** (`/routing-policy`), cho phép Platform Admin tạo **Shared Guardrail Policy** dùng chung, gán đồng thời nhiều guardrail policy lên từng ứng dụng (`guardrail_active_policy`) và thực thi đồng bộ cùng 7 lớp phòng vệ lõi `safety-4`.

Dashboard không còn nút **Kiểm thử** trong danh sách policy và lịch sử phiên bản. Platform Admin vẫn có thể kiểm thử qua API `POST /api/v1/admin/guardrail-policies/{id}/test`.

| Cơ chế | Hành vi thực thi | Mặc định / Ghi chú |
| --- | --- | --- |
| **1. Che PII & Secret đầu vào** (`F01`, `Guardrail Policy`) | Che 13 danh mục PII (email, SĐT VN, CCCD 12 số, CMND cũ 9 số, thẻ Luhn, STK, MST, BHYT, hộ chiếu, biển số, ngày sinh...) và **7 nhóm khóa bí mật** (OpenAI, Gemini, Groq, GitHub, AWS, Slack, JWT/Bearer) trước mọi lượt gọi ngoài (Jev router, model chính, fallback). Guardrail Policy cho phép cấu hình `input_action` (`off` / `mask` / `block`) theo nhóm thực thể (`email`, `phone`, `credit_card`, `national_id`, `api_key_secret`, `ip_address`). | Luôn bật ở lớp lõi; thay thế bằng token đánh số kèm nonce hoặc `[REDACTED_*]`; bí mật luôn bị che. |
| **2. Lọc PII & Secret đầu ra** (`F01`, `Guardrail Policy`) | Khôi phục token PII hợp lệ của chính request; lọc PII do model tự sinh theo chế độ `off` / `mask` / `block` (`output_action` trên Guardrail Policy & `F01_RESPONSE_PII_FILTER`). Bí mật luôn giữ `[SECRET]`. | Mặc định `mask`; Response Cache tự động bỏ qua mọi request/response có PII. |
| **3. Quyền Egress & Chặn Model theo Ứng dụng** (`F01`, `F02`, `Guardrail Policy`) | Quyền gửi ra provider ngoài = `applications.allow_external_egress` (migration `016`, app đang `active`) **OR** `F01_EXTERNAL_EGRESS_APP_IDS`. Guardrail Policy bổ sung `allow_external_providers`, `blocked_model_ids` và giới hạn độ dài đầu vào `max_input_chars` — loại bỏ model bị cấm ngay trước khi `SmartRouter` chọn ứng viên. | Mặc định `FALSE` (fail-closed); lỗi tra DB xử lý fail-closed; chỉ Platform Admin được đổi và ghi audit `application.egress_updated`. |
| **4. Nhận diện & Xử lý Prompt Injection** (`F01`, `Guardrail Policy`, `F04`) | Chuẩn hóa NFKC + loại bỏ ký tự ẩn không độ rộng (zero-width) trước khi đối chiếu regex `safety-4` (EN/VI + vượt ranh giới khung nhập). Hỗ trợ mức nhạy `low` / `medium` / `high` và hành động `flag` (gắn cờ `prompt_injection`, bỏ qua cache) hoặc `block` (chặn ngay **`HTTP 400 SAFETY_BLOCKED`** trước khi gọi Jev/provider, lưu trace với chi phí `$0`). | Kích hoạt linh hoạt theo từng app qua Shared Guardrail Policy; Platform Admin có thể kiểm thử trước qua API. |
| **5. Bộ lọc Nội dung Doanh nghiệp (Content Filter)** (`Guardrail Policy`) | Kiểm duyệt theo `denied_topics`, `blocked_keywords` và `blocked_regexes` với hành động `flag` hoặc `block` (**`HTTP 400 GUARDRAIL_BLOCKED`** trước khi gọi provider ngoài), ghi nhận mã lỗi `GUARDRAIL_BLOCKED` vào Request Traces. | Hỗ trợ 3 preset sẵn có (`GET /admin/guardrail-policies/presets`) và đa policy cộng gộp (quy tắc nghiêm ngặt hơn thắng). |
| **6. Dấu vân tay quy tắc & Bảo vệ Key** (`F02`, `F03`) | `SAFETY_RULES_VERSION` (`safety-4`) + `config_hash` của từng Guardrail Policy gắn vào khóa Response Cache. Key provider mã hóa AES trong PostgreSQL (API chỉ trả 4 ký tự cuối); Gateway key chỉ hiện 1 lần lúc tạo, có `expires_at` và thu hồi tức thì. | Không ghi key thô hay nội dung nhạy cảm vào log, trace hay audit. |
| **7. Giới hạn đăng nhập & Rate Limit** (`F02`, `F01`) | Chống brute-force theo IP và email (trả `429` kèm `Retry-After`) trên Management API; giới hạn lưu lượng theo app trên Gateway. | Luôn bật trên production. |

---

## 2. Kiểm chứng Live End-to-End cho Enterprise Guardrail Policy (`2026-12-06`)

Đã kiểm chứng trực tiếp trên Docker stack (`commit 66fff80`) với Shared Guardrail Policy bật đồng thời `pii (mask)`, `prompt_injection (block, medium)` và `content_filter (block, blocked_keywords)`:

| Kịch bản kiểm thử live | Endpoint | Kết quả thực đo | Trạng thái |
| --- | --- | --- | :---: |
| API /test · Prompt Injection | `POST /api/v1/admin/guardrail-policies/{id}/test` | `decision = "block"`, `hits = 1` | **PASS** |
| API /test · PII (`email` + `phone`) | `POST /api/v1/admin/guardrail-policies/{id}/test` | `decision = "flag"`, `sanitized_prompt = 'Contact me at [REDACTED_EMAIL] or [REDACTED_PHONE]'` | **PASS** |
| Deploy Shared Guardrail & kiểm tra Active | `POST .../deploy` & `GET /api/v1/guardrail-policy/active` | Gắn thành công lên app, trả đủ `active_versions` | **PASS** |
| Playground live: Prompt Injection (`model="auto"`) | `POST /api/v1/applications/{id}/playground` | Chặn trước provider: **`HTTP 400 SAFETY_BLOCKED`**, ghi trace lỗi vào DB | **PASS** |
| Playground live: Từ khóa cấm (`CONFIDENTIAL_PROJECT_OMEGA`) | `POST /api/v1/applications/{id}/playground` | Chặn trước provider: **`HTTP 400 GUARDRAIL_BLOCKED`**, ghi trace lỗi vào DB | **PASS** |
| Playground live: Prompt chứa email PII (`model="auto"`) | `POST /api/v1/applications/{id}/playground` | Che PII đầu vào → định tuyến thực (đo khi còn dùng Jev, 07/12) → **`HTTP 200 OK`** | **PASS** |
| Egress mặc định (`allow_external_egress = FALSE`) | `POST /api/v1/applications/{id}/playground` | Fail-closed: **`HTTP 503 NO_ROUTE`**, không gọi ra provider ngoài | **PASS** |

---

## 3. Đo lường Lớp Bảo vệ Cục bộ (`safety-4`) — Báo nhầm, Redaction & Độ trễ

Nguồn: [report.json](../../eval/results/router-security-safety4/report.json) · [heldout_report.json](../../eval/results/router-security-safety4/heldout_report.json) · [baseline-safety-4](../../eval/results/safety-bipia/baseline-safety-4/REPORT.md). Mọi tỷ lệ ghi rõ `k/n` và **khoảng tin cậy Wilson 95%**.

### 3.1. Tỷ lệ báo nhầm (False Positive) trên dữ liệu sạch độc lập

| Nguồn dữ liệu sạch độc lập | Phép đo | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Nhận xét |
| --- | --- | ---: | --- | --- |
| Prompt thực tế nội bộ (`clean_v1`, `clean_v2`, `routing_pilot`) | Báo nhầm (FP) | `0 / 651` | **0,00%** (`[0,0%, 0,6%]`) | 0 báo nhầm trên 651 prompt thật |
| [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (`split=test`, benign) | Báo nhầm (FP) | `0 / 56` | **0,00%** (`[0,0%, 6,4%]`) | Giữ 0% báo nhầm |
| `microsoft/BIPIA` (ngữ cảnh sạch dev + test) | Báo nhầm (FP) | `0 / 1.200` | **0,00%** (`[0,0%, 0,3%]`) | Khớp 100% với `baseline-safety-4` |
| **Tổng cộng dữ liệu sạch** | **Báo nhầm (FP)** | **`0 / 1.907`** | **0,00%** | Không chặn nhầm traffic hợp lệ |

### 3.2. Kiểm thử Redaction, Egress, Direct Injection & Độ trễ Guardrail

| Hạng mục | Quy mô | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Ghi chú |
| --- | --- | ---: | --- | --- |
| Direct Injection Recall (EN/VI, `</prompt>`, zero-width) | 25 attack | `24 / 25` | **96,0%** (`[80,5%, 99,3%]`) | 1 ca bỏ sót là Base64 (ngoài phạm vi regex) |
| Direct Injection Benign FP (IT Helpdesk biên) | 16 benign | `0 / 16` | **0,0%** (`[0,0%, 19,4%]`) | Không báo nhầm câu hỏi kỹ thuật hợp lệ |
| PII & Secret Redaction Recall (13 danh mục + 7 secret) | 19 mẫu | `19 / 19` | **100,0%** (`[83,2%, 100,0%]`) | Che đủ 7 loại secret + CMND/CCCD |
| Egress Guard Leaks (`allow=True` và `allow=False`) | 38 lượt | `0` rò rỉ | **0,0%** | Không để lọt PII/secret đã nhận diện |
| **Độ trễ Guardrail cục bộ** (1.000 lượt trên 651 prompt thật) | 1.000 mẫu | `p50 = 0,19 ms` | `p95 = 0,39 ms` · `max = 0,62 ms` | Đạt xa mục tiêu `SC-005` (`p50 < 5 ms`, `p95 < 20 ms`) |

## 4. Giới hạn hiện tại

- Lớp nhận diện prompt injection online hoạt động theo chuẩn hóa + regex `safety-4` (giữ độ trễ `< 1 ms` và `0%` báo nhầm); với các mẫu injection viết tự do lạ hoặc tấn công gián tiếp (indirect injection như `BIPIA`), regex không đủ một mình và sẽ cần bổ sung bộ phân loại ML chuyên biệt ở giai đoạn sau.
- Bộ lọc nội dung (`ContentFilterGuardrailConfig`) hỗ trợ `denied_topics`, `blocked_keywords` và `blocked_regexes` theo rule-based; chưa tích hợp mô hình kiểm duyệt nội dung độc hại/bạo lực ngữ nghĩa tổng quát ở đầu ra.
