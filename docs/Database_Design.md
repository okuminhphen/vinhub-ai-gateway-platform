# AIP-01 — Thiết kế database PostgreSQL

**Trạng thái đề xuất để review trước khi viết migration.** Thiết kế chi tiết ưu tiên luồng Gateway–Playground–Trace. Các mục sau ghi rõ phần mở rộng cần cho quản trị, cảnh báo và đánh giá G1. [System Contracts](Contracts.md) · [PRD G1](g1/PRD.md#9-mô-hình-dữ-liệu-chính) · [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md)

## 1. Quy ước schema

- `id` của các bảng chính dùng `uuid` do backend cấp. HTTP truyền ID dưới dạng opaque string. `requests.id` dùng cùng ID được cấp lúc nhận request để Gateway, Playground, History và Trace tương quan được với nhau.
- Thời điểm dùng `timestamptz`. Cột `created_at` dùng `DEFAULT now()` trừ `requests.created_at`, vốn nhận thời điểm backend bắt đầu xử lý lượt gọi.
- Số tiền dùng USD, lưu `numeric(18,8)` và serialize thành chuỗi thập phân. Giá và chi phí có `CHECK >= 0`. Chi phí chưa xác định lưu `NULL`. Số đếm token và độ trễ dùng `integer` với `CHECK >= 0`. Độ trễ đo bằng mili giây.
- Các cột trong mục 2 mặc định `NOT NULL` trừ khi ghi `NULL`. Cột trạng thái dùng `text` với `CHECK` theo tập giá trị đã chốt. Trạng thái hoặc giá trị tạm đề xuất được ghi tại bảng tương ứng.
- Khóa ngoại giữa các bản ghi nghiệp vụ mặc định `ON DELETE RESTRICT` để giữ lịch sử. `request_attempts.request_id` dùng `ON DELETE CASCADE` để job retention có thể xóa một trace cùng các attempt của nó. Thu hồi key và tắt app/model dùng cập nhật trạng thái.

## 2. Schema cho Gateway–Playground–Trace

### F02 — Danh tính, application và API key

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `users` | `id uuid PK`, `email text`, `role text`, `created_at timestamptz` | `UNIQUE(email)` sau khi chuẩn hóa ở backend. `role IN ('ai_engineer', 'platform_admin')`. Cột định danh đăng nhập bổ sung theo plan F02. |
| `applications` | `id uuid PK`, `owner_id uuid FK → users.id`, `name text`, `description text NULL`, `status text DEFAULT 'active'`, `created_at timestamptz` | `INDEX(owner_id)`. Tập trạng thái đề xuất `active`, `disabled`. |
| `application_members` | `application_id uuid FK → applications.id`, `user_id uuid FK → users.id`, `can_read boolean DEFAULT false`, `can_manage boolean DEFAULT false`, `can_use_playground boolean DEFAULT false` | `PK(application_id, user_id)`, `INDEX(user_id, application_id)`. Đây là phương án đề xuất cho quyền trực tiếp theo người dùng. |
| `api_keys` | `id uuid PK`, `application_id uuid FK → applications.id`, `name text`, `key_hash text`, `prefix text`, `created_at timestamptz`, `revoked_at timestamptz NULL` | `UNIQUE(key_hash)`, `INDEX(application_id, created_at DESC, id DESC)`. `revoked_at >= created_at` khi đã thu hồi. |

`owner_id` ghi người sở hữu. Nếu chọn `application_members`, thao tác tạo app tạo luôn bản ghi cấp quyền ban đầu cho người tạo trong cùng giao dịch. Backend kiểm tra quyền tương ứng với thao tác, dùng `application_id` lấy từ bản ghi key khi thu hồi. Đường đọc trace, history và metrics dùng cùng phạm vi app. Gateway kiểm tra `revoked_at` và trạng thái app trước khi gọi router. Secret đầy đủ được trả một lần ở endpoint tạo key. [Spec F02](../specs/003-f02-application-integration/spec.md)

### F01/F03 — Catalog, giá và phiên bản policy

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `providers` | `id uuid PK`, `name text`, `base_url text`, `secret_ref text`, `status text` | `UNIQUE(name)`. Tập trạng thái đề xuất `active`, `disabled`. `secret_ref` trỏ tới cấu hình hoặc kho bí mật của server. |
| `models` | `id uuid PK`, `provider_id uuid FK → providers.id`, `model_name text`, `enabled boolean`, `context_limit integer NULL`, `capabilities jsonb DEFAULT '{}'` | `UNIQUE(provider_id, model_name)`, `CHECK(context_limit > 0)` khi có giá trị. |
| `model_prices` | `id uuid PK`, `model_id uuid FK → models.id`, `effective_from timestamptz`, `price_in numeric(18,8) NULL`, `price_out numeric(18,8) NULL` | `UNIQUE(model_id, effective_from)`. Giá không âm. Đề xuất chuẩn hóa giá về USD trên một triệu token. |
| `routing_policies` | `id uuid PK`, `name text`, `created_by uuid FK → users.id`, `created_at timestamptz` | `INDEX(created_by)`. `id` định danh policy qua các lần sửa. |
| `routing_policy_versions` | `id uuid PK`, `policy_id uuid FK → routing_policies.id`, `version text`, `created_by uuid FK → users.id`, `created_at timestamptz`, `rules jsonb`, `constraints jsonb`, `snapshot_config jsonb` | `UNIQUE(version)`, `INDEX(policy_id, created_at DESC)`. Mỗi lần sửa sinh một dòng version. Nội dung snapshot là bất biến. |

- Khi tính chi phí, chọn bảng giá có `effective_from` mới nhất tại hoặc trước thời điểm dispatch của attempt. Ghi số tiền đã tính và `model_price_id` khi đã chọn được giá. Lưu phiên bản giá để kết quả cũ đọc lại được sau khi đổi giá. Nếu thiếu giá hoặc usage cần thiết, chi phí là `NULL`.
- `snapshot_config` giữ các cấu hình hoặc định danh phiên bản bất biến cần để đọc lại quyết định, gồm tập model hợp lệ, cấu hình classifier/router, điều kiện retry/fallback và cấu hình bảo vệ. Tham chiếu model trong `rules` được kiểm tra khi validate policy. Giữ secret và dữ liệu nhạy cảm ngoài snapshot.
- F01 giữ một snapshot trong suốt lượt xử lý. Cấu hình nguồn snapshot cho tích hợp được nêu trong plan tương ứng. Kích hoạt production cần cả bằng chứng F05 hợp lệ và xác nhận của Admin, kể cả khi khôi phục version cũ. [Spec F03](../specs/004-f03-model-routing-policy/spec.md) · [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md)

### F01/F04 — Request và attempt

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `requests` | `id uuid PK`, `application_id uuid FK → applications.id`, `policy_version_id uuid NULL FK → routing_policy_versions.id`, `created_at timestamptz`, `status text`, `task_type text NULL`, `difficulty text NULL`, `confidence numeric NULL`, `selected_model_id uuid NULL FK → models.id`, `actual_model_id uuid NULL FK → models.id`, `routing_reason text NULL`, `fallback_models jsonb NULL`, `fallback_used boolean DEFAULT false`, `pii_masked_count integer NULL`, `latency_ms integer`, `cost_usd numeric(18,8) NULL`, `error_code text NULL` | `status IN ('success', 'error', 'cancelled')`. `difficulty IN ('easy', 'medium', 'hard')` và `confidence BETWEEN 0 AND 1` khi có. `INDEX(application_id, created_at DESC, id DESC)` cho history theo app và `INDEX(created_at DESC, id DESC)` cho history toàn hệ thống. |
| `request_attempts` | `id uuid PK`, `request_id uuid FK → requests.id`, `attempt_number integer`, `model_id uuid FK → models.id`, `dispatched_at timestamptz`, `status text`, `latency_ms integer`, `error_code text NULL`, `prompt_tokens integer NULL`, `completion_tokens integer NULL`, `total_tokens integer NULL`, `model_price_id uuid NULL FK → model_prices.id`, `cost_usd numeric(18,8) NULL` | `UNIQUE(request_id, attempt_number)`, `CHECK(attempt_number > 0)`, `status IN ('success', 'timeout', 'error', 'cancelled')`, `INDEX(model_id, dispatched_at DESC)`. Nếu có `model_price_id`, giá phải thuộc model của attempt. |

Một request được router tiếp nhận có một dòng `requests` khi kết thúc. Chỉ ghi những attempt đã dispatch, theo thứ tự bắt đầu từ 1. Ghi request và toàn bộ attempt trong cùng giao dịch trước khi trả kết quả cuối nếu caller còn kết nối. Khi caller hủy sau lúc router tiếp nhận, lưu trạng thái `cancelled` theo contract. Các lỗi ở biên trước khi vào router vẫn có thể có mã tương quan HTTP mà chưa có trace. [Trace contract](Contracts.md#34-f04--monitoring--trace)

`policy_version_id` tham chiếu đúng snapshot đã dùng, kể cả sau khi đổi active. Khi xuất API, lấy `policy_version` từ `routing_policy_versions.version`. Classification và routing có thể thiếu nếu bước tương ứng chưa hoàn tất. `selected_model_id` ghi model ban đầu, `actual_model_id` ghi model sinh kết quả cuối. `fallback_used` ghi việc đã dispatch sang model khác. Retry cùng model vẫn sinh attempt mới.

Usage cấp trace lấy từ attempt trả kết quả. Chi phí cấp request có giá trị khi đủ dữ liệu để tính tổng các attempt. Metrics đếm lượt gọi từ `requests` và cộng token, chi phí theo các attempt có dữ liệu, phân theo model thực thi. Dùng `created_at` và `id` làm cặp sắp xếp ổn định cho cursor history. Trace lưu metadata đã lọc, giữ prompt, câu trả lời, credential và lỗi provider thô ngoài trace. [Spec F04](../specs/005-f04-observability-monitoring/spec.md)

### Quan hệ của đợt đầu

Sơ đồ bên dưới mô tả các khóa ngoại PostgreSQL dự kiến cho luồng Gateway–Playground–Trace. Bảng đối chiếu lưu ý các khác biệt so với [ERD sơ bộ của toàn G1](Contracts.md#61-erd-sơ-bộ-từ-contract).

| Trong Contracts | Trong thiết kế DB |
| --- | --- |
| `ROUTING_POLICIES → REQUESTS` và `ROUTING_POLICIES → EVALUATION_RUNS` | `ROUTING_POLICIES → ROUTING_POLICY_VERSIONS → REQUESTS / EVALUATION_RUNS`. Khóa ngoại trỏ tới snapshot bất biến đã dùng. Request có thể thiếu snapshot nếu dừng trước bước chọn policy. |
| `USERS → APPLICATIONS` | Giữ `owner_id` và đề xuất thêm `application_members` để cấp quyền cho nhiều engineer trên cùng app. |
| Giá nằm trong `MODELS` | Tách `model_prices` để lưu giá theo thời điểm hiệu lực. Attempt có thể tham chiếu đúng bản giá dùng khi tính chi phí. |
| Model thực thi gắn với `REQUEST_ATTEMPTS` | Giữ quan hệ đó. `requests` có thêm hai FK nullable để ghi model được chọn ban đầu và model sinh kết quả cuối. |
| `AUDIT_LOGS`, `EVALUATION_DATASETS`, `EVALUATION_RUNS`, `EVALUATION_RESULTS` | Thuộc các đợt sau, mô tả tại [mục 3](#3-phần-mở-rộng-trước-khi-phát-hành-g1). |

```mermaid
erDiagram
    USERS ||--o{ APPLICATIONS : owns
    USERS ||--o{ APPLICATION_MEMBERS : has
    APPLICATIONS ||--o{ APPLICATION_MEMBERS : grants
    APPLICATIONS ||--o{ API_KEYS : has
    APPLICATIONS ||--o{ REQUESTS : sends
    PROVIDERS ||--o{ MODELS : provides
    MODELS ||--o{ MODEL_PRICES : has
    USERS ||--o{ ROUTING_POLICIES : creates
    USERS ||--o{ ROUTING_POLICY_VERSIONS : creates
    ROUTING_POLICIES ||--o{ ROUTING_POLICY_VERSIONS : versions
    ROUTING_POLICY_VERSIONS |o--o{ REQUESTS : governs
    MODELS |o--o{ REQUESTS : selected_model
    MODELS |o--o{ REQUESTS : actual_model
    REQUESTS ||--o{ REQUEST_ATTEMPTS : contains
    MODELS ||--o{ REQUEST_ATTEMPTS : executes
    MODEL_PRICES |o--o{ REQUEST_ATTEMPTS : prices
```

## 3. Phần mở rộng trước khi phát hành G1

| Phạm vi | Thiết kế dự kiến và yêu cầu toàn vẹn |
| --- | --- |
| F05 — Dataset và run | `evaluation_datasets` lưu một dòng mỗi phiên bản với `id`, `name`, `version`, `kind`, `content_hash` và `UNIQUE(name, version)`. `evaluation_runs` tham chiếu đúng phiên bản dataset qua `dataset_id`, đúng snapshot qua `policy_version_id` và lưu `kind`, `criteria_version`, `baseline_model_id`, `settings`, `status`, `started_at`, `completed_at`, `valid_until`. Dataset và tiêu chí dùng để cấp bằng chứng phải truy lại được theo phiên bản. |
| F05 — Kết quả và chia sẻ | `evaluation_results` lưu kết quả tổng hợp theo `run_id`, `strategy`, `quality_score`, `total_cost_usd`, `avg_latency_ms`. Dùng `UNIQUE(run_id, strategy)` cho kết quả tổng hợp. Plan F05 chốt schema case/result, báo cáo và quan hệ báo cáo–app để cấp quyền đọc. Giữ trạng thái regression `pass`, `fail`, `insufficient_data` với bằng chứng của đúng run. |
| F03 — Kích hoạt và audit | Bản ghi active tham chiếu `routing_policy_versions.id`. Chốt ràng buộc duy nhất theo phạm vi active trước khi thêm bảng. Trong cùng giao dịch, khóa bản ghi phạm vi, kiểm tra lại bằng chứng cho đúng snapshot và hiệu lực tại thời điểm kích hoạt, cập nhật active và ghi audit. `audit_logs` lưu `actor_id → users.id`, `action`, `entity_type`, `entity_id`, `before jsonb`, `after jsonb`, `created_at`. Audit kích hoạt ghi version cũ/mới và `evaluation_run_id`. |
| F04 — Cảnh báo | `alert_thresholds` lưu chỉ số, ngưỡng, cửa sổ, trạng thái và phạm vi app hoặc hệ thống. `alerts` lưu ngưỡng đã áp dụng, giá trị đo, phạm vi và thời điểm. Chốt cửa sổ, cách chống trùng và retention trong plan F04. Tính metrics ban đầu từ request/attempt. |

[Spec F03](../specs/004-f03-model-routing-policy/spec.md) · [Spec F04](../specs/005-f04-observability-monitoring/spec.md) · [Spec F05](../specs/006-f05-evaluation-optimization/spec.md)

## 4. Thứ tự migration và điểm cần chốt

1. Tạo bảng người dùng, app, quyền app và Gateway key sau khi plan F02 chốt cơ chế đăng nhập và cách cấp quyền theo người dùng hoặc nhóm.
2. Tạo catalog và policy versions rồi tạo `requests` và `request_attempts`. Trước khi nối catalog thật, chốt nguồn model allowlist và đơn vị bảng giá với F01/F03. Test trace theo một request thành công, một request fallback, một request có dữ liệu chi phí thiếu và một ca ngoài phạm vi app.
3. Bổ sung schema evaluation và audit. Chốt phạm vi active toàn hệ thống hay theo app, dataset held-out, tiêu chí và hiệu lực bằng chứng trước migration kích hoạt production. Test kích hoạt và rollback, gồm thiếu bằng chứng, sai snapshot, hết hạn, thiếu xác nhận và cập nhật đồng thời.
4. Chốt cửa sổ đo và thời gian lưu trace theo F04 rồi bổ sung bảng cảnh báo và job retention. Test thay đổi giá theo thời gian, dữ liệu thiếu và lọc theo quyền app.
