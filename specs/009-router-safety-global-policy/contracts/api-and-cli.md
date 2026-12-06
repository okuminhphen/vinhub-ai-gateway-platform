# Contracts: API, Policy Schema & CLI (Feature 009)

## 1. Application Egress API (F02)

### `PATCH /applications/{app_id}`
- **Quyền**:
  - `platform_admin`: được cập nhật `name`, `status`, và `allow_external_egress`.
  - `ai_engineer`: chỉ được cập nhật ứng dụng thuộc phạm vi được cấp và **không** được gửi `allow_external_egress` (trả `403 FORBIDDEN`).
- **Request bổ sung**:
  ```json
  {
    "allow_external_egress": true
  }
  ```
- **Response (`200 OK`)**: trả đối tượng `Application` có thêm `"allow_external_egress": true | false`.

## 2. Routing Policy API (F03)

### `POST /admin/routing-policies` & `PATCH /admin/routing-policies/{policy_id}`
- **Trường mới (tùy chọn)**:
  ```json
  {
    "injection_action": "flag"
  }
  ```
  - Giá trị hợp lệ: `"flag"` (mặc định) hoặc `"block"`. Giá trị khác trả `422`.
  - Khi `PATCH` không gửi `injection_action`, hệ thống kế thừa từ phiên bản mới nhất.
- **Response**: bổ sung `"injection_action": "flag" | "block"` trong thân policy và trong `GET /routing-policy/active`.

### `POST /admin/routing-policies/{policy_id}/activate` & `/rollback`
- Hỗ trợ cả policy có `application_id = null` (Global Policy) lẫn `application_id = "<app_id>"`.
- Khi caller cũ gửi `evaluation_run_id` cho Global Policy (`application_id = null`), `F05GateProvider` kiểm tra bằng chứng có `binding.scope == ("global",)`, `execution_mode == "live"`, `dataset_split == "held_out"`, `status == "pass"`, khớp `config_hash` và `f01_runtime_hash`, kèm `confirm = true`.

## 3. Gateway Runtime Behavior (F01)

### `POST /v1/chat/completions`
- Khi phát hiện dấu hiệu prompt injection:
  - Nếu `policy.injection_action == "flag"`: giữ nguyên luồng hiện tại — ghi `safety_flags: ["prompt_injection"]` vào trace/metadata, bypass response cache, tiếp tục định tuyến.
  - Nếu `policy.injection_action == "block"`: dừng xử lý trước khi gọi nhà cung cấp sinh câu trả lời, trả HTTP `400` với mã lỗi an toàn `SAFETY_BLOCKED` (không echo prompt thô hay chi tiết regex), ghi trace `status = "blocked"` và `safety_flags: ["prompt_injection"]`.

## 4. Regression CLI (`src/manage_regression.py`)

- Thêm tham số tùy chọn `--eval-app-id <app_id>`:
  - Bắt buộc khi chạy hồi quy cho Global Policy (`snapshot.application_id is None`).
  - Ứng dụng `<app_id>` phải tồn tại, ở trạng thái `active` và có quyền egress (`allow_external_egress = True` hoặc nằm trong `F01_EXTERNAL_EGRESS_APP_IDS`).
  - Kết quả hồi quy và `RegressionApproval` lưu với `scope = ("global",)` để nhận diện đúng phạm vi lượt đánh giá Global Policy.
