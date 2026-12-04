# Checklist triển khai tối ưu routing policy theo app

Mỗi đầu việc kết thúc bằng một hành vi chạy được qua cổng phù hợp. Bắt đầu với fixture và app pilot. [Kế hoạch và các quyết định cần chốt](plan.md)

## Mốc A · Chốt đặc tả

- [ ] **T01 · Cập nhật spec FR-011 và hợp đồng chủ sở hữu** · Không phụ thuộc · M
  - **Phạm vi** Mở feature Spec Kit theo quy ước repo. Liên kết FR-011 với F01, F03, F04 và F05. Ghi luồng chatbot, worker, proposal, A/B, cảnh báo và preference.
  - **Xong khi** Chốt tiêu chí đủ dữ liệu, hành động Admin được phép, cửa sổ lưu và nội dung được gửi ngoài. Ghi rõ điều kiện bật live A/B và bộ mặc định pilot.
  - **Kiểm** Đối chiếu AIP-01, PRD G1, đặc tả an toàn F01/F03, F05 và `docs/Contracts.md`. Chạy `python scripts/check_local.py --only docs`.

## Mốc B · Phân tích một app và duyệt draft

- [ ] **T02 · Lưu và đọc preference theo app** · Sau T01 · M
  - **Phạm vi** Migration PostgreSQL, service đọc và cập nhật có xác thực, audit version và kiểm tra đồng thời.
  - **Xong khi** App A và B có giá trị riêng. Admin cập nhật dựa trên version đang xem. Một profile lưu được trần cứng và ưu tiên mềm đã chốt.
  - **Kiểm** Integration test PostgreSQL gồm hai app, truy cập sai quyền, cập nhật chồng nhau và đọc lại sau khi khởi động.

- [ ] **T03 · Lưu proposal tối ưu có bằng chứng** · Sau T01, T02 · M
  - **Phạm vi** Mang phần đã có tại `0b4c15b` sang nhánh triển khai sau khi đối chiếu `develop`. Bổ sung kho proposal, diff và truy vấn danh sách/detail có phân quyền.
  - **Xong khi** Fixture v20 → v21 tạo đúng một đề xuất thay fallback hard với đúng app, base version/hash, preference version, nguồn và độ phủ. Thiếu dữ liệu trả lý do. Bên gọi thấy đúng một proposal khi retry cùng tín hiệu.
  - **Kiểm** Unit test ngân sách, dấu hiệu 429/timeout, trace sai app hoặc version, chất lượng chưa đo. Integration test chống trùng, phạm vi, và API trả về đúng số liệu.

- [ ] **T04 · Duyệt đề xuất để tạo draft từ Policies** · Sau T03 · M
  - **Phạm vi** Nối bảng trước/sau và hai hành động tạo draft hoặc bỏ qua vào màn Policies. API kiểm lại snapshot, catalog và điều kiện hiện hành trong giao dịch.
  - **Xong khi** Một quyết định sinh đúng một draft hoặc một bản ghi bỏ qua. Base đổi thì báo đề xuất cũ. Ghi actor, lý do và liên kết đến proposal trong audit.
  - **Kiểm** Test retry đồng thời, policy đổi trong lúc mở review, role và đường bỏ qua. Duyệt preview theo `client/AGENTS.md` và thử luồng trên browser.

- [ ] **T05 · Chạy bộ phân tích mỗi 24 giờ** · Sau T03 · M
  - **Phạm vi** Entrypoint worker, lịch chạy và khóa theo app/kỳ. Cấu hình app tham gia pilot và hiển thị lý do bỏ qua trong nội bộ.
  - **Xong khi** Hai worker cùng đọc một kỳ chỉ tạo một kết quả. Lượt chạy lỗi có thể retry. Worker gọi cùng service với API đề xuất và chạy được khi LLM chưa cấu hình.
  - **Kiểm** Giả lập đồng hồ, hai worker, lỗi giữa claim và lưu, đề xuất đang mở và không đủ mẫu. Kiểm bộ đếm gọi LLM bằng 0.

**Checkpoint B** — Admin đọc được proposal PhungAPP có trace, tạo draft hoặc bỏ qua, và nhìn thấy kết quả worker sau khi chạy lại.

## Mốc C · Chatbot có tool calling và ngữ cảnh

- [ ] **T06 · Chat tối ưu policy đang chạy** · Sau T03, T04 · M
  - **Phạm vi** Phiên chat trong Policies, công cụ đọc app/policy, metrics và proposal. Renderer lấy diff từ snapshot có cấu trúc.
  - **Xong khi** Lời nhắc “Tối ưu policy hiện tại cho tôi” trả thẻ trước/sau có trace và trạng thái validate. Hỏi tiếp “vì sao không dùng mini?” giữ đúng proposal. Backend áp giới hạn số vòng gọi tool và thời gian chờ.
  - **Kiểm** LLM giả lập gọi các tool theo hai thứ tự, thử lỗi provider, hỏi app ngoài scope và bật nhiều phiên. Kiểm UI với metadata gốc và câu giải thích có nguồn.

- [ ] **T07 · Đề xuất policy khi tạo mới** · Sau T02, T06 · M
  - **Phạm vi** Service chọn cấu hình từ mẫu, catalog và benchmark đã phép. Thêm công cụ kiểm tra candidate và xử lý khi app thiếu lịch sử.
  - **Xong khi** App mới ra candidate được validate hoặc yêu cầu đúng preference còn thiếu. App kế thừa Global Policy ghi rõ nguồn tham chiếu và draft chỉ áp dụng cho app được chọn. Thẻ tách số đo thực khỏi kỳ vọng.
  - **Kiểm** Fixture app mới hoàn toàn, app kế thừa global, model disabled, policy mẫu không hợp lệ và báo cáo benchmark cũ.

- [ ] **T08 · Ghim đề xuất trong chat và lưu preference có xác nhận** · Sau T02, T06 · M
  - **Phạm vi** Quản lý lịch sử chat ngắn hạn, đề xuất đang xem, quyền theo Admin/app, TTL và thao tác lưu preference.
  - **Xong khi** Hỏi nhiều lượt vẫn giữ đúng window và proposal. Đổi app tách ngữ cảnh. Một yêu cầu trong chat chỉ thành preference lâu dài sau thao tác lưu của Admin.
  - **Kiểm** Test phiên khác app hoặc khác người dùng, cache/memory hết hiệu lực, stale policy, xóa phiên và retry lưu preference.

**Checkpoint C** — Hai prompt mẫu trả được kết quả trên Policies. Thao tác duyệt yêu cầu tài khoản Admin.

## Mốc D · A/B định tuyến và vòng phản hồi

- [ ] **T09 · Chốt và duyệt cấu hình thử nghiệm** · Sau T01, T04 · M
  - **Phạm vi** Kho experiment và manifest bất biến cho A/B, API bắt đầu/dừng, liên kết gate evidence và actor.
  - **Xong khi** App có tối đa một thử đang chạy. Hiện và lưu scope, tỷ lệ, cap, deadline, snapshot và fingerprint. Ý định bật live yêu cầu evidence đạt đúng snapshot và quyền đã chốt.
  - **Kiểm** Test sai app/hash, thiếu gate, gate hết hạn, hai request bắt đầu đồng thời và dừng lặp.

- [ ] **T10 · Gán nhánh tại Gateway và ghi trace** · Sau T09 · M
  - **Phạm vi** Chọn nhánh trước dispatch, ghi experiment ID và biến thể vào F04, áp dụng egress/guardrail và namespace cache theo snapshot.
  - **Xong khi** Cùng đơn vị phân nhóm giữ một nhánh. Request có đúng một snapshot, retry/fallback được tính vào cùng nhánh. Khi dừng cấp B, request đang xử lý giữ snapshot đã chọn.
  - **Kiểm** Unit test tính ổn định, split biên và assignment ngoài scope. Integration test app A/B, cache giữa nhánh, trace lỗi và không có lượt provider lặp do A/B. So p95 Gateway khi bật và tắt trong fixture.

- [ ] **T11 · Tính kết quả A/B và dừng theo guardrail** · Sau T10 · M
  - **Phạm vi** Tổng hợp dashboard theo nhánh, kiểm cỡ mẫu, tỷ lệ gán, độ phủ dữ liệu và giới hạn ngân sách thử.
  - **Xong khi** Dashboard có sample count, cost, p95, lỗi và quality có nguồn. Thiếu mẫu hoặc lệch tỷ lệ thì ghi chưa kết luận. Kịch bản vượt cap ngừng cấp B theo cơ chế đã chốt.
  - **Kiểm** Fixture có nhánh lỗi, đủ mẫu, SRM và thiếu cost. Test ngừng B khi đạt điều kiện dừng, nhánh A tiếp tục phục vụ.

- [ ] **T12 · Kích hoạt theo F03 và đo vòng tiếp theo** · Sau T05, T11 · M
  - **Phạm vi** Dẫn Admin từ báo cáo A/B về cổng kích hoạt F03. Gắn activation và kết quả thử vào vòng phân tích sau.
  - **Xong khi** Không có tự kích hoạt. Admin chọn version có bằng chứng phù hợp và audit ghi kết quả. Lượt định kỳ sau biết số liệu nào thuộc trước và sau khi kích hoạt.
  - **Kiểm** Hai kịch bản Admin áp dụng/bỏ qua, gate hết hiệu lực sau thử nghiệm, runtime drift và app khác không chịu tác động.

**Checkpoint D** — Demo A/B hoàn tất trên fixture từ hai snapshot đã ghim, dừng được nhánh B và có bằng chứng đưa vào vòng phân tích sau.

## Mốc E · Cảnh báo và bàn giao

- [ ] **T13 · Ghi hàng đợi gửi cảnh báo ngân sách** · Sau T01 · M
  - **Phạm vi** Tái dùng sự kiện từ F04. Lưu trạng thái gửi, khoá khử trùng, cooldown và phạm vi kênh theo app.
  - **Xong khi** Cùng sự kiện và kênh chỉ tạo một hàng chờ. Cảnh báo số liệu thiếu hiển thị riêng. Hai tiến trình có thể chạy restart mà sự kiện vẫn đọc được.
  - **Kiểm** Integration test vượt ngưỡng, lặp kỳ, lỗi giao dịch giữa lúc ghi sự kiện và hàng chờ, truy cập ngoài app.

- [ ] **T14 · Gửi email và Slack bằng worker** · Sau T13 · M
  - **Phạm vi** Hai adapter với config kênh do Admin duyệt, timeout, retry, nội dung metadata và link dashboard. Hiển thị trạng thái gửi.
  - **Xong khi** Hai kênh gửi được qua adapter giả lập, lỗi tạm retry đúng lịch và lỗi hẳn hiển thị được. Tham chiếu bí mật đứng ngoài message, API trả về và log.
  - **Kiểm** Fake SMTP/email transport và mock Slack, test 429/5xx, cooldown và timeout khi chưa nhận xác nhận gửi. Gửi thật chỉ đến đích được cấu hình cho thử nghiệm.

- [ ] **T15 · Nghiệm thu và bàn giao** · Sau T07, T08, T12, T14 · M
  - **Phạm vi** Demo một app từ chatbot hoặc worker đến proposal, draft, hồi quy, A/B, cảnh báo, xác nhận Admin và vòng phân tích sau.
  - **Xong khi** Có trace, báo cáo, quyết định Admin, hạn hiệu lực, chi phí demo và danh sách giới hạn. Phân biệt nghiệm thu fixture với nghiệm thu live.
  - **Kiểm** Chạy `python -m pytest tests/ -v`, `python scripts/check_local.py --only lint,docs`, `npm run lint` và `npm run build` trong `client/`, rồi kiểm tra browser và ghi kết quả ở validation của feature.
