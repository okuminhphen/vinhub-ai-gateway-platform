# Quickstart — Nghiệm thu F01 bằng provider giả lập

## Chuẩn bị và chạy

Chạy từ gốc repo sau khi triển khai các test mô tả trong [kế hoạch](plan.md). Dùng Python theo CI và cài dependencies của repo nếu môi trường chưa có. Bộ thử chỉ dùng dữ liệu tổng hợp, policy trong bộ nhớ và provider giả lập. Không cần cấu hình key, khởi động server hay kết nối tới provider.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -X utf8 -m pip install -r requirements.txt
python -m pytest tests/test_services/test_prompt_routing.py tests/test_services/test_prompt_routing_integration.py -v
python -m pytest tests/ -v
~~~

Bước cài dependencies cần nguồn gói sẵn có. Các lệnh pytest chạy offline sau khi cài xong. Tên tệp test là đích triển khai của kế hoạch.

## Bộ thử chuẩn

- Fixture cấp quyền ứng dụng cho kỹ sư AI và quyền toàn hệ thống cho admin. Dùng thêm một danh tính ngoài phạm vi. P1 đặt `easy` theo A1 → B1 → A2, còn `medium` và `hard` có hai mục riêng cùng đặt A2 → B1 → A1. P2 đổi tuyến `easy` thành B1 → A1 → A2. P3 đặt `uncertain_difficulty` là `medium` và đổi tuyến `medium` thành B1 → A2 → A1. A1 và B1 ở hai provider ngoài. A2 là model nội bộ.
- Dùng đúng prompt có nhãn trong T01–T04 và T12. Cho mỗi provider trả chuỗi khác nhau để xác nhận kết quả thực sự đến từ model mong đợi. Spy của provider ghi thứ tự, mốc thời gian và payload thực nhận. Mọi adapter không đăng ký làm test thất bại. [Spec F01](spec.md)
- Clock bắt đầu tại 0 ms và bộ chờ giả lập tăng thời gian theo kịch bản. Công đoạn tức thời trong fixture tiêu 0 ms. Mặc định 100 ms mỗi lượt, 350 ms toàn request, tổng 100 đơn vị chi phí và 30 đơn vị hạch toán mỗi lượt, gồm lượt timeout. Các ca biên chỉ đổi giá trị liên quan. Không dùng thời gian ngủ thật để phân biệt 39 và 40 ms.
- Unit test chạy từng quy tắc phân loại, điều kiện model, kiểm tra quyền, ranh giới ngân sách và bộ che PII. Integration test chạy điểm vào dịch vụ và kiểm tra đồng thời kết quả cuối, call log độc lập của adapter và trace đã lọc. [Hợp đồng dịch vụ](contracts/f01-routing.md)

## Ma trận nghiệm thu

| Ca | Thiết lập và kích hoạt | Kết quả cần xác nhận |
| --- | --- | --- |
| T01–T04 và T12, FR-002–003, SC-001 | Gửi prompt có độ khó `easy`, `medium`, `hard` và prompt thiếu ngữ cảnh. Chạy lại T01 khi đổi P1 sang P2 rồi trở về P1. Với prompt thiếu ngữ cảnh, thử P1 và P3. | T01 chỉ A1, T02 và T12 chỉ A2 với hai nhãn khác nhau, T03 chỉ B1 với P2 rồi chỉ A1 với P1. T04 gọi A2 theo `hard` ở P1 và gọi B1 theo `medium` ở P3. Trace ghi đúng nhãn và policy. |
| Biên prompt rỗng | Gửi chuỗi rỗng và chuỗi chỉ chứa khoảng trắng từ app được phép. | Trả `invalid_prompt` với 0 lần phân loại và 0 lượt gọi provider. |
| T05, FR-004–005, FR-007, SC-002 | A1 tại 0 ms hết hạn ở 100 ms. B1 bắt đầu lúc 100 ms và trả sau 40 ms. Cho A1 trả muộn trong lúc chờ B1 hoặc sau khi đã chốt. | A1 → B1, mỗi model một lượt, A2 không được gọi. Chốt đúng một kết quả của B1 tại 140 ms, chi phí cộng dồn 60 đơn vị. Trace vẫn ghi A1 timeout và B1 thành công sau cả phản hồi muộn. |
| T06, FR-004, SC-002 | Sau khi A1 timeout, lần lượt cấu hình B1 bị cấm, không an toàn, cần 80 đơn vị khi chỉ còn 70, hoặc cần 100 ms khi chỉ còn 50 ms. Với ca thời gian, đặt deadline 150 ms, A2 cần 40 ms và trả trong 30 ms. | A1 → A2 ở mọi biến thể, B1 không nhận payload hoặc bị tính phí. Ở ca thời gian, kết quả đến lúc 130 ms và trong deadline. |
| Biên thời gian và chi phí, FR-004–005, SC-002 | Biến thể T06 với deadline 140/139 ms và A2 cần 40 ms. Kiểm tra riêng B1 cần 70 đơn vị với 70/69 còn lại. Đặt riêng deadline toàn request 100 ms, cho A1 trả lúc 100 ms hoặc muộn hơn. | A2 bắt đầu khi còn 40 ms và bị bỏ qua khi còn 39 ms, B1 bắt đầu khi còn đúng 70 đơn vị và bị bỏ qua khi còn 69. Khi kết quả đến đúng hạn chót hoặc muộn hơn, chỉ gọi A1 và trả một lỗi request_deadline. |
| Kiểm tra lại trước gửi, FR-004 | Sau khi A1 timeout ở 100 ms, cho B1 cần 50 ms và hết hạn request ở 150 ms. Chuẩn bị payload B1 tốn thêm 1 ms. A2 cần 40 ms và trả sau 30 ms. | B1 đủ thời gian khi bắt đầu chuẩn bị nhưng bị loại trước khi gọi. Chỉ gọi A1 → A2 và hạch toán hai lượt. |
| T07 và tuyến trống/trùng, FR-003–005, SC-002 | Loại mọi ứng viên trước lượt đầu. Lặp lại với chỉ A1 timeout và phần fallback trống hoặc không hợp lệ. Sau cùng cho cả ba timeout và chèn một ID model lặp trong tuyến. | Theo từng ca, thứ tự thực gọi là rỗng, chỉ A1 hoặc A1 → B1 → A2. Ca cả ba kết thúc ở 300 ms với 90 đơn vị. Mỗi ca có một lỗi no_route, không gọi lại model. |
| T08, FR-005, SC-002 | A1 trả lỗi khác timeout với chuỗi lỗi có bí mật mẫu. | Chỉ gọi A1. Trả provider_error công khai. Không lộ chuỗi lỗi thô trong kết quả, trace hoặc log F01. |
| Hủy từ caller | Caller hủy khi A1 đang chờ và request còn ngân sách. | Hủy dừng luồng chờ. Danh sách gọi chỉ có A1 và không ghi một lần fallback. |
| T09, FR-006–007, SC-003 | Dùng prompt hợp lệ có mai@example.test. A1 timeout, B1 thành công. | Spy của A1 và B1 đều thấy [EMAIL] và không thấy địa chỉ gốc. Kiểm tra bộ che nhận payload riêng của từng lượt ngay trước khi gửi. |
| T10, FR-006, SC-003 | Bộ che báo không an toàn ngay từ đầu. Lặp lại với biến thể A1 được gửi bản đã che và timeout, còn bộ che từ chối ở lượt B1. Thử cả khi A2 được cấp quyền nội bộ và khi bị cấm. | Ca đầu không có lượt ngoài. Ca biến thể không gửi B1, A1 chỉ nhận bản đã che. Nếu được phép, chỉ A2 còn được xét. Nếu bị cấm và không có model nội bộ hợp lệ, nhận lỗi no_route. |
| T11, FR-001 và FR-007, SC-003 | Gửi và đọc trace bằng danh tính ngoài phạm vi. Lặp lại bằng danh tính được phép, có key và PII tổng hợp ở dữ liệu thử. Cho A2 phản hồi nhắc lại địa chỉ gốc. | Truy cập ngoài quyền có 0 lượt gọi và 0 trace bị lộ. Trace được phép đọc khớp thứ tự và trạng thái từng lượt. Kết quả, trace và log F01 không chứa key, PII gốc hoặc nội dung lỗi nhạy cảm. |

Các ca biên bổ sung bằng fixture phải giữ mọi điều kiện còn lại hợp lệ để lỗi quan sát được chỉ do điều kiện đang thử. Ghi kết quả thực tế theo SC-001–SC-003 khi triển khai. Bộ thử ở đây xác minh hành vi với dữ liệu tổng hợp, còn policy production cần ngưỡng và bằng chứng hồi quy theo AIP-01.

## Kết quả nghiệm thu `002` (2026-11-17)

Chạy trên nhánh `feature/f01-gateway-routing`, Windows, venv Python 3.13.

| Lệnh | Kết quả |
| --- | --- |
| `ruff check src/ tests/` | Sạch |
| `python -m pytest tests/ -v` | 175 passed. Baseline trước thay đổi là 58 passed. |
| Ba file test F01 | 117 passed: `test_routing_models.py`, `test_prompt_routing.py` và `test_prompt_routing_integration.py` |

| Tiêu chí | Kết quả |
| --- | --- |
| SC-001 | Đạt. T01–T04 và T12 trả đúng nhãn, đúng model và đúng phiên bản policy với P1/P2/P3. Bộ thử gọi A1, A2, B1 trên ba provider giả lập. |
| SC-002 | Đạt. T05 trả kết quả B1 tại 140 ms với chi phí 60, bỏ qua phản hồi muộn của A1 ở 120 ms và 200 ms. T06 đạt ở các biến thể cấm, không an toàn, chi phí và thời gian, gồm biên 40/39 ms và 70/69 đơn vị. T07 có số lượt 0/1/3, ca cả ba timeout kết thúc ở 300 ms với chi phí 90. T08 có đúng một lượt và không lộ chuỗi lỗi. |
| SC-003 | Đạt. A1 và B1 chỉ nhận payload đã che. Khi che không an toàn, không có lượt gọi ra ngoài. Truy cập ngoài quyền có 0 lượt gọi và 0 trace. Trace, kết quả và log không chứa key hoặc PII gốc. |

T11 phát hiện bộ che mặc định chỉ che email, nên key nằm trong prompt vẫn được gửi ra ngoài. Đã sửa `redact_pii` để che cả bí mật nhận diện được.

Các mục còn lại thuộc [nghiệm thu tích hợp G1](spec.md#nghiệm-thu-tích-hợp-g1) và chưa làm trong `002`: Gateway API `POST /v1/chat/completions` và `GET /v1/models`, Small LLM classifier, tích hợp LiteLLM và danh sách lỗi retry, metadata gửi Playground F02 và Trace F04. Phạm vi PII và quyền egress production vẫn chờ team chốt.
