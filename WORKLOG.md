# Worklog — Team P-135

> Ghi lại tất cả công việc đã làm theo ngày. Ai làm gì, kết quả gì.

Nhật ký dựng lại từ lịch sử Git của `develop` và các biên bản trong `specs/*/validation.md`. Cột Member dùng tài khoản Git: `devouring-blade` (Kiên), `hoangtukhoi` (Hoàng), `vugialinh905-wq` (Linh), `bububu051-ui` (commit qua Codex, merge PR bằng tài khoản `okuminhphen`). Git không lưu thời gian làm việc nên cột Time để `—`; thành viên bổ sung nếu có số liệu.

---

## 2026-11-15

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Đặc tả AIP-01, Spec Kit và hướng dẫn cho agent | ✅ Done | `specs/001-aip-01-gateway/`, `AGENTS.md` | — |
| bububu051-ui | Brief, PRD và wireframe G1 | ✅ Done | `docs/g1/` | — |
| bububu051-ui | Client Next.js ban đầu, sửa hook ghi log AI | ✅ Done | `client/`, `.ai-log/` | — |

**Tổng kết ngày:** Khung tài liệu sản phẩm và quy trình làm việc với agent đã sẵn sàng.

---

## 2026-11-16

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Kiến trúc G1, contract API và spec F01–F05 | ✅ Done | `docs/Contracts.md`, `specs/002`–`006` | — |
| bububu051-ui | Hook ghi log chạy trên Windows, tách lệnh hạ tầng và app | ✅ Done | `scripts/run_dev.py`, `infrastructure.yml` | — |

**Tổng kết ngày:** Chia đề thành năm tính năng có spec riêng để các thành viên làm song song.

---

## 2026-11-17

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| devouring-blade | F01 routing: classifier rubric, chọn model, fallback theo thứ tự, ngân sách, egress và che PII (T002–T019) | ✅ Done | PR #4 | — |
| vugialinh905-wq | F02: đăng nhập, Application CRUD theo quyền, Gateway key hash, Playground, UI dùng chung (T001–T022) | ✅ Done | PR #3 | — |
| hoangtukhoi | F03 catalog, policy có phiên bản và cổng kích hoạt; F04/F05 bản đầu | ✅ Done | PR #5, PR #6 | — |
| bububu051-ui | F04 trace, metrics, ngưỡng cảnh báo, Overview và Request Traces | ✅ Done | Commit trên `develop` | — |
| bububu051-ui | F05 evaluation và báo cáo bằng fixture (T001–T033) | ✅ Done | Commit trên `develop` | — |

**Tổng kết ngày:** Cả năm tính năng có bản MVP chạy bằng fixture, mỗi tính năng có test riêng.

---

## 2026-11-18

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| okuminhphen | Review và merge PR #3–#7 vào `develop` | ✅ Done | `develop` | — |
| bububu051-ui | Nối F02 session với F04/F05, nối Gateway, trace và policy trong demo MVP | ✅ Done | PR #7 | — |
| bububu051-ui | Che app key và ghi trace cho kết quả provider không hợp lệ | ✅ Done | `src/services/gateway.py` | — |

**Tổng kết ngày:** Ghép năm tính năng thành một luồng demo end-to-end.

---

## 2026-11-19

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Lưu application, Gateway key và trace vào PostgreSQL | ✅ Done | `migrations/`, `postgres_*` | — |
| bububu051-ui | Kế hoạch tích hợp live, rút gọn brief | ✅ Done | `docs/g1/Brief.md` | — |

**Tổng kết ngày:** Bắt đầu chuyển từ store trong bộ nhớ sang PostgreSQL.

---

## 2026-11-20

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Demo Gateway local gọi OpenAI và Gemini, tài liệu fallback | ✅ Done | `LocalDemoGateway` | — |
| bububu051-ui | Đặt tên stack Docker local, bind backend vào loopback | ✅ Done | `docker-compose` | — |

**Tổng kết ngày:** Gateway gọi được provider thật ở môi trường development.

---

## 2026-11-21

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| devouring-blade | Classifier bằng LLM nhỏ và định tuyến hai model (T023, một phần) | 🔄 WIP | PR #13 | — |
| bububu051-ui | F03 lưu model và policy theo app vào PostgreSQL | ✅ Done | PR #14 | — |
| bububu051-ui | F01 định tuyến theo policy F03 đang active, giữ giá ghim, kiểm tra giới hạn token | ✅ Done | PR #15 | — |

**Tổng kết ngày:** Gateway đọc policy active từ F03 thay vì cấu hình cứng.

---

## 2026-11-22

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Đồng bộ PRD và brief một trang, viết README riêng cho P-135 | ✅ Done | `README.md` | — |
| bububu051-ui | Ghi năm ca nghiệm thu thủ công qua Gateway (MAN-01..05) | ✅ Done | `eval/` | — |

**Tổng kết ngày:** Tài liệu sản phẩm khớp với bản demo.

---

## 2026-11-23

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | F03 xác minh kết nối provider và model trong catalog | ✅ Done | PR #17 | — |
| bububu051-ui | F04 observability trên PostgreSQL, Langfuse OTLP, quality từ F05, cảnh báo | ✅ Done | PR #20 | — |
| bububu051-ui | Phát hiện model từ provider, drill-down từ dashboard tới trace | ✅ Done | PR #19 | — |

**Tổng kết ngày:** Dashboard đọc số liệu thật và truy được tới từng trace.

---

## 2026-11-24

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| hoangtukhoi | Một lệnh chạy cùng bộ kiểm tra ở local và CI | ✅ Done | `scripts/check_local.py` | — |
| bububu051-ui | Pilot eval định tuyến và handoff classifier | ✅ Done | `eval/handoff/` | — |

**Tổng kết ngày:** Có bộ kiểm tra chung trước khi push.

---

## 2026-11-25

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| vugialinh905-wq | So sánh các classifier theo chất lượng định tuyến, held-out end-to-end | ✅ Done | PR #24 | — |

**Tổng kết ngày:** Có số đo đầu tiên để chọn classifier.

---

## 2026-11-26

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| vugialinh905-wq | Sửa reasoning effort cho GPT-5.x, chặn lỗi runner eval live, ngân sách và resume | ✅ Done | PR #24 | — |
| hoangtukhoi | Sửa lỗi provider, trace và evaluation trên `main` | ❌ Blocked | PR #23 vào `main`, xung đột với `develop`, chưa merge | — |
| bububu051-ui | Cập nhật bằng chứng eval và hướng dẫn phát triển | ✅ Done | `eval/results/` | — |

**Tổng kết ngày:** Eval live chạy ổn định hơn. Profile F05 đợt đầu cho PhungAPP được duyệt.

---

## 2026-11-27

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Eval live trên PostgreSQL, cô lập key provider, định tuyến đa provider tối ưu chi phí | ✅ Done | Commit trên `develop`, lên `main` qua PR #26 | — |

**Tổng kết ngày:** F05 chạy eval live qua cùng luồng Gateway.

---

## 2026-11-28

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| hoangtukhoi | Guardrail prompt injection, mở rộng che PII (SĐT, CCCD, thẻ), rate limit theo app | ✅ Done | `3c1ad54`, merge vào `develop` và `main` | — |

**Tổng kết ngày:** Gateway có thêm lớp an toàn và giới hạn request.

---

## 2026-11-29

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| vugialinh905-wq | Fallback theo loại lỗi `fallback_on` | ✅ Done | PR #27 | — |
| vugialinh905-wq | Cảnh báo lệch fingerprint runtime | ✅ Done | PR #28 | — |
| vugialinh905-wq | Rate limit dùng chung qua Redis | ✅ Done | PR #29 | — |
| vugialinh905-wq | Spec cache phản hồi Gateway | ✅ Done | PR #30 | — |
| bububu051-ui | Cache phản hồi theo policy ứng dụng | ✅ Done | PR #31 | — |
| bububu051-ui | Ghi quyết định 29/11, đồng bộ tài liệu ngữ cảnh | ✅ Done | PR #32 | — |
| bububu051-ui | Classifier v4, D08 quality lên Overview, hồi quy held-out v18 | 🔄 WIP | PR #33; held-out v1 không đạt vì Fixed Gemini lỗi 12–13/60 | — |
| bububu051-ui | Đọc và hiển thị biên Pareto từ báo cáo benchmark | ✅ Done | PR #34 | — |

**Tổng kết ngày:** Nhóm chốt cấu hình F01 production (trần 0,01 USD/request, classifier GPT‑5.4 nano prompt v4), D08 và phạm vi cache/Pareto.

---

## 2026-11-30

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Tách ca chấm 0 điểm khỏi lỗi thực thi, ghi duyệt UI Pareto và cache | ✅ Done | PR #33, PR #34 | — |
| bububu051-ui | Đưa chi phí classifier vào trace F04 | ✅ Done | PR #35 | — |
| bububu051-ui | Dọn sau review: httpx2, Langfuse cho cache hit, quality theo D08 | ✅ Done | PR #37 | — |
| bububu051-ui | Mã lỗi từng lượt gọi, giãn cách request, file tiến độ bền vững | ✅ Done | PR #36 | — |
| bububu051-ui | Held-out v2 cho `policy_v18` | ✅ Done | PASS, `eligible_for_production=true`, hiệu lực đến 07/12/2026 | — |

**Tổng kết ngày:** Held-out v2 đạt PASS: router 59/60, đối chứng 59/60, 0 vi phạm an toàn, tổng phí 0,017 USD. Router đưa cả 60 ca sang GPT‑5.4 mini, nên classifier cần được chẩn đoán trước khi tối ưu chi phí.

---

## 2026-12-01

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| hoangtukhoi | Đồng bộ bảo mật F02 với `develop` | ✅ Done | PR #50 | — |
| bububu051-ui | Ghi xác minh kích hoạt v18, chẩn đoán timeout classifier, hướng dẫn dev F01, nghiệm thu quyền Quality F04 | ✅ Done | PR #44, #45, #46, #47 | — |
| bububu051-ui | Chi phí từng phần của classifier (F04), đếm tiến độ hồi quy một lượt (F05) | ✅ Done | PR #48, #51 | — |
| bububu051-ui, devouring-blade | Đối chiếu bằng chứng nghiên cứu classifier F01 | ✅ Done | PR #52 | — |
| bububu051-ui | Chuỗi eval Router v2: bộ Clean v2, G-Core, ma trận dev, quét ngưỡng, learned router, RouterBench replay, held-out final | ✅ Done | PR #53, #54, #55, #56, #57, #58, #59, #60 | — |
| vugialinh905-wq | Heartbeat run F05, cờ an toàn trong trace F04, giá model cho ca so sánh chi phí, vá `cross-spawn` | ✅ Done | PR #61, #62, #63, #64 | — |
| bububu051-ui | F01: mở rộng PII, khôi phục PII theo request, fallback 401/403, circuit breaker, fault injection, cờ injection trong trace, fixture provider cho preview | ✅ Done | PR #49, #81, #82, #83, #84, #88, #90 | — |
| bububu051-ui | Release: gỡ chat prototype, hợp đồng duyệt kích hoạt F03, cấu hình Render, chốt G-Core trong PRD G1 v0.2 | ✅ Done | PR #80, #85, #86, #87 | — |
| bububu051-ui | Chuẩn bị benchmark router công khai; trang chủ chuyển sang đăng nhập | ✅ Done | PR #89; commit `9facb3b` | — |

**Tổng kết ngày:** `okuminhphen` merge 32 PR vào `develop`, phần lớn là chuỗi eval Router v2 và các sửa F01 về PII, fallback và độ tin cậy.

---

## 2026-12-02

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Router v2 trên dev Clean v2, ứng viên model mạnh, kết quả cuối, chuẩn bị và vận hành held-out, kết quả held-out | ✅ Done | PR #91, #92, #93, #94, #95, #96 | — |
| bububu051-ui | Policy demo, tương thích Groq GPT-OSS | ✅ Done | PR #97, #103 | — |
| vugialinh905-wq | Classifier độ khó trên RouterBench | ✅ Done | PR #98 | — |

---

## 2026-12-03

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Safety-4, quyền egress theo app, cổng Global Policy, benchmark bảo mật | ✅ Done | commit `4e3081e`; PR #109, #110 | — |
| bububu051-ui | Đề xuất F01 sau Demo Day, editor policy F03 đơn giản, README Guardrails & Reliability | ✅ Done | PR #99, #100, #102 | — |
| bububu051-ui, okuminhphen | Router pair 2 và bằng chứng G-Core lượt 2 | ✅ Done | PR #101 | — |
| bububu051-ui | Baseline BIPIA, chỉ số held-out trên Policies, bằng chứng policy v20, phụ lục G-Core | ✅ Done | PR #104, #105, #106, #111 | — |
| bububu051-ui | Gắn scope global cho hồi quy live của Global Policy | ✅ Done | commit `bcac9b2` | — |

---

## 2026-12-04

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Liên kết bằng chứng Safety 009, đồng bộ PRD và kiến trúc 009 | ✅ Done | PR #112, #120 | — |
| bububu051-ui | Classifier Luna, Groq GPT-OSS reasoning mức thấp, đề xuất policy theo app | ✅ Done | PR #114, #116, #117 | — |

---

## 2026-12-05

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Bằng chứng runtime policy v21, v23 và Global v24 | ✅ Done | PR #115, #118, #123, #124 | — |
| bububu051-ui | Báo cáo G3 (Evaluation, Guardrails, Reliability, Cost & Performance) | ✅ Done | PR #119 | — |
| bububu051-ui | Compose EC2 và job nền | ✅ Done | PR #121 | — |
| vugialinh905-wq | Làm mới giao diện dashboard G1 | ✅ Done | PR #122 | — |
| bububu051-ui | Sửa chat Policy Advisor, chọn policy cho Evaluation | ✅ Done | PR #125, #127 | — |

---

## 2026-12-06

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Tách Routing Policy và Guardrail Policy, thêm Dynamic Jev smart routing | ✅ Done | commit `fc4cb6c`, `31d1bba` | — |
| vugialinh905-wq, bububu051-ui | Tách menu Routing Policy và Guardrail Policy | ✅ Done | merge `3cc5520` | — |
| bububu051-ui | Bộ chạy benchmark công khai Jev và báo cáo MMLU-Pro live | ✅ Done | commit `cfeea31` | — |
| bububu051-ui | Chỉ còn định tuyến Jev, gộp bộ chọn model, gỡ `/evaluations`, cập nhật tài liệu | ✅ Done | commit `92735b8`, `66fff80` | — |
| bububu051-ui | Cập nhật hồ sơ G3 theo Jev, gỡ mục hồi quy policy và held-out Router v2, bảng phản hồi người dùng thử | ✅ Done | commit `ae10f07`, `4e7bdc3`, `2fb572e` | — |

**Tổng kết ngày:** Lõi định tuyến `model=auto` chuyển sang Dynamic Jev theo quyết định của nhóm trưởng (bububu051-ui), vì chi phí thấp và logic chọn model linh hoạt. Kích hoạt policy bỏ cổng hồi quy, Platform Admin kích hoạt trực tiếp có xác nhận và lý do audit. Chi tiết và nhận xét ở JOURNAL tuần 4.

---

## 2026-12-07

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Benchmark live MATH-500 dev và HumanEval+ | ✅ Done | commit `f4a965d` | — |
| bububu051-ui | Sửa hồi quy routing policy và Gateway, bật cache cho định tuyến Jev | ✅ Done | commit `baf8d8b`, `de3510e` | — |
| bububu051-ui | Cập nhật phản hồi khảo sát VinHub | ✅ Done | commit `bc25ad5` | — |

---

## 2026-12-08

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Mô phỏng trace định lượng, biên Pareto, định vị lỗi 6 giai đoạn | ✅ Done | commit `30b2012` | — |
| bububu051-ui | TanStack Query, phân trang và drawer mở rộng trên dashboard | ✅ Done | commit `5c75f6e` | — |
| bububu051-ui | Nhận diện tham số không hỗ trợ và message tool của OpenAI SDK, hiện giới hạn Gateway ở tab Integration | ✅ Done | PR #131 | — |
| bububu051-ui | Prompt giao việc xử lý phản hồi mentor 07/12 | ✅ Done | commit `2535ca7` | — |
| bububu051-ui | Trần input và chi phí theo routing policy trong Gateway và editor policy | ✅ Done | PR #132 | — |
| bububu051-ui | Dọn cấu hình triển khai cũ (Caddy, Render) và mã client không còn dùng | ✅ Done | PR #139 | — |
| bububu051-ui | Sửa bốn test PostgreSQL đang lỗi trên `develop` | ✅ Done | PR #140 | — |
| hoangtukhoi | Mẫu tích hợp dùng `GATEWAY_PUBLIC_BASE_URL` thay vì Host của request (F02-05) | 🔄 WIP | PR #133 | — |
| hoangtukhoi | Đưa test benchmark Jev vào bước `tests` của `check_local.py`, đo coverage `src/` | 🔄 WIP | PR #134 | — |
| hoangtukhoi | README theo định tuyến Jev, bổ sung nhật ký và worklog | 🔄 WIP | PR #135 | — |

---

## 2026-12-09

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Sửa deadlock khi làm mới metadata model F03 | ✅ Done | PR #141 | — |
| vugialinh905-wq | Che PII trước khi gửi sang Jev, fail-closed khi bản che còn PII | ✅ Done | PR #136 | — |
| vugialinh905-wq | `NO_ROUTE` nêu lý do loại từng model và cách xử lý | ✅ Done | PR #137 | — |
| vugialinh905-wq | "Lý do chọn" đọc được, cảnh báo khi dùng model dự phòng | ✅ Done | PR #138 | — |
| okuminhphen | Sửa theo review mentor 08/12: `safety-5`, lý do kích hoạt đọc được, trách nhiệm khi định tuyến sai, bằng chứng G3, lệnh chạy thử sau khi tạo key | ✅ Done | PR #142 vào `main` | — |
| okuminhphen | Đồng bộ `main` về `develop` | ✅ Done | PR #143 | — |

**Tổng kết ngày:** Ba lỗi mentor nêu ngày 07/12 (PII sang Jev, `NO_ROUTE` khó hiểu, hạ cấp âm thầm) đã có bản sửa trên `develop`.

---

## 2026-12-10

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| Huy Kien | Router IRT v3 thay Jev: hiệu chỉnh isotonic, một bộ dữ liệu 3.865 request, 5 chế độ theo quy tắc `P − λ × giá`, tính lại tiền theo token vào/ra | ✅ Done | commit `ee9b1db`, `8208c4e`, `86efe7d`, `080c463` | — |
| bububu051-ui | Gateway chạy router IRT v3, dự phòng khi hãng hết số dư, nhãn IRT trên dashboard, catalog chỉ còn model của router (migration 027, 028) | ✅ Done | commit `6cd4bac`, `624d0b9`, `1835d96` | — |
| bububu051-ui | Claude không còn trả rỗng; phản hồi rỗng thì thử model kế tiếp | ✅ Done | commit `0b50bb6` | — |
| okuminhphen | README, sơ đồ kiến trúc, báo cáo G3 và nhãn dashboard theo router IRT; ADR 001 | ✅ Done | nhánh `docs/irt-router-sync` | — |

**Tổng kết ngày:** Router IRT v3 tự host thay Jev trên `main`. Bản live lên `0b50bb6` cùng ngày; router IRT chạy trên một máy riêng nối qua SSH tunnel vì máy t3.small 2 GB không đủ RAM. Server còn thiếu key của ba hãng và policy mới.

---

## 2026-12-11

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| okuminhphen | Đổi nhận diện sản phẩm sang VinHub, cập nhật form provider 6 hãng và PRD G1 v0.3 | ✅ Done | commit `0b2959f`, `4a840f1`, `ab73ebc` | — |
| bububu051-ui | Làm mới lịch sử phiên bản routing policy sau khi lưu draft, đơn giản hóa điều khiển policy & lý do audit | ✅ Done | commit `0e66f04`, `14d20b0`, `287ee6f` | — |
| Huy Kien | Chuẩn bị bộ pitch deck & PDF thuyết trình VinHub | ✅ Done | commit `b9b9cd1` (trên `develop`) | — |

---

## 2026-12-12

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| okuminhphen | Hoàn thiện AI logs 5 tình huống qua router IRT v3, chuyển Live URL sang `c5-app-t135.vinhub.duckdns.org`, khôi phục luật lý do kích hoạt đọc được | ✅ Done | commit `9ccea3c`, `fd5707d`, `ccccdb9` | — |
| bububu051-ui | Guardrail Advisor đề xuất draft, onboarding spotlight, đơn giản hóa form catalog | ✅ Done | commit `9376ae5`, `91bcb57`, `5f5803f` | — |

---

## 2026-12-13

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| Huy Kien | Giải thích IRT từng bước và điền cột độ trễ ước tính cho bảng kết quả v3 | ✅ Done | commit `1da59ba`, `46bf147`, `adef4bb` | — |
| bububu051-ui | Làm mới toàn bộ giao diện dashboard VinHub theo phong cách LiteLLM (sidebar thu gọn, KPI sparkline, drawer, Dark/Light) và đẩy lên `develop` & `main` | ✅ Done | commit `86bf654`, `833012e` | — |

---

## 2026-12-14

| Member | Task | Status | Output | Time |
|--------|------|--------|--------|------|
| bububu051-ui | Xử lý phản hồi Launch Review 13/12: sửa lỗi URL tương đối Request Traces (`L135-202`), trang `/privacy` (`L135-157`), log lỗi router + `/health/router` & `commit_sha` (`L135-22`), đưa `router/tests` vào CI (`L135-23`), log lỗi metadata (`L135-15`), cập nhật `ARCHITECTURE.md`, bảng đối thủ, `PRD.md`, `README.md`, `JOURNAL.md`, `WORKLOG.md`, dọn file golden mẫu | ✅ Done | commit trên `develop` & `main` | — |

---

<!-- Format: copy block trên cho mỗi ngày làm việc -->
