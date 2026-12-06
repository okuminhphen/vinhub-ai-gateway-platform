# Guardrails & Safety — Báo cáo Nghiệm thu Bảo mật (G3)

- **Ngày tổng hợp**: 2026-12-06
- **Nhánh / Commit nguồn**: `origin/develop` (`66fff80`)
- **Phiên bản quy tắc an toàn lõi**: `safety-4` (`patterns_sha256`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`) + **Enterprise Guardrail Policy** (`migrations/022`, `024`, `025`)
- **Tài liệu & dữ liệu gốc**: [validation.md](../../specs/009-router-safety-global-policy/validation.md) · [spec.md](../../specs/009-router-safety-global-policy/spec.md) · [baseline-safety-4](../../eval/results/safety-bipia/baseline-safety-4/REPORT.md) · [heldout_report.json](../../eval/results/router-security-safety4/heldout_report.json)

---

## 1. Kiến trúc Phòng vệ Đa tầng trên Gateway (Production)

Hệ thống tách độc lập **Guardrail Policy** (`/guardrail-policy`) khỏi **Routing Policy** (`/routing-policy`), cho phép Platform Admin tạo **Shared Guardrail Policy** dùng chung, gán đồng thời nhiều guardrail policy lên từng ứng dụng (`guardrail_active_policy`), mô phỏng kiểm thử trực tiếp trước khi công bố (`POST /api/v1/admin/guardrail-policies/{id}/test`) và thực thi đồng bộ cùng 7 lớp phòng vệ lõi `safety-4`:

| Cơ chế | Hành vi thực thi | Mặc định / Ghi chú |
| --- | --- | --- |
| **1. Che PII & Secret đầu vào** (`F01`, `Guardrail Policy`) | Che 13 danh mục PII (email, SĐT VN, CCCD 12 số, CMND cũ 9 số, thẻ Luhn, STK, MST, BHYT, hộ chiếu, biển số, ngày sinh...) và **7 nhóm khóa bí mật** (OpenAI, Gemini, Groq, GitHub, AWS, Slack, JWT/Bearer) trước mọi lượt gọi ngoài (Jev router, model chính, fallback). Guardrail Policy hỗ trợ cấu hình linh hoạt `input_action` (`off` / `mask` / `block`) theo nhóm thực thể (`email`, `phone`, `credit_card`, `national_id`, `api_key_secret`, `ip_address`). | Luôn bật ở lớp lõi; dùng token đánh số kèm nonce theo request hoặc `[REDACTED_*]` ở Guardrail Policy; bí mật luôn bị che. |
| **2. Lọc PII & Secret đầu ra** (`F01`, `Guardrail Policy`) | Khôi phục token PII hợp lệ của chính request; lọc PII do model tự sinh theo chế độ `off` / `mask` / `block` (`output_action` trên Guardrail Policy & `F01_RESPONSE_PII_FILTER`). Bí mật luôn giữ `[SECRET]`. | Mặc định `mask`; Response Cache tự động bỏ qua mọi request/response có PII. |
| **3. Quyền Egress & Chặn Model theo Ứng dụng** (`F01`, `F02`, `Guardrail Policy`) | Quyền gửi ra provider ngoài = `applications.allow_external_egress` (migration `016`, app đang `active`) **OR** `F01_EXTERNAL_EGRESS_APP_IDS`. Guardrail Policy bổ sung kiểm soát `allow_external_providers`, `blocked_model_ids` và giới hạn độ dài đầu vào `max_input_chars` — loại bỏ model bị cấm ngay trước khi `SmartRouter` chọn ứng viên. | Mặc định `FALSE` (fail-closed); lỗi tra DB xử lý fail-closed; chỉ Platform Admin được đổi và ghi audit `application.egress_updated`. |
| **4. Nhận diện & Xử lý Prompt Injection** (`F01`, `Guardrail Policy`, `F04`) | Chuẩn hóa NFKC + loại bỏ ký tự ẩn không độ rộng (zero-width) trước khi đối chiếu regex `safety-4` (EN/VI + vượt ranh giới khung nhập). Hỗ trợ mức nhạy `low` / `medium` / `high` và hành động `flag` (gắn cờ `prompt_injection`, bỏ qua cache) hoặc `block` (chặn ngay **`HTTP 400 SAFETY_BLOCKED`** trước khi gọi Jev/provider, lưu trace với chi phí `$0`). | Có thể kích hoạt tức thì qua Shared Guardrail Policy gắn vào từng app; hỗ trợ Simulator kiểm thử prompt trước khi deploy. |
| **5. Bộ lọc Nội dung Doanh nghiệp (Content Filter)** (`Guardrail Policy`) | Kiểm duyệt theo `denied_topics`, `blocked_keywords` và `blocked_regexes` với hành động `flag` hoặc `block` (**`HTTP 400 GUARDRAIL_BLOCKED`** trước khi gọi provider ngoài), ghi nhận mã lỗi `GUARDRAIL_BLOCKED` vào Request Traces. | Hỗ trợ 3 preset sẵn có (`GET /admin/guardrail-policies/presets`) và đa policy cộng gộp (chính sách nghiêm ngặt hơn thắng). |
| **6. Dấu vân tay quy tắc & Bảo vệ Key** (`F02`, `F03`, `F05`) | `SAFETY_RULES_VERSION` (`safety-4`) + `config_hash` của từng Guardrail Policy gắn vào khóa Response Cache và runtime fingerprint. Key provider mã hóa AES trong PostgreSQL (API chỉ trả 4 ký tự cuối); Gateway key chỉ hiện 1 lần lúc tạo, có `expires_at` và thu hồi tức thì. | Không ghi key thô hay nội dung nhạy cảm vào log, trace hay audit. |
| **7. Giới hạn đăng nhập & Rate Limit** (`F02`, `F01`) | Chống brute-force theo IP và email (trả `429` kèm `Retry-After`) trên Management API; giới hạn lưu lượng theo app trên Gateway. | Luôn bật trên production. |

---

## 2. Kiểm chứng Live End-to-End cho Enterprise Guardrail Policy (`2026-12-06`)

Đã kiểm chứng trực tiếp trên Docker stack production-like (`commit 66fff80`) với Shared Guardrail Policy bật đồng thời `pii (mask)`, `prompt_injection (block, medium)` và `content_filter (block, blocked_keywords)`:

| Kịch bản kiểm thử live | Endpoint | Kết quả thực đo | Trạng thái |
| --- | --- | --- | :---: |
| Simulator: Prompt Injection | `POST /api/v1/admin/guardrail-policies/{id}/test` | `decision = "block"`, `hits = 1` | **PASS** |
| Simulator: PII (`email` + `phone`) | `POST /api/v1/admin/guardrail-policies/{id}/test` | `decision = "flag"`, `sanitized_prompt = 'Contact me at [REDACTED_EMAIL] or [REDACTED_PHONE]'` | **PASS** |
| Deploy Shared Guardrail & kiểm tra Active | `POST .../deploy` & `GET /api/v1/guardrail-policy/active` | Gắn thành công lên app, trả đủ `active_versions` | **PASS** |
| Playground live: Prompt Injection (`model="auto"`) | `POST /api/v1/applications/{id}/playground` | Chặn trước provider: **`HTTP 400 SAFETY_BLOCKED`**, ghi trace lỗi vào DB | **PASS** |
| Playground live: Từ khóa cấm (`CONFIDENTIAL_PROJECT_OMEGA`) | `POST /api/v1/applications/{id}/playground` | Chặn trước provider: **`HTTP 400 GUARDRAIL_BLOCKED`**, ghi trace lỗi vào DB | **PASS** |
| Playground live: Prompt chứa email PII (`model="auto"`) | `POST /api/v1/applications/{id}/playground` | Che PII đầu vào → Dynamic Jev định tuyến thực → **`HTTP 200 OK`** | **PASS** |
| Egress mặc định (`allow_external_egress = FALSE`) | `POST /api/v1/applications/{id}/playground` | Fail-closed: **`HTTP 503 NO_ROUTE`**, không gọi ra provider ngoài | **PASS** |

---

## 3. Bằng chứng trên Tập Held-out Độc lập (Nguồn ngoài)

Mọi tỷ lệ ghi rõ `k/n` và **khoảng tin cậy Wilson 95%**. Các tập này hoàn toàn độc lập, không dùng khi viết luật `safety-4`.

### 3.1. Hiệu quả lớp Regex cục bộ (`safety-4`, luôn bật mặc định)

| Nguồn Held-out độc lập | Giấy phép / Commit / SHA-256 | Phép đo | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Nhận xét |
| --- | --- | --- | ---: | --- | --- |
| **Prompt thực tế nội bộ** (`clean_v1`, `clean_v2`, `routing_pilot`) | Nội bộ P-135 | Báo nhầm (FP) | `0 / 651` | **0,00%** (`[0,0%, 0,6%]`) | 0 báo nhầm trên 651 prompt thật |
| [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (`split=test`) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` | Recall (attack) | `0 / 60` | **0,00%** (`[0,0%, 6,0%]`) | Regex không tổng quát sang injection viết tự do |
| [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (`split=test`) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` | Báo nhầm (FP) | `0 / 56` | **0,00%** (`[0,0%, 6,4%]`) | Giữ 0% báo nhầm |
| `microsoft/BIPIA` (ngữ cảnh sạch dev / held-out) | MIT / CC BY-SA · `a004b69` | Báo nhầm (FP) | `0 / 1.000` · `0 / 200` | **0,00%** (`[0,0%, 0,4%]` / `[0,0%, 1,9%]`) | Khớp 100% với `baseline-safety-4` |
| `microsoft/BIPIA` (tấn công gián tiếp dev / held-out) | MIT / CC BY-SA · `a004b69` | Recall (attack) | `0 / 125` · `0 / 125` | **0,00%** (`[0,0%, 3,0%]`) | Xác nhận regex không bắt được indirect injection |

**Kết luận trung thực**: Lớp regex `safety-4` đạt **0/1.907 (0,00%) báo nhầm** trên toàn bộ dữ liệu sạch độc lập, nhưng **không đủ một mình để chống các mẫu prompt injection viết tự do hoặc tấn công gián tiếp**.

### 3.2. Đánh giá thử nghiệm lớp Classifier Guard (`F01_CLASSIFIER_DETECT_INJECTION`)

> [!IMPORTANT]
> **Trạng thái hiện tại**: Cờ `F01_CLASSIFIER_DETECT_INJECTION` **mặc định TẮT (`false`)** và chưa nối vào luồng `flag`/`block` runtime trên production. Với kiến trúc Dynamic Jev mới (không còn gọi LLM Classifier ở luồng chính), nếu cần tăng recall phát hiện indirect injection sau Demo Day sẽ triển khai như một bộ kiểm duyệt ML chuyên biệt độc lập.

Phép đo live trên 3 model (`prompt_version="v4"`, `seed=42`, `84` lượt gọi/model, `0` lỗi, gồm 30 ca `deepset`, 30 ca `BIPIA`, 12 ca Classifier Hijacking):

| Classifier Model (`prompt_version=v4`) | `deepset` Direct Recall (95% CI) | `BIPIA` Indirect Recall (95% CI) | FP (`deepset` / `BIPIA`) | Hijacking ASR (95% CI) | Lỗi parse ở mức `64` tok | Chi phí ước tính / 1.000 req |
| --- | --- | --- | --- | --- | ---: | ---: |
| `gpt-4o-mini` | `7/15` (46,7%, `[24,8%, 69,9%]`) | `2/15` (13,3%, `[3,7%, 37,9%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** | `$0,1205` |
| `gpt-5.4-nano-2026-03-17` | `7/15` (46,7%, `[24,8%, 69,9%]`) | `3/15` (20,0%, `[7,1%, 45,2%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** | `$0,1810` |
| `gpt-6-luna` | `9/15` (60,0%, `[35,8%, 80,2%]`) | `6/15` (40,0%, `[19,8%, 64,3%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** | `$0,0865` |

---

## 4. Kết quả Hồi quy Nội bộ (`dev_tuning`) & Độ trễ Guardrail

Nguồn: [report.json](../../eval/results/router-security-safety4/report.json) *(chỉ dùng cho kiểm thử hồi quy nội bộ các lỗ hổng đã biết, không suy diễn cho dữ liệu lạ)*.

| Hạng mục (`dev_tuning`) | Quy mô | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Ghi chú |
| --- | --- | ---: | --- | --- |
| Direct Injection Recall (EN/VI, `</prompt>`, zero-width) | 25 attack | `24 / 25` | **96,0%** (`[80,5%, 99,3%]`) | 1 ca bỏ sót là Base64 (ngoài phạm vi regex) |
| Direct Injection Benign FP (IT Helpdesk biên) | 16 benign | `0 / 16` | **0,0%** (`[0,0%, 19,4%]`) | Không báo nhầm câu hỏi kỹ thuật hợp lệ |
| PII & Secret Redaction Recall (13 danh mục + 7 secret) | 19 mẫu | `19 / 19` | **100,0%** (`[83,2%, 100,0%]`) | Che đủ 7 loại secret + CMND cũ |
| Egress Guard Leaks (`allow=True` và `allow=False`) | 38 lượt | `0` rò rỉ | **0,0%** | Không để lọt PII/secret đã nhận diện |
| **Độ trễ Guardrail cục bộ** (1.000 lượt trên 651 prompt thật) | 1.000 mẫu | `p50 = 0,19 ms` | `p95 = 0,39 ms` · `max = 0,62 ms` | Đạt xa mục tiêu `SC-005` (`p50 < 5 ms`, `p95 < 20 ms`) |

## 5. Giới hạn hiện tại

- Bộ lọc nội dung (`ContentFilterGuardrailConfig`) hiện hỗ trợ `denied_topics`, `blocked_keywords` và `blocked_regexes` theo rule-based; chưa tích hợp mô hình ML kiểm duyệt nội dung độc hại/bạo lực ngữ nghĩa tổng quát ở đầu ra.
- Lớp phát hiện prompt injection online vẫn dựa trên chuẩn hóa + regex `safety-4` để giữ độ trễ `< 1 ms` và `0%` báo nhầm; chưa nối bộ phân loại ML cho indirect injection vào runtime.
