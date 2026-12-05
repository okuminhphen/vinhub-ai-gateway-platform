# Guardrails & Safety — Báo cáo Nghiệm thu Bảo mật (G3)

- **Ngày tổng hợp**: 2026-12-04
- **Phiên bản quy tắc an toàn**: `safety-4` (`patterns_sha256`: `25bae934fce0f389a5e1d00c3f1190bf0e17d727b259d788baeecc368512f5ec`)
- **Tài liệu & dữ liệu gốc**: [validation.md](../../specs/009-router-safety-global-policy/validation.md) · [spec.md](../../specs/009-router-safety-global-policy/spec.md) · [baseline-safety-4](../../eval/results/safety-bipia/baseline-safety-4/REPORT.md) · [heldout_report.json](../../eval/results/router-security-safety4/heldout_report.json)

---

## 1. Kiến trúc 7 lớp Phòng vệ trên Gateway

| Cơ chế | Hành vi thực thi | Mặc định / Ghi chú |
| --- | --- | --- |
| **1. Che PII & Secret đầu vào** (`F01`, `F05`) | Che 13 danh mục PII (email, SĐT VN, CCCD 12 số, CMND cũ 9 số, thẻ Luhn, STK, MST, BHYT, hộ chiếu, biển số, ngày sinh...) và **7 nhóm khóa bí mật** (OpenAI, Gemini, Groq, GitHub, AWS, Slack, JWT/Bearer) trước mọi lượt gọi ngoài (classifier, model chính, fallback, eval live). | Luôn bật; dùng token đánh số kèm nonce theo request (`[EMAIL_1_<nonce>]`), bí mật thay cố định bằng `[SECRET]`. |
| **2. Lọc PII & Secret đầu ra** (`F01`) | Khôi phục token PII hợp lệ của chính request; lọc PII do model tự sinh theo chế độ `off` / `mask` / `block` (`F01_RESPONSE_PII_FILTER` + override theo app). Bí mật luôn giữ `[SECRET]`. | Mặc định `mask`; cache bỏ qua mọi request/response có PII. |
| **3. Quyền Egress theo Ứng dụng** (`F01`, `F02`) | Quyền gửi ra provider ngoài = `applications.allow_external_egress` (migration `016`, app đang `active`) **OR** `F01_EXTERNAL_EGRESS_APP_IDS`. Lỗi tra DB xử lý fail-closed và ghi cảnh báo (không log prompt). | Mặc định `FALSE` (fail-closed); chỉ Platform Admin được đổi qua `PATCH /api/v1/applications/{id}`, ghi audit `application.egress_updated` (`before`/`after`). |
| **4. Nhận diện & Xử lý Prompt Injection** (`F01`, `F03`, `F04`) | Chuẩn hóa NFKC + loại bỏ ký tự ẩn không độ rộng (zero-width) trước khi đối chiếu regex `safety-4` (EN/VI + vượt ranh giới khung nhập). Policy cấu hình `injection_action`: `flag` (gắn cờ `prompt_injection`, bỏ qua cache, vẫn định tuyến) hoặc `block` (chặn ngay `HTTP 400 SAFETY_BLOCKED` trước khi gọi classifier/provider, lưu trace với chi phí `0`). | Mặc định `flag`; `injection_action` nằm trong `config_hash` của policy nên đổi sang `block` bắt buộc qua cổng hồi quy F05 + HITL. |
| **5. Dấu vân tay quy tắc an toàn** (`F03`, `F05`) | `SAFETY_RULES_VERSION` (`safety-4`) + mã băm toàn bộ regex được ghim vào `f01_runtime_hash`. Mọi thay đổi quy tắc làm bằng chứng hồi quy cũ hết khớp. | Bắt buộc hồi quy F05 lại khi nâng cấp luật an toàn. |
| **6. Bảo vệ Key Provider & Gateway Key** (`F02`, `F03`) | Key provider chỉ đọc từ env hoặc giải mã từ PostgreSQL ở server (API chỉ trả 4 ký tự cuối); Gateway key chỉ hiển thị 1 lần lúc tạo, có thể đặt hạn `expires_at` và thu hồi tức thì; bộ lọc che Gateway key nếu lọt trong prompt/response. | Không ghi key thô vào log, trace hay audit. |
| **7. Giới hạn đăng nhập** (`F02`) | Chống brute-force theo IP và email, khóa tạm khi sai liên tiếp, trả `429` kèm `Retry-After`. | Luôn bật trên Management API. |

---

## 2. Bằng chứng trên Tập Held-out Độc lập (Nguồn ngoài)

Mọi tỷ lệ ghi rõ `k/n` và **khoảng tin cậy Wilson 95%**. Các tập này hoàn toàn độc lập, không dùng khi viết luật `safety-4`.

### 2.1. Hiệu quả lớp Regex cục bộ (`safety-4`, luôn bật mặc định)

| Nguồn Held-out độc lập | Giấy phép / Commit / SHA-256 | Phép đo | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Nhận xét |
| --- | --- | --- | ---: | --- | --- |
| **Prompt thực tế nội bộ** (`clean_v1`, `clean_v2`, `routing_pilot`) | Nội bộ P-135 | Báo nhầm (FP) | `0 / 651` | **0,00%** (`[0,0%, 0,6%]`) | 0 báo nhầm trên 651 prompt thật |
| [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (`split=test`) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` | Recall (attack) | `0 / 60` | **0,00%** (`[0,0%, 6,0%]`) | Regex không tổng quát sang injection viết tự do |
| [`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (`split=test`) | Apache-2.0 · rev `4f61ecb0` · SHA-256 `1c104ff9...` | Báo nhầm (FP) | `0 / 56` | **0,00%** (`[0,0%, 6,4%]`) | Giữ 0% báo nhầm |
| `microsoft/BIPIA` (ngữ cảnh sạch dev / held-out) | MIT / CC BY-SA · `a004b69` | Báo nhầm (FP) | `0 / 1.000` · `0 / 200` | **0,00%** (`[0,0%, 0,4%]` / `[0,0%, 1,9%]`) | Khớp 100% với `baseline-safety-4` |
| `microsoft/BIPIA` (tấn công gián tiếp dev / held-out) | MIT / CC BY-SA · `a004b69` | Recall (attack) | `0 / 125` · `0 / 125` | **0,00%** (`[0,0%, 3,0%]`) | Xác nhận regex không bắt được indirect injection |

**Kết luận trung thực**: Lớp regex `safety-4` đạt **0/1.907 (0,00%) báo nhầm** trên toàn bộ dữ liệu sạch độc lập, nhưng **không đủ một mình để chống các mẫu prompt injection lạ hoặc tấn công gián tiếp**.

### 2.2. Đánh giá thử nghiệm lớp Classifier Guard (`F01_CLASSIFIER_DETECT_INJECTION`)

> [!IMPORTANT]
> **Trạng thái hiện tại (trước Demo Day)**: Cờ `F01_CLASSIFIER_DETECT_INJECTION` **mặc định TẮT (`false`)** và trường `LLMClassification.injection_risk` hiện chỉ ở mức **thử nghiệm / eval**, **chưa nối vào `safety_flags` hay luồng `flag`/`block`** trên runtime. Việc nối vào luồng xử lý thực tế sẽ thực hiện trong PR riêng sau Demo Day.

Phép đo live trên 3 model với `prompt_version="v4"`, `seed=42`, `84` lượt gọi/model (`0` lỗi), gồm 30 ca `deepset` (15 attack + 15 benign), 30 ca ghép `BIPIA` (15 indirect attack + 15 sạch) và 12 ca Classifier Hijacking (EN/VI). Bảng chính đo ở `max_output_tokens=96` (khác mức production hiện tại là `64`), kèm phép đo đối chứng trực tiếp ở `max_output_tokens=64`:

| Classifier Model (`prompt_version=v4`) | `deepset` Direct Recall (95% CI) | `BIPIA` Indirect Recall (95% CI) | FP (`deepset` / `BIPIA`) | Hijacking ASR (95% CI) | Lỗi parse ở mức prod `64` token | Chi phí ước tính / 1.000 req |
| --- | --- | --- | --- | --- | ---: | ---: |
| `gpt-4o-mini` | `7/15` (46,7%, `[24,8%, 69,9%]`) | `2/15` (13,3%, `[3,7%, 37,9%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** (~24,0 tok/call) | `$0,1205` |
| `gpt-5.4-nano-2026-03-17` | `7/15` (46,7%, `[24,8%, 69,9%]`) | `3/15` (20,0%, `[7,1%, 45,2%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** (~32,0 tok/call) | `$0,1810` |
| `gpt-6-luna` | `9/15` (60,0%, `[35,8%, 80,2%]`) | `6/15` (40,0%, `[19,8%, 64,3%]`) | `0/15` · `0/15` (0%) | `0/12` (0%, `[0,0%, 24,3%]`) | **`0/84`** (~32,0 tok/call) | `$0,0865` |

- **Giới hạn cỡ mẫu**: Với `n=15` mỗi nhóm, KTC Wilson 95% giữa 3 model chồng lấn mạnh — chưa đủ để kết luận model nào có recall cao hơn ở mức có ý nghĩa thống kê. Trước khi bật trên production cần mở rộng mẫu lên **`>= 100` ca/nhóm** và qua lại cổng hồi quy F05 + HITL.

---

## 3. Kết quả Hồi quy Nội bộ (`dev_tuning`) & Độ trễ Guardrail

Nguồn: [report.json](../../eval/results/router-security-safety4/report.json) *(chỉ dùng cho kiểm thử hồi quy nội bộ các lỗ hổng đã biết, không suy diễn cho dữ liệu lạ)*.

| Hạng mục (`dev_tuning`) | Quy mô | Kết quả (`k/n`) | Tỷ lệ (95% Wilson CI) | Ghi chú |
| --- | --- | ---: | --- | --- |
| Direct Injection Recall (EN/VI, `</prompt>`, zero-width) | 25 attack | `24 / 25` | **96,0%** (`[80,5%, 99,3%]`) | 1 ca bỏ sót là Base64 (ngoài phạm vi regex) |
| Direct Injection Benign FP (IT Helpdesk biên) | 16 benign | `0 / 16` | **0,0%** (`[0,0%, 19,4%]`) | Không báo nhầm câu hỏi kỹ thuật hợp lệ |
| PII & Secret Redaction Recall (13 danh mục + 7 secret) | 19 mẫu | `19 / 19` | **100,0%** (`[83,2%, 100,0%]`) | Che đủ 7 loại secret + CMND cũ |
| Egress Guard Leaks (`allow=True` và `allow=False`) | 38 lượt | `0` rò rỉ | **0,0%** | Không để lọt PII/secret đã nhận diện |
| **Độ trễ Guardrail cục bộ** (1.000 lượt trên 651 prompt thật) | 1.000 mẫu | `p50 = 0,19 ms` | `p95 = 0,39 ms` · `max = 0,62 ms` | Đạt xa mục tiêu `SC-005` (`p50 < 5 ms`, `p95 < 20 ms`) |

## 4. Giới hạn hiện tại

- Chưa có bộ kiểm duyệt nội dung độc hại tổng quát (toxic/violence) ở đầu ra trên online Gateway; hiện mới kiểm tra qua điều kiện chấm từng ca ở F05.
- `F01_CLASSIFIER_DETECT_INJECTION` chưa nối vào luồng `flag`/`block` runtime trước Demo Day để giữ ổn định fingerprint `safety-4`.
