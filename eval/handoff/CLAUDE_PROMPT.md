Lỗi thời từ 04/12/2026. Không dùng để giao việc mới; xem hiện trạng ở [README.md](README.md#hiện-trạng-04122026) cùng thư mục.

# Prompt giao Claude Opus

```text
Bạn tiếp quản phần eval classifier và routing của P-135, đề AIP-01. Bắt đầu từ develop mới nhất. Đọc CLAUDE.md, AGENTS.md và eval/handoff/README.md cùng evidence được dẫn. Đọc đặc tả F01/F05 và kiểm tra code/test tương ứng trước khi sửa.

Mục tiêu là kiểm tra trên dữ liệu độc lập xem classifier nào cho trade-off tốt nhất theo thứ tự chất lượng > chi phí > độ trễ. Dùng GPT-5.4 nano v1 làm baseline. So Qwen 3.8 27B và Gemini 3.5 Flash-Lite khi tài khoản gọi được. Classifier trả task_type, difficulty, confidence. Policy của app chọn model_id từ catalog doanh nghiệp rồi LiteLLM thực thi. Trình bày gán nhãn classifier, chất lượng chọn tuyến và chất lượng end-to-end thành ba chỉ số riêng.

Triển khai và chạy harness dùng lại được. Chọn khoảng 300–500 câu public có nguồn, revision, tiêu chí chọn, input hash và nhóm tác vụ. Khóa manifest trước khi đo, tách nhóm đã dùng để tinh chỉnh và báo riêng bộ IT Helpdesk, CSKH và tool call. RouterBench dùng cho replay trên cặp model lịch sử. Arena 55K dùng cho độ đồng ý với người dùng ở các cặp khớp model, báo riêng phiếu hòa. Đối với fleet hiện tại, chạy mỗi model trả lời một lần cho mỗi case qua LiteLLM, lưu ma trận đã chấm rồi tái sử dụng cho tất cả classifier. Nếu model, tài khoản hoặc quota chặn một phép đo, lưu lỗi và coverage thực tế, thử phục hồi có giới hạn và hoàn tất các phần độc lập.

So cùng case IDs, prompt v1, timeout, policy và phiên bản model. Có đối chứng fixed-cheap, fixed-strong, rules-only và oracle. Báo route pass, exact label khi có nhãn, lỗi và fallback, ca strong-only bị bỏ lỡ, p50/p95 và phí tách classifier/generator/tổng. Phân tích theo nhóm và ghi khoảng tin cậy theo cặp. Với ứng viên dẫn đầu, chạy end-to-end trên tập chưa dùng để chỉnh rồi đưa ra đề xuất dựa trên ngưỡng chất lượng. Khi kết quả chưa tách được các ứng viên, ghi rõ bằng chứng còn thiếu.

Tuân thủ app scope, che PII, giữ key và raw trace khỏi Git. Các thay đổi cấu hình production đi qua F05 regression và Admin HITL. Chạy kiểm thử theo AGENTS.md, lưu đường dẫn báo cáo và manifest, tóm tắt kết quả đã xác minh cùng bước tiếp theo.
```
