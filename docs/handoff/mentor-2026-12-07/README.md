# Prompt giao việc xử lý phản hồi mentor 07/12

Tài liệu tạm thời. Xóa cả thư mục này khi các PR dưới đây đã merge.

Mỗi file là một prompt tự đủ ngữ cảnh: mở Claude Code tại repo trên máy bạn và dán toàn bộ nội dung file vào. Mỗi prompt tạo đúng một PR vào `develop`.

GitHub Actions của repo hiện không chạy. Kết quả `python scripts/check_local.py` trên máy là cổng kiểm trước khi merge; người review tự chạy lại trên nhánh của PR.

## Linh: làm nối tiếp, Kiên review

Ba việc cùng sửa `src/services/gateway.py`, `src/services/smart_routing/` và `RoutingDecisionPanel.tsx`. Chỉ bắt đầu việc sau khi PR trước đã merge.

| Thứ tự | Prompt | Nhánh |
| --- | --- | --- |
| 1 | [Che PII trước khi gửi sang Jev (P0)](f01-jev-pii-mask-claude-prompt.md) | `fix/f01-jev-pii-mask` |
| 2 | [`NO_ROUTE` nêu lý do và cách sửa](f01-no-route-message-claude-prompt.md) | `fix/f01-no-route-message` |
| 3 | ["Lý do chọn" đọc được, báo rõ khi dùng model dự phòng](f01-routing-reason-claude-prompt.md) | `fix/f01-routing-reason` |

## Hoàng: làm song song, Phụng review

Ba việc không đụng file của nhau và không đụng chuỗi của Linh.

| Prompt | Nhánh |
| --- | --- |
| [Mẫu code tích hợp dùng URL công khai HTTPS (P1)](f02-integration-public-url-claude-prompt.md) | `fix/f02-integration-public-url` |
| [README theo Jev, Live URL, nhật ký và worklog](docs-readme-jev-live-url-claude-prompt.md) | `docs/readme-jev-live-url` |
| [Đưa test benchmark vào bộ kiểm tra local và đo coverage](local-checks-eval-tests-coverage-claude-prompt.md) | `chore/eval-tests-coverage` |

Thứ tự ưu tiên của Hoàng là từ trên xuống.

## Chưa giao

- PRD theo Jev: chờ nhóm trả lời các câu hỏi của mentor về quyết định chuyển sang Jev.
- Lý do kích hoạt policy và cổng hồi quy (F03): chờ chốt giữ hay bỏ cổng.
- Số liệu G3 so với Fixed-cheap và kết quả held-out cùng miền.
