# Feature Specification: F03 — Model & Routing Policy Management

**Created** 2026-11-16 · **Status** Bản dự thảo để team duyệt

Platform Admin quản lý provider, model và policy có phiên bản. AI Engineer xem thông tin model được công khai và policy áp dụng trong phạm vi ứng dụng của mình. [PRD G1](../../docs/g1/PRD.md#f03-model--routing-policy-management) · [Hợp đồng tích hợp](../001-aip-01-gateway/feature-map.md)

## User Scenarios & Testing

### Story 1 — Quản lý provider và model (P1)

Admin khai báo provider, cấu hình bí mật và thêm model với capability, context limit và giá. Admin có thể sửa hoặc bật/tắt model. Kiểm thử bằng catalog có model hợp lệ, model tắt và model thiếu cấu hình. Engineer chỉ thấy thông tin được phép; response dành cho cả hai vai trò và log không lộ credentials.

### Story 2 — Tạo và kiểm tra policy (P1)

Trên màn Policies, Admin cấu hình model ưu tiên và chuỗi dự phòng theo thứ tự cho ba tuyến mặc định `easy`, `medium`, `hard`. Khi sửa policy có tuyến riêng theo tác vụ, editor liệt kê số lượng và tên các nhóm cũ. Các tuyến đó được giữ khi lưu, trừ khi Admin chọn bỏ nhóm cũ khỏi phiên bản mới. Kiểm thử riêng bằng catalog mẫu. Một ứng viên tham chiếu model không tồn tại, bị tắt hoặc không có chuỗi dự phòng khả dụng báo lỗi xác định được. Policy đang chạy giữ nguyên khi sửa hoặc validate ứng viên.

### Story 3 — Kích hoạt hoặc khôi phục policy (P1)

Admin xem bằng chứng hồi quy của ứng viên, xác nhận rồi mới kích hoạt. Khi cần, Admin chọn một bản đã lưu và làm lại các bước kiểm tra của luồng kích hoạt. Dùng kết quả gate giả lập cho test logic của F03. Khi tích hợp, chạy qua F05 và kiểm tra request mới nhận đúng version, request đang xử lý giữ snapshot đã dùng.

### Edge Cases

- Tuyến mặc định cần đủ `easy`, `medium`, `hard` ngay cả khi policy khai báo đầy đủ tuyến riêng theo tác vụ. Validate đánh dấu `constraints.quality_floor` nếu chưa có nguồn chất lượng F05 đáng tin cậy.
- Báo cáo thiếu, `FAIL`, chưa hoàn tất, hết hiệu lực hoặc thuộc version cấu hình khác đều không cho kích hoạt. Sửa ứng viên sau khi chạy gate phải có kết quả hợp lệ cho cấu hình sau sửa.
- Hai Admin cùng xác nhận phải ra một trạng thái active nhất quán cho cùng phạm vi và lịch sử phản ánh thay đổi đã áp dụng. Một thay đổi provider/model/prompt/quy tắc an toàn ảnh hưởng routing production phải có bằng chứng cho đúng cấu hình hiệu lực.
- Khi không có ứng viên đáp ứng ràng buộc, thực hiện phương án được policy định nghĩa; lượt dự phòng vẫn bị kiểm tra quyền, khả năng xử lý và ràng buộc bắt buộc.

## Requirements

| Mã PRD | Yêu cầu chức năng |
| --- | --- |
| `F03-01`, `F03-02` | Cho Admin quản lý provider có thể chứa nhiều model. Credentials lấy từ cấu hình server hoặc secret storage, không trả bí mật đầy đủ sau cấu hình và không ghi log. |
| `F03-03`, `F03-04` | Cho Admin xem/thêm/sửa và bật/tắt model. Lưu provider, tên model, capability, context limit và giá riêng cho input/output theo thời gian hiệu lực. Chỉ model đang bật, cấu hình hợp lệ và được phép mới là ứng viên routing. |
| `F03-05`, `F03-06`, `F03-07` | Policy chọn model ưu tiên theo task type và `easy` / `medium` / `hard`, cấu hình ràng buộc chi phí/chất lượng/độ trễ, thứ tự fallback và xử lý tình huống hết ứng viên. |
| `F03-08` | Kiểm tra tham chiếu model, tính khả dụng của chuỗi fallback và các điều kiện bắt buộc trước khi áp dụng. Trả lỗi đủ thông tin để Admin xác định phần cấu hình cần sửa. |
| `F03-09`, `F03-10` | Lưu policy có phiên bản. Áp dụng hoặc khôi phục production khi cấu hình hợp lệ, có bằng chứng hồi quy F05 hợp lệ gắn đúng cấu hình và được Admin có quyền xác nhận. Lưu phiên bản, người thực hiện và thời điểm. Cung cấp snapshot ổn định cho F01 và snapshot ứng viên cho F05. |

**Dữ liệu chính** gồm Provider, Model, bảng giá, Routing Policy Version, snapshot cấu hình hiệu lực, Activation Record và tham chiếu kết quả F05.

### F03-11 — Xác minh catalog trước khi dùng trong policy mới

- Catalog hỗ trợ OpenAI, Gemini và Groq. Backend giải `secret_ref` từ cấu hình server, gọi endpoint chính thức với thời gian chờ giới hạn và chỉ lưu provider nếu kết nối thành công. Lỗi thiếu key, key sai, quyền, quota và timeout có mã riêng. Lỗi tạm thời cho phép Admin thử lại. API, UI, audit và log không lộ key.
- Admin chọn provider đã xác minh, chọn model từ danh sách hãng cung cấp hoặc nhập đúng model ID, giới hạn context/đầu ra và giá. Backend gọi đúng model bằng prompt tổng hợp cố định và chỉ ghi nhận xác minh sau khi có nội dung văn bản. Lỗi quyền gọi model được gắn với trường model.
- Probe, Validate Policy và runtime F01 dùng cùng điều kiện chat. `capabilities.chat=false` chặn gọi thử và làm model không hợp lệ cho tuyến chat. Model cũ bỏ trống trường này tiếp tục đủ điều kiện chat nếu đạt các kiểm tra khác.
- Probe provider/model hoàn tất trước giao dịch ghi. Kiểm tra lại dữ liệu được dùng để probe và ràng buộc duy nhất trong giao dịch. Nếu cấu hình thay đổi, trả xung đột để Admin thử lại.
- Khi Gemini trả HTTP 503 vì nhu cầu cao trong lúc gọi thử model, hệ thống tự thử lại một lần. Nếu vẫn quá tải, trả mã lỗi rõ để Admin biết khi nào nên thử lại.
- Validate mọi tham chiếu của policy chưa từng áp dụng dựa trên trạng thái xác minh và cấu hình sử dụng được. Migration giữ snapshot, lịch sử và tuyến của policy đang chạy. Xác minh catalog không mở cổng production. Điều kiện F05 PASS và Admin xác nhận tiếp tục áp dụng.

### Key riêng theo kết nối provider

Platform Admin nhập hoặc thay key trong Models. Backend xác minh tại endpoint chính thức, mã hóa key và lưu phiên bản theo provider. Màn hình chỉ hiện dấu nhận biết đã che. Xác minh catalog, F01 và lượt chạy F05 dùng cùng tham chiếu đã ghim. Nếu provider đang được policy active sử dụng, Admin tạo kết nối ứng viên riêng để đổi key qua policy mới và cổng F05. Việc xác minh thất bại giữ cấu hình trước đó.

### F03-05 đến F03-07 — Giới hạn và mặc định trong editor

- Form tạo policy điền trần chi phí và độ trễ từ `runtime_limits` của API. Bỏ trống dùng giới hạn server. Giá trị nhập vượt trần hiện lỗi cạnh trường và chặn lưu. Form sửa giữ các giá trị đã lưu khi mở, kể cả trường rỗng. Giá trị cũ vượt trần vẫn có thể được lưu lại nếu giữ nguyên, với giới hạn thực thi do Gateway áp dụng.
- Form tạo mặc định chọn `medium` khi classifier thiếu tín hiệu và trả lỗi khi hết ứng viên. Mặc định tick bốn lỗi fallback gồm timeout, 429, 5xx và lỗi kết nối. Admin có thể bật thêm lỗi xác thực provider. Form sửa giữ các lựa chọn đã lưu.
- Ô ngưỡng chất lượng ở trạng thái khóa cho tới khi có nguồn chất lượng F05. Giá trị đã lưu được giữ khi tạo phiên bản mới. Nếu Admin bấm **Bỏ ngưỡng**, phiên bản mới lưu `quality_floor: null`.

### F03-07 — Loại lỗi được fallback

- Policy draft và snapshot có `fallback_on`: tập con của `timeout`, `rate_limited` (HTTP 429), `server_error` (HTTP 5xx), `connection` và `auth` (HTTP 401/403 từ provider). API tạo policy bật cả năm loại khi bỏ trường `fallback_on`. Danh sách đã lưu trong snapshot tiếp tục có hiệu lực. Lỗi 400, lỗi nội dung và lỗi chưa phân loại không cấu hình được. API trả `422` khi gửi giá trị ngoài danh sách. [Hành vi F01-07](../002-f01-prompt-routing/spec.md#f01-07--fallback-theo-loại-lỗi)
- Validate báo `FALLBACK_ERRORS_EMPTY` khi danh sách rỗng và `DUPLICATE_FALLBACK_ERROR` khi trùng, cùng `path=fallback_on`. Yêu cầu có ít nhất một loại (đã duyệt ngày 29/11/2026).
- `fallback_on` thuộc `config_hash`, nên đổi giá trị tạo cấu hình mới và cần bằng chứng hồi quy mới. Thứ tự khai báo được chuẩn hoá. PATCH bỏ trống trường này thì kế thừa phiên bản mới nhất.
- Trường lưu trong `snapshot_config` JSONB, không cần migration. Snapshot cũ thiếu trường này được đọc theo mặc định và giữ nguyên `config_hash` đã lưu.
- Màn Policies cho Admin chọn loại lỗi khi tạo hoặc sửa, và hiển thị lựa chọn khi kiểm tra một phiên bản.

### F03-09, F03-10 — Cổng hồi quy cho cấu hình runtime

- Fingerprint runtime gồm cấu hình F01, môi trường, trạng thái classifier, nội dung prompt classifier và bộ quy tắc an toàn. Bộ quy tắc an toàn được định danh bằng `SAFETY_RULES_VERSION` cùng SHA-256 của các regex che PII, bí mật và nhận diện prompt injection. Đổi regex làm fingerprint đổi ngay. Đổi logic kiểm tra bằng code phải tăng version; test ghim version với mã nguồn của các hàm chặn.
- Khi backend khởi động và mỗi lần đọc trạng thái policy, hệ thống so fingerprint đang chạy với `f01_runtime_hash` trong bằng chứng của lần kích hoạt đã tạo ra policy active ở từng scope. Kết quả là `match`, `drift` hoặc `unverified` (`RUNTIME_UNAVAILABLE`, `EVIDENCE_UNAVAILABLE`, `FINGERPRINT_NOT_RECORDED`). Bằng chứng quá hạn lưu giữ 90 ngày cho kết quả `unverified`.
- Mặc định `F03_RUNTIME_DRIFT_MODE=warn`: ghi log, hiện trạng thái trên màn Policies và trả trong API. `off` tắt phần báo cáo. Cả hai chế độ **không chặn traffic**. Kích hoạt và khôi phục luôn cần bằng chứng khớp cấu hình đang chạy, nên khi runtime đã đổi thì phải chạy lại hồi quy trước khi áp dụng, kể cả khi khôi phục phiên bản cũ.
- **Quyết định (đã duyệt ngày 29/11/2026):** khi phát hiện lệch chỉ cảnh báo, không chặn traffic.
- Đưa quy tắc an toàn vào fingerprint làm mọi bằng chứng hồi quy ghi trước thay đổi này hết khớp. Policy đang active tiếp tục phục vụ và hiện `drift` cho tới khi có lượt hồi quy mới và Admin kích hoạt.

### F03-09, F03-10 — Xác nhận và lịch sử

- Kích hoạt và khôi phục đều bắt buộc có lý do dài 10–500 ký tự sau khi bỏ khoảng trắng đầu cuối. Lý do và audit được ghi cùng giao dịch cập nhật phiên bản active.
- Duyệt rubric hoặc tiêu chí lấy người duyệt từ phiên Admin phía server. Với `F03_REQUIRE_SECOND_APPROVER=true`, người đã duyệt bộ tiêu chí không thể xác nhận kích hoạt hoặc khôi phục bằng bộ đó. Dữ liệu cũ có người duyệt rỗng, hiển thị “Chưa ghi nhận” và giữ nguyên hiệu lực bằng chứng.
- Màn Policies hiển thị trạng thái và mã lượt hồi quy gần nhất. Phiên bản đang chạy là `active`, phiên bản từng chạy đã được thay thế là `superseded`. Phiên bản chưa chạy hồi quy là `draft`, lượt đang chờ hoặc đang chạy là `evaluating`, lượt hoàn tất đạt và còn hiệu lực là `passed`, lượt lỗi hoặc trượt là `failed`, và bằng chứng đạt đã hết hạn hoặc bị thu hồi là `expired`.
- Cổng kích hoạt luôn kiểm bằng chứng lại trên server. Điều kiện chất lượng được đặt trong tiêu chí hồi quy F05. Trình chỉnh policy giữ nguyên giá trị quality floor của các phiên bản cũ khi lưu.

## Success Criteria

- Admin quản lý được catalog và policy có ba mức. Bộ nghiệm thu có ca model tắt hoặc cấu hình lỗi bị loại khi chọn ứng viên và ca validate policy không khả dụng.
- Admin thấy kết quả kiểm tra provider/model và có thể dùng model đã xác minh trong draft. Test bao phủ quyền Admin, lỗi key/quyền model, retry và catalog trước nâng cấp.
- Bộ nghiệm thu có ca từ chối ngoài quyền, thiếu bằng chứng, report không đạt, lệch phiên bản, thiếu xác nhận, kích hoạt hợp lệ và khôi phục hợp lệ. Mỗi thao tác thành công ghi đúng version và người thực hiện.
- Sau thay đổi active, request đang xử lý tiếp tục theo snapshot đã chốt, request mới nhận snapshot theo trạng thái mới.

## Assumptions

- Tập model, độ ưu tiên giữa các mục tiêu và cách xác định hiệu lực bằng chứng chốt cùng F01/F05 trong plan. Màn quản trị theo [Wireframe G1](../../docs/g1/Wireframe_UI_Flow.md). Fixture gate dùng để kiểm tra phát triển F03; điều kiện phát hành dùng kết quả F05 thật.
- Cấu hình `injection_action` (`flag`/`block` trong `config_hash`) và quy trình kích hoạt Global Policy (`scope=("global",)` qua cổng hồi quy F05) được mô tả tại [Đặc tả 009 — Nâng cấp Guardrail & Global Policy](../009-router-safety-global-policy/spec.md).
