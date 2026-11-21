# Hợp đồng F03 với F01 và F05

## Snapshot cho F01

Sau khi xác thực Gateway key và quyền sử dụng app, F01 gọi `read_active_snapshot(database_url, application_id)` từ `src/services/postgres_policy_store.py` đúng một lần để chọn policy cho request. Hàm lấy phiên bản active của app trước, sau đó dùng bản toàn hệ thống. Hàm trả `None` khi app không tồn tại, đã tắt hoặc chưa có policy áp dụng. F01 giữ nguyên kết quả trong cả lượt chính và các lượt dự phòng. Bản local demo có cơ chế chọn cấu hình riêng.

Kết quả là `PolicyVersion` chứa `policy_id`, `version` và `snapshot`. Snapshot chứa scope, rules theo `task_type` và độ khó, thứ tự fallback, constraints, hành vi khi hết tuyến, model và `config_hash`. Dùng tuyến `default/<difficulty>` khi task chưa được khai báo. Khi classifier thiếu tín hiệu, dùng `default/<uncertain_difficulty>`. Gắn `policy_id` và `version` vào metadata vận hành.

Mỗi model ghim `catalog_revision`, tên model, provider ID/kind, context limit và lịch sử giá. `ModelSnapshot.price_at(dispatched_at)` chọn bản giá có `effective_from` mới nhất không vượt thời điểm dispatch có múi giờ. Giá tính theo USD trên một triệu token, dùng bản mới ngay tại mốc hiệu lực. Ghi `id` của bản giá cho F04. Nếu thiếu giá hoặc usage, biểu diễn chi phí là chưa có dữ liệu.

F01 kiểm tra binding catalog và trạng thái khả dụng trước dispatch. `catalog_revision(provider, model)` dùng để đối chiếu catalog hiện hành với snapshot khi chuẩn bị lượt gọi. F01 chịu trách nhiệm làm sạch PII, hạn chế egress và đọc credential ở backend theo binding được tin cậy.

## Ứng viên và bằng chứng cho F05

F05 dùng `read_candidate_snapshot(database_url, policy_id, version)` để lấy chính xác ứng viên đã lưu. Hàm trả `None` khi cặp ID/version không tồn tại. API Admin tương đương là `GET /api/v1/admin/routing-policies/{policy_id}/versions/{version}/snapshot`. Sửa draft tạo version mới, nên một lượt eval đang chạy có thể tiếp tục dùng snapshot đã đọc.

F05 kết hợp `config_hash` và phiên bản F03 với các revision runtime để dựng `candidate_snapshot_hash`. Cấu hình eval ghim scope, baseline Fixed Model, classifier/router, prompt/template, sampling/retry, safety/PII, model/provider revisions và lịch giá. Profile production cũng ghim dataset held-out, rubric/scorer, tiêu chí được duyệt và thời hạn hiệu lực. Với policy cấp app, scope bằng ID của app đó. Với policy toàn hệ thống, tập app do profile production đã duyệt xác định.

`src/services/f03_evidence.py` cung cấp `F05GateProvider` dùng `GateResolver` của F05. Bộ dựng `expected_binding` nhận chính ứng viên đang được kiểm tra và chỉ đọc dữ liệu tin cậy của backend. API chỉ nhận `evaluation_run_id` và không dùng nội dung báo cáo do trình duyệt cung cấp. Khi nối nguồn production, factory từ `get_policy_gate` nhận `PostgresPolicyStore`. Dùng `store.conn` để khởi tạo resolver trong giao dịch F03. Kho F05 cần giữ hiệu lực kết quả đọc và khóa thay đổi liên quan đến revoke cho tới khi ghi active, history và audit hoàn tất.

Nguồn production và quality chưa được cấu hình trong nhánh này. Factory mặc định tạo nguồn rỗng. Một lượt eval fixture PASS bị từ chối ở resolver production. Kết quả quality floor bị chặn tại `constraints.quality_floor` cho tới khi có nguồn chất lượng F05 được nối và xác minh.

## Quản trị

- Dùng phiên F02 ở tất cả API quản trị. AI Engineer đọc `GET /api/v1/routing-policy/active?application_id=...` trong app được cấp. `GET /api/v1/models` chỉ trả model thuộc policy áp dụng trong các app được cấp và đang khả dụng.
- `POST /api/v1/admin/routing-policies/{policy_id}/activate` và `/rollback` nhận `{version, evaluation_run_id, confirm}`. Cả hai kiểm tra với cùng nguồn evidence. Chọn phiên bản cũ hơn active cùng scope để khôi phục. API `/activate` cũng giữ hành vi cũ khi áp dụng lại một phiên bản trước.
- `POST /api/v1/admin/routing-policies/{policy_id}/validate?version=...` trả `issues[].path` cho phiên bản được chỉ định. `GET /api/v1/admin/routing-policies/activations` trả lịch sử. `GET /api/v1/admin/f03/audit?limit=50` trả các sự kiện audit mới nhất. Màn Policies đọc `production_gate_available` từ danh sách policy.
- Migration `003_f03_active_and_audit.sql` được áp dụng theo startup PostgreSQL hiện có. Catalog F03 lưu tên biến môi trường trong `secret_ref`. API quản trị chấp nhận tên biến viết hoa và từ chối giá trị khóa thật. Snapshot và audit được lưu với cấu hình định tuyến và tham chiếu cần thiết để kiểm tra.
