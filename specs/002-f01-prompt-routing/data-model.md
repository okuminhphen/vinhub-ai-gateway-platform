# Data Model — F01 định tuyến prompt

Các thực thể dưới đây mô tả dữ liệu của dịch vụ và bộ kiểm thử. [Hợp đồng điểm gọi](contracts/f01-routing.md)

| Thực thể | Trường chính | Quan hệ và kiểm tra |
| --- | --- | --- |
| CallerContext | ID danh tính nội bộ, vai trò và phạm vi ứng dụng | Bên gọi phía server thiết lập từ nguồn xác thực và phân quyền đáng tin cậy. Kỹ sư AI cần quyền trên ứng dụng mục tiêu. Admin cần quyền toàn hệ thống hoặc quyền tương ứng đã được cấp. |
| RoutingRequest | ID request do dịch vụ cấp, ID ứng dụng, prompt | Cần ứng dụng hợp lệ và prompt có nội dung ngoài khoảng trắng. Ngân sách lấy từ policy đã chụp. Prompt gốc chỉ dùng trong bộ nhớ ở những bước cần nội dung. |
| PolicySnapshot | Phiên bản, phạm vi ứng dụng, tuyến `easy`, `medium`, `hard`, `uncertain_difficulty`, ngân sách tối đa và điều kiện an toàn/egress | Snapshot bất biến theo request. `uncertain_difficulty` phải là một trong ba nhãn và dùng khi classifier không chắc chắn. Mỗi mục tuyến trỏ tới model đã đăng ký và có điều kiện cùng mức chi phí, thời gian. Vị trí biểu thị mức ưu tiên đã chọn dựa trên chất lượng kỳ vọng, chi phí và độ trễ. |
| ModelCandidate | ID model, ID provider, loại nội bộ/bên ngoài, thời gian chờ tối đa và định mức chi phí | ID model là duy nhất trong danh mục. Cấu hình từ chối model không có adapter, thời gian không dương hoặc chi phí âm. Mục trùng trong tuyến bị bỏ qua nếu model đã được gọi. |
| RequestBudget | Thời điểm bắt đầu, deadline tuyệt đối, giới hạn chi phí, chi phí đã hạch toán | Dùng đồng hồ đơn điệu. Thời gian còn lại là phần đến deadline. Chi phí còn lại giảm khi gửi và vẫn giữ phần đã hạch toán nếu lượt timeout. |
| OutboundPayload | Nội dung thực gửi và ID lượt | Mỗi lượt chuẩn bị payload riêng. Payload ngoài cần quyết định cho phép sau khi che PII. Nếu không xác minh được, không gửi ra ngoài. Provider spy chỉ giữ payload mẫu tổng hợp trong bộ thử. |
| RoutingAttempt | Số thứ tự, model, thời điểm bắt đầu/kết thúc, định mức đã hạch toán, kết quả | Chỉ tạo lượt khi thực sự dispatch. Trạng thái từ đang chờ sang thành công, timeout hoặc lỗi. Kết quả đóng một lần. Ứng viên bị loại không tính là lượt thử. |
| RoutingTrace | ID request, ID ứng dụng, phiên bản policy, nhãn, các lượt, lý do fallback và trạng thái cuối | Chỉ chứa metadata được cho phép. Không lưu prompt, payload, key, nội dung phản hồi hoặc nội dung exception. Quyền đọc dựa trên ứng dụng của trace. |
| RoutingResult | ID request, kết quả đã lọc hoặc mã và thông báo lỗi công khai | Đúng một trạng thái cuối cho mỗi request. Phản hồi nội bộ cũng đi qua bước lọc. |

## Chuyển trạng thái

1. Request đi qua kiểm tra quyền. Nếu bị từ chối, trả lỗi công khai và số lượt gọi bằng 0. Request được phép chụp policy đang áp dụng và gắn một nhãn duy nhất, dùng `uncertain_difficulty` nếu phân loại không chắc chắn.
2. Duyệt ứng viên cùng tuyến. Điều kiện model, quyền gửi, mức an toàn và ngân sách được kiểm tra trước dispatch. Khi cần chỉ xử lý nội bộ, ứng viên ngoài bị bỏ qua.
3. Lượt được dispatch có hạn riêng và là lượt duy nhất dịch vụ chờ tại thời điểm đó. Thành công đúng hạn chuyển sang lọc phản hồi và chốt request. Lượt thất bại có loại lỗi nằm trong `fallback_on` của policy cho phép xét ứng viên tiếp theo khi request còn hạn; loại khác chốt lỗi.
4. Deadline toàn request hoặc hết ứng viên chốt lỗi công khai. Dữ liệu đến sau khi lượt hoặc request đã chốt không được ghi thành một lượt thành công hay một kết quả mới.
