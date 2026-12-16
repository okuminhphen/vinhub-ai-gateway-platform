# AIP-01 — System Contracts

## 1. Mục đích và phạm vi

**Trạng thái: bản đề xuất để team review.** Tài liệu quy định giao diện mục tiêu giữa **Frontend (Next.js)**, **Backend (FastAPI)**, **AI Core** và **Data Science/Evaluation** cho [PRD G1](g1/PRD.md). Mục 2, 3.1–3.2, 3.4 (chi tiết trace) và 4 là phần cần review trước để tích hợp Gateway–Playground–Trace. Các endpoint quản trị còn lại cần hoàn thiện schema trước khi giao phần tương ứng cho FE và BE.

| Phạm vi | Giao diện | Trạng thái trong repo |
|---|---|---|
| F01 với provider giả lập | Điểm gọi Python `route_prompt` | Theo [hợp đồng F01](../specs/002-f01-prompt-routing/contracts/f01-routing.md). Chỉ timeout của attempt kích hoạt fallback trong mốc này |
| Gateway G1 | `/v1/chat/completions`, `/v1/models` và Management API dưới `/api/v1` | Giao diện mục tiêu. Bản tích hợp đầu dùng JSON non-streaming |

**5 nhóm chức năng:**

- **F01 — Intelligent Auto Routing**
- **F02 — Application Integration & API Key Management**
- **F03 — Model & Routing Policy Management**
- **F04 — AI Gateway Observability & Monitoring**
- **F05 — Routing Evaluation & Optimization**

**Quy ước chung**

- Base path cho Management API: `/api/v1`; endpoint gọi LLM: `/v1/chat/completions`.
- JSON field dùng `snake_case`; thời gian là ISO 8601 UTC (`2026-11-16T08:00:00Z`); ID là opaque string (ví dụ `app_001`), không dựa vào định dạng ID để viết logic.
- Tiền dùng USD. API G1 biểu diễn tiền bằng chuỗi thập phân, ví dụ `"0.0042"`. Backend tính bằng `Decimal` và lưu bằng `NUMERIC`. Giá/chi phí chưa xác định dùng `null`; `"0"` là số tiền đã xác định bằng 0.
- Request/response API quản trị phải có schema rõ ràng; không lẫn Gateway API key với provider secret.
- Danh sách của Management API có phân trang `limit`, `cursor` và response `items`, `next_cursor` (`null` nếu hết).
- Mutation và yêu cầu gọi model có thể tạo tác dụng hoặc chi phí. Client chỉ retry tự động khi endpoint đã công bố và thực thi hợp đồng idempotency. Retry của provider do AI Core điều phối theo policy.
- Các giá trị, model ID và ngưỡng trong ví dụ chỉ minh họa, không phải kết quả benchmark hay cấu hình đã chốt.

## 2. Xác thực và phân quyền

| Kênh | Credentials | Quyền |
|---|---|---|
| Dashboard → Management API | `Authorization: Bearer <user_access_token>` | RBAC `ai_engineer` / `platform_admin` và quyền trên app |
| Enterprise App → Gateway | Gateway API key (`Authorization: Bearer <gateway_api_key>`) | Chỉ theo application chứa key |
| Gateway → LLM Provider | Provider API key/secret ở server | Không trả cho frontend/client |

- AI Engineer chỉ truy cập application và request/trace mà họ được cấp quyền; mọi query được lọc ở backend.
- Platform Admin xem dữ liệu hệ thống, cấu hình provider/model/policy, chạy evaluation.
- API key chỉ hiển thị **một lần** lúc tạo; database lưu hash, prefix và metadata; khi thu hồi phải bị từ chối ngay.
- Secrets không ghi trong log, response hoặc source control.
- Contract tích hợp chốt loại credential và cách truyền access token. Cơ chế login nội bộ hay OAuth, thời hạn token và refresh token được chốt trong plan F02 trước khi triển khai Login.
- Credential của Dashboard và Gateway key có phạm vi riêng. Backend xác thực tại từng biên và dựng `CallerContext` từ dữ liệu đã xác thực. `app_id` trong URL là tài nguyên cần kiểm tra quyền. Request bị từ chối không gọi classifier/provider.

### 2.1. Error contract dùng chung

```json
{
  "error": {
    "code": "UNAUTHORIZED",
    "message": "Authentication required or invalid credentials",
    "details": null
  },
  "request_id": "req_001"
}
```

| HTTP | `error.code` | Trường hợp |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Request không hợp lệ theo business rule |
| 400 | `STREAM_NOT_SUPPORTED` | Gateway G1 nhận `stream: true` |
| 400 | `INPUT_TOO_LARGE` | Ước lượng đầu vào vượt trần hiệu lực của app trên Active Policy Gateway hoặc Playground. |
| 400 | `UNSUPPORTED_PARAMETER` | Chat Completions nhận tham số OpenAI hợp lệ về schema nhưng Gateway chưa hỗ trợ. `error.param` chỉ rõ trường bị từ chối. |
| 401 | `UNAUTHORIZED` | Thiếu, sai, hết hạn hoặc bị thu hồi credential |
| 403 | `FORBIDDEN` | Role không được phép thực hiện thao tác, hoặc Gateway key thuộc app đã tắt hay không được dùng model yêu cầu |
| 404 | `NOT_FOUND` | Không tìm thấy tài nguyên trong phạm vi được phép |
| 409 | `CONFLICT` | Trùng tên hoặc vi phạm trạng thái |
| 422 | `SCHEMA_VALIDATION_ERROR` | Sai định dạng field |
| 429 | `RATE_LIMIT_EXCEEDED` | Vượt rate limit |
| 500 | `INTERNAL_ERROR` | Lỗi hệ thống ngoài dự kiến |
| 502 | `PROVIDER_ERROR` | Không thể hoàn tất do lỗi provider hoặc không thể trả kết quả đã lọc an toàn |
| 503 | `NO_ROUTE` | Không còn ứng viên hợp lệ và deadline request vẫn còn. Nếu đã gọi ít nhất một model và các model còn lại bị bỏ vì không đủ thời gian, trả `504 GATEWAY_TIMEOUT` |
| 503 | `SERVICE_UNAVAILABLE` | Kho PostgreSQL không sẵn sàng hoặc chưa commit được trace của lượt gọi |
| 504 | `GATEWAY_TIMEOUT` | Vượt deadline toàn request |

`NO_ROUTE` do không còn model hợp lệ mang `error.details` (với Gateway API là `error.details` cạnh `code`):
`{"reason":"NO_ELIGIBLE_MODEL","excluded_reasons":{"<mã lý do>":<số model>}}`. Chỉ lời gọi từ dashboard (Playground) có thêm `excluded_models: [{"model_id","reason"}]`; Gateway key không nhận danh sách model. `message` nêu số model bị loại theo từng mã lý do và không chứa nội dung prompt. Các `NO_ROUTE` khác (chưa có policy active, policy không khớp app) giữ `details` là `null` hoặc vắng.

Trong `gateway_metadata.call_costs` của Playground, mỗi phần tử của `generation` và `classifier` có `model_id`, `status`, `error_code` (`null` khi thành công), `estimated_cost_usd` và `latency_ms` (`null` khi thiếu số đo). Dashboard dùng các trường này để hiện thứ tự, kết quả và thời gian từng lượt khi `fallback_used` là `true`. Phản hồi `/v1` cho Gateway key giữ nguyên envelope.

Management API, gồm Playground, trả body lỗi như trên. Gateway API trả `{"error":{"message":"...","type":"...","code":"..."}}`. Trong Gateway, `type` là `invalid_request_error` cho 4xx (trừ 429), `rate_limit_error` cho 429 và `server_error` cho 5xx. Cả hai API dùng `x-request-id` trên phản hồi Gateway/Playground, kể cả lỗi trước bước routing. Một mã tương quan trên phản hồi lỗi không bảo đảm có trace.

Tài nguyên thuộc app không tồn tại hoặc nằm ngoài phạm vi người gọi đều trả `404 NOT_FOUND`. Lỗi công khai chỉ chứa thông tin an toàn để hiển thị. Deadline toàn request thắng timeout của từng attempt khi hai mốc trùng nhau.

## 3. API Contracts

### 3.1. F02 — Auth, Application & API Key

| Method | Endpoint | Vai trò | Kết quả |
|---|---|---|---|
| POST | `/api/v1/auth/login` | Public | `{"email","password"}` → `{"access_token","token_type":"bearer","expires_in"}`. Có giới hạn tần suất và khoá tạm |
| POST | `/api/v1/auth/logout` | Cả hai | Thu hồi mọi access token của user, trả `204` |
| GET | `/api/v1/auth/me` | Cả hai | User và role |
| GET | `/api/v1/applications` | Engineer/Admin | Danh sách app theo quyền |
| POST | `/api/v1/applications` | Engineer/Admin | Tạo app, trả `201` |
| GET | `/api/v1/applications/{id}` | Có quyền đọc app hoặc Admin | Chi tiết app |
| PATCH | `/api/v1/applications/{id}` | Có quyền quản lý app hoặc Admin | Cập nhật app |
| GET | `/api/v1/applications/{id}/keys` | Có quyền quản lý app hoặc Admin | Danh sách metadata keys |
| POST | `/api/v1/applications/{id}/keys` | Có quyền quản lý app hoặc Admin | Tạo key, hiện plaintext **một lần** |
| DELETE | `/api/v1/keys/{id}` | Có quyền quản lý app hoặc Admin | Thu hồi key, trả `204` |
| GET | `/api/v1/admin/audit-events` | Admin | Nhật ký audit F02, mới nhất trước, phân trang bằng cursor |
| GET | `/api/v1/applications/{id}/integration` | Có quyền đọc app hoặc Admin | F02-05: `gateway_endpoint`, `models_endpoint`, hướng dẫn xác thực và mẫu `curl` với key giả `gw_YOUR_GATEWAY_KEY` |
| POST | `/api/v1/applications/{app_id}/playground` | Engineer có quyền trên app hoặc Admin | Thử Auto Routing bằng danh tính app, trả `200` với kết quả F01 |
| POST | `/api/v1/applications/{app_id}/playground/levels` | Engineer có quyền trên app hoặc Admin | So sánh model và chi phí ước tính ở 5 mức độ, không gọi model |

F02-05: `gateway_endpoint`, `models_endpoint` và mẫu `curl` dựng từ `GATEWAY_PUBLIC_BASE_URL` khi biến được đặt, không phụ thuộc `Host` hay scheme của request. Biến trống thì dựng từ URL của request.

Người tạo app có quyền quản lý app. Quyền đọc, quyền quản lý và quyền sử dụng Playground được kiểm tra theo quyền đã cấp. Với endpoint thu hồi key, backend tra app của key trước khi kiểm tra quyền. App tồn tại trong phạm vi nhưng đã tắt trả `409 CONFLICT` ở Playground.

**Phiên đăng nhập:**

- Access token mang `token_version` của user lúc cấp. Đăng xuất, khoá tài khoản (`status=disabled`) hoặc đổi mật khẩu làm tăng `token_version`, nên mọi token cũ của user trả `401 UNAUTHORIZED` ngay, kể cả token chưa hết hạn. Đăng xuất thu hồi phiên trên mọi thiết bị.
- Email sai, mật khẩu sai và tài khoản bị khoá trả cùng một lỗi `401 UNAUTHORIZED`. Backend luôn chạy hàm băm mật khẩu để thời gian phản hồi không cho biết email có tồn tại hay không.
- `POST /api/v1/auth/login` giới hạn số lượt mỗi phút theo IP (`AUTH_LOGIN_PER_IP_PER_MINUTE`, mặc định 20) và theo email (`AUTH_LOGIN_PER_EMAIL_PER_MINUTE`, mặc định 10). Sau `AUTH_LOCKOUT_FAILURES` lần sai liên tiếp (mặc định 5) trong `AUTH_LOCKOUT_MINUTES` phút (mặc định 15), email bị khoá tạm đến khi lần sai cũ nhất ra khỏi cửa sổ. Đăng nhập đúng xoá bộ đếm lần sai. Vượt giới hạn hoặc đang khoá trả `429 RATE_LIMIT_EXCEEDED` với `Retry-After`, áp dụng như nhau cho email có và không tồn tại. Bộ đếm dùng Redis khi có `REDIS_URL`, Redis lỗi thì tạm đếm trong bộ nhớ. IP lấy từ kết nối TCP; chỉ đặt `AUTH_TRUST_FORWARDED_FOR=true` khi backend đứng sau reverse proxy ghi đè `X-Forwarded-For`.
- Response dưới `/api/v1/auth/` có `Cache-Control: no-store`. Mọi response của backend có `X-Content-Type-Options: nosniff`.
- Dashboard giữ access token trong `sessionStorage` và gửi qua header `Authorization`. CORS không bật credentials và chỉ cho method `GET`, `POST`, `PATCH`, `DELETE` cùng header `Authorization`, `Content-Type`, `Idempotency-Key`, `X-Gateway-Cache`. Production từ chối khởi động khi `CORS_ORIGINS` rỗng, có `*` hoặc có origin `http://` không phải loopback.


**POST `/api/v1/applications`**

Request:
```json
{"name":"IT Helpdesk","description":"Internal IT support application"}
```
Response `201`:
```json
{
  "id":"app_001",
  "name":"IT Helpdesk",
  "description":"Internal IT support application",
  "status":"active",
  "allow_external_egress":false,
  "created_at":"2026-11-16T08:00:00Z"
}
```
Trường `allow_external_egress` có mặt ở mọi phản hồi `GET`/`POST`/`PATCH` của Application, mặc định `false` (trừ khi biến môi trường `F02_DEFAULT_EXTERNAL_EGRESS=true`). Chỉ Platform Admin được ghi `allow_external_egress` qua `PATCH /api/v1/applications/{id}`; vai trò khác nhận `403 FORBIDDEN`. Khi giá trị thay đổi, backend ghi sự kiện audit `application.egress_updated` với `details: {"before": bool, "after": bool}`; khi tạo mới, `application.create` ghi kèm `details.allow_external_egress`. Quyền egress thực tế của app là phép OR giữa cột DB này (khi app đang `active`) và danh sách `F01_EXTERNAL_EGRESS_APP_IDS`.

**POST `/api/v1/applications/{id}/keys`**

Request:
```json
{"name":"Development Key","expires_at":"2027-03-01T00:00:00Z"}
```
`expires_at` tuỳ chọn, ISO 8601 có múi giờ (thiếu múi giờ trả `422`), phải ở tương lai (không thì `400 VALIDATION_ERROR`). Bỏ trống là key không hết hạn.

Response `201` (**chỉ endpoint tạo key có field `key`**):
```json
{
  "id":"key_001",
  "name":"Development Key",
  "key":"gw_example_secret",
  "prefix":"gw_exam",
  "created_at":"2026-11-16T08:00:00Z",
  "expires_at":"2027-03-01T00:00:00Z"
}
```

GET danh sách key chỉ trả `{id, name, prefix, created_at, revoked_at, expires_at}`; tuyệt đối không trả lại `key`. Từ thời điểm `expires_at`, Gateway từ chối key với `401 UNAUTHORIZED` như key sai, trước khi đọc cache hay gọi provider.

**GET `/api/v1/admin/audit-events`**

Chỉ Platform Admin (Engineer trả `403 FORBIDDEN`). Query `limit` (1–200, mặc định 50) và `cursor` (lấy từ `next_cursor` của trang trước; cursor sai trả `400`). Response:
```json
{
  "items":[{
    "id":"aud_001","occurred_at":"2026-12-01T03:00:00Z","actor_id":"usr_001","actor_label":"engineer@example.org",
    "action":"api_key.revoke","target_type":"api_key","target_id":"key_001","application_id":"app_001",
    "details":{"name":"Development Key"}
  }],
  "next_cursor":null
}
```
`action` gồm `application.create` (`details` gồm `name` và `allow_external_egress`), `application.update` (`details.fields` là các trường đổi), `application.disable`, `application.enable`, `application.egress_updated` (`details` gồm `before` và `after`), `api_key.create` (`details` có tên và `expires_at`), `api_key.revoke`, `user.disable`, `user.enable`, `user.revoke_sessions`. Thao tác từ CLI vận hành có `actor_id = null` và `actor_label = "cli:manage_user"`. Sự kiện không chứa key, tiền tố key, mật khẩu hay secret. Thu hồi lại key đã thu hồi không ghi thêm sự kiện. Chưa có API đổi quyền thành viên app nên chưa có sự kiện `application_member.*`; bảng đã chấp nhận `target_type = "application_member"` cho thao tác đó.

**GET `/api/v1/applications/{app_id}/playground/models` — F02-06**

Dùng access token và quyền Playground trên app. Trả `{"items":["model_001"]}` gồm các ID khả dụng theo policy đang kích hoạt của app, cùng tập model cụ thể với `/v1/models`. Giao diện tự thêm lựa chọn Auto routing. App ngoài quyền trả `404 NOT_FOUND`. App đã tắt trả `409 CONFLICT`.

**POST `/api/v1/applications/{app_id}/playground` — F02-06**

Ngoài các trường của Gateway, body nhận `routing_mode` (không bắt buộc): `sieu_tiet_kiem`, `tiet_kiem`, `can_bang`, `dam_bao` hoặc `dam_bao_cao`. Giá trị này thay mức độ suy từ policy cho riêng request đó. Chỉ Playground nhận trường này; gửi bằng Gateway key trả `422`, vì mức độ của app do policy quyết định. `POST .../playground/levels` nhận `messages`, `tools`, `response_format` và trả `{"items":[{"level","model","estimated_cost_usd","source"}]}`; app không dùng router IRT trả `409 CONFLICT`.

`gateway_metadata.call_costs` của Playground có hai mảng `generation` và `classifier` theo thứ tự gọi. `estimated_cost_usd` là chuỗi thập phân hoặc `null`. `latency_ms` là số mili giây đã đo của lượt gọi, khớp `attempts` hoặc `auxiliary_calls` trong trace. Payload cũ có thể thiếu `latency_ms`. Lượt chưa gọi vắng mặt, ví dụ chọn model thủ công thì mảng classifier rỗng. Tổng `estimated_cost_usd` của request vẫn `null` khi thiếu bất kỳ phần chi phí bắt buộc nào.

```json
{
  "model": "auto",
  "messages": [{"role": "user", "content": "Phân tích một yêu cầu hỗ trợ nội bộ"}]
}
```

- Body nhận `messages`, `temperature` tùy chọn và `model` mặc định `auto`. Chọn model cụ thể bỏ qua classifier, giữ egress, che PII, ngân sách, rate limit và cache của Gateway. Model ngoài policy đang kích hoạt trả `403 FORBIDDEN` trước khi gọi classifier hoặc provider.
- FE gửi access token của người dùng. Backend kiểm tra quyền trên `app_id`, dựng `CallerContext` và gọi trực tiếp cùng dịch vụ `route_prompt` mà Gateway dùng. FE không cần gửi hay lưu Gateway key cho luồng này.
- `200` dùng schema completion của mục 3.2 và bổ sung `gateway_metadata.policy_name` khi có tên policy. Khi chọn model cụ thể, `gateway_metadata.difficulty_source` và `routing.difficulty_source` trong trace là `explicit`. FE đọc `gateway_metadata.request_id` và mở `GET /api/v1/requests/{request_id}` bằng access token. Lỗi theo Management API ở mục 2.1. FE giữ prompt khi request lỗi để người dùng có thể thử lại.

### 3.2. F01 — Gateway / Intelligent Auto Routing

| Method | Endpoint | Xác thực | Chức năng |
|---|---|---|---|
| POST | `/v1/chat/completions` | Gateway API key | Request với `model="auto"` hoặc model được phép |
| GET | `/v1/models` | Gateway API key | Danh sách model ID được phép, gồm `auto` |

**Request (non-stream):**
```http
POST /v1/chat/completions
Authorization: Bearer <GATEWAY_API_KEY>
Content-Type: application/json
```
```json
{
  "model":"auto",
  "messages":[
    {"role":"user","content":"Phân tích nguyên nhân lỗi 502 trong hệ microservices"}
  ],
  "stream":false,
  "temperature":0.2,
  "max_completion_tokens":256
}
```

`max_tokens` và `max_completion_tokens` là hai trường tùy chọn kiểu số nguyên dương. Khi có cả hai, Gateway lấy giá trị nhỏ hơn rồi áp trần runtime, model, context và ngân sách của policy. Giá trị sai kiểu, không dương hoặc trường không hỗ trợ trả `422`. Trần yêu cầu là một phần của khóa response cache.

**Response `200` (tương thích cấu trúc Chat Completions, mở rộng `gateway_metadata`):**
```json
{
  "id":"chatcmpl_001",
  "object":"chat.completion",
  "created":1794816000,
  "model":"model_balanced",
  "choices":[
    {
      "index":0,
      "message":{"role":"assistant","content":"Lỗi 502 có thể đến từ upstream..."},
      "finish_reason":"stop"
    }
  ],
  "usage":{"prompt_tokens":120,"completion_tokens":350,"total_tokens":470},
  "gateway_metadata":{
    "request_id":"req_001",
    "task_type":"incident_analysis",
    "difficulty":"hard",
    "classification_confidence":0.92,
    "selected_model":"model_strong",
    "actual_model":"model_balanced",
    "policy_version":"policy_v1",
    "routing_reason":"Hard reasoning task; quality-first policy",
    "fallback_used":true,
    "latency_ms":11620,
    "estimated_cost_usd":"0.0051",
    "safety_flags":[],
    "cache":"miss",
    "cache_bypass_reason":null,
    "cache_source_request_id":null
  }
}
```

**Quy định:**

- Request yêu cầu `model` và `messages`. `role` là `system`, `user`, `assistant` hoặc `tool`; `content` là chuỗi. `temperature` tùy chọn trong `[0, 2]`. Khi bỏ `stream`, backend mặc định `false`. `stream: true` trả `400 STREAM_NOT_SUPPORTED`. Thiếu trường bắt buộc, trường ngoài các trường được nhận diện dưới đây, enum hoặc kiểu sai trả `422 SCHEMA_VALIDATION_ERROR`. Body đúng schema nhưng không có message `user` chứa văn bản khác khoảng trắng trả `400 VALIDATION_ERROR`.
- Gateway và Playground nhận `tools` (tối đa 128, chỉ `type: "function"`, tên khớp `[A-Za-z0-9_-]{1,64}`), `tool_choice`, `parallel_tool_calls` và `response_format` (`text`, `json_object`, `json_schema`). `tool_choice` và `parallel_tool_calls` bị bỏ qua khi không có `tools`, trừ `required` hoặc tên hàm cụ thể trả `400 VALIDATION_ERROR`. Khi model gọi tool, `finish_reason` là `tool_calls`, `message.tool_calls` chứa lời gọi và `content` có thể là `null`. Gateway không chạy tool.
- Với router IRT và `model: "auto"`, request có message cuối là kết quả tool sẽ chạy tiếp trên model đã gọi tool, không định tuyến lại (`routing_reason` là `Tool loop; same model`). Gateway nhận ra model qua ID tool call nên client phải gửi lại đúng `id` đã nhận. Câu hỏi mới của người dùng, ID không do Gateway cấp, hoặc model không còn được phép thì định tuyến lại. Model đang giữ bị lỗi thì chuyển sang model dự phòng như thường.
- Mỗi message `tool` cần `tool_call_id` của message assistant ngay trước nhóm đó, và mọi tool call phải có kết quả trước message kế tiếp. Trùng tên tool, thiếu hoặc thừa kết quả trả `400 VALIDATION_ERROR` trước khi gọi provider. Ứng dụng phải gửi lại nguyên `id`: ID của Gemini chứa chữ ký cần cho lượt sau.
- Gateway đổi tham số theo từng hãng. Claude Opus, Sonnet 5.5 và Qwen không nhận mọi kiểu ép gọi tool; Claude không nhận `json_object` hay `json_schema` thiếu `strict`; DeepSeek và Qwen không nhận `json_schema`. Ở các trường hợp đó Gateway thay bằng câu hướng dẫn trong system message, nên không bảo đảm tuyệt đối như tham số gốc: ứng dụng vẫn phải kiểm tra JSON và tên tool. DeepSeek tắt suy nghĩ khi hội thoại có tool. Claude từ 4.7 và GPT 6.x không nhận `temperature` khác 1, Gateway bỏ trường này.
- PII trong nội dung, đối số tool, kết quả tool, mô tả tool và schema được che trước khi rời Gateway và khôi phục trong đối số trả về. Guardrail xét kết quả tool như nội dung người dùng, và xét đối số tool như đầu ra.
- Sau xác thực Gateway key và kiểm tra rate limit, `POST /v1/chat/completions` trả `400 UNSUPPORTED_PARAMETER` cho `functions` và `function_call` khác `null` trước khi xét message.
- Gateway xét message theo chỉ số tăng dần. Trong từng message, `400 UNSUPPORTED_PARAMETER` ưu tiên theo thứ tự `role: "function"`, `function_call` khác `null` của assistant, `name` khác `null` (riêng message `tool` thì bỏ qua `name`), rồi đến `content` dạng mảng. `error.param` chỉ trường bị từ chối, ví dụ `functions`, `messages[1].role`, `messages[1].function_call`, `messages[0].name` hoặc `messages[0].content`.
- Gateway bỏ qua `tool_calls: []` và giá trị `null` của `tool_calls`, `function_call`, `tool_call_id` và `name`. Chỉ message assistant có `tool_calls` chứa phần tử hoặc `function_call` khác `null` có thể bỏ `content` hoặc gửi `content: null` mà qua được schema. Role `tool` bắt buộc có `tool_call_id`, role khác không được có. Các trường lạ, role không hợp lệ, kiểu sai và trường tool ở sai role trả `422 SCHEMA_VALIDATION_ERROR`.
- Cả `STREAM_NOT_SUPPORTED` và `UNSUPPORTED_PARAMETER` đều tính vào rate limit và trả `x-request-id`. Gateway dừng trước khi định tuyến hoặc lưu trace.
- Active Policy Gateway và Playground áp dụng trần đầu vào nhỏ hơn giữa `F01_MAX_INPUT_TOKENS` và `constraints.max_input_tokens` của routing policy đang hiệu lực. Gateway tính `64 + tổng(32 + số byte UTF-8)`, dùng nội dung dài hơn giữa bản gốc và bản đã che PII cho mỗi message, rồi cộng số byte của tool call, `tools` và `response_format`. Vượt trần trả `400 INPUT_TOO_LARGE` cùng kích thước ước lượng, trần hiệu lực và `x-request-id` trước khi gọi classifier, Jev hoặc provider. Request trong trần nhưng thiếu tuyến do context model hoặc ngân sách trả lỗi định tuyến theo policy.
- Gateway chỉ thử model dự phòng khi loại lỗi của lượt nằm trong `fallback_on` của policy: `timeout`, `rate_limited` (429), `server_error` (5xx được phân loại lỗi máy chủ), `connection` hoặc `auth` (401/403 từ provider). Policy mới mặc định bật cả năm loại. Lỗi 400, lỗi nội dung và lỗi chưa phân loại kết thúc request. Phản hồi rỗng (`OUTPUT_TOKEN_LIMIT`, `EMPTY_COMPLETION`) luôn thử model tiếp theo nếu còn hạn, không phụ thuộc `fallback_on`; hết model thì trả `502` với mã đó. Mỗi lượt ghi `error_code` là `ATTEMPT_TIMEOUT`, `PROVIDER_RATE_LIMITED`, `PROVIDER_SERVER_ERROR`, `PROVIDER_CONNECTION_ERROR`, `PROVIDER_BAD_REQUEST`, `PROVIDER_AUTH_ERROR`, `PROVIDER_CONTENT_REJECTED`, `PROVIDER_ERROR`, `OUTPUT_TOKEN_LIMIT` hoặc `EMPTY_COMPLETION`; lượt thành công là `null`. Ở cấp request, ngoài tập mã lỗi trước đó, bổ sung `400 SAFETY_BLOCKED` khi policy đặt `injection_action="block"` và prompt khớp dấu hiệu prompt injection (chặn trước khi gọi classifier và provider, lưu trace với `safety_flags=["prompt_injection"]`, chi phí bằng `0`, trả kèm `request_id`). [Quy tắc F01-07](../specs/002-f01-prompt-routing/spec.md#f01-07--fallback-theo-loại-lỗi) · [Đặc tả nâng cấp bảo mật 009](../specs/009-router-safety-global-policy/spec.md)
- Khi circuit của provider mở, router ghi lý do bỏ qua `provider_circuit_open` cho model tương ứng. Bước bỏ qua diễn ra trước khi dispatch nên không phát sinh lượt gọi hoặc chi phí.
- Ví dụ là một ca fallback thành công. `selected_model` là lựa chọn ban đầu. `actual_model` là model tạo kết quả cuối và bằng `model` ở cấp completion. `fallback_used` cho biết đã gọi model khác sau khi gọi model được chọn ban đầu. Retry trên cùng model không tính là fallback.
- Mọi trường trong `gateway_metadata` của ví dụ đều có mặt. Trường phân loại có thể là `null` nếu không phân loại, chẳng hạn model được chỉ định trực tiếp. `usage` ở cấp completion là token của attempt trả kết quả và có thể là `null` nếu provider không báo. `estimated_cost_usd` là ước tính trên mọi attempt tính được theo usage và bảng giá, trả `null` khi chưa đủ dữ liệu để tính tổng. Ngân sách dispatch của router là số đo riêng. `latency_ms` là độ trễ toàn request.
- Khi dùng rubric cục bộ, Gateway và trace giữ nhãn độ khó thực tế và trả `null` ở trường confidence vì rubric chưa được hiệu chuẩn để sinh điểm.
- Bộ lọc che key Gateway do F02 cấp nếu key xuất hiện trong tin nhắn gửi ra provider hoặc trong phản hồi model.
- Bộ che PII dùng token đánh số theo loại trong từng request, ví dụ `[EMAIL_1_<nonce>]` và `[PHONE_1_<nonce>]`. Nonce chỉ gồm chữ cái để bộ che không nhận nhầm token ở lượt kiểm tra tiếp theo. Ánh xạ nằm trong bộ nhớ của request. Phản hồi chỉ khôi phục token đầy đủ thuộc chính request đó. Bí mật dùng `[SECRET]` và luôn giữ bản che. Classifier nhận bản che không đánh số. `pii_masked_count` đếm mọi mục được che trong đầu vào. Bộ che nhận diện số điện thoại Việt Nam (kể cả dạng `+84` và cách nhóm), CCCD 12 số có mã tỉnh `001`–`096` và số thẻ 13–19 chữ số qua kiểm tra Luhn.
- Với Active Gateway, `F01_RESPONSE_PII_FILTER` điều khiển PII do model tự sinh trong phản hồi. `off` giữ nguyên, `mask` che (mặc định), `block` trả lỗi khi phát hiện PII. Đặt `F01_RESPONSE_PII_FILTER_OVERRIDES` theo dạng `app1:off,app2:block` để áp chế độ riêng cho từng app. Cache bỏ qua request có PII và không lưu phản hồi còn PII.
- `safety_flags` liệt kê tín hiệu an toàn của request, hiện gồm `prompt_injection` khi tin nhắn `user` khớp mẫu injection đã biết (tiếng Anh và tiếng Việt, sau chuẩn hóa NFKC và loại bỏ ký tự ẩn). Với `injection_action="flag"` (mặc định), Gateway ghi nhận cờ, bỏ qua cache và vẫn định tuyến; với `injection_action="block"`, Gateway từ chối ngay với `400 SAFETY_BLOCKED` trước khi gọi classifier hoặc provider và ghi trace lỗi với chi phí `0`. Backend chỉ ghi log mã mẫu khớp, không ghi nội dung prompt. Mảng rỗng khi không có tín hiệu.
- `POST /v1/chat/completions` giới hạn số request mỗi ứng dụng trong cửa sổ trượt 60 giây theo `GATEWAY_RATE_LIMIT_PER_MINUTE` (mặc định 60, `0` để tắt). Vượt giới hạn trả `429 RATE_LIMIT_EXCEEDED` với header `Retry-After` tính bằng giây và không gọi provider. Request nhận `429` không tính thêm vào giới hạn. Khi backend có `REDIS_URL`, các tiến trình dùng chung bộ đếm trong Redis (khoá theo `APP_ENV` và ID ứng dụng, tự hết hạn sau một cửa sổ). Không có `REDIS_URL` thì mỗi tiến trình đếm trong bộ nhớ. Redis không trả lời trong 250 ms thì tiến trình đó tạm đếm trong bộ nhớ và thử lại Redis sau 5 giây; trong lúc đó giới hạn tính riêng từng tiến trình và request vẫn được phục vụ. Khi Redis lỗi, tạm đếm trong bộ nhớ thay vì từ chối request (đã duyệt ngày 29/11/2026).
- `gateway_metadata` là phần mở rộng của AIP-01. Gateway công bố `x-request-id`, `x-routed-model` và `x-fallback-used` trên response thành công. `request_id` là cùng một mã trong body, header, history và trace. Trace dùng Management API và nằm trong phạm vi quyền app của người gọi.
- Gateway và Playground dùng chung cache F01 và giới hạn số request theo app. Cache tắt mặc định. Khi policy theo app bật cache, các request giống hệt có thể nhận cùng câu trả lời trong TTL, kể cả khi `temperature > 0` hoặc bỏ trống. Gửi header `X-Gateway-Cache: bypass` để bỏ qua đọc và ghi. Giá trị khác không thể ép bật cache.
- Response thành công và lỗi đã lưu trace trả header `X-Gateway-Cache` và `gateway_metadata.cache` cùng giá trị `hit`, `miss` hoặc `bypass`. Với `bypass`, `cache_bypass_reason` là `disabled`, `egress_denied`, `preview`, `client`, `safety`, `pii`, `safety_check` hoặc `store_unavailable`. Với `hit`, `usage` là `null`, chi phí là 0, `cache_source_request_id` trỏ tới trace có usage gốc và cache hit có mã request riêng. Khi Redis không đọc được, F01 chuyển sang đường gọi provider. Khi Redis không ghi được sau một lượt miss đã có trace, lượt đó giữ trạng thái miss và vẫn trả phản hồi.
- Với model chỉ định trực tiếp, backend vẫn kiểm tra quyền app, model allowlist và policy. Chế độ này không tự chuyển sang model khác. `auto` mới đi theo tuyến fallback của policy.
- `GET /v1/models` trả `{ "object": "list", "data": [{ "id": "auto", "object": "model", "created": 1794816000, "owned_by": "gateway" }] }`. Danh sách là dữ liệu đã lọc cho app của Gateway key. `created` dùng Unix giây.

### 3.3. F03 — Provider, Model & Routing Policy

| Method | Endpoint | Role | Nội dung |
|---|---|---|---|
| GET/POST | `/api/v1/admin/providers` | Admin | Danh sách / kiểm tra kết nối rồi tạo provider |
| PATCH | `/api/v1/admin/providers/{id}` | Admin | Cập nhật trạng thái/cấu hình hoặc xác minh lại |
| GET | `/api/v1/admin/providers/{id}/available-models` | Admin | Model ID do hãng liệt kê cho provider đang bật và đã xác minh |
| GET/POST | `/api/v1/admin/models` | Admin | Danh sách / gọi thử model rồi tạo |
| GET | `/api/v1/admin/router/models` | Admin | Router IRT: `{available, provider_ids, api_models}`. `api_models` là tên API router chấm điểm được, rẻ → đắt, bỏ model router tắt; router không trả lời thì `available=false`. Trang Models dùng để gắn nhãn "Router chọn được" |
| PATCH | `/api/v1/admin/models/{id}` | Admin | Cập nhật model hoặc gọi thử lại |
| GET/POST | `/api/v1/admin/routing-policies` | Admin | Danh sách / tạo policy draft |
| PATCH | `/api/v1/admin/routing-policies/{id}` | Admin | Sửa draft, sinh `version` mới |
| POST | `/api/v1/admin/routing-policies/{id}/validate` | Admin | Kiểm tra logic/model refs của phiên bản được chỉ định |
| POST | `/api/v1/admin/routing-policies/{id}/activate`, `/rollback` | Admin | Áp dụng phiên bản hợp lệ sau xác nhận của Admin |
| POST | `/api/v1/admin/routing-policies/{id}/deploy`, `/api/v1/admin/guardrail-policies/{id}/deploy` | Admin | Công bố phiên bản dùng chung và áp dụng cho danh sách app đã chọn |
| POST | `/api/v1/admin/guardrail-policies/{id}/detach` | Admin | Gỡ một phiên bản guardrail khỏi một app |
| GET | `/api/v1/guardrail-policy/active?application_id={id}` | Engineer/Admin | Danh sách `active_versions` của app có quyền đọc |
| GET | `/api/v1/admin/routing-policies/{id}/versions` | Admin | Liệt kê phiên bản |
| GET | `/api/v1/admin/routing-policies/{id}/versions/{version}/snapshot` | Admin | Đọc snapshot ứng viên chính xác |
| GET | `/api/v1/admin/routing-policies/activations` | Admin | Lịch sử kích hoạt và khôi phục |
| GET | `/api/v1/admin/f03/audit` | Admin | Sự kiện audit gần nhất |
| DELETE | `/api/v1/admin/applications/{app_id}/response-cache` | Admin | Xóa cache của app và ghi audit |
| GET | `/api/v1/routing-policy/active?application_id={id}` | Engineer/Admin | Snapshot đang áp dụng theo quyền app |
| GET | `/api/v1/models` | Engineer/Admin | Thông tin public của model khả dụng |

**Xác minh catalog.** POST provider nhận `name`, `base_url`, `secret_ref`, `kind` và `status` như trước. Backend nhận `kind=external` và các cặp chính xác `https://api.openai.com/v1` / `OPENAI_API_KEY`, `https://generativelanguage.googleapis.com/v1beta` / `GEMINI_API_KEY`, `https://api.groq.com/openai/v1` / `GROQ_API_KEY`, cùng ba hãng router IRT chọn được qua điểm cuối tương thích OpenAI: `https://api.anthropic.com/v1` / `ANTHROPIC_API_KEY`, `https://api.deepseek.com/v1` / `DEEPSEEK_API_KEY` và `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` / `DASHSCOPE_API_KEY`. Backend kiểm tra kết nối qua API danh sách model của hãng. POST model yêu cầu provider đã xác minh và đang bật, model ID chính xác, `context_limit`, `capabilities.max_output_tokens` và giá input/output. Backend gửi một prompt tổng hợp ngắn để xác nhận model có thể trả văn bản.

API `available-models` chỉ trả `{items: [{id}]}` từ endpoint chính thức, dùng credential của bản ghi provider. Gemini chỉ đưa model có `generateContent` vào danh sách. Với OpenAI, Groq và ba hãng tương thích OpenAI, backend cần gọi thử model để xác nhận khả năng sinh văn bản. Giá và giới hạn token vẫn do Admin nhập. Danh sách và lỗi đọc danh sách không tạo bản ghi catalog.

`POST /api/v1/admin/providers` và `PATCH /api/v1/admin/providers/{id}` nhận thêm `api_key` chỉ ghi. Khi cung cấp, API xác minh chính key đó và lưu bản mã cùng nhà cung cấp trong một giao dịch. Response có `credential_last4` hoặc `null` cho kết nối dùng biến môi trường. F01 và F05 đọc cùng kết nối đã ghim. Thay key trên kết nối đang được policy active sử dụng trả `409 CONFLICT` với `details.reason=PROVIDER_ACTIVE`. Admin có thể đăng ký kết nối ứng viên và đưa model tương ứng vào policy mới để xét qua F05.

Admin có thể thêm `"verify": true` vào PATCH để xác minh lại cùng lúc lưu. Kiểm tra kết nối lại hoặc đổi endpoint/tham chiếu provider đặt lại trạng thái xác minh của các model liên quan. Đổi giới hạn token bằng PATCH thường đặt lại trạng thái model. Phản hồi catalog bổ sung `verified_at` (UTC hoặc `null`). Trường `secret_ref` vẫn chỉ chứa tên tham chiếu cấu hình. Không lưu giá trị key, prompt trả lời hay payload lỗi hãng. Kiểm tra thất bại không ghi catalog hoặc audit. Envelope lỗi chứa `details.field` và `details.retryable`, với mã `CREDENTIAL_MISSING`, `CREDENTIAL_INVALID`, `PROVIDER_PERMISSION_DENIED`, `PROVIDER_QUOTA_EXCEEDED`, `PROVIDER_RATE_LIMITED`, `PROVIDER_TIMEOUT`, `PROVIDER_UNAVAILABLE`, `MODEL_UNAVAILABLE`, `MODEL_CHAT_UNSUPPORTED`, `MODEL_PROBE_FAILED`, `MODEL_CONFIG_REQUIRED`, `PROVIDER_NOT_SUPPORTED` hoặc `PROVIDER_NOT_VERIFIED`. Admin có thể gửi lại cùng thông tin sau lỗi tạm thời.

Ví dụ phản hồi khi gọi đúng model ID nhưng key thiếu quyền trên hãng:

```json
{
  "error": {
    "code": "PROVIDER_PERMISSION_DENIED",
    "message": "Key chưa được cấp quyền cho thao tác này tại provider.",
    "details": {"field": "model_name", "retryable": false}
  },
  "request_id": "req_example"
}
```

F01 và F03 đều loại model khai báo `capabilities.chat: false` khỏi tuyến chat. Bỏ trống trường này vẫn tương thích với catalog cũ. Gọi thử trả `MODEL_CHAT_UNSUPPORTED` tại `details.field=capabilities.chat`. Validate Policy báo cùng mã tại `models[<model_id>].capabilities.chat`, kể cả khi model đã có `verified_at`.

Probe chạy ngoài giao dịch ghi. Backend chỉ lưu sau khi probe thành công và giao dịch mới xác nhận cấu hình cùng các ràng buộc duy nhất. Cấu hình bị thay đổi trong lúc probe trả HTTP 409 với `details.reason=CATALOG_CHANGED_DURING_VERIFICATION` và `details.retryable=true`. Nếu Gemini báo nhu cầu cao với HTTP 503 khi gọi thử model, backend đợi một giây và gửi lại một lần. Nếu lần sau vẫn quá tải, API trả `PROVIDER_OVERLOADED` (HTTP 503) và `details.retryable=true`.

Policy chưa từng áp dụng chỉ validate thành công khi mọi model được tham chiếu đủ cấu hình và đã xác minh. Validate báo theo vị trí tham chiếu với mã `MODEL_NOT_VERIFIED` hoặc `PROVIDER_NOT_VERIFIED`. Policy active và lịch sử trước nâng cấp tiếp tục sử dụng snapshot hiện có. Kích hoạt vẫn yêu cầu Admin xác nhận phiên bản.

`application_id` trong draft chọn scope app. Giá trị `null` chọn scope toàn hệ thống. Validate yêu cầu đủ ba tuyến `default` và báo lỗi theo `issues[].path` nếu cấu hình ngưỡng chất lượng khi chưa có nguồn đáng tin cậy. [Hợp đồng bàn giao F03](../specs/004-f03-model-routing-policy/contracts/integration.md)

**Trạng thái cấu hình runtime.** `GET /api/v1/admin/routing-policies` trả thêm `runtime_drift_mode` (`warn` hoặc `off`) và `runtime_checks[]`, mỗi phần tử cho một scope đang có policy active: `{application_id, version, evaluation_run_id, status, reason}`. `status` là `match`, `drift` hoặc `unverified`; `reason` là `FINGERPRINT_MISMATCH`, `RUNTIME_UNAVAILABLE`, `EVIDENCE_UNAVAILABLE`, `FINGERPRINT_NOT_RECORDED` hoặc `null`. `GET /api/v1/routing-policy/active` trả thêm `runtime_check: {status, reason}` cạnh `active` (`null` khi tắt báo cáo; response `{"active": null}` không đổi). Trạng thái phục vụ quan sát runtime. Nếu client truyền `evaluation_run_id`, activate và rollback trả `409 SNAPSHOT_MISMATCH` khi bằng chứng được yêu cầu lệch cấu hình đã ghim. Nhóm chốt chỉ cảnh báo, không chặn traffic (đã duyệt ngày 29/11/2026).

**Giới hạn server.** `GET /api/v1/admin/routing-policies` trả `runtime_limits` cho Platform Admin, gồm `max_cost_usd` (chuỗi thập phân USD/request), `max_input_tokens` (ước lượng byte UTF-8 gồm phần đóng gói message), `request_timeout_ms` (số nguyên ms cho toàn request) và `attempt_timeout_ms` (số nguyên ms cấu hình cho mỗi lượt gọi). API đọc cấu hình của Active Policy Gateway đang chạy. Khi gateway đó chưa được khởi tạo, API đọc cấu hình F01 từ môi trường. Giá trị policy có thể siết thêm giới hạn của server. `constraints.max_input_tokens` nhận số nguyên từ 128 hoặc `null`. Bỏ trường này hoặc đặt `null` sẽ dùng trần server. PATCH thay toàn bộ object `constraints` khi gửi object này. Phiên bản thiếu trần riêng giữ `config_hash` tương thích với snapshot trước thay đổi.

**Policy create request:**
```json
{
  "name":"Default Routing Policy",
  "rules":[
    {"difficulty":"easy","primary_model":"model_fast","fallback_models":["model_balanced"]},
    {"difficulty":"medium","primary_model":"model_balanced","fallback_models":["model_strong"]},
    {"difficulty":"hard","primary_model":"model_strong","fallback_models":["model_balanced"]}
  ],
  "constraints":{"quality_floor":0.85,"max_cost_per_request_usd":"0.05","max_input_tokens":8192},
  "fallback_on":["timeout","rate_limited","server_error","connection","auth"]
}
```

`response_cache` tùy chọn khi tạo, bỏ trống khi PATCH thì kế thừa. Cấu hình gồm `enabled` (mặc định `false`), `ttl_seconds` (số nguyên từ 1 đến 86.400, mặc định 300) và `data_classification` (`synthetic`, `internal_non_sensitive` hoặc `null`). Có thể bật cache cho policy theo app hoặc policy dùng chung với một trong hai loại dữ liệu được phép. Trường này nằm trong snapshot và `config_hash`, nên bật, tắt, sửa TTL hoặc sửa loại dữ liệu đều cần phiên bản cấu hình hợp lệ và xác nhận Admin trước khi có hiệu lực. Vùng key tách theo app và lần áp dụng phiên bản.

Admin xóa cache theo app qua DELETE. API trả `204` nếu xóa thành công, kể cả khi app chưa có mục lưu, và ghi `response_cache.purge` vào audit. App ngoài phạm vi hoặc thiếu trả `404`. Kho không khả dụng trả `503`. Xóa không thay đổi policy.

`fallback_on` tùy chọn khi tạo (bỏ trống dùng cả năm loại, gồm `auth`) và khi PATCH (bỏ trống kế thừa giá trị đã lưu). Giá trị ngoài năm loại trên trả `422`. Validate báo `FALLBACK_ERRORS_EMPTY` hoặc `DUPLICATE_FALLBACK_ERROR` tại `fallback_on`.

`injection_action` tùy chọn khi tạo (mặc định `"flag"`, chấp nhận `"flag"` hoặc `"block"`) và khi PATCH (bỏ trống kế thừa giá trị đã lưu). Trường này nằm trong snapshot và `config_hash`, nên thay đổi giữa `flag` và `block` sinh phiên bản mới và cần xác nhận Admin trước khi kích hoạt.

**Đề xuất `smart_routing` theo app (FR-011).** `GET /api/v1/admin/applications/{application_id}/policy-recommendations?days=7` dành cho Platform Admin. `days` từ 1 đến 30. Kết quả chỉ đọc, gồm cửa sổ, số trace đã quét, policy hiệu lực và `smart_routing_proposal` khi có tín hiệu.

`status` là `no_app_policy` khi thiếu policy áp dụng được, `no_supported_signal` khi không có thay đổi có căn cứ, hoặc `proposed`. Đề xuất gồm `signal` (`fallback`, `latency`, `cost` hoặc `reliability`), `smart_routing`, `max_cost_per_request_usd`, `sample_count`, `trace_ids` và số đo liên quan. Khi policy có trần input riêng, đề xuất trả thêm `max_input_tokens` với giá trị đang lưu. `proposal` tiếp tục phục vụ snapshot cũ dùng tuyến cố định. App thiếu hoặc tắt trả `404`, nguồn F04 hoặc Gateway không khả dụng trả `503`. [Đặc tả tối ưu theo app](../specs/010-app-policy-optimization/spec.md)

**Policy response:**
```json
{
  "id":"policy_001",
  "version":"policy_v1",
  "name":"Default Routing Policy",
  "status":"draft",
  "response_cache":{"enabled":false,"ttl_seconds":300,"data_classification":null},
  "rules":[
    {"difficulty":"easy","primary_model":"model_fast","fallback_models":["model_balanced"]},
    {"difficulty":"medium","primary_model":"model_balanced","fallback_models":["model_strong"]},
    {"difficulty":"hard","primary_model":"model_strong","fallback_models":["model_balanced"]}
  ],
  "constraints":{"quality_floor":0.85,"max_cost_per_request_usd":"0.05"},
  "fallback_on":["timeout","rate_limited","server_error","connection","auth"]
}
```

**Trạng thái phiên bản policy.** Với policy dùng chung, `published_at` xác định bản nháp hay bản đã công bố, còn `active_versions` cho biết từng app đang chạy bản nào. Trường `status` tương thích API cũ. `active` là bản đang được áp dụng, `superseded` là bản đã được thay thế và `draft` là trạng thái mặc định. Nếu có dữ liệu F05, API có thể trả các trạng thái `evaluating`, `passed`, `failed`, `expired` cùng `latest_evaluation_run_id` và `criteria_approved_by` để đọc lịch sử. Admin xác nhận áp dụng phiên bản hợp lệ trực tiếp.

**Kích hoạt và khôi phục policy.** `POST /api/v1/admin/routing-policies/{id}/activate` và `/rollback` nhận `{ "version": "policy_v1", "confirm": true, "reason": "Đã kiểm tra cấu hình và xác nhận áp dụng." }`. `version` là snapshot bất biến gồm policy và cấu hình ảnh hưởng kết quả. `reason` bắt buộc dài 20–500 ký tự và có ít nhất 3 từ sau khi bỏ khoảng trắng đầu cuối, không chứa từ gõ lặp một chữ cái (ví dụ `jjjjj`). Luật này áp dụng chung cho kích hoạt, khôi phục và `POST /deploy` của Routing Policy và Guardrail Policy. Lỗi validation trả `422`.

**Policy dùng chung.** Tạo Routing Policy bằng `scope: "shared"`, `smart_routing` hợp lệ và bỏ trống `application_id`. Tạo Guardrail Policy dùng chung bằng cách bỏ trống `application_id`. `POST /deploy` trên policy nhận `{ "version": "policy_v1", "application_ids": ["app_a", "app_b"], "confirm": true, "reason": "Áp dụng cấu hình cho các app đã chọn." }`. Mảng rỗng công bố phiên bản. Mảng có ID công bố nếu cần rồi gán chính xác phiên bản cho các app được chỉ định trong một giao dịch. Nếu một app nằm ngoài phạm vi quyền, API trả `404` và giao dịch không ghi dữ liệu.

Response trả `version`, `published_at` và `activations[]` với mỗi thay đổi thực tế gồm `application_id`, `action` và `previous_version`. Gán lại đúng bản hiện hành không thêm lịch sử. Chọn bản đã dùng trước đó cho một app ghi `rollback`. API danh sách trả `scope` và `published_at` cho bản mới nhất, cùng `active_versions` theo app và `policy_id` của mỗi lần gán. Lưu bản nháp hoặc công bố riêng không đổi phiên bản đang chạy.

Mỗi app có một gán Routing Policy. Guardrail lưu một gán cho mỗi cặp app và policy, nên nhiều Guardrail Policy có thể chạy đồng thời trên một app. Cập nhật một phiên bản Guardrail chỉ đổi gán của policy được chọn. `POST /detach` nhận `application_id`, `version` hiện hành, `confirm: true` và `reason`. Phiên bản đã thay đổi trả `409 ACTIVE_VERSION_CHANGED` trong `error.details.reason`. Thao tác ghi lịch sử `detach` và audit. Tra cứu active của Guardrail trả `active_versions` đầy đủ. Trường `active` tương thích chứa snapshot khi app chỉ có một gán, còn lại trả `null`.

Backend kiểm tra phiên bản, catalog và quyền Admin trước khi ghi active, lịch sử và audit. `evaluation_run_id` là trường tùy chọn cho caller cũ muốn yêu cầu đối chiếu F05. Khi có mã lượt chạy, bằng chứng phải đạt và còn hiệu lực cho đúng phiên bản, dataset và bộ tiêu chí. Bằng chứng thiếu, sai hoặc hết hạn trả `409 CONFLICT` kèm lý do trong `error.details.reason`. Khi `F03_REQUIRE_SECOND_APPROVER=true`, Admin đã duyệt bộ tiêu chí của lượt hồi quy không được xác nhận kích hoạt hoặc khôi phục bằng lượt đó. Trường hợp này trả `409 CONFLICT` với `error.details.reason=SECOND_APPROVER_REQUIRED`. Bằng chứng cũ chưa có người duyệt vẫn qua các kiểm tra hiện hành.

Khôi phục dùng cùng luồng xác nhận cho phiên bản cũ đã lưu. Backend ghi lý do, người xác nhận, phiên bản cũ/mới và thời điểm trong cùng giao dịch cập nhật phiên bản active và audit. Bản ghi giữ mã lượt F05 nếu caller cũ đã gửi mã. Request đang xử lý giữ snapshot đã chụp.


### Policy Advisor và thử nghiệm routing theo app

Đường quản trị dưới `/api/v1/admin/applications/{application_id}` dùng quyền Platform Admin.
Các response của Advisor và A/B có `Cache-Control: no-store`. Các thao tác chat, duyệt proposal và bắt đầu/dừng thử nghiệm nhận `Idempotency-Key`.

| Tài nguyên | Thao tác |
| --- | --- |
| `policy-chat` | Gửi tin nhắn, trả `session_id`, `status`, `outcome`, `reason`, `tools`, lời trả lời, `latency_ms`, `cost_usd` và `proposal_id` nếu có. Chi phí để trống khi thiếu usage hoặc giá của bất kỳ lượt model nào. Lượt thành công có outcome `proposal_ready`, `no_signal`, `blocked` hoặc `answered`. Khi chưa đọc được dữ liệu, trả `status=no_tool`. Lỗi tool trả `200` với `status=tool_error` và hoàn tất lượt hiện tại. Đọc hoặc xóa phiên tại `policy-chat/{session_id}` theo actor và app. |
| `policy-preferences` | Đọc preference. PATCH cần `expected_version` và `confirmed`. |
| `policy-proposals` | Liệt kê, đọc snapshot trước/sau và bằng chứng. Quyết định tại `policy-proposals/{id}/decision` lưu audit và có thể tạo draft F03. |
| `routing-experiments` | Lưu manifest với A là policy hiệu lực và B là draft của app. Admin xác nhận riêng qua `/{id}/start` hoặc `/{id}/stop`. Đọc mẫu, độ phủ, chênh lệch và lý do chưa kết luận tại `/{id}`. |
| `alert-destinations` | Đọc và cập nhật opt-in theo kênh email/Slack. API chỉ trả tham chiếu đích đã cấu hình. |
| `alert-deliveries` | Đọc kết quả gửi từng kênh, bao gồm retry, lỗi và trạng thái chưa xác nhận. |

Tạo hoặc bắt đầu A/B live với `assignment_unit=gateway_key` yêu cầu tối thiểu `ceil(10000 * max(5, min_samples_per_arm) / min(share_bps, 10000 - share_bps))` Gateway key phân biệt. Nếu thiếu, API trả `422 EXPERIMENT_UNDERPOWERED` với `required_keys` và `provided_keys`. Chia theo request dùng ID do server tạo. Danh sách `eligible_key_ids` rỗng cho phép mọi Gateway key còn hiệu lực của app tham gia. A/B live yêu cầu app đã opt-in và dùng Gateway key, còn Playground chạy policy active.

`held_out_run_id` tùy chọn. Admin bắt đầu bằng xác nhận trực tiếp và lý do 10–500 ký tự. Khi bỏ qua trường này, thời hạn bằng chứng bằng `ends_at`. Khi có ID, hệ thống kiểm gate tương thích với manifest cũ. Mỗi request đủ điều kiện chỉ thực thi snapshot A hoặc B, gồm cả cấu hình `smart_routing` của nhánh được phục vụ.

Báo cáo A/B trả `results.assignment_unit` và dùng đơn vị này để kiểm số mẫu quan sát và SRM. `results.warnings` có `request_unit_shared_clients` với live theo request để ghi nhận một client có thể gặp cả A và B. Cảnh báo này không làm mất delta. Báo cáo cũng trả `results.reservations.pending`, `results.reservations.unknown_usage` và `results.cost_coverage_complete`. Nếu cost là chỉ số chính và độ phủ chưa đủ, delta để trống. Sau 150 giây, job F04 thử đối chiếu trace đã lưu. Nếu chưa có trace, job giữ phần dự trù và ghi `unknown_usage`.

Telemetry chat Advisor lưu metadata từng lần gọi model theo app, actor, session và lượt. Giá lấy từ cấu hình classifier F01 khi cùng model, hoặc từ giá catalog OpenAI đúng model khi khác. Chi phí chat hiện được ghi riêng.

Trace F04 có thể có `experiment` với ID thử nghiệm, nhánh được gán, nhánh phục vụ, version/hash phục vụ và lý do lệch. Các trace cũ có trường này rỗng. Kết quả thử live và kết quả tạo draft đều dẫn về luồng xác nhận kích hoạt F03. [Hợp đồng Spec Kit 010](../specs/010-app-policy-optimization/contracts/api-and-tools.md)

### 3.4. F04 — Monitoring & Trace

| Method | Endpoint | Role | Nội dung |
|---|---|---|---|
| GET | `/api/v1/metrics/summary` | Engineer/Admin | Tổng quan theo phạm vi quyền |
| GET | `/api/v1/metrics/by-model` | Engineer/Admin | Theo model |
| GET | `/api/v1/requests` | Engineer/Admin | Lịch sử request, filter + cursor |
| GET | `/api/v1/requests/{request_id}` | Engineer/Admin | Chi tiết routing và fallback attempts theo mã từ Gateway/Playground |
| GET/POST | `/api/v1/admin/alert-thresholds` | Admin | Xem và tạo ngưỡng chi phí hoặc độ trễ theo phạm vi và cửa sổ đo |
| PATCH | `/api/v1/admin/alert-thresholds/{id}` | Admin | Cập nhật hoặc tắt ngưỡng |
| GET | `/api/v1/alerts` | Engineer/Admin | Cảnh báo Dashboard lọc theo quyền app |


**GET `/api/v1/metrics/summary?from=2026-11-01&to=2026-11-16&application_id=app_001`**

Response:
```json
{
  "total_requests":2450,
  "successful_requests":2400,
  "total_cost_usd":"12.5",
  "total_tokens":1200000,
  "average_latency_ms":1200,
  "p95_latency_ms":2600,
  "fallback_count":35,
  "error_count":50,
  "cache":{
    "hits":150,
    "misses":50,
    "bypasses":2250,
    "hit_rate":0.75,
    "hit_latency":{"p50_latency_ms":8,"p95_latency_ms":24},
    "miss_latency":{"p50_latency_ms":780,"p95_latency_ms":1300}
  }
}
```

Các bộ lọc `from` và `to` là mốc UTC nửa mở `[from, to)`. Để trống một mốc giữ đầu cửa sổ tương ứng mở. Overview chủ động gửi bảy ngày UTC gồm hôm nay làm mặc định cho các truy vấn liên quan.

Summary đếm cache hit trong `total_requests` và `successful_requests`. Cache hit có chi phí 0 và không tạo attempt. `cache.hit_rate` là `hits / (hits + misses)` hoặc `null` khi không có lượt đủ điều kiện. `hit_latency` và `miss_latency` trả P50/P95 theo mẫu độ trễ cấp request, hoặc `null` khi thiếu mẫu. `bypasses` đếm riêng và trace cũ chưa có trạng thái vẫn được tính vào tổng request.

Summary giữ `daily_requests` và bổ sung `daily_metrics`. Mỗi phần tử mang `date` (UTC), `total_requests`, `total_cost_usd`, `total_tokens`, `error_rate`, `p95_latency_ms` và `coverage` cùng cấu trúc KPI. Danh sách chỉ chứa ngày có request trong phạm vi đã lọc. Ngày vắng có 0 request và các số đo khác là `null`. Chi phí và token cộng theo attempt có số đo. P95 dùng mẫu latency cấp request trong ngày, áp dụng cùng cách tính KPI.

`provider_breakdown` gồm `provider_id`, `provider_name`, `total_attempts`, `total_tokens`, `total_cost_usd` và `coverage`. Một attempt đóng góp cho provider của model đã gọi, kể cả khi lỗi hoặc fallback. Provider coverage gồm `tokens` và `cost_attempts`. Hai trường provider có thể là `null` nếu thiếu mapping.

`GET /api/v1/metrics/by-model` trả `quality: null` khi không có nguồn hợp lệ và Overview hiển thị `N/A`. Mỗi điểm có `application_id`, `model_id`, `score`, mã quan sát `source` và `source_type` gồm `live`, `fixture`, `imported_benchmark` hoặc `null`. F04 chỉ đọc điểm trong các app có quyền và thuộc nhóm model của cửa sổ trace được chọn.

Lịch sử hỗ trợ `fallback_used`, `error_code` ở cấp request và `attempt_status`, `attempt_error_code` ở cấp lượt gọi. Khi có `model_id` cùng bộ lọc lượt gọi, cùng một attempt phải thỏa tất cả điều kiện. Áp dụng các bộ lọc trước khi phân trang và trong phạm vi app được quyền đọc.

Khi vận hành chuyển lịch sử, lọc theo app nhận trên Overview và Request Traces sẽ tính cả request được chuyển.
Request ID và quyền đọc tiếp tục dựa trên bản ghi nguồn.

**GET `/api/v1/requests/{request_id}`**

Response:
```json
{
  "id":"req_001",
  "application_id":"app_001",
  "created_at":"2026-11-16T08:00:00Z",
  "status":"success",
  "classification":{"task_type":"incident_analysis","difficulty":"hard","confidence":0.92},
  "routing":{
    "selected_model":"model_strong",
    "actual_model":"model_balanced",
    "fallback_models":["model_balanced"],
    "policy_version":"policy_v1",
    "reason":"Hard reasoning task; quality-first policy"
  },
  "attempts":[
    {"model_id":"model_strong","attempt_number":1,"status":"timeout","latency_ms":10000,"error_code":"ATTEMPT_TIMEOUT","usage":{"prompt_tokens":120,"completion_tokens":0,"total_tokens":120},"estimated_cost_usd":"0.0009"},
    {"model_id":"model_balanced","attempt_number":2,"status":"success","latency_ms":1500,"error_code":null,"usage":{"prompt_tokens":120,"completion_tokens":350,"total_tokens":470},"estimated_cost_usd":"0.0042"}
  ],
  "usage":{"prompt_tokens":120,"completion_tokens":350,"total_tokens":470},
  "estimated_cost_usd":"0.0051",
  "latency_ms":11620,
  "fallback_used":true,
  "pii_masked_count":0,
  "error_code":null
}
```

- `id` bằng `gateway_metadata.request_id` và `x-request-id` của lượt gọi tương ứng. `status` là `success`, `error` hoặc `cancelled`. `routing.actual_model`, `usage`, `classification` hoặc `routing` có thể là `null` nếu bước tương ứng chưa hoàn tất. Khi thất bại, `error_code` là mã công khai của kết quả cuối. Các attempt được xếp theo `attempt_number`, gồm các lượt dispatch và lượt mô phỏng đã ghi nhận. `ATTEMPT_TIMEOUT` là lỗi một lượt, `GATEWAY_TIMEOUT` là lỗi deadline toàn request. `SIMULATED_TIMEOUT` ghi lượt timeout mô phỏng với usage và chi phí bằng 0. Thẻ `[simulate-timeout]` có hiệu lực trong demo local khi bật fault injection và với app được cấp phép trong `F01_FAULT_INJECTION_APP_IDS`. Trên production, để trống biến này trừ các app dành riêng cho demo.
- `classification` lấy từ Small LLM classifier khi có. `routing.reason` cho biết nguồn nhãn: `Small LLM classification` khi confidence đạt ngưỡng, `Low classifier confidence; policy safe route` khi dưới ngưỡng và router dùng nhãn an toàn của policy, `Difficulty-based routing` khi classifier lỗi hoặc không chạy và router dùng rubric cục bộ, `Policy default for uncertain prompt` khi rubric cũng không đủ căn cứ. Với hai nguồn rubric, `task_type` là `general` và `confidence` là `null`.
- `usage` cấp trace là usage của attempt trả kết quả, giống Gateway. Số liệu monitoring tổng hợp token và chi phí từ các attempt có dữ liệu của đúng model. Đếm request logic một lần, kể cả khi có nhiều attempt. `latency_ms` cấp request bao gồm phân loại, gọi model và hoàn tất phản hồi.
- Danh sách Request Traces, chi tiết trace và metadata Playground trả `recorded_cost_usd` là số tiền đã ghi nhận tính bằng USD, dạng chuỗi thập phân hoặc `null` nếu chưa biết chi phí nào. Khi thiếu phí một lượt, `estimated_cost_usd` cấp request vẫn là `null`. Dashboard hiển thị phần tiền ghi nhận (kể cả 0) cùng nhãn “Chưa đủ dữ liệu để tính tổng”. Chi phí của lượt chưa đủ dữ liệu tiếp tục là `null`.
- Trace có `auxiliary_calls` cho lượt classifier đã gửi, với schema số đo giống attempt. Lượt phụ có số thứ tự riêng, không xuất hiện trong chuỗi fallback. Token trả về client và `usage` cấp trace vẫn là usage của lượt sinh phản hồi. Chi phí cấp request và metrics cộng các lượt sinh và lượt phụ có giá và usage. Request thiếu số đo ở một lượt giữ chi phí cấp request là `null`.
- Lịch sử và trace có `cache`, `cache_bypass_reason`, `cache_source_request_id`. Với hit, `attempts` và `auxiliary_calls` đều rỗng, `usage` là `null`, chi phí 0, và `routing` giữ model cùng policy đã tạo phản hồi nguồn. Dùng API trace thông thường để mở mã nguồn trong cùng phạm vi quyền. Trace cũ có các trường cache là `null`. Khi chỉ lọc theo `model_id`, cache hit khớp model đã sinh phản hồi.
- Trace mặc định chỉ chứa metadata đã lọc. API trace không trả prompt, câu trả lời, key hoặc lỗi provider thô. Backend trả `404` khi trace ngoài quyền. Với request đã được nhận vào router và kết thúc khi caller còn kết nối, ghi trace trước khi trả kết quả cuối để Playground có thể mở ngay.
- Request và toàn bộ attempt commit cùng nhau. Khi kho trace không commit được, Gateway và Playground trả `503 SERVICE_UNAVAILABLE` cùng mã tương quan. `latency_ms` của request và attempt dùng `null` khi thiếu số đo.
- Cảnh báo tối thiểu cần có chỉ số, giá trị đo, ngưỡng, thời gian và phạm vi (`application_id` hoặc toàn hệ thống). Quy tắc tạo cảnh báo, cửa sổ và schema quản lý chi tiết thuộc plan [F04](../specs/005-f04-observability-monitoring/spec.md). Chỉ cảnh báo khi có dữ liệu và giá trị vượt ngưỡng.

### 3.5. F05 — Evaluation

| Method | Endpoint | Role | Nội dung |
|---|---|---|---|
| GET | `/api/v1/admin/evaluations/datasets` | Admin | Danh sách dataset |
| POST | `/api/v1/admin/evaluations/runs` | Admin | Bắt đầu run, trả `202` |
| GET | `/api/v1/admin/evaluations/runs/{id}` | Admin | Trạng thái + báo cáo |
| GET | `/api/v1/applications/{app_id}/evaluation-reports/{report_id}` | Engineer có quyền trên app hoặc Admin | Xem báo cáo đã chia sẻ cho app |

**Request:**
```json
{
  "kind":"regression",
  "dataset_id":"routerbench_subset",
  "dataset_version":"v1",
  "strategies":["fixed_model","intelligent_router"],
  "baseline_model_id":"model_strong",
  "policy_id":"policy_001",
  "policy_version":"policy_v1",
  "criteria_version":"criteria_v1"
}
```

**Response `202`:**
```json
{"run_id":"eval_001","status":"pending"}
```

Nếu ứng dụng của lượt live nằm ngoài phạm vi được phép gọi provider, `POST /api/v1/admin/evaluations/runs` trả `400 INVALID_EVALUATION` với `error.details.reason = "APP_EGRESS_DENIED"`. Backend từ chối trước khi tạo lượt chạy hoặc gọi provider. Các lỗi cấu hình khác vẫn có mã `INVALID_EVALUATION`.

**Response `200` khi completed:**
```json
{
  "run_id":"eval_001",
  "kind":"regression",
  "dataset_id":"routerbench_subset",
  "dataset_version":"v1",
  "policy_id":"policy_001",
  "policy_version":"policy_v1",
  "criteria_version":"criteria_v1",
  "completed_at":"2026-11-16T08:00:00Z",
  "valid_until":"2026-11-17T08:00:00Z",
  "status":"completed",
  "results":[
    {"strategy":"fixed_model","quality_score":0.93,"total_cost_usd":"12.0","average_latency_ms":2200},
    {"strategy":"intelligent_router","quality_score":0.91,"total_cost_usd":"5.0","average_latency_ms":1400}
  ],
  "regression":{"status":"pass","quality_delta":-0.02,"notes":"Meets agreed threshold"}
}
```

`kind` là `benchmark` hoặc `regression`. Chỉ regression dùng phiên bản held-out và bộ tiêu chí đã chốt mới có thể cấp bằng chứng kích hoạt. `status` của run là `pending | running | completed | failed`. `regression.status` là `pass | fail | insufficient_data`; thiếu số đo bắt buộc không thể trả `pass`. `valid_until` lấy từ quy định hiệu lực của bộ tiêu chí. Hai chiến lược chạy trên cùng tập request và cùng cách chấm. Held-out không dùng để tune policy. Engineer chỉ xem bản đã chia sẻ cho đúng app và nhận `404` khi ngoài phạm vi. Schema chia sẻ và báo cáo theo nhóm/case hoàn thiện trong plan [F05](../specs/006-f05-evaluation-optimization/spec.md).

Admin chia sẻ báo cáo benchmark development đã hoàn tất qua `POST /api/v1/admin/evaluations/reports/{report_id}/shares` với `application_id`, rồi công bố qua `POST /api/v1/admin/evaluations/reports/{report_id}/quality-publications` với `application_id`, `model_id`, `strategy`, `rubric_version` và `publication_policy_version`. Máy chủ tính điểm từ dữ liệu benchmark và chỉ dùng policy công bố đã duyệt. Thu hồi grant làm mất quyền đọc quality từ publication tương ứng. Sau khi chia sẻ lại, cần công bố dưới grant mới. [Đề xuất D08](../specs/006-f05-evaluation-optimization/plan.md#d08--công-bố-quality-trên-f04--chờ-duyệt)

Khi chạy CLI hồi quy `python -m src.manage_regression` cho **Global Policy** (`application_id = null`), bắt buộc truyền thêm `--eval-app-id <app_id>` trỏ tới một ứng dụng đang `active` có quyền egress hợp lệ để thực thi tập đánh giá; bằng chứng hồi quy lưu ra vẫn gắn phạm vi `scope = ("global",)` để cổng kích hoạt F03 đối chiếu đúng cho Global Policy.

### 3.6. F04/F05 — Quantitative Trace Simulation & Failure Diagnostics (FR-010)

Metadata-only counterfactual simulation trên dữ liệu trace thực tế (`routing_decision.candidate_probabilities`, `usage`, `attempts`, `VersionedPricing`, `QualityScore`) và tự động phát hiện, khoanh vùng điểm lỗi theo 6 tầng pipeline Gateway. Không thực hiện gọi provider LLM ngoài và không đọc/lưu prompt hay output thô. [Đặc tả 012](../specs/012-quantitative-trace-simulation/spec.md)

| Method | Path | Quyền | Ghi chú |
|---|---|---|---|
| POST | `/api/v1/observability/simulations/run` | Admin hoặc Engineer có quyền trên app | Chạy mô phỏng đa kịch bản (presets + custom) & tính biên Pareto 3 chiều (Cost × Quality/Suitability × P95 Latency) |
| GET | `/api/v1/observability/diagnostics` | Admin hoặc Engineer có quyền trên app | Phát hiện và khoanh vùng điểm lỗi 6 tầng + drift so với cửa sổ baseline, trả về `evidence_trace_ids` và `suggested_fix` |
| POST | `/api/v1/admin/applications/{application_id}/simulations/create-draft` | Admin | Chuyển phương án `smart_routing` đã mô phỏng thành Draft Policy (F03) bất biến; không tự kích hoạt production |

- **RBAC**: Engineer chỉ truy cập được dữ liệu trong `readable_app_ids`; truy cập app ngoài phạm vi nhận `404 NOT_FOUND`. Engineer gọi `create-draft` nhận `403 FORBIDDEN`.
- **Tách bạch chỉ số**: `quality_score` (từ F05 `QualityScore`) tách biệt hoàn toàn với `expected_suitability` (từ xác suất ghi trong trace: xác suất trả lời đúng của router IRT, hoặc xác suất chọn của Jev với trace trước 10/12/2026). Trường `pareto_quality_axis` ghi rõ trục chất lượng được dùng (`f05_quality_score` hoặc `expected_suitability`).

## 4. AI Service Contracts (Backend ↔ AI Core)

AI Core là module Python trong backend FastAPI. Gateway và Playground đều gọi `route_prompt` bất đồng bộ. Bảng dưới đây mô tả biên tích hợp G1. Mốc giả lập vẫn dùng hợp đồng Python của F01, nhận prompt và chỉ fallback khi attempt timeout.

| Kiểu dữ liệu | Nội dung tại biên tích hợp |
|---|---|
| `CallerContext` | Do backend dựng sau xác thực. Gồm loại caller (`user` hoặc `gateway_key`), định danh caller, `application_id` đã kiểm tra và quyền áp dụng. Với user có vai trò. Với Gateway key có ID key. Credential thô chỉ dùng tại biên xác thực. |
| `RoutingRequest` | `request_id`, `messages` đã validate về cấu trúc, `model`, `temperature` tùy chọn. `request_id` và ngân sách/deadline được cấp ở server. Không lấy quyền, policy version hay deadline từ body client. |
| `PolicySnapshot` | Snapshot bất biến lấy từ nguồn policy theo phạm vi của app sau bước xác thực. Gồm version, model hợp lệ, tuyến theo task/độ khó, điều kiện retry/fallback, ngân sách và phương án khi độ tin cậy thấp. Router giữ cùng snapshot suốt lượt xử lý. |
| `RoutingAttempt` | `attempt_number` bắt đầu từ 1, `model_id`, `status` (`success`, `timeout`, `error`, `cancelled`), `latency_ms`, `error_code` an toàn hoặc `null`, `usage` và `estimated_cost_usd` khi có đủ dữ liệu. Chỉ ghi lượt đã dispatch. |
| `RoutingResult` | Hai biến thể phân biệt bằng `status`: `success` có câu trả lời đã lọc, metadata, usage hoặc `null` và attempts. `error` có `request_id`, mã lỗi nội bộ cho phép ánh xạ công khai và thông tin trace đã lọc nếu có. Khi caller hủy, ngừng điều phối, ghi trace `cancelled` nếu đã nhận vào router. |

Backend sở hữu HTTP, auth, RBAC, thời điểm bắt đầu request và mapping lỗi. AI Core sở hữu phân loại, thứ tự dispatch, retry/fallback, ngân sách và lý do định tuyến. `classify`, `route` và `execute` có thể là các bước nội bộ của AI Core. F01 phát metadata đã lọc cho F04. F04 sở hữu nơi lưu trace và kiểm tra quyền đọc. F05 dùng cùng kiểu kết quả với snapshot ứng viên trong môi trường eval.

Gateway kiểm tra quyền egress và che PII trên payload **trước từng lần gửi ra ngoài**, gồm classifier bên ngoài và mọi lần retry/fallback. Nếu không thể gửi an toàn, router chỉ xét nhánh nội bộ còn hợp lệ theo policy hoặc kết thúc bằng lỗi. AI Core lọc phản hồi trước khi trả kết quả. Kết quả muộn không thay thế kết quả đã chốt. Deadline toàn request và hạn mỗi attempt được tính riêng.

| Mã từ biên routing | HTTP | Mã public |
|---|---|---|
| `access_denied` | `404` với app/trace ngoài quyền hoặc `403` khi role/model không được phép | `NOT_FOUND` hoặc `FORBIDDEN` |
| `invalid_prompt` | `400` | `VALIDATION_ERROR` |
| `safety_blocked` | `400` | `SAFETY_BLOCKED` |
| `no_route` | `503` | `NO_ROUTE` |
| `request_deadline` | `504` | `GATEWAY_TIMEOUT` |
| `provider_error` | `502` | `PROVIDER_ERROR` |

Lỗi credential và lỗi schema được xử lý trước khi gọi router theo mục 2.1. Danh sách lỗi provider được phép retry/fallback, taxonomy phân loại, Small LLM và ngưỡng confidence thuộc plan tích hợp F01/F03. Trong mốc giả lập, lỗi ngoài timeout kết thúc request.

## 5. Data Contracts (AI Core / Backend ↔ DB / Evaluation)

| Entity logic | Trường bắt buộc | Sinh ra từ |
|---|---|---|
| `Application` | id, name, owner_id, status, created_at | F02 |
| `GatewayApiKey` | id, application_id, key_hash, prefix, created_at, revoked_at | F02 |
| `Provider` | id, name, base_url, secret_ref, status | F03 |
| `Model` | id, provider_id, model_name, enabled, price_in, price_out, capabilities | F03 |
| `RoutingPolicy` | id, version, name, status, rules/constraints, created_by | F03 |
| `RequestTrace` | id, application_id, task_type, difficulty, confidence, selected_model, actual_model, policy_version, latency_ms, cost_usd, status | F01/F04 |
| `RequestAttempt` | id, request_id, attempt_number, model_id, status, latency_ms, error_code | F01/F04 |
| `EvaluationDataset` | id, name, version, kind, content_hash | F05 |
| `EvaluationRun` | id, kind, dataset_id/version, policy_id/version, criteria_version, status, started_at, completed_at, valid_until | F05 |
| `EvaluationResult` | id, run_id, strategy, quality_score, total_cost_usd, avg_latency_ms | F05 |
| `AuditLog` | id, actor_id, action, entity_type, entity_id, before, after, created_at | F03 + security |

**Chú ý:** `quality_score` của request vận hành **không được tự đặt** khi chưa có phương pháp chấm. Online request có thể không có quality score; evaluation run có score khi evaluator hoàn tất.

## 6. Từ Contracts thiết kế được Database không?

Schema vật lý đề xuất cho đợt Gateway–Playground–Trace và phạm vi các migration tiếp theo nằm trong [Thiết kế database](Database_Design.md).

**Có.** Contract giúp xác định entity, quan hệ, kiểu dữ liệu, quyền truy cập và luồng ghi/đọc. Tuy nhiên **không thể suy ra toàn bộ thiết kế database chỉ từ JSON response**: nhiều field là dữ liệu tính toán (aggregate), nhiều entity cần thêm unique constraint, index, retention, version, migration và giao dịch để đảm bảo tính toàn vẹn.

### 6.1. ERD sơ bộ từ contract

```mermaid
erDiagram
    USERS ||--o{ APPLICATIONS : owns
    APPLICATIONS ||--o{ API_KEYS : has
    PROVIDERS ||--o{ MODELS : provides
    USERS ||--o{ ROUTING_POLICIES : creates
    APPLICATIONS ||--o{ REQUESTS : sends
    ROUTING_POLICIES ||--o{ REQUESTS : governs
    REQUESTS ||--o{ REQUEST_ATTEMPTS : retries
    MODELS ||--o{ REQUEST_ATTEMPTS : executes
    EVALUATION_DATASETS ||--o{ EVALUATION_RUNS : used_by
    ROUTING_POLICIES ||--o{ EVALUATION_RUNS : tested_by
    EVALUATION_RUNS ||--o{ EVALUATION_RESULTS : contains
    USERS ||--o{ AUDIT_LOGS : performs
```

### 6.2. Các bảng PostgreSQL gợi ý

| Bảng | PK / FK quan trọng | Kiểu dữ liệu nổi bật | Index / Constraint cần quan tâm |
|---|---|---|---|
| `users` | PK `id` | email, password_hash hoặc oauth_subject, role | `UNIQUE(email)` |
| `applications` | PK `id`, FK `owner_id → users` | name, description, status | INDEX(owner_id), có thể UNIQUE(owner_id, name) |
| `api_keys` | PK `id`, FK `application_id → applications` | key_hash, prefix, revoked_at | `UNIQUE(key_hash)`, INDEX(application_id) |
| `providers` | PK `id` | name, base_url, secret_ref, status | UNIQUE(name) |
| `models` | PK `id`, FK `provider_id → providers` | capabilities JSONB, enabled, price_in/out NUMERIC | UNIQUE(provider_id, model_name) |
| `routing_policies` | PK `id`, FK `created_by → users` | version, rules JSONB, constraints JSONB, status | UNIQUE(version), INDEX(status); chỉ một active policy nếu thiết kế toàn cục |
| `requests` | PK `id`, FK `application_id → applications`, FK `policy_id → routing_policies` | task_type, difficulty, confidence NUMERIC, cost_usd NUMERIC, latency_ms INTEGER, metadata JSONB | INDEX(application_id, created_at DESC), INDEX(status, created_at) |
| `request_attempts` | PK `id`, FK `request_id → requests`, FK `model_id → models` | attempt_number, latency_ms, error_code | UNIQUE(request_id, attempt_number) |
| `evaluation_datasets` | PK `id` | name, version, kind, content_hash | UNIQUE(name, version) |
| `evaluation_runs` | PK `id`, FK `dataset_id`, FK `policy_id` | status, settings JSONB, started_at | INDEX(status, started_at) |
| `evaluation_results` | PK `id`, FK `run_id` | strategy, quality_score NUMERIC, cost_usd NUMERIC, latency_ms | UNIQUE(run_id, strategy) nếu chỉ lưu summary |
| `audit_logs` | PK `id`, FK `actor_id → users` | before JSONB, after JSONB, created_at | INDEX(created_at DESC), INDEX(actor_id) |

**Gợi ý thiết kế:**

1. Dùng PostgreSQL `UUID` cho PK nếu muốn ID nhất quán; public ID có thể tách khỏi PK để API dùng định danh opaque.
2. Giá và chi phí dùng `NUMERIC(18,8)` hoặc độ chính xác tương đương; không dùng `FLOAT` để tính tiền.
3. `requests` lưu một bản ghi/request, `request_attempts` lưu **nhiều lần gọi** khi retry/fallback. Cần phân biệt model router chọn và model thực thi thành công.
4. `routing_policies.rules` có thể là JSONB cho tiện phát triển; cần validation bằng Pydantic và lưu policy snapshot/version để trace tái lập.
5. `metrics/summary` là dữ liệu **tính từ requests + attempts**, không cần một bảng riêng ngay từ đầu. Chỉ thêm bảng aggregate/materialized view khi tải tăng.
6. `evaluation_runs` nên lưu cấu hình so sánh và version dataset/model; nếu cần xem từng prompt, bổ sung bảng `evaluation_cases` và `evaluation_case_results`.
7. Định nghĩa bảo mật dữ liệu trace: ưu tiên metadata, không lưu prompt/response thô nếu không cần; cấu hình retention và backup.
8. Nếu một application có **nhiều AI Engineer**, thêm bảng `application_members(user_id, application_id, role)` thay vì chỉ dựa vào `owner_id`.
9. Cần quyết định chính sách active policy (`global` hoặc `per-app`) trước khi khóa schema, vì nó ảnh hưởng `routing_policies` và quan hệ với `applications`.

### 6.3. Thứ tự thiết kế DB khuyến nghị

1. Chốt API + AI service schema và trạng thái nghiệp vụ (key revoked, policy draft/active, request error/fallback, eval pending/running/completed).
2. Vẽ ERD và xác định quan hệ 1–N, N–N.
3. Chọn PK/FK, `NOT NULL`, `UNIQUE`, `CHECK`, indexes và kiểu dữ liệu.
4. Viết SQLAlchemy models + Alembic migrations.
5. Dựng seed data cho 2 role, 3 model, 1 policy.
6. Viết integration tests chứng minh API contract đọc/ghi được DB và RBAC đúng.

## 7. Repo contracts và luồng làm song song

Đường dẫn bên dưới bám repo P-135. `contracts/` và file TypeScript sinh tự động là vị trí đề xuất cho bước triển khai.

```text
docs/Contracts.md            # Contract nghiệp vụ để team review
contracts/
  openapi.json                # Bản OpenAPI G1 dùng cho FE và BE
  fixtures/                   # Ví dụ dùng chung cho mock và kiểm thử
src/<module>/api.py          # Route, auth và mapping HTTP của từng module F01–F05
src/models/                  # Kiểu request/response và kiểu routing dùng chung
src/<module>/adapters/       # Biên gọi PostgreSQL, provider và dịch vụ ngoài
client/src/lib/               # API client và type sinh từ OpenAPI
```

- BE sở hữu bản OpenAPI theo version. Chốt schema G1 để FE dùng mock trước khi endpoint chạy. FE sinh type từ `contracts/openapi.json` cùng phiên bản, không lấy OpenAPI của prototype để thiết kế G1. Khi BE triển khai, xuất schema từ FastAPI/Pydantic và kiểm tra nó khớp bản đã chốt trong CI.
- FE và BE dùng cùng fixture cho success, lỗi và dữ liệu `null`. AI dùng dữ liệu tương ứng cho provider giả lập, so khớp thứ tự attempt và kỳ vọng routing. Fixture chỉ dùng dữ liệu tổng hợp, không dùng làm kết quả benchmark thật.

**Phân chia công việc:**

| Thành viên | Trách nhiệm chính |
|---|---|
| BE | OpenAPI, auth/RBAC, HTTP endpoints, ánh xạ lỗi, lưu/đọc trace, DB schema và migrations khi cần |
| FE | Next.js, API client sinh type từ OpenAPI, mock từ fixture và liên kết Playground–Trace |
| AI Core | Kiểu dữ liệu routing, `route_prompt`, phân loại, policy snapshot, giới hạn và điều phối adapter/fallback |
| Data Science | Evaluation dataset schema, evaluation runner, benchmark, metric definitions và regression criteria |

**Bốn fixture nghiệm thu luồng đầu:**

| Fixture | Kỳ vọng chung |
|---|---|
| Thành công | `200` và một attempt. `selected_model` bằng `actual_model`. `fallback_used: false`. Gateway/Playground và trace của cùng request dùng chung mã và metadata. |
| Fallback thành công | Dùng ví dụ F01/F04 ở trên. Cùng `req_001`, `selected_model: model_strong`, `actual_model: model_balanced`, `fallback_used: true`; attempts lần lượt `timeout`, `success`. |
| Ngoài phạm vi app | Token hợp lệ của Engineer A gọi Playground hoặc đọc trace app B thì nhận `404 NOT_FOUND`. Không lộ dữ liệu B. Số lượt classifier/provider bằng 0 khi gửi Playground. |
| Hết deadline toàn request | `504 GATEWAY_TIMEOUT`. Management dùng body mục 2.1, Gateway dùng envelope tương thích Chat Completions, cả hai có `x-request-id`. Không trả completion sau deadline. |

Ví dụ Gateway và Playground có hai credential khác nhau. Khi kiểm thử chúng bằng hai lần gọi độc lập, mỗi lượt có mã riêng. So mã của từng response với trace tương ứng.

**Definition of Done cho contract:**

- Endpoint có request/response schema, ví dụ, status code, auth policy.
- Frontend được generate type từ OpenAPI, không tự đoán field.
- Backend validate schema và chạy test quyền truy cập.
- AI Core có unit tests bảo đảm output đúng Pydantic contract.
- Nếu thay đổi thêm dữ liệu lưu trữ, review migration, khóa ngoại và indexes tương ứng trong phần triển khai.
- Thay đổi breaking contract phải review chung giữa các thành viên liên quan.
