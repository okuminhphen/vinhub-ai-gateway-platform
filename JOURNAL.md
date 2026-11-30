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

<!-- Tiếp tục copy block trên cho Week 5, 6 -->
