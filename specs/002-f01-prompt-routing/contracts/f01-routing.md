# Hợp đồng dịch vụ — F01 định tuyến prompt

Điểm gọi dành cho phía server. Các tên hàm dưới đây là hợp đồng Python dự kiến. Hợp đồng bên ngoài của prototype được mô tả trong [spec kỹ thuật chung](../../../docs/team-spec.md).

| Thao tác | Đầu vào | Đầu ra |
| --- | --- | --- |
| route_prompt (async) | CallerContext đã xác thực, ID ứng dụng, prompt | RoutingResult với ID request và câu trả lời đã lọc, hoặc mã cùng thông báo lỗi công khai. |
| read_trace | CallerContext đã xác thực, ID ứng dụng, ID request | Trace metadata nếu người gọi được cấp quyền và trace thuộc ứng dụng này. Khi bị từ chối, phản hồi không chứa trace hoặc xác nhận trace tồn tại. |
| Provider invoke (async) | ID model, payload đã chuẩn bị, thời hạn lượt gọi | Kết quả thành công hoặc lỗi đã phân loại. Chỉ timeout được xác định bởi thời hạn hoặc adapter đã phân loại mới cho phép fallback. |

CallerContext đến từ phía server. Mã phiên chat, prompt và giá trị do client tự khai không cấp quyền ứng dụng hay chọn policy. Phiên bản policy được lấy từ nguồn policy của ứng dụng sau bước phân quyền.

## Điều kiện gọi provider

- Chụp policy một lần và chốt nhãn `easy`, `medium` hoặc `hard`. Khi không chắc chắn, dùng `uncertain_difficulty` của policy đã chụp. Duyệt tuyến của nhãn theo thứ tự policy. Kiểm tra model có quyền, đạt yêu cầu an toàn, chưa được thử và phù hợp ngân sách.
- Hạn chờ ứng viên phải nhỏ hơn hoặc bằng thời gian còn lại và thời gian còn lại phải dương. Hạch toán định mức chi phí khi dispatch nếu nó nhỏ hơn hoặc bằng phần còn lại. Kiểm tra lại ngân sách ngay trước dispatch sau khi chuẩn bị payload. Ứng viên bị bỏ qua không tiêu chi phí.
- Mỗi lượt gửi ra ngoài phải quyết định lại quyền egress và xử lý PII trên payload sắp gửi. Khi quyền gửi bị từ chối hoặc che không an toàn, bỏ qua các ứng viên ngoài còn lại và chỉ xét ứng viên nội bộ được policy cho phép trong tuyến. Điều kiện cấm một model riêng lẻ chỉ loại model đó.
- Hạn của lượt tính từ lúc dispatch và luôn bị chặn bởi deadline tuyệt đối của request. Kết quả phải đến trước cả hai hạn. Nếu hai hạn cùng tới, ưu tiên chốt lỗi deadline toàn request. Kết quả đến muộn bị bỏ qua kể cả sau tín hiệu hủy. Hủy từ bên gọi không phải timeout để kích hoạt fallback.
- Trả đúng một kết quả cuối. Lọc PII và bí mật trước khi công bố phản hồi, kể cả phản hồi từ model nội bộ. Kiểm tra deadline toàn request lần cuối sau bước lọc và trước khi công bố. Nếu hết hạn, trả request_deadline. Nếu còn hạn nhưng không thể lọc an toàn, trả provider_error. Trace và log không chứa payload, key hoặc lỗi thô.

## Mã lỗi công khai dự kiến

| Mã | Khi dùng | Thông báo |
| --- | --- | --- |
| access_denied | Caller không có quyền trên ứng dụng hoặc trace mục tiêu | Bạn không có quyền truy cập tài nguyên này. |
| invalid_prompt | Prompt rỗng hoặc chỉ chứa khoảng trắng | Prompt không hợp lệ. |
| no_route | Không có policy áp dụng, không còn ứng viên hợp lệ hoặc các lượt hợp lệ đều timeout trước deadline toàn request | Không còn model phù hợp để xử lý yêu cầu. |
| request_deadline | Đã tới hạn tuyệt đối của request | Yêu cầu đã hết thời gian chờ. |
| provider_error | Lỗi khác timeout hoặc không thể lọc an toàn phản hồi | Không thể hoàn tất yêu cầu. |

## Biên kiểm thử

Fixture đăng ký A1 và B1 là provider ngoài, A2 là provider nội bộ. Mỗi adapter ghi thời điểm, model và bản sao payload nó thực nhận, rồi phát kết quả theo kịch bản. Đồng hồ và cơ chế chờ giả lập dùng cùng trục thời gian. Chi tiết trạng thái và các ca kiểm tra nằm trong [mô hình dữ liệu](../data-model.md) và [quickstart](../quickstart.md).
