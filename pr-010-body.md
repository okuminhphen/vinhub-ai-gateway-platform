## Tóm tắt

Thêm phần mở rộng FR-011 của AIP-01 cho từng ứng dụng, theo [spec 010](specs/010-app-policy-optimization/spec.md):

- **Policy Advisor (F05):** đề xuất đổi fallback từ metrics lịch sử. Có chatbot dùng tool và job phân tích mỗi 24 giờ, job này không gọi LLM.
- **HITL (F03):** Admin chọn tạo draft hoặc bỏ qua đề xuất. Kích hoạt vẫn cần hồi quy held-out đạt và Admin xác nhận như hiện nay.
- **Preference theo app:** lưu theo version, chỉ có hiệu lực khi Admin xác nhận.
- **A/B định tuyến (F01/F05):** gán nhánh ổn định tại Gateway, giới hạn chi phí cho nhánh B, dừng B khi chạm ngưỡng an toàn, báo cáo theo từng nhánh.
- **Cảnh báo vượt ngân sách qua email/Slack (F04):** dùng hàng đợi gửi, chống gửi trùng, thử lại có giới hạn, ghi trạng thái từng kênh.

Migration mới: `017`–`020`. Không sửa migration cũ.

## Review

Đã review và sửa 10 điểm (R1–R10), mỗi điểm một commit:

- Đề xuất cũ đóng được và không còn chặn đề xuất mới.
- Không tạo đề xuất khi app đang có draft chờ duyệt.
- Chặn A/B live thiếu số Gateway key.
- Tool lỗi không làm hỏng phiên chat.
- Nhánh A của A/B không còn khóa dòng experiment.
- Trace F04 được ghi trước khi đối soát chi phí A/B.
- Có job dọn khoản đặt trước bị treo.
- Phân tích chỉ lấy khóa ghi ngắn khi lưu; đề xuất trùng được ghi `skipped`.
- Prompt Advisor chuyển sang `prompts/policy_advisor.md`.

Chi tiết trong [validation.md](specs/010-app-policy-optimization/validation.md).

## Kiểm tra

- `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 và Redis: **1.432 passed, 1 skipped** (benchmark cache Q9 tùy chọn).
- `scripts/check_local.py` đạt. Bước audit cần `PYTHONUTF8=1` trên Windows.
- `npm run lint`, `npm run build`, `npm run test:routes`, `npm run test:evaluations` đạt.

## Giới hạn đã biết

- **A/B live cần nhiều Gateway key:** tối thiểu 60 key khi chia 50%, và không tạo được khi chia 10% vì cần 300 key, vượt giới hạn 100. App thông thường chỉ dùng được A/B ở chế độ fixture.
- **Latency khi bật A/B (đo local, provider giả):**

  | Bài đo | A/B tắt, p50 / p95 | A/B bật, p50 / p95 |
  | --- | ---: | ---: |
  | Tuần tự | 112 / 145 ms | 148 / 209 ms |
  | 20 request đồng thời | 464 / 471 ms | 557 / 657 ms |

  Phần tăng thêm nhiều khả năng do mỗi request có A/B mở thêm kết nối PostgreSQL, chưa dùng pool. Pool kết nối là việc sau.
- **Khoản đặt trước không rõ usage** vẫn được tính vào trần chi phí, nên thử nghiệm có thể dừng sớm. Báo cáo A/B có hiển thị số khoản này.
- **Chưa kiểm chứng:** gửi email/Slack tới đích thật, A/B trên traffic thật.
- **Chatbot trả câu soạn sẵn theo kết quả tool,** không dùng nội dung LLM trả về.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
