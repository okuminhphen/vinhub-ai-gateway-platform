# Phase 1 · Quickstart nghiệm thu

Chạy fixture trên PostgreSQL cô lập trước khi bật thử nghiệm hoặc gửi cảnh báo cho app thật. [Tasks](tasks.md) · [Hợp đồng](contracts/api-and-tools.md)

## 1. Chuẩn bị

- Từ gốc worktree, cài Python 3.11, Node.js và dependency theo hướng dẫn repo. Dùng cấu hình test với kho nghiệp vụ cô lập. Khi chạy toàn bộ suite PostgreSQL, đặt `P135_TEST_POSTGRES_URL` trỏ tới DB loopback tên `p135_test`. Preview G1 chạy thủ công dùng DB riêng `p135_acceptance`. Đặt `P135_TEST_REDIS_URL` tới Redis dành cho fixture.
- Seed hai app với quyền khác nhau, một app tối ưu có dấu vết như PhungAPP v20 và một app dùng để test bootstrap hoặc cách ly. Seed tài khoản Platform Admin, phiên AI Engineer, catalog fixture và held-out evidence giả lập. Fake LLM, provider routing, Slack và email. Chuẩn bị cờ bật runner fixture và test clock.
- Mở backend và dashboard theo [hướng dẫn local của repo](../../README.md). Trên Windows, có thể gọi lệnh bằng Python trong venv và `npm.cmd` nếu PowerShell chặn npm script.

```powershell
python -m pytest tests/ -v
python scripts/check_local.py --only lint,docs
npm --prefix client run lint
npm --prefix client run build
```

Các file test mới được liệt kê trong [tasks.md](tasks.md). Lệnh test không cần token provider thật.

## 2. Chat, memory và HITL

1. Đăng nhập Admin, mở Policies, chọn app có policy v20 fixture. Hỏi “Tối ưu policy hiện tại cho tôi”. Chờ một đề xuất hard fallback từ mini sang OSS, xem bảng trước/sau, số mẫu, lý do ngân sách và mở trace. Hỏi tiếp “Vì sao không dùng mini?” và kiểm đúng context proposal.
2. Đổi sang app chưa có policy riêng. Hỏi “Đề xuất policy khi tạo mới” và kiểm phân biệt chưa có cấu hình với kế thừa Global Policy. Tạm đặt preference trong chat rồi tải lại. App preference chỉ đổi sau thao tác xác nhận lưu. Thử mở lại session từ app hoặc Admin khác và xác nhận bị từ chối.
3. Bấm tạo draft rồi gửi lại cùng quyết định. Kỳ vọng cùng một draft, audit hợp lệ và policy active chưa đổi. Thử bỏ qua, active đổi trong lúc review và actor thiếu quyền. Kiểm cổng chỉ cho kích hoạt khi đúng evidence F05 còn hiệu lực.

## 3. Worker và A/B fixture

1. Với cấu hình kiểm thử, chạy một kỳ worker hai lần hoặc song song. Chạy bằng `python -m src.manage_policy_optimization analyze --application-id app_phung_fixture`. Kỳ vọng một kết quả có hiệu lực và 0 lượt gọi LLM. Đổi đồng hồ sang kỳ sau, seed dữ liệu mới và kiểm vòng phản hồi đọc phiên bản mới.
2. Tạo experiment fixture A/B bằng draft đã validate và evidence. Duyệt thử bằng Admin. Gửi request fixture qua hai đơn vị phân nhóm đã biết. Lặp cùng đơn vị, kiểm arm ổn định, có đúng một policy thực thi và cache bypass nhất quán ở cả hai nhánh.
3. Làm B chạm cap hoặc thay đổi fingerprint trong fixture. Kỳ vọng ngừng nhận B mới và request đang chạy giữ snapshot. Seed một batch lệch tỷ lệ và một batch đủ mẫu. So trạng thái chưa kết luận hoặc đủ bằng chứng, kèm cost/p95/quality và coverage. Lưu thêm đo p50/p95 Gateway A/B bật và tắt trên cùng fixture.

## 4. Cảnh báo

1. Cấu hình ngưỡng F04 và hai endpoint giả, seed chi phí vượt ngưỡng ở cửa sổ đã đóng rồi chạy đánh giá hai lần. Kỳ vọng một alert và một công việc gửi cho mỗi đích được bật.
2. Mock Slack 429 kèm `Retry-After` và lỗi email tạm. Xác minh retry, cooldown và trạng thái từng kênh. Thử timeout không rõ đích đã nhận để kiểm trạng thái `ambiguous`. Đọc message kiểm chỉ chứa app, cửa sổ, ngưỡng, số đo, coverage và link dashboard.

## 5. Gate cho thử thật

Ghi app, actor duyệt, config hash, evidence, thời hạn, traffic unit, tỷ lệ B, cỡ mẫu, giới hạn tuyệt đối và ngưỡng dừng trước live. Kiểm quyền egress và các destination được duyệt, thi hành cổng F03 riêng nếu kích hoạt. Thiếu thông tin thì nghiệm thu fixture và giữ live tắt. Báo rõ lần nào gọi provider thật, gửi thông báo thật hoặc bị skip.


## 6. Demo A/B live theo request

1. Dùng app có policy active A và nằm trong `F05_ROUTING_EXPERIMENT_LIVE_APPS`. Chuẩn bị một draft B chưa từng kích hoạt của chính app đó.
2. Chuẩn bị run held-out cho B với profile `live_f01_v1`. Run phải đạt, đã được duyệt, còn hiệu lực và khớp snapshot B cùng fingerprint của Gateway đang chạy.
3. Vào **Policies**, chọn app, mở **Thử nghiệm routing A/B** → **Tạo thử nghiệm**. Chọn **Live** và **Theo request**, nhập ID run và thông số thử nghiệm. Ví dụ, chọn 50% B nếu phạm vi pilot đã duyệt phù hợp. Bỏ trống danh sách ID key để tất cả key còn hiệu lực của app tham gia. Lưu manifest, nhập lý do rồi bấm **Xác nhận bắt đầu thử** bằng tài khoản Admin.
4. Dùng Gateway key đang hiệu lực của app. Cấp key vào biến môi trường tiến trình `P135_GATEWAY_TEST_KEY` bằng kênh lưu trữ bí mật đang dùng. Ví dụ dưới đây dùng Gateway local cổng 8000. Chỉnh địa chỉ theo instance cô lập.

   ```powershell
   $gatewayUrl = 'http://127.0.0.1:8000'
   $headers = @{ Authorization = "Bearer $env:P135_GATEWAY_TEST_KEY" }
   $body = @{
     model = 'auto'
     messages = @(@{ role = 'user'; content = 'Tóm tắt vòng đời của một chiếc lá trong một câu.' })
   } | ConvertTo-Json -Depth 4
   Invoke-RestMethod -Method Post -Uri "$gatewayUrl/v1/chat/completions" -Headers $headers `
     -ContentType 'application/json' -Body $body | Select-Object id
   ```

5. Về **Thử nghiệm routing A/B** và bấm **Làm mới số liệu**. Xem đơn vị **Theo request**, số mẫu và số liệu từng nhánh. Một key có thể sinh request ở cả hai nhánh. Chênh lệch xuất hiện sau khi đủ mẫu và các điều kiện đo. Playground dùng policy active và không tính vào thử nghiệm.

## 7. Cấu hình vận hành

- Trong **Policies**, chọn app và mở **Ưu tiên đã lưu và lịch phân tích** để xác nhận bật phân tích. Job Compose dò mỗi 15 phút để retry và chốt một kết quả cho mỗi app đã bật trong ngày UTC. Dùng cùng cấu hình F01 với backend khi đánh giá reservation. Chat cần quyền egress của app và cấu hình LLM phân loại. Worker dùng các số liệu và phép tính F01 với 0 lượt gọi LLM.
- **Bootstrap** hiện dùng snapshot global đang có hiệu lực làm mẫu được duyệt. App có policy riêng dùng luồng tối ưu. Khi app chưa có policy hiệu lực hoặc quyền egress chưa được cấp, Advisor hiển thị điều kiện còn thiếu.
- Sau khi Admin chọn đơn vị gán và duyệt phạm vi pilot, opt-in app trong `F05_ROUTING_EXPERIMENT_LIVE_APPS`. Với đơn vị Gateway key, mỗi key thuộc một nhánh và danh sách phải đủ key cho cỡ mẫu yêu cầu. Fixture chỉ start trong môi trường `test`.
- Đích Slack và email được cấu hình qua `F04_ALERT_SLACK_DESTINATIONS` và `F04_ALERT_EMAIL_DESTINATIONS`, mỗi biến là một JSON object từ tham chiếu ngắn đến đích. Email dùng `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT`, `F04_ALERT_SMTP_FROM` và thông tin xác thực SMTP nếu cần. `F04_ALERT_DASHBOARD_URL` nhận địa chỉ HTTPS dashboard để thêm liên kết theo app. Giữ các giá trị trong kho cấu hình server.
- Chạy `python -m scripts.run_f04_jobs evaluate-and-deliver` để đánh giá cửa sổ F04 và lấy tối đa 25 công việc gửi mỗi lần. Render chạy lệnh này theo lịch F04 sẵn có. Chọn app trên Overview để bật các đích được cấp và xem trạng thái gửi.
