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

<!-- Format: copy block trên cho mỗi ngày làm việc -->
