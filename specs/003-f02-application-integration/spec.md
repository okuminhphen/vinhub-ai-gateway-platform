# Feature Specification: F02 — Application Integration & API Key Management

**Created** 2026-11-16 · **Status** Bản dự thảo để team duyệt

AI Engineer tích hợp ứng dụng của mình với Gateway và thử luồng routing trong Playground. Platform Admin hỗ trợ và quản trị ứng dụng toàn hệ thống. [PRD G1](../../docs/g1/PRD.md#f02-application-integration--api-key-management) · [Hợp đồng tích hợp](../001-aip-01-gateway/feature-map.md)

## User Scenarios & Testing

### Story 1 — Quản lý ứng dụng trong phạm vi được cấp (P1)

AI Engineer và Platform Admin đăng nhập rồi vào Overview theo vai trò. AI Engineer tạo app, thấy app trong danh sách, cập nhật thông tin và trạng thái. Admin có thể quản lý app của cả hai nhóm. Kiểm thử riêng bằng hai Engineer thuộc hai app và một Admin. Engineer A truy cập trực tiếp trang hoặc API của app B vẫn bị từ chối kể cả khi biết ID. Thông tin đăng nhập sai hiển thị lỗi và người chưa đăng nhập không vào phần quản trị.

### Story 2 — Cấp key và tích hợp Gateway (P1)

Engineer mở app của mình, tạo key, sao chép bí mật một lần và chạy request mẫu. Khi load lại app chỉ thấy thông tin nhận diện key và trạng thái. Với app đủ điều kiện, key hợp lệ ánh xạ đúng app. Thu hồi key rồi gửi lại cùng request phải bị từ chối trước khi gọi model. Người ngoài phạm vi app không thể tạo hoặc thu hồi key. Kiểm thử riêng bằng bộ xác thực Gateway và provider giả lập.

### Story 3 — Kiểm tra routing bằng Playground (P1)

Engineer hoặc Admin chọn app có quyền, nhập prompt và gửi ở chế độ Auto. Theo [contract G1](../../docs/Contracts.md), FE gọi `POST /api/v1/applications/{app_id}/playground` bằng access token người dùng. BE kiểm tra quyền app và gọi cùng dịch vụ routing với Gateway. Giao diện hiển thị trạng thái chờ, lỗi hoặc kết quả thật kèm thông tin routing. Mã request mở được trace tương ứng với cùng phạm vi quyền. Kiểm thử giao diện độc lập bằng response mẫu, sau đó đối chiếu Playground với Gateway và F04.

### Edge Cases

- Key thuộc app khác, đã thu hồi hoặc không hợp lệ không tạo được ngữ cảnh app để gọi Gateway. App bị vô hiệu hóa cũng không được xử lý request mới.
- Sau lần hiển thị đầu, quyền Admin cũng chỉ cho xem metadata của key. Nếu mất key, người có quyền tạo key mới; trang hoặc log không có bản sao plaintext.
- Playground phải hiện lỗi khi Gateway thất bại và giữ prompt để người dùng thử lại. Không tạo kết quả routing từ dữ liệu UI.

## Requirements

| Mã PRD | Yêu cầu chức năng |
| --- | --- |
| `F02-01` | Tạo, xem và cập nhật tên/thông tin, trạng thái của application theo quyền. |
| `F02-02`, `F02-03`, `F02-04` | Mỗi Gateway key thuộc đúng một application. Hiển thị bí mật đầy đủ duy nhất khi tạo, lưu hash và thông tin quản lý, cho phép thu hồi để chặn xác thực mới. Không log hoặc trả lại key đầy đủ sau khi tạo. |
| `F02-05` | Cung cấp Gateway endpoint, hướng dẫn xác thực và ví dụ request với key mẫu. |
| `F02-06` | Playground hỗ trợ `model=auto`, dùng cùng luồng Gateway với F01 và hiển thị response, classification, model, lý do định tuyến, độ trễ và chi phí khi có. Khi fallback, hiển thị model ban đầu, model dự phòng và trạng thái. Luồng gửi dùng danh tính ứng dụng đã được xác thực và sinh request history như request thường. |
| `F02-07` | Backend kiểm tra quyền app cho từng thao tác; Engineer chỉ truy cập app được cấp, Admin quản lý toàn hệ thống. F02 cung cấp ngữ cảnh đã xác thực cho các tính năng tiêu thụ, không truyền bí mật key. |

**Dữ liệu chính** gồm Application, người dùng/quan hệ quyền app, Gateway API Key và trạng thái, Request Context. F01 sở hữu lựa chọn model và metadata; F02 sở hữu UI Playground và cách cung cấp danh tính app.

## Success Criteria

- Bộ nghiệm thu có các ca cho phép đúng quyền, từ chối ngoài app, app bị tắt, key sai hoặc bị thu hồi. Ở mọi ca bị từ chối, provider nhận 0 lượt gọi.
- Sau khi tạo, thao tác reload, xem chi tiết hoặc kiểm tra log của luồng tạo/xác thực key không thấy bí mật đầy đủ.
- Một request hợp lệ qua ví dụ tích hợp và một request qua Playground đều đi vào Gateway. Request của Playground hiển thị dữ liệu F01 và mở đúng trace của F04 bằng mã request.

## Assumptions

- Team chốt cơ chế đăng nhập và cách cấp quyền app trong plan theo [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md). Dùng envelope và mã lỗi từ contract G1. Fixture cho phép phát triển UI và kiểm tra phân quyền trước khi nối provider.
