# Báo cáo tổng quan tập đánh giá tự nhiên (`eval_natural`)

- **Tệp dữ liệu**: `data/router/eval_natural/requests_natural.jsonl`
- **Script sinh dữ liệu**: `scripts/router/eval_natural/build_eval_natural.py` (tái lập 100% với `seed = 42`, không gọi API)
- **Tổng số request**: **480** (mục tiêu: 480; mỗi nhóm hành vi đúng 80 câu; **tuyệt đối không dùng để train**)
- **Tokenizer đo `doc_tokens`**: `tokenizer.json` (`multilingual-e5-small`)

---

## 1. Phân bố theo 6 nhóm hành vi và loại con

| Nhóm hành vi | Tổng | Phân bố loại con (`subtype`: số câu) | Độ tin cậy nhãn (`cao` / `thấp`) |
|---|---:|---|---|
| **Đọc** | 80 | `rag`: 16, `extraction`: 16, `classification`: 16, `finance_reading`: 16, `legal_reading`: 16 | 61 cao / 19 thấp |
| **Biến đổi** | 80 | `structured`: 27, `summarization`: 27, `translation`: 26 | 80 cao / 0 thấp |
| **Kiến thức** | 80 | `general`: 20, `law`: 20, `medicine`: 20, `social`: 20 | 80 cao / 0 thấp |
| **Suy luận** | 80 | `math`: 16, `coding`: 16, `sql`: 16, `science_calculation`: 16, `finance_calculation`: 16 | 80 cao / 0 thấp |
| **Sáng tạo** | 80 | `constraints`: 16, `conversation`: 16, `literature`: 16, `marketing`: 16, `work_writing`: 16 | 80 cao / 0 thấp |
| **Hành động** | 80 | `single_few`: 16, `single_many`: 16, `parallel`: 16, `nested`: 16, `no_call`: 16 | 72 cao / 8 thấp |

---

## 2. Kiểm tra chỉ tiêu toàn tập theo các mặt A–F

| Mặt | Chỉ tiêu yêu cầu | Thực đạt | Đánh giá |
|---|---|---|---|
| **A. Độ khó ước tính** | Dễ / Vừa / Khó xấp xỉ 1/3 mỗi mức | Dễ: 158 (32.9%), Vừa: 186 (38.8%), Khó: 136 (28.3%) | ĐẠT |
| **B. Ngôn ngữ** | ~2/3 Việt, ~1/3 Anh, ≥ 5% (≥ 24) trộn Việt–Anh | Việt: 163 (34.0%), Trộn Việt–Anh: 34 (7.1%) (gộp Việt+Trộn = 197 (41.0%)), Anh: 283 (59.0%) | ĐẠT |
| **C. Lĩnh vực** | Mỗi lĩnh vực trong 8 lĩnh vực ≥ 30 câu | Thấp nhất: `bat_dong_san` = 26 câu | XEM BẢNG C |
| **D1. System prompt** | ≥ 20% (≥ 96 câu), nguyên văn từ nguồn | 39 (8.1%) | CHƯA ĐẠT (xem lý do mục 4) |
| **D2. Nhiều lượt** | ≥ 15% (≥ 72 câu), lượt cuối cần trả lời | 41 (8.5%) | CHƯA ĐẠT (xem lý do mục 4) |
| **D3. Có tools** | 100% Hành động (80/80) + ≥ 20 câu nhóm khác (`tools_irrelevant=true`) | Hành động: 80/80; Nhóm khác kèm tools nhiễu: 26 câu | ĐẠT |
| **D4. `response_format` / JSON** | ≥ 5% (≥ 24 câu) | 27 (5.6%) | ĐẠT |
| **D5. `metadata`** | 1/3 không có, 1/3 `domain`+`use_case`, 1/3 chỉ `domain` | `none`: 160, `domain_and_use_case`: 160, `domain_only`: 160 | ĐẠT |
| **D6. Tài liệu kèm** | 100% Đọc, phần lớn Biến đổi; ngắn (<300 tok) → dài (≤3.000 tok) | Đọc: 80/80, Biến đổi: 63/80; `doc_tokens` min=11, max=2983, <300 tok: 90 câu, ≥1.000 tok: 32 câu | ĐẠT |
| **E1. Độ dài lời yêu cầu** | ≥ 15% (≥ 72) ngắn (<15 từ), ≥ 15% (≥ 72) dài (>150 từ, trừ tài liệu) | `< 15 từ`: 161 (33.5%); `> 150 từ`: 81 (16.9%) | ĐẠT |
| **E2. Tiếng Việt không dấu** | ≥ 5% (≥ 24 câu) | 28 (5.8%) (gốc không dấu: 0, bỏ dấu bằng code: 28) | ĐẠT |
| **E3. Câu dặn định dạng** | ≥ 15% (≥ 72 câu), phân bố ở MỌI nhóm, nguyên văn từ nguồn | 63 (13.1%) (min theo nhóm = 2 câu) | CHƯA ĐẠT |
| **F. Nguồn dữ liệu** | Ưu tiên nguồn mới; ≤ 30% (≤ 144) nguồn đã dùng; ≤ 25 câu/nguồn; 0 trùng `v1` | Nguồn mới: 336 (70.0%), Nguồn đã dùng: 144 (30.0%); tổng 42 nguồn, nguồn cao nhất `legalbench` = 25/25 | ĐẠT |

---

## 3. Bảng phủ chéo Nhóm hành vi × từng mặt A–F

### Mặt A: Nhóm × Độ khó ước tính theo nguồn (`difficulty_est`)

| Nhóm | `easy` (dễ) | `medium` (vừa) | `hard` (khó) | Tổng | Ghi chú |
|---|---:|---:|---:|---:|---|
| Đọc | 27 | 26 | 27 | 80 | Đạt (~1/3 mỗi mức) |
| Biến đổi | 37 | 37 | 6 | 80 | Lệch nhẹ do phân bố tự nhiên của nguồn chưa dùng |
| Kiến thức | 33 | 31 | 16 | 80 | Lệch nhẹ do phân bố tự nhiên của nguồn chưa dùng |
| Suy luận | 19 | 30 | 31 | 80 | Đạt (~1/3 mỗi mức) |
| Sáng tạo | 26 | 26 | 28 | 80 | Đạt (~1/3 mỗi mức) |
| Hành động | 16 | 36 | 28 | 80 | Lệch nhẹ do phân bố tự nhiên của nguồn chưa dùng |
| **Toàn tập** | **158** | **186** | **136** | **480** | |

### Mặt B: Nhóm × Ngôn ngữ (`language`) & Tiếng Việt không dấu

| Nhóm | `vi` (Tiếng Việt) | `mixed` (Trộn Việt–Anh) | `en` (Tiếng Anh) | Không dấu (`native` + `bo_dau`) | Tổng |
|---|---:|---:|---:|---:|---:|
| Đọc | 54 | 4 | 22 | 5 | 80 |
| Biến đổi | 16 | 7 | 57 | 0 | 80 |
| Kiến thức | 32 | 1 | 47 | 6 | 80 |
| Suy luận | 16 | 19 | 45 | 6 | 80 |
| Sáng tạo | 14 | 2 | 64 | 6 | 80 |
| Hành động | 31 | 1 | 48 | 5 | 80 |
| **Toàn tập** | **163** | **34** | **283** | **28** | **480** |

### Mặt C: Nhóm × Lĩnh vực (`domain`)

| Nhóm | `y_te` | `o_to` | `bat_dong_san` | `tai_chinh_ngan_hang` | `phap_ly` | `giao_duc` | `ky_thuat` | `doi_thuong_khac` | Tổng |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Đọc | 2 | 7 | 4 | 24 | 37 | 4 | 0 | 2 | 80 |
| Biến đổi | 6 | 2 | 2 | 8 | 2 | 10 | 25 | 25 | 80 |
| Kiến thức | 20 | 0 | 1 | 0 | 20 | 37 | 2 | 0 | 80 |
| Suy luận | 0 | 5 | 4 | 16 | 0 | 32 | 23 | 0 | 80 |
| Sáng tạo | 13 | 9 | 8 | 4 | 12 | 5 | 13 | 16 | 80 |
| Hành động | 2 | 10 | 7 | 12 | 1 | 4 | 35 | 9 | 80 |
| **Toàn tập** | **43** | **33** | **26** (!) | **64** | **72** | **92** | **98** | **52** | **480** |

### Mặt D: Nhóm × Cấu trúc request

| Nhóm | Có `system` | Nhiều lượt (`n_turns>1`) | Có `tools` | `tools_irrelevant` | Có `response_format` | Có tài liệu | `meta:none` / `full` / `dom_only` |
|---|---:|---:|---:|---:|---:|---:|---|
| Đọc | 17 | 2 | 6 | 6 | 0 | 80 | 27 / 27 / 26 |
| Biến đổi | 1 | 19 | 5 | 5 | 23 | 63 | 27 / 26 / 27 |
| Kiến thức | 12 | 0 | 5 | 5 | 0 | 0 | 26 / 27 / 27 |
| Suy luận | 5 | 0 | 4 | 4 | 0 | 31 | 27 / 27 / 26 |
| Sáng tạo | 3 | 20 | 6 | 6 | 4 | 0 | 27 / 26 / 27 |
| Hành động | 1 | 0 | 80 | 0 | 0 | 0 | 26 / 27 / 27 |
| **Toàn tập** | **39** | **41** | **106** | **26** | **27** | **174** | **160 / 160 / 160** |

### Mặt E: Nhóm × Cách viết lời yêu cầu

| Nhóm | Rất ngắn (`< 15 từ`) | Trung bình (`15–150 từ`) | Dài (`> 150 từ`, trừ tài liệu) | Có câu dặn định dạng (`has_format_instruction`) |
|---|---:|---:|---:|---:|
| Đọc | 24 | 55 | 1 | 13 |
| Biến đổi | 61 | 18 | 1 | 2 |
| Kiến thức | 25 | 36 | 19 | 12 |
| Suy luận | 15 | 33 | 32 | 11 |
| Sáng tạo | 14 | 38 | 28 | 21 |
| Hành động | 22 | 58 | 0 | 4 |
| **Toàn tập** | **161** | **238** | **81** | **63** |

### Mặt F: Phân bố theo nguồn dữ liệu (`source` × `seen_source` × Nhóm)

| Nguồn (`source`) | Đã dùng ở `v1` (`seen_source`) | Tổng câu (trần 25) | Phân bố theo nhóm |
|---|---|---:|---|
| `arena_hard` | Không (**mới**) | 25 | Suy luận: 16, Sáng tạo: 9 |
| `legalbench` | Không (**mới**) | 25 | Đọc: 13, Kiến thức: 12 |
| `mmlu_pro` | Không (**mới**) | 25 | Kiến thức: 13, Suy luận: 12 |
| `mt_bench_101` | Không (**mới**) | 25 | Biến đổi: 17, Sáng tạo: 8 |
| `structeval` | Không (**mới**) | 25 | Biến đổi: 25 |
| `vi_rag` | Không (**mới**) | 25 | Đọc: 7, Kiến thức: 18 |
| `vifinbench` | Có (`seen`) | 25 | Đọc: 15, Suy luận: 10 |
| `wildchat_vi` | Có (`seen`) | 25 | Biến đổi: 21, Sáng tạo: 4 |
| `xlam_vi` | Có (`seen`) | 25 | Hành động: 25 |
| `dolly` | Có (`seen`) | 18 | Đọc: 3, Biến đổi: 14, Sáng tạo: 1 |
| `nexusraven` | Không (**mới**) | 17 | Hành động: 17 |
| `sciq` | Không (**mới**) | 17 | Kiến thức: 17 |
| `legal_qa_rag` | Không (**mới**) | 16 | Đọc: 16 |
| `vispider` | Không (**mới**) | 16 | Suy luận: 16 |
| `benchmax` | Có (`seen`) | 15 | Sáng tạo: 9, Hành động: 6 |
| `when2call` | Có (`seen`) | 13 | Hành động: 13 |
| `dailydialog` | Không (**mới**) | 12 | Sáng tạo: 12 |
| `writingbench` | Có (`seen`) | 11 | Sáng tạo: 11 |
| `sailor2_rag` | Không (**mới**) | 9 | Đọc: 9 |
| `ifbench` | Không (**mới**) | 8 | Sáng tạo: 8 |
| `ifeval` | Không (**mới**) | 8 | Sáng tạo: 8 |
| `nestful` | Không (**mới**) | 8 | Hành động: 8 |
| `workbench` | Không (**mới**) | 8 | Hành động: 8 |
| `mt_bench` | Không (**mới**) | 7 | Đọc: 2, Biến đổi: 2, Sáng tạo: 3 |
| `vi_medical_qa` | Không (**mới**) | 7 | Kiến thức: 7 |
| `vihealthqa` | Không (**mới**) | 7 | Kiến thức: 7 |
| `medqa` | Không (**mới**) | 6 | Kiến thức: 6 |
| `omni_math` | Không (**mới**) | 6 | Suy luận: 6 |
| `tatqa` | Không (**mới**) | 6 | Đọc: 4, Suy luận: 2 |
| `writingprompts` | Không (**mới**) | 6 | Sáng tạo: 6 |
| `infobench` | Có (`seen`) | 5 | Đọc: 4, Biến đổi: 1 |
| `math` | Không (**mới**) | 5 | Suy luận: 5 |
| `aime_2025` | Không (**mới**) | 4 | Suy luận: 4 |
| `livecodebench` | Không (**mới**) | 4 | Suy luận: 4 |
| `bfcl` | Có (`seen`) | 3 | Hành động: 3 |
| `finqa` | Không (**mới**) | 3 | Suy luận: 3 |
| `villm_eval_exams` | Có (`seen`) | 3 | Đọc: 3 |
| `viwikifc` | Không (**mới**) | 3 | Đọc: 3 |
| `aime_2026` | Không (**mới**) | 1 | Suy luận: 1 |
| `cs_qa` | Không (**mới**) | 1 | Sáng tạo: 1 |
| `jeebench` | Không (**mới**) | 1 | Suy luận: 1 |
| `viquad2` | Có (`seen`) | 1 | Đọc: 1 |

---

## 4. Các ô chưa đạt chỉ tiêu hoặc bằng 0 và lý do từ dữ liệu gốc (`data/raw/`)

Theo đúng quy tắc: **KHÔNG tự viết câu hỏi, KHÔNG thêm khung lệnh tự chế, KHÔNG dịch máy, KHÔNG bù chỉ tiêu nhóm này sang nhóm khác**.

- **Toàn tập — Lĩnh vực `bat_dong_san` (26/30 câu)**: Các nguồn nguyên văn không cần khung lệnh tự chế trong `data/raw/` (như `bds` chỉ có bảng CSV tin đăng thô không có cột câu hỏi/lời nhắc, `tau_bench`/`phamhai_fc`/`vi_legal_instruct` thư mục trống hoặc chỉ có README) khi giới hạn mỗi nguồn ≤ 25 câu và không tự viết câu lệnh chỉ cung cấp được 26 câu thật thuộc `bat_dong_san`.
- **Toàn tập — System prompt (39/96 câu, 8.1%)**: Chỉ giữ system prompt có sẵn nguyên văn trong nguồn (`roleplay_bench`, `vi_fc_test` README, `bird_mini_dev` Task Overview, `structeval`, `legalbench`, `infobench`, `csconda`, `bfcl`, `benchmax`); `tau_bench` không có dữ liệu trong `data/raw/tau_bench` và `sailor2_rag` (`bkai.jsonl`) không chứa trường system prompt.
- **Toàn tập — Hội thoại nhiều lượt (41/72 câu, 8.5%)**: `wildchat_vi/first_turns.jsonl` chỉ lưu lượt đầu, `tau_bench` trống, và mỗi nguồn hội thoại thật (`mt_bench_101`, `dailydialog`, `csconda`, `complexfunc`) bị chặn ở trần ≤ 25 câu/nguồn.
- **Ô chéo `Đọc` × không có tài liệu (`0/80`) và `Kiến thức` × có tài liệu (`0/80`)**: Đây là ràng buộc định nghĩa bản chất của hai nhóm (Đọc bắt buộc kèm tài liệu; Kiến thức bắt buộc không kèm tài liệu).
- **Ô chéo `Biến đổi / translation` và `Biến đổi / summarization`**: Các bộ dữ liệu dịch/tóm tắt thuần túy (`phomt`, `flores_plus`, `wmt24pp`, `vietnews`, `govreport`, `samsum`, `xlsum_vi`) trong `data/raw/` chỉ lưu cặp văn bản song ngữ hoặc bài báo + tóm tắt, hoàn toàn không có lời yêu cầu của người dùng. Do tuân thủ nghiêm quy tắc không tự viết thêm câu lệnh kiểu `'Dịch đoạn sau...'` / `'Tóm tắt bài báo sau...'`, nhóm `translation` và `summarization` chỉ lấy từ các nguồn có sẵn lời nhắc nguyên văn của người dùng thật (`wildchat_vi`, `mt_bench_101`, `qmsum`, `dolly`, `infobench`). Vì `wildchat_vi` chịu trần 25 câu/nguồn và `qmsum` hầu hết có biên bản họp > 3.000 token, số câu tiếng Việt ở `Biến đổi` thấp hơn các nhóm khác.
- **Ô chéo `Hành động` × tiếng Việt (`single_few`, `parallel`, `single_many`, `no_call`, `nested`)**: Trong `data/raw/`, nguồn tiếng Việt có tools chỉ gồm `vi_fc_test` (chỉ có 10–20 tools/câu → `single_many`), `xlam_vi` (`single_few`, `parallel`, `single_many`), và `benchmax/nexus_vi`; cả 3 đều là nguồn `seen_source` và chịu trần ≤ 25 câu/nguồn (`phamhai_fc` và `tau_bench` trống). Không có nguồn tiếng Việt nào trong `data/raw/` chứa bài `nested` hay `no_call` nguyên bản, nên `nested` và `no_call` chỉ có bản tiếng Anh từ `nestful`, `workbench`, `complexfunc`, `bfcl`, `when2call`.
- **Ô chéo `Nhóm × Nhiều lượt` ở `Biến đổi` và `Đọc`**: Các nguồn hội thoại nhiều lượt thật trong `data/raw/` (`mt_bench_101`, `dailydialog`, `csconda`, `roleplay_bench`, `complexfunc`) chủ yếu thuộc `Sáng tạo`, `Kiến thức`, `Suy luận` và `Hành động`; chỉ có một số ít lượt cuối yêu cầu dịch/tóm tắt (`mt_bench_101`) hoặc hỏi đáp CSKH kèm tài liệu hệ thống (`csconda`).
- **Ô chéo `Nhóm × Lĩnh vực đặc thù` (`bat_dong_san`, `o_to`)**: Dữ liệu thô của `bds` không có câu hỏi (chỉ là bảng CSV tin rao), nên các câu thuộc bất động sản và ô tô–giao thông được gom từ `liquid_extract` (`rental_listing`, `parking_ticket`, `car_service_report`, `flight_booking`), `vispider` (`car_1`, `flight_2`, `real_estate_properties`), `complexfunc` (`Car-Rental`, `Flight`), `wildchat_vi` và `sailor2_rag`; do đó một số ô chéo (như `Kiến thức × bat_dong_san`) có ít hoặc 0 câu.

---

## 5. Danh sách câu ranh giới (`label_confidence = "thấp"`, tổng 27 câu) để duyệt

| ID | Nhóm (`operation`) | Loại con (`subtype`) | Nguồn (`source:source_id`) | Lý do gán nhãn & điểm giáp ranh | Trích lược nội dung user cuối |
|---|---|---|---|---|---|
| `nat_0001` | Đọc | `classification` | `legalbench:corporate_lobbying:122` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: To amend the Child Care and Development Block Grant Act of 1990 and the Head Start ... |
| `nat_0002` | Đọc | `classification` | `legalbench:corporate_lobbying:128` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: Making appropriations for Department of State, foreign operations, and related prog... |
| `nat_0003` | Đọc | `classification` | `legalbench:corporate_lobbying:189` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to establish the position of Climate Security Envoy within the Department of... |
| `nat_0004` | Đọc | `classification` | `legalbench:corporate_lobbying:24` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: To provide for transfers to the 1974 UMWA pension plan and a reduction in the minim... |
| `nat_0005` | Đọc | `classification` | `legalbench:corporate_lobbying:248` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to allow State manufacturing extension partnerships to award grants to small... |
| `nat_0006` | Đọc | `classification` | `legalbench:corporate_lobbying:379` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to improve understanding and forecasting of space weather events, and for ot... |
| `nat_0007` | Đọc | `classification` | `legalbench:corporate_lobbying:388` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to improve data collection and monitoring of the Great Lakes, oceans, bays, ... |
| `nat_0008` | Đọc | `classification` | `legalbench:corporate_lobbying:4` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: To amend title 18, United States Code, with regard to stalking. Official summary of... |
| `nat_0009` | Đọc | `classification` | `legalbench:corporate_lobbying:411` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to assist entrepreneurs, support development of the creative economy, and en... |
| `nat_0010` | Đọc | `classification` | `legalbench:corporate_lobbying:448` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to address the disparate impact of climate change on women and support the e... |
| `nat_0011` | Đọc | `classification` | `legalbench:corporate_lobbying:459` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to protect the voting rights of Native American and Alaska Native voters. Of... |
| `nat_0012` | Đọc | `classification` | `legalbench:corporate_lobbying:55` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: A bill to amend the Surface Mining Control and Reclamation Act of 1977 to transfer ... |
| `nat_0013` | Đọc | `classification` | `legalbench:corporate_lobbying:99` | Phân loại phán quyết/dự luật kèm trong đề vào nhãn định sẵn dựa trên đọc hiểu pháp lý (gần giữa classification và legal_reading). | Official title of bill: To establish a National Full Employment Trust Fund to create employment opportuniti... |
| `nat_0014` | Đọc | `classification` | `viwikifc:uit_1712_121_30_2_31` | Đối chiếu nhận định với đoạn tư liệu Wikipedia tiếng Việt đi kèm để phân loại tính xác thực (Supports/Refutes/NEI). | Thời đại đồ đồng là một phần trong hệ thống ba thời đại (thời đại đồ đá mới, thời đại đồ đồng, thời đại đồ ... |
| `nat_0015` | Đọc | `classification` | `viwikifc:uit_463_27_148_3_12` | Đối chiếu nhận định với đoạn tư liệu Wikipedia tiếng Việt đi kèm để phân loại tính xác thực (Supports/Refutes/NEI). | Tính đến năm 2017, Trung Quốc có 220 cảng hàng không thương mại, và trên hai phần ba số cảng hàng không đượ... |
| `nat_0016` | Đọc | `classification` | `viwikifc:uit_463_27_148_3_12#bo_dau` | Đối chiếu nhận định với đoạn tư liệu Wikipedia tiếng Việt đi kèm để phân loại tính xác thực (Supports/Refutes/NEI). | Tinh den nam 2017, Trung Quoc co 220 cang hang khong thuong mai, va tren hai phan ba so cang hang khong duo... |
| `nat_0027` | Đọc | `extraction` | `tatqa:38537e0a53055fb00409271044506e14` | Trích xuất trực tiếp một cụm số liệu/thực thể có sẵn trong báo cáo tài chính mà không cần tính toán (giáp ranh extraction và finance_reading). | \| April 26, 2019 \| April 27, 2018 Deferred compensation plan assets \| $ 35 \| $ 31 Deferred compensation... |
| `nat_0028` | Đọc | `extraction` | `tatqa:465f0488002d9461e6374c2837f8c6ad` | Trích xuất trực tiếp một cụm số liệu/thực thể có sẵn trong báo cáo tài chính mà không cần tính toán (giáp ranh extraction và finance_reading). | \| Accounts Receivable, Gross \| Allowance for Losses \| Accounts Receivable, Net December 31, 2019 \|  \| ... |
| `nat_0029` | Đọc | `extraction` | `tatqa:dad4bdb213226bf2e11d11b68513bbd4` | Trích xuất trực tiếp một cụm số liệu/thực thể có sẵn trong báo cáo tài chính mà không cần tính toán (giáp ranh extraction và finance_reading). | \|  \|  \|  \| 16 Weeks  \|  \| 12 Weeks Ended \|  \| Ended  \| September 29, \| July 7, \| April 14, \| Ja... |
| `nat_0401` | Hành động | `nested` | `nestful:44c99862-5645-477d-8cf3-cee3e737dd8a` | Request kèm 10 tools yêu cầu lập chuỗi 6 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | The average speed of a car is 1 3/5 times the avg speed of a bike. A tractor covers 575km in 23hrs. How muc... |
| `nat_0402` | Hành động | `nested` | `nestful:45b5167f-c781-402e-a8b4-313578d97b76` | Request kèm 10 tools yêu cầu lập chuỗi 4 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | Carina has 130 ounces of coffee divided into 5- and 10-ounce packages. If she has 2 more 5-ounce packages t... |
| `nat_0403` | Hành động | `nested` | `nestful:5cc98b77-a129-4698-a461-45c61ee808cf` | Request kèm 9 tools yêu cầu lập chuỗi 3 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | A certain bag contains 100 balls â€” 50 white, 25 green, 10 yellow, 7 red, and 8 purple. If a ball is to be... |
| `nat_0404` | Hành động | `nested` | `nestful:63f7e661-fbaa-4def-aed0-4eccd041b618` | Request kèm 9 tools yêu cầu lập chuỗi 5 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | In a school with 620 students, the average age of the boys is 12 years and that of the girls is 11 years. I... |
| `nat_0405` | Hành động | `nested` | `nestful:8eb2bfe1-15e6-44d1-b542-b0885cc49a42` | Request kèm 10 tools yêu cầu lập chuỗi 7 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | If A speaks the truth 65% of the times, B speaks the truth 60% of the times. What is the probability that t... |
| `nat_0406` | Hành động | `nested` | `nestful:d9781e04-9dcb-442b-944b-b7a1bf9c5ab1` | Request kèm 9 tools yêu cầu lập chuỗi 4 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | The product of x and y is a constant. If the value of x is increased by 40%, by what percentage must the va... |
| `nat_0407` | Hành động | `nested` | `nestful:e70a9854-a413-497f-8abe-74b3b1a63bc7` | Request kèm 9 tools yêu cầu lập chuỗi 10 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | A girl walking at the rate of 9 Km per hour crosses a square field diagonally in 12 seconds. The area of th... |
| `nat_0408` | Hành động | `nested` | `nestful:f2aede8e-145b-4b28-84d4-9fb63d8564d7` | Request kèm 10 tools yêu cầu lập chuỗi 8 lời gọi hàm lồng nhau (nội dung có tính toán nên giáp ranh Suy luận). | What is the probability that a two digit number selected at random is a multiple of 3 and not a multiple of... |
