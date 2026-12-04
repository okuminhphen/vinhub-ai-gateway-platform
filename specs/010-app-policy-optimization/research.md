# Phase 0 · Quyết định nghiên cứu

## R1 · Chatbot dùng tool calling, lịch định kỳ dùng chung bộ phân tích

- **Quyết định** Dùng luồng chat riêng trong Policies, với client LLM hiện có sau một cổng có thể giả lập. Backend khóa actor/app, kiểm tham số của từng tool, giới hạn ba vòng tool và thời gian chờ cấu hình được. Tool chỉ đọc hoặc chạy bộ tính toán. Dữ liệu LLM trả về chỉ dùng cho phần diễn giải được kiểm nguồn. Bảng trước/sau và số liệu được dựng từ proposal phía server.
- **Lý do** Tool calling phục vụ truy vấn hội thoại theo ngữ cảnh. Rà nền code thấy có factory `ChatOpenAI` và phụ thuộc LangGraph, còn route chat prototype đã được gỡ. Một vòng tool có trạng thái giới hạn đủ cho feature. Đường chạy định kỳ gọi bộ phân tích trực tiếp và giữ chi phí LLM bằng 0.
- **Phương án đã xem xét** Đưa agent vào đường gọi Gateway, phục hồi chat prototype chung hoặc dùng LLM để tính điểm. Các phương án này tăng phạm vi gọi provider, khó đối chiếu phép tính và tạo đường ghi policy mới. [Hướng dẫn workflow và agent](https://www.anthropic.com/research/building-effective-agents#what-are-agents)

## R2 · Tín hiệu lịch sử và lựa chọn policy

- **Quyết định** Tái dùng trace F04 và phép tính reservation F01 từ MVP `0b4c15b`. Phân tích pilot theo app và policy version. Đổi đúng fallback đầu khi thấy timeout thật, request hết tuyến, fallback hiện tại vượt phần chi phí còn lại trong phép tính bảo thủ và ứng viên còn đủ ngân sách/thời gian. Candidate lấy từ snapshot và catalog hợp lệ. Benchmark development dùng để sàng lọc, held-out dùng kiểm định sau khi chốt draft.
- **Lý do** History cho biết kết quả đã quan sát của model và tuyến đã dùng. Thành công của model ở nhóm khác chỉ đủ giúp chọn ứng viên để kiểm thử. Không dự đoán chất lượng hard từ success rate của medium. App chưa có lịch sử lấy mẫu khởi đầu đã duyệt hoặc Global Policy làm tham chiếu, chỉ tạo proposal app khi điều kiện phù hợp. [Dudík, Langford và Li về đánh giá từ dữ liệu đã ghi](https://arxiv.org/abs/1103.4601)
- **Phương án đã xem xét** Tối ưu trực tiếp theo trung bình tổng và tự học trọng số online. Cả hai cần nguồn quality, mức độ bao phủ mô hình và thiết kế thử nghiệm lớn hơn phạm vi pilot.

## R3 · Lượt định kỳ, lưu preference và chống ghi trùng

- **Quyết định** Worker là tiến trình ngoài web server. PostgreSQL giữ khóa app/kỳ UTC, lease theo owner, heartbeat và kết thúc có kiểm owner. Lưu proposal và kết quả phân tích cùng giao dịch xác nhận. Fingerprint proposal gồm app, base hash, preference version, phiên bản quy tắc và diff chuẩn hoá. App preference có version riêng, chat có TTL riêng theo actor/app.
- **Lý do** Mô hình claim và lease của F05 đã có kiểm thử ca chết giữa chừng. Bên chạy lại tiếp tục được mà bản đã mất quyền claim không thể ghi đè. Từ chối trùng qua các kỳ bằng fingerprint đang mở. Nội dung chat không cập nhật preference nếu Admin chưa xác nhận. [Cách PostgreSQL hỗ trợ claim hàng đợi](https://www.postgresql.org/docs/17/sql-select.html)
- **Phương án đã xem xét** Scheduler trong mỗi tiến trình web và thêm broker. PostgreSQL cùng một tiến trình worker đủ cho pilot, tránh chia quyền claim giữa nhiều hệ thống.

## R4 · Tách phê duyệt draft, thử và kích hoạt

- **Quyết định** Duyệt proposal chỉ tạo một draft qua F03. Duyệt live B kiểm quyền app, opt-in, cap, hạn, hash/fingerprint, và resolver F05 ở phạm vi cụ thể trước khi cấp traffic. Tái kiểm trước khi cấp B, kể cả gate hết hạn hoặc bị thu hồi. Sau A/B, dùng activate/rollback F03 và quy tắc second approver hiện có để đổi active.
- **Lý do** Mỗi quyết định có một phạm vi khác nhau. Evidence A/B bổ sung cho quyết định, gate held-out vẫn kiểm đúng ứng viên. Nếu A đổi, B hết hiệu lực hoặc kho reservation lỗi, dùng bộ chọn active hiện tại của F01 và ngừng cấp B. Giữ snapshot đã ghim của request đang chạy. Tái dùng [hợp đồng F03](../../docs/Contracts.md#33-f03--provider-model--routing-policy) và [đặc tả F05](../006-f05-evaluation-optimization/spec.md).
- **Phương án đã xem xét** Đổi active sang B rồi rollback khi vượt ngưỡng. Phương án đó bỏ ranh giới giữa thử nghiệm và kích hoạt, đồng thời có thể đưa traffic trở về snapshot A đã cũ.

## R5 · Phân nhóm, cap và báo cáo A/B

- **Quyết định** Fixture stateless gán bằng request ID. Live mặc định tắt, cần đơn vị phiên hoặc chủ thể giả danh ổn định đã duyệt, hash theo experiment, scope và fingerprint bất biến. Loại explicit-model và traffic ngoài điều kiện trước khi gán. Ghi arm được gán và snapshot/arm thực thi riêng, kể cả lỗi trước dispatch trong luồng thử. Tạm bypass cache ở cả A/B trong pilot và ghi lý do riêng.
- **Lý do** Cache của F01 gắn với version và activation, khiến so A cache nóng với B chưa kích hoạt khó đọc. Gán ổn định hạn chế một phiên chuyển nhánh. Kiểm SRM theo distinct assignment unit, kèm sample, coverage và tỉ lệ không thực thi B. Kết luận khi đạt cỡ mẫu, độ phủ và tiêu chí công bố trước. [Microsoft Research về kiểm tra lệch tỷ lệ mẫu](https://www.microsoft.com/en-us/research/articles/diagnosing-sample-ratio-mismatch-in-a-b-testing/)
- **Cap** Đặt trước chi phí bảo thủ từ một ledger riêng trước khi dispatch B. Đối soát theo trace gồm classifier và mọi attempt. Luồng concurrent không vượt cap và thiếu usage giữ mức đặt trước. Gửi notification F04 độc lập với bước kiểm cap.
- **Phương án đã xem xét** Gọi cả A và B cho mỗi request hoặc chia ngẫu nhiên lại mỗi lượt của cùng phiên. Pilot dùng mỗi request một nhánh để hạn chế chi phí và giữ trải nghiệm nhất quán theo phiên.

## R6 · Ngân sách và thông báo ngoài

- **Quyết định** Tái dùng F04 với cửa sổ UTC 1 giờ hoặc 24 giờ và cơ chế chờ dữ liệu muộn. Ghi alert và hàng đợi theo đích/kênh trong cùng giao dịch. Worker claim có lease, nhả giao dịch trước lúc gửi và chỉ owner được ghi kết quả. Slack dùng webhook đã cấu hình và email dùng adapter theo cấu hình vận hành. Đích chỉ là tham chiếu nội bộ do Admin chọn. Tôn trọng `Retry-After`, lặp lại có giới hạn, giữ trạng thái kết quả bất định nếu mất xác nhận sau gửi.
- **Lý do** Cảnh báo có mục tiêu gửi sớm sau khi F04 đóng cửa sổ hợp lệ. Outbox bảo đảm một bản ghi gửi trong DB cho một alert/đích. Vận chuyển ngoài có thể giao lại sau kết quả bất định nên không cam kết exactly-once ở Slack/email. [Prometheus về nhóm và khử trùng cảnh báo](https://prometheus.io/docs/alerting/latest/alertmanager/) · [Slack rate limits](https://docs.slack.dev/apis/web-api/rate-limits/) · [Slack incoming webhooks](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/)
- **Phương án đã xem xét** Gửi đồng bộ trong Gateway hoặc chạy cảnh báo theo lịch phân tích 24 giờ. Cả hai gắn nhịp thông báo với công việc có mục tiêu và ràng buộc khác.
