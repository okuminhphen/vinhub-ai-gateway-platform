# Research — F01 định tuyến prompt

Các quyết định dưới đây áp dụng cho lát cắt nghiệm thu tại chỗ. Căn cứ là [spec F01](spec.md), [AIP-01](../001-aip-01-gateway/spec.md), [spec kỹ thuật](../../docs/team-spec.md) và hành vi của mã hiện tại.

## R01 — Điểm vào và phạm vi ứng dụng

**Quyết định** — Cung cấp dịch vụ Python bất đồng bộ trong tầng services. Bên gọi nội bộ truyền danh tính đã xác thực từ phía server và ID ứng dụng. Dịch vụ dùng cùng quy tắc phân quyền cho định tuyến và đọc trace. Bộ thử cấp danh tính, quyền, policy và kho trace trong bộ nhớ.

**Lý do** — Prototype chat chỉ nhận tin nhắn và mã phiên. Mã phiên không chứng minh quyền của ứng dụng. Hàm get_llm đang chọn model theo vai trò classify, generate hoặc judge, trong khi F01 chọn theo độ khó của prompt và policy ứng dụng. [Routes hiện tại](../../src/api/routes.py) · [Cascade hiện tại](../../src/services/llm.py)

**Phương án đã cân nhắc** — Đổi get_llm cho cả graph sẽ ảnh hưởng reason, generate và eval. Thêm HTTP endpoint hoặc gắn F01 vào chat đòi hỏi hợp đồng xác thực và hợp đồng HTTP ngoài phạm vi spec. Kiểm thử tích hợp đi qua điểm vào dịch vụ để thực thi logic F01 và quan sát biên provider.

## R02 — Phân loại và chọn policy

**Quyết định** — Chụp policy sau khi xác nhận quyền rồi phân loại cục bộ một lần bằng rubric của spec. Thao tác trực tiếp có đầu vào rõ đi theo `easy`, vài bước xác định đi theo `medium`, còn so sánh đa tiêu chí hoặc cần cân nhắc đánh đổi đi theo `hard`. Khi thiếu ngữ cảnh hoặc không đủ căn cứ, dùng nhãn an toàn của policy. Giữ snapshot và nhãn đến hết request. Duyệt theo thứ tự đã cấu hình và kiểm tra điều kiện từng model.

**Lý do** — T01–T04 và T12 cần kết quả lặp lại được. Phân loại cục bộ giữ prompt trong dịch vụ trước bước kiểm tra egress. Fixture phân biệt ba nhãn dù P1 dùng chung thứ tự model cho `medium` và `hard`. P2 kiểm chứng đổi tuyến `easy`; P3 kiểm chứng thay đổi nhãn an toàn.

**Phương án đã cân nhắc** — Gọi model ngoài để phân loại tạo thêm một lượt xử lý dữ liệu và cần thêm ngân sách. Chấm điểm động hoặc chỉ dựa vào số ký tự của prompt không phản ánh thứ tự đã duyệt hoặc độ khó đã mô tả.

## R03 — Thứ tự, thời hạn và hạch toán chi phí

**Quyết định** — Thử tuần tự. Lấy deadline tuyệt đối từ đồng hồ đơn điệu ở đầu request. Dùng hạn chờ theo ứng viên làm mức thời gian cần để được phép bắt đầu. Sau chuẩn bị payload, kiểm tra lại ngay trước gửi. Đồng thời hạch toán đủ chi phí đã khai báo cho lượt khi bắt đầu gửi, kể cả timeout. Cả hai giới hạn chấp nhận đúng bằng phần còn lại khi thời gian còn dương. Chỉ timeout của lượt được phép chuyển sang ứng viên tiếp theo. Hết hạn request kết thúc toàn bộ xử lý.

**Lý do** — Giữ đúng thứ tự, tránh chi vượt ngân sách khi không biết chi phí thực của lượt timeout, và không cho một lượt dự phòng tiêu lại phần ngân sách đã dùng. Deadline luôn thắng kết quả đến đúng mốc hoặc sau mốc. Lượt đã đóng không thể sửa kết quả hoặc trace. Adapter phải kết thúc việc chờ khi tới deadline, kể cả khi provider chưa xác nhận hủy.

**Phương án đã cân nhắc** — Gọi song song làm thay đổi thứ tự và có thể chi cho nhiều model. Đếm số lượt hoặc đặt lại timeout của request sau mỗi lần lỗi làm mất giới hạn tổng. Chờ provider xác nhận hủy có thể làm quá hạn.

## R04 — Biên che PII và kiểm tra phản hồi

**Quyết định** — Áp dụng kiểm tra quyền gửi dữ liệu và che PII trên payload sắp gửi của từng lượt ngoài. Ở bộ thử, cấu hình nhận diện mẫu email tổng hợp và che bằng [EMAIL]. Khi kết quả xử lý không xác minh được, chặn gửi ra ngoài và chỉ xét model nội bộ được phép. Trước khi trả phản hồi, che PII và bí mật nhận diện được, hoặc chuyển sang lỗi công khai nếu nội dung không thể làm sạch. Trace và log chỉ chứa metadata được phép.

**Lý do** — Lượt dự phòng là một lần gửi mới, có provider, quyền và payload riêng. Bảo vệ phản hồi cần bao phủ cả trường hợp model nội bộ nhắc lại prompt. Guardrails hiện tại kiểm tra một số mẫu và có đường log chứa đoạn input trùng mẫu, nên cần biên xử lý riêng cho F01. [Guardrails hiện tại](../../src/agents/guardrails.py)

**Phương án đã cân nhắc** — Che một lần rồi bỏ kiểm tra ở fallback không chứng minh an toàn cho payload thực gửi. Chỉ kiểm tra trace cũng không chứng minh provider nhận được nội dung đã che. Mẫu nhận diện của bộ thử không xác định phạm vi PII hoặc quyền egress production, vốn do team chốt theo AIP-01.

## R05 — Kiểm thử tại biên provider

**Quyết định** — Dùng fixture pytest để gắn A1, A2 và B1 theo kịch bản và ghi lại thứ tự, thời điểm và payload thực nhận. Dùng đồng hồ và bộ chờ giả lập chung một trục thời gian. Test tích hợp chạy dịch vụ thật với phân loại, điều kiện policy, che PII và kiểm soát truy cập. Fixture chuẩn bị tình huống không thể che an toàn tại biên xử lý dữ liệu.

**Lý do** — Repo đã dùng injection cho reason và generate trong [fixture chung](../../tests/conftest.py). Dời vị trí giả lập xuống biên provider cho phép xác minh thời điểm gọi và nội dung thực nhận, gồm phản hồi đến muộn, mà các fixture graph đang che đi.

**Phương án đã cân nhắc** — Chờ bằng thời gian thật dễ dao động tại biên 39/40 ms. Giả lập toàn bộ router chỉ kiểm tra dữ liệu do test tự tạo. Test gọi mạng cần key và không kiểm soát được timeout hoặc dữ liệu phản hồi.
