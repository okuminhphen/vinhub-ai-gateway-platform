# Weekly Journal — Team P-135

> Ghi lại mỗi tuần: học được gì, khó khăn gì, quyết định gì, kế hoạch tiếp.

Đề tài AIP-01: AI Agent Gateway định tuyến model đa nhà cung cấp theo chi phí và chất lượng. Chi tiết từng ngày ở [WORKLOG](WORKLOG.md), bằng chứng nghiệm thu ở `specs/*/validation.md`.

---

## Week 1: 09/11/2026 - 15/11/2026

### Mục tiêu tuần này
- [x] Phân tích đề AIP-01 và viết đặc tả chung
- [x] Viết brief, PRD và wireframe G1
- [x] Dựng repo, Spec Kit, hook ghi log AI và client ban đầu

### Đã hoàn thành
- Đặc tả AIP-01 (FR-001…FR-011) và bộ hướng dẫn cho coding agent.
- Brief, PRD, wireframe G1 với hai vai trò Kỹ sư AI và Admin nền tảng.

### Khó khăn & Giải pháp
| Khó khăn | Giải pháp | Kết quả |
|----------|-----------|---------|
| Đề rộng, gồm cả phần cơ bản lẫn nâng cao | Chia thành năm tính năng F01–F05, xếp phần nâng cao vào backlog sau G1 | Phạm vi G1 rõ ràng trong PRD |
| Hook ghi log AI chưa chạy ổn với Codex | Sửa cấu hình hook | Prompt được ghi vào `.ai-log/` |

### Bài học
- Chốt phạm vi Must/Should trước khi code giúp năm người làm song song mà ít giẫm chân nhau.

### Kế hoạch tuần sau
- [x] Viết spec, contract và kiến trúc cho F01–F05
- [x] Làm MVP cho từng tính năng bằng fixture

---

## Week 2: 16/11/2026 - 22/11/2026

### Mục tiêu tuần này
- [x] Spec và contract cho F01–F05
- [x] MVP từng tính năng chạy bằng fixture, có test
- [x] Ghép thành luồng demo end-to-end
- [x] Chuyển dữ liệu sang PostgreSQL và gọi provider thật ở development

### Đã hoàn thành
- F01 routing (Kiên), F02 app/key/Playground (Linh), F03 catalog và policy (Hoàng), F04 observability và F05 evaluation bằng fixture.
- Ghép Gateway, trace và policy thành demo MVP. Gateway đọc policy active từ F03.
- Application, key, trace, model và policy lưu trong PostgreSQL.
- Demo local gọi OpenAI và Gemini thật. README riêng cho P-135, năm ca nghiệm thu thủ công MAN-01..05.

### Khó khăn & Giải pháp
| Khó khăn | Giải pháp | Kết quả |
|----------|-----------|---------|
| Năm tính năng làm song song, ghép lại dễ lệch contract | Contract API chung trong `docs/Contracts.md` và PR tích hợp riêng | Demo end-to-end chạy được |
| Store trong bộ nhớ mất dữ liệu khi restart | Thêm PostgreSQL với migration đánh số | Dữ liệu bền vững |

### Bài học
- Test bằng fixture giúp kiểm tra luồng trước khi có key provider, nhưng không thay được lượt chạy với provider thật.

### Kế hoạch tuần sau
- [x] Observability trên dữ liệu thật và Langfuse
- [x] Eval định tuyến live và chọn classifier
- [x] Chốt cấu hình F01 production

---

## Week 3: 23/11/2026 - 29/11/2026

### Mục tiêu tuần này
- [x] Dashboard và trace dùng số liệu thật
- [x] Eval live và so sánh classifier
- [x] Bổ sung fallback theo loại lỗi, rate limit Redis, guardrail
- [x] Chốt quyết định F01 production, D08, phạm vi cache và Pareto
- [ ] Held-out đạt cho policy ứng viên

### Đã hoàn thành
- F03 xác minh provider và model. F04 đọc PostgreSQL, gửi telemetry Langfuse, drill-down tới trace.
- Một lệnh kiểm tra chung cho local và CI (Hoàng). Guardrail prompt injection, che thêm SĐT/CCCD/thẻ, rate limit theo app (Hoàng).
- So sánh classifier theo chất lượng định tuyến và sửa runner eval live (Linh).
- Fallback theo `fallback_on`, cảnh báo lệch fingerprint, rate limit Redis, spec cache (Linh, PR #27–#30).
- Cache phản hồi theo policy (PR #31), quyết định 29/11 (PR #32), Pareto (PR #34).
- Quyết định ngày 29/11: trần 0,01 USD/request, ca hard dùng GPT‑5.4 mini dự phòng Gemini 3.5 Flash-Lite, classifier GPT‑5.4 nano prompt v4, D08 hiệu lực 7 ngày, đưa cache và Pareto vào G1.

### Khó khăn & Giải pháp
| Khó khăn | Giải pháp | Kết quả |
|----------|-----------|---------|
| Held-out v1 cho v18 không đạt vì Fixed Gemini lỗi 12–13/60 do quota | Chẩn đoán trên dev, giãn cách 6,5 s giữa các request | Dev ổn định 12/12; v1 đóng sau ba lần dùng |
| Eval dựng policy bỏ mất `fallback_on` nên đo sai so với Gateway | Sửa `evaluation_live` và `run_routing_eval`, thêm test hồi quy | Eval dùng đúng cấu hình ứng viên |
| Nhiều PR song song xung đột | Xếp thứ tự merge và gộp chồng nhánh | #27–#35 merge không mất thay đổi |
| CI không chạy | Lỗi thanh toán của tổ chức GitHub; chạy `scripts/check_local.py` trước khi push | Còn chờ admin tổ chức |

### Bài học
- Held-out chỉ dùng để chốt, không dùng để tinh chỉnh. Chạy lại nhiều lần trên cùng bộ làm bằng chứng mất giá trị.
- Phải ổn định model đối chứng trước khi chạy hồi quy. Lỗi quota của đối chứng làm gate thiếu dữ liệu dù ứng viên tốt.
- Eval phải đi qua đúng luồng và cấu hình của Gateway production, nếu không số đo không đại diện.

### Kế hoạch tuần sau
- [x] Held-out mới (v2) và chạy hồi quy cho v18
- [ ] Kích hoạt policy có bằng chứng và thử khôi phục
- [ ] Demo trực tuyến

---

## Week 4: 30/11/2026 - 06/12/2026

### Mục tiêu tuần này
- [x] Held-out v2 đạt cho `policy_v18`
- [ ] Admin kích hoạt v18 trước 07/12 và thử khôi phục, ghi biên bản F03
- [ ] Chẩn đoán classifier trên dev và ghi phân bố định tuyến vào báo cáo F05
- [ ] Hiển thị tên thay vì ID trên dashboard, Playground chọn model hoặc Auto routing
- [ ] Demo trực tuyến có HTTPS
- [ ] Merge `develop` vào `main`

### Đã hoàn thành
- Chi phí classifier vào trace F04 (PR #35), dọn sau review (PR #37), chẩn đoán hồi quy và file tiến độ bền vững (PR #36).
- Held-out v2 `eval_dba77ad8…` đạt PASS: router 59/60, Fixed Gemini 59/60, delta 0 trên 60 cặp, p95 3.188 ms, 0 vi phạm an toàn so với 1 của đối chứng, tổng phí 0,017 USD.
- 01–03/12: chuỗi eval Router v2 và held-out (PR #53–#60, #91–#96, #101, #111); F01 về PII, fallback 401/403, circuit breaker và fault injection (PR #49, #81–#84); safety-4, quyền egress theo app và cổng Global Policy (commit `4e3081e`).
- 04–05/12: báo cáo G3 (PR #119), Compose EC2 và job nền (PR #121), làm mới dashboard G1 (PR #122), bằng chứng runtime policy v21/v23/Global v24 (PR #115, #118, #123, #124).
- 06/12, quyết định chuyển lõi định tuyến `model=auto` sang Dynamic Jev:
  - Commit: `fc4cb6c` (03:09, tách Routing/Guardrail Policy và thêm Dynamic Jev smart routing), `92735b8` (19:12, chỉ còn định tuyến Jev, gỡ `/evaluations`, cập nhật tài liệu), `4e7bdc3` (20:21, gỡ mục hồi quy policy và held-out Router v2 khỏi tài liệu G3).
  - Phạm vi: Gateway lọc model hợp lệ theo ràng buộc cứng, gửi request và mô tả model sang API quyết định Jev của TypeSafe, kết hợp xác suất phù hợp với giá và độ trễ theo trọng số policy. Migration 026 chuyển policy theo độ khó cũ sang Jev. Routing Policy và Guardrail Policy tách thành hai loại có phiên bản riêng. [Thay đổi định tuyến](docs/ROUTING_MIGRATION.md)
  - Hệ quả đã biết: kích hoạt policy không còn yêu cầu bằng chứng hồi quy F05; trang `/evaluations` gỡ khỏi dashboard, benchmark chạy bằng `eval/run_jev_public_benchmark.py`.
  - Người quyết định: nhóm trưởng (bububu051-ui).
  - Lý do chuyển sang Jev: chi phí thấp và logic chọn model linh hoạt, kết hợp xác suất phù hợp của Jev với giá và độ trễ theo trọng số policy.
  - Lý do bỏ cổng hồi quy: quy trình kích hoạt qua bằng chứng held-out có nhiều bước. Nhóm chọn để Platform Admin kích hoạt trực tiếp, có xác nhận và lý do audit. Nếu cần sẽ bổ sung lại cổng sau. [Spec 011](specs/011-split-routing-guardrail-policies/spec.md)
  - Nhận xét về chi phí: trên MMLU-Pro 300 ca, Jev tốn 38% phí so với luôn dùng GPT-5.4 và đạt G-Core; phí gọi Jev chiếm khoảng 5% tổng phí. So với luôn dùng Flash-Lite, Jev tốn khoảng 1,9 lần nhưng chỉ đúng hơn 2 ca (243 so với 241). Jev rẻ khi so với model mạnh, chưa chứng minh được là rẻ hơn model rẻ nhất. [Báo cáo](eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md)
  - Nhận xét về cổng hồi quy: đề bài AIP-01 yêu cầu HITL khi đổi policy production và yêu cầu mọi thay đổi routing, prompt, model hoặc quy tắc an toàn qua held-out regression gate trước khi áp dụng. Kích hoạt trực tiếp có xác nhận và audit đáp ứng HITL, chưa đáp ứng regression gate. API kích hoạt vẫn kiểm tra bằng chứng F05 khi yêu cầu có `evaluation_run_id`, nên có thể bắt buộc lại cho production mà không phải viết lại luồng.

### Khó khăn & Giải pháp
| Khó khăn | Giải pháp | Kết quả |
|----------|-----------|---------|
| Lượt v2 đầu bị cắt sau khoảng 7 phút, kết quả chỉ nằm trong RAM | Đóng lượt cũ, ghi tiến độ từng ca ra JSONL, chạy lại một lần dạng tiến trình nền | Lượt chạy lại hoàn tất 120/120 |
| Retry cùng model trong eval khác hành vi Gateway production | Tắt retry, chỉ giãn cách | Bằng chứng đo đúng F01-07 |
| Router đưa cả 60 ca sang GPT‑5.4 mini dù policy cho ca dễ/trung bình chạy Gemini | Lên kế hoạch chẩn đoán classifier trên dev | Đang chờ |

### Bài học
- Tiến trình chạy lâu phải ghi kết quả từng bước ra đĩa và chạy tách khỏi phiên công cụ.
- Gate PASS chưa đủ để kết luận định tuyến hiệu quả. Cần xem phân bố định tuyến và chi phí so với đối chứng.

### Kế hoạch tuần sau
- [ ] Hoàn tất nghiệm thu ba luồng ở mục 8 của PRD trên demo trực tuyến
- [ ] Chuẩn bị báo cáo eval và slide

---

## Week 5: 07/12/2026 - 13/12/2026

### Mục tiêu tuần này
- [x] Che PII trước khi gửi sang Jev kể cả khi app chưa gắn Guardrail Policy
- [ ] Mẫu tích hợp trên dashboard dùng URL HTTPS công khai
- [ ] Đưa test bộ chạy benchmark Jev vào bộ kiểm tra local và đo coverage
- [ ] README, nhật ký và worklog khớp sản phẩm đang chạy

### Đã hoàn thành
- 07/12: benchmark live MATH-500 dev và HumanEval+ (commit `f4a965d`), sửa hồi quy routing policy và bật cache cho định tuyến Jev (commit `baf8d8b`, `de3510e`).
- 08/12: mô phỏng trace định lượng và biên Pareto (commit `30b2012`), TanStack Query trên dashboard (commit `5c75f6e`), nhận diện tham số không hỗ trợ và hiện giới hạn Gateway ở tab Integration (PR #131), prompt giao việc xử lý phản hồi mentor (commit `2535ca7`).
- 08/12 tối: Gateway áp trần input và chi phí theo routing policy (PR #132), dọn cấu hình triển khai cũ (Caddy, Render) và mã client không còn dùng (PR #139), sửa bốn test PostgreSQL đang lỗi trên `develop` (PR #140).
- 09/12: sửa deadlock khi làm mới metadata model F03 (PR #141); che PII trước khi gửi sang Jev, fail-closed khi bản che còn PII (PR #136); `NO_ROUTE` nêu lý do loại từng model và cách xử lý (PR #137); "Lý do chọn" đọc được và cảnh báo khi câu trả lời đến từ model dự phòng (PR #138).
- 09/12 tối: sửa theo review mentor 08/12 và merge vào `main` (PR #142): nhận diện câu cài lệnh tiếng Việt `safety-5`, lý do kích hoạt policy phải đọc được, mục trách nhiệm khi định tuyến sai trong README, bằng chứng người dùng thử và coverage trong `docs/g3/evaluation-evidence.md`, lệnh chạy thử ngay sau khi tạo key.
- 10/12: thay Jev bằng router IRT v3 tự host (commit `ee9b1db` đến `0b50bb6`): catalog còn 12 model của router (migration 027, 028), dự phòng khi hãng hết số dư, Claude không còn trả rỗng. Viết lại README, sơ đồ kiến trúc và báo cáo G3 theo router IRT, ghi quyết định ở [ADR 001](docs/adr/001-irt-router-thay-jev.md).
- 11–13/12: đổi tên thương hiệu sang **VinHub** (`0b2959f`), phát hành **PRD G1 v0.3** (`4a840f1`), bổ sung **AI logs** 5 tình huống (`9ccea3c`), nâng cấp Policy/Guardrail Advisor & onboarding spotlight (`91bcb57`, `5f5803f`), chuyển Live URL sang `https://c5-app-t135.vinhub.duckdns.org/` (`fd5707d`), khôi phục luật lý do kích hoạt đọc được (`ccccdb9`), cập nhật tài liệu bảng kết quả v3 (`adef4bb`).
- 13–14/12: làm mới toàn bộ giao diện dashboard theo mật độ LiteLLM (`86bf654` / `833012e`), khắc phục phản hồi launch review mentor 13/12: sửa lỗi tải Request Traces với URL tương đối (`L135-202`), thêm trang `/privacy` (`L135-157`), bổ sung log cảnh báo & `/health/router` + `commit_sha` (`L135-22`), đưa `router/tests` vào CI (`L135-23`), log lỗi metadata (`L135-15`), cập nhật `ARCHITECTURE.md`, bảng so sánh đối thủ, `README.md`, `PRD.md`, dọn file golden mẫu.

### Khó khăn & Giải pháp
| Khó khăn | Giải pháp | Kết quả |
|----------|-----------|---------|
| Mentor 07/12: điểm sơ bộ Demo Day 43/70, lượt trước 45/70 | Xử lý từng điểm mentor nêu bên dưới | Đang làm |
| Mentor 07/12, lỗi P0: prompt có SĐT/CCCD đi sang Jev khi app chưa gắn Guardrail Policy | PR #136 (Lin Lin): che PII trước khi gửi Jev, fail-closed khi không xác minh được. Từ 10/12 router IRT chạy trong hạ tầng của nhóm nên câu hỏi không còn đi ra bên thứ ba ở bước chọn model | Đã merge vào `develop` ngày 09/12; xong hẳn ngày 10/12 |
| Mentor 07/12: trên MMLU-Pro 300 ca, router đúng 243, "luôn dùng Flash-Lite" đúng 241, router tốn khoảng 1,9 lần phí Flash-Lite; chưa có bằng chứng router hơn model rẻ. [Báo cáo](eval/results/jev-public-benchmark/mmlu-pro_public-test_live/REPORT.md) | Nhánh `feature/irt-router-v1` (Huy Kien, 07/12) thử thay Jev bằng IRT router v1. Ngày 10/12 nhóm chốt router IRT v3 tự host thay Jev ([ADR 001](docs/adr/001-irt-router-thay-jev.md)) | Đã merge vào `main` ngày 10/12. Trên 304 câu test, ở mức chi phí của Haiku 5.5 router đúng 92,4% so với 90,1% |
| Mentor 07/12: PRD, README, tài liệu G3 và bản live mô tả sản phẩm theo bốn cách khác nhau | Viết lại README theo code `develop`, bổ sung nhật ký và worklog (PR #135). Tab Code của Playground dùng URL HTTPS công khai (PR #133) | Đang làm |
| Mentor 07/12: lỗi `NO_ROUTE` bằng tiếng Anh, không nói lý do; câu khó bị hạ cấp sang model dự phòng mà Playground chỉ hiện nhãn nhỏ | PR #137 trả lý do loại từng model kèm cách xử lý bằng tiếng Việt; PR #138 ghép câu "Lý do chọn" và hiện chuỗi lượt gọi khi dùng model dự phòng | Đã merge vào `develop` ngày 09/12 |
| Mentor 07/12: test bộ chạy benchmark Jev nằm ngoài bộ kiểm tra, repo chưa đo coverage | PR #134 đưa test vào bước `tests` của `check_local.py` và đo coverage `src/` | Đã merge; coverage `src/` 92% ngày 09/12 |
| Đổi Jev sang router IRT ngày 10/12 làm README, sơ đồ và báo cáo G3 lệch code lần nữa | Viết lại theo router IRT, đánh dấu tài liệu Jev là lịch sử, ghi ADR 001; phát hành PRD v0.3 (11/12) và đồng bộ `ARCHITECTURE.md` (14/12) | Đã đồng bộ PRD v0.3, README, sơ đồ, `ARCHITECTURE.md`; bản live chạy trên `https://c5-app-t135.vinhub.duckdns.org/`, router đặt trên máy riêng |

### Bài học
- Đổi lõi định tuyến phải cập nhật README, PRD, tài liệu G3 và bản live cùng lúc, nếu không người chấm thấy bốn mô tả khác nhau.
- Gate PASS trên benchmark chưa đủ: cần so router với model rẻ nhất về cả chất lượng lẫn chi phí.
- So router với từng model đơn ở cùng mức chi phí cho câu trả lời rõ hơn một ngưỡng G-Core duy nhất: router IRT hơn hẳn ở vùng rẻ, ngang model mạnh ở vùng đắt.

### Kế hoạch tuần sau
- [ ] Merge các PR xử lý phản hồi mentor 07/12
- [x] Điền Live URL của Dashboard và Gateway vào README (`https://c5-app-t135.vinhub.duckdns.org/`, cập nhật từ domain cũ `happyroute.duckdns.org`)

---

<!-- Tiếp tục copy block trên cho Week 6 -->
