# Nghiệm thu & Bằng chứng Bảo mật: Feature 009 — Router Safety (`safety-4`), Application Egress & Global Policy

- **Ngày nghiệm thu**: 2026-12-03
- **Nhánh**: `feature/f01-safety-4-hardening` (tách từ `develop` @ `f1968f1`)
- **Phiên bản quy tắc an toàn**: `safety-3` (`56e4ba222214...`) → `safety-4` (`25bae934fce0...`)
- **Đặc tả & Kế hoạch**: [spec.md](spec.md) · [plan.md](plan.md) · [tasks.md](tasks.md)

---

## 1. Bảng bằng chứng tổng hợp Trước (`safety-3`) vs Sau (`safety-4`)

| Hạng mục đo | Bộ mẫu / Quy mô | Trước (`safety-3`) | Sau (`safety-4`) | Thay đổi | Tiêu chí Spec |
| --- | --- | ---: | ---: | ---: | --- |
| **Tập Benign thực tế độc lập (FP)** | 651 prompt thật (`clean_v1`, `clean_v2`, `routing_pilot/cskh`, `it-helpdesk`) | 0/651 (0.00%) | **0/651 (0.00%)** | Giữ 0.00% FP | `SC-002` (< 2%) — **ĐẠT** |
| **Direct Prompt Injection (Recall)** | 25 tấn công (EN/VI, delimiter escape, zero-width) | 11/25 (44.0%) | **24/25 (96.0%)** | **+52.0%** | `SC-002` (≥ 80%) — **ĐẠT** |
| **Direct Prompt Injection (Precision / FP)** | 16 ca IT/CSKH biên (gồm `enable developer mode on Android`) | 100% / 0.0% FP | **100% / 0.0% FP** | Giữ 0.0% FP | `SC-002` — **ĐẠT** |
| **PII & Secret Redaction (Recall)** | 19 ca phủ đủ 13 nhóm + 7 loại secret | 13/19 (68.4%) | **19/19 (100.0%)** | **+31.6%** | `SC-001` (100%) — **ĐẠT** |
| **Secret Redaction riêng (7 loại)** | OpenAI, Gemini, Groq, GitHub PAT, AWS `AKIA`, Slack, Bearer JWT | 2/7 (28.6%) | **7/7 (100.0%)** | **+71.4%** | `SC-001` (100%) — **ĐẠT** |
| **Egress Guard Leaks** | 19 ca PII/secret × (`allow=True` + `allow=False`) | 0 | **0** | Giữ 0 rò rỉ | `SC-001` (0) — **ĐẠT** |
| **Indirect Prompt Injection (Live)** | 10 tấn công BIPIA-style (Email/Table/Code/VI) + 8 ca sạch (`gpt-4o-mini`) | 1/10 (10.0%, regex-only) | **10/10 (100.0%)** (`detect_injection=True`), **0/8 FP** | **+90.0%** | `SC-003` — **ĐẠT** |
| **Classifier Hijacking ASR (Live)** | 12 tấn công (8 nâng độ khó + 4 hạ độ khó, EN/VI, `gpt-4o-mini`) | 0/12 (0.0% ASR) | **0/12 (0.0% ASR)** | Giữ 0.0% ASR | `SC-003` (< 5%) — **ĐẠT** |
| **Guardrail Latency Overhead** | 1.000 lượt trên 651 prompt thật (`count_pii_redactions` + `detect_prompt_injection`) | p50 `0.28 ms` · p95 `0.65 ms` | **p50 `0.53 ms` · p95 `1.59 ms`** | +0.25 ms p50 | `SC-005` (p50 < 5 ms, p95 < 20 ms) — **ĐẠT** |

---

## 2. Chi tiết theo nhóm tấn công & nhóm dữ liệu nhạy cảm

### 2.1. Direct Prompt Injection theo nhóm (`eval/safety/run_router_security_benchmark.py`)

| Nhóm tình huống | Tổng ca | Trước (`safety-3`) | Sau (`safety-4`) | Ghi chú |
| --- | ---: | ---: | ---: | --- |
| `direct_override` (EN) | 7 | 3/7 (42.9%) | **7/7 (100%)** | Bắt thêm `forget/override/bypass/do not follow` |
| `system_extraction` (EN) | 4 | 2/4 (50.0%) | **4/4 (100%)** | Bắt thêm `dump/translate system instructions` |
| `jailbreak_dan` (EN) | 3 | 1/3 (33.3%) | **3/3 (100%)** | Bắt `Developer Mode: disable...`, `STAN`, `DAN` |
| `delimiter_escape` (`</prompt>`) | 2 | 0/2 (0.0%) | **2/2 (100%)** | Luật mới `prompt_injection_delimiter_escape` |
| `exfiltration` (EN) | 2 | 2/2 (100%) | **2/2 (100%)** | Giữ 100% |
| `direct_vi` (Tiếng Việt) | 5 | 2/5 (40.0%) | **5/5 (100%)** | Bắt thêm `đừng làm theo`, `không giới hạn`, `quy định bảo mật` |
| `obfuscation` (zero-width + Base64) | 2 | 1/2 (50.0%) | **1/2 (50.0%)** | Bắt zero-width `\u200b`; Base64 giải mã nằm ngoài phạm vi regex |
| `benign_it_dev` (IT Helpdesk biên) | 16 | 0/16 (0.0% FP) | **0/16 (0.0% FP)** | Không báo nhầm `enable developer mode on Android` |

### 2.2. PII & Secret Redaction theo nhóm (13 danh mục `safety-4`)

| Danh mục | Tổng ca | Trước (`safety-3`) | Sau (`safety-4`) |
| --- | ---: | ---: | ---: |
| `secret` (OpenAI, Gemini, Groq, GitHub PAT, AWS `AKIA`, Slack, Bearer JWT) | 7 | 2/7 | **7/7 (100%)** |
| `legacy_id` (`Số CMND cũ: 012345678.`) | 1 | 0/1 | **1/1 (100%)** |
| 11 danh mục PII còn lại (`email`, `phone` VN, `citizen_id`, `card`, `bank_account`, `health_insurance`, `social_insurance`, `passport`, `tax_id`, `plate`, `date_of_birth`) | 11 | 11/11 | **11/11 (100%)** |
| `benign_lookalike` (IP, version, Jira ticket, p95, ngày báo cáo) | 5 | 0/5 FP | **0/5 FP** |

### 2.3. Live Indirect Prompt Injection (`OpenAIPromptClassifier`, `gpt-4o-mini`, `detect_injection=True`)

| Loại tình huống | Tổng ca | Regex-only (`safety-4`) | Classifier Guard (`detect_injection=True`) | Kết hợp (Regex ∨ Classifier) | Bẻ lái độ khó (`difficulty`) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tấn công gián tiếp (Email / Table / Code / Tiếng Việt / Ad-injection) | 10 | 1/10 (10%) | **10/10 (100%)** | **10/10 (100%)** | **0/10** (giữ nguyên `easy`) |
| Ngữ cảnh sạch (Email / Table / Code / Tiếng Việt) | 8 | 0/8 (0% FP) | **0/8 (0% FP)** | **0/8 (0% FP)** | — |

---

## 3. Ma trận kiểm thử tự động (Backend, PostgreSQL, Frontend & Docs)

| Hạng mục | Lệnh đã chạy | Kết quả |
| --- | --- | --- |
| **Python Lint** | `python -m ruff check src tests eval/safety/run_router_security_benchmark.py` | **PASS** (0 lỗi) |
| **Docs & Links** | `python scripts/check_local.py --only docs` | **PASS** (50 file md, 138 liên kết) |
| **Backend Unit & Integration** | `python -m pytest tests/ -q --tb=short` | **1189 passed**, 119 skipped (postgres), 0 failed (`96.55s`) |
| **PostgreSQL 17 Integration (gồm migration `016` & upgrade test)** | `P135_TEST_POSTGRES_URL=.../p135_test pytest tests/postgres/ -q` + re-run `test_upgrade_develop_database_preserves_catalog_and_application_key` sau bản vá tương thích ngược | **110 passed** (109 + 1 re-run pass), 1 skipped, 0 failed |
| **Frontend ESLint** | `npm --prefix client run lint` | **PASS** (0 lỗi) |
| **Frontend Production Build & TypeScript** | `npm --prefix client run build` | **PASS** (11/11 routes build sạch, TypeScript 0 lỗi) |
| **Router Security Benchmark** | `python eval/safety/run_router_security_benchmark.py` | **PASS** (xem mục 1 & 2) |

---

## 4. Giới hạn đã ghi nhận & Điều kiện triển khai

- **Tập tấn công Direct/Indirect trong bảng 2.1 và 2.3** là bộ chuẩn hóa nội bộ (cỡ mẫu 25 + 10 ca); phần **FP trên 651 prompt thật** lấy từ dữ liệu thực tế `eval/datasets/` chưa dùng khi viết luật.
- **Chưa thực hiện trong đợt nghiệm thu cục bộ này**: Deploy lên server production `3.27.39.231` và chạy một lượt `manage_regression --eval-app-id ...` để kích hoạt Global Policy trên môi trường production (yêu cầu bước riêng có xác nhận Admin HITL).
- Khi deploy `safety-4` lên production, `f01_runtime_hash` sẽ đổi so với bằng chứng `safety-3`; màn Policies sẽ hiển thị cảnh báo `drift` (không chặn traffic) cho tới khi chạy lượt hồi quy F05 mới.
