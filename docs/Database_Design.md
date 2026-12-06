# AIP-01 — Thiết kế database PostgreSQL

Migration [001](../migrations/001_f02_f03.sql) tạo kho F02 và bảng tham chiếu F03. Migration [002](../migrations/002_f04_traces.sql) tạo kho trace/attempt cho F04 T025. Migration [003](../migrations/003_f03_active_and_audit.sql) lưu active, lịch sử và audit F03. Migration [004](../migrations/004_f03_catalog_verification.sql) thêm metadata xác minh catalog. Migration [005](../migrations/005_f04_alerts.sql) tạo bảng `alert_thresholds`, `alert_threshold_versions`, `alerts`, `alert_evaluation_checkpoints` (F04 T030–T032, chạy bù cửa sổ trễ), `f05_report_shares` và `f04_quality_observations` (F04 T029 / F05 T041, ràng buộc share grant, F03 model revision, coverage và thời hạn). Các bảng F05 run/dataset vẫn là thiết kế dự kiến. [System Contracts](Contracts.md) · [PRD G1](g1/PRD.md) · [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md)

## 1. Quy ước schema

- Giữ ID opaque của code hiện có dưới dạng `text` trong cột PK và FK, gồm `usr_…`, `app_…`, `key_…`, ID catalog F03 và `req_…`. F02 và Gateway sinh UUID đầy đủ trong phần hậu tố của ID mới. `requests.id` giữ nguyên request ID trên HTTP. `routing_policy_versions.version` làm PK để trace tham chiếu trực tiếp snapshot như `policy_v1`.
- Thời điểm dùng `timestamptz`. `requests.created_at` nhận thời điểm backend vào luồng xử lý. `requests.recorded_at` do PostgreSQL đặt bằng `statement_timestamp()` khi bắt đầu insert trace sau khi kết thúc routing, độc lập với `created_at` và `dispatched_at`. Bản ghi chỉ hiển thị sau khi cả giao dịch commit. T031 có thể dùng thời điểm ghi để xử lý dữ liệu đến muộn.
- Số tiền dùng USD và serialize thành chuỗi thập phân. Migration dùng `numeric` để giữ chính xác Decimal khi đọc lại và so sánh replay. Giá và chi phí phải hữu hạn, không âm. Chi phí chưa xác định lưu `NULL`. Số đếm token và độ trễ dùng `integer` không âm. `latency_ms` ở cả request và attempt cho phép `NULL` khi thiếu số đo và giữ `0` khi đo được bằng không.
- Các cột trong mục 2 mặc định `NOT NULL` trừ khi ghi `NULL`. Cột trạng thái dùng `text` với `CHECK` theo tập giá trị đã chốt. Trạng thái hoặc giá trị tạm đề xuất được ghi tại bảng tương ứng.
- Khóa ngoại giữa các bản ghi nghiệp vụ mặc định `ON DELETE RESTRICT` để giữ lịch sử. `request_attempts.request_id` dùng `ON DELETE CASCADE` để job retention có thể xóa một trace cùng các attempt của nó. Thu hồi key và tắt app/model dùng cập nhật trạng thái.

## 2. Schema cho Gateway–Playground–Trace

### F02 — Danh tính, application và API key

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `users` | `id text PK`, `email text`, `role text`, `password_hash text`, `created_at timestamptz` | `UNIQUE(email)` sau khi chuẩn hóa. `role IN ('ai_engineer', 'platform_admin')`. Mật khẩu dùng scrypt của F02. |
| `applications` | `id text PK`, `owner_id text FK → users.id`, `name text`, `description text NULL`, `status text DEFAULT 'active'`, `created_at timestamptz` | `UNIQUE(owner_id, lower(name))`. Trạng thái `active`, `disabled`. |
| `application_members` | `application_id text FK → applications.id`, `user_id text FK → users.id`, `can_read boolean DEFAULT false`, `can_manage boolean DEFAULT false`, `can_use_playground boolean DEFAULT false` | `PK(application_id, user_id)`, `INDEX(user_id, application_id)`. |
| `api_keys` | `id text PK`, `application_id text FK → applications.id`, `name text`, `key_hash text`, `prefix text`, `created_at timestamptz`, `revoked_at timestamptz NULL` | `UNIQUE(key_hash)`, `INDEX(application_id, created_at DESC, id DESC)`. `revoked_at >= created_at` khi đã thu hồi. |

`owner_id` ghi người sở hữu. Nếu chọn `application_members`, thao tác tạo app tạo luôn bản ghi cấp quyền ban đầu cho người tạo trong cùng giao dịch. Backend kiểm tra quyền tương ứng với thao tác, dùng `application_id` lấy từ bản ghi key khi thu hồi. Đường đọc trace, history và metrics dùng cùng phạm vi app. Gateway kiểm tra `revoked_at` và trạng thái app trước khi gọi router. Secret đầy đủ được trả một lần ở endpoint tạo key. [Spec F02](../specs/003-f02-application-integration/spec.md)

### F01/F03 — Catalog, giá và phiên bản policy

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `providers` | `id text PK`, `name text`, `base_url text`, `secret_ref text`, `kind text`, `status text`, `created_at timestamptz`, `verified_at timestamptz NULL` | `UNIQUE(name)`. Trạng thái `active`, `disabled`. `secret_ref` trỏ tới cấu hình hoặc kho bí mật của server. |
| `provider_credentials` | `ref text PK`, `provider_id text FK → providers.id`, `ciphertext bytea`, `created_at timestamptz` | Migration 006. Mỗi key đã xác minh có một tham chiếu bất biến và được mã hóa phía ứng dụng. `providers.credential_last4` giữ đuôi hiển thị. Backend lấy khóa mã hóa qua `PROVIDER_CREDENTIAL_ENCRYPTION_KEY`. |
| `models` | `id text PK`, `provider_id text FK → providers.id`, `model_name text`, `enabled boolean`, `context_limit integer NULL`, `capabilities jsonb DEFAULT '{}'`, `created_at timestamptz`, `verified_at timestamptz NULL` | `UNIQUE(provider_id, model_name)`, `CHECK(context_limit > 0)` khi có giá trị. |
| `model_prices` | `id bigint identity PK`, `model_id text FK → models.id`, `effective_from timestamptz`, `price_in numeric NULL`, `price_out numeric NULL` | `UNIQUE(model_id, effective_from)`. `UNIQUE(model_id, id)` cho FK kép của attempt. Đơn vị USD trên một triệu token. |
| `routing_policies` | `id text PK`, `name text`, `created_by text FK → users.id`, `created_at timestamptz` | `INDEX(created_by)`. `id` định danh policy qua các lần sửa. |
| `routing_policy_versions` | `version text PK`, `policy_id text FK → routing_policies.id`, `seq integer`, `created_by text FK → users.id`, `created_at timestamptz`, `rules jsonb`, `constraints jsonb`, `snapshot_config jsonb`, `published_at timestamptz NULL` | Mỗi lần sửa sinh một snapshot. Timestamp công bố của policy dùng chung nằm ngoài snapshot và hash. |
| `f03_active_policy` | `scope_key text PK`, `application_id text NULL FK → applications.id`, `version text FK → routing_policy_versions.version` | Một bản active tại `global` hoặc mỗi `app:<application_id>`. Nhiều app có thể trỏ vào cùng version. |
| `f03_activations` | ID, thứ tự giao dịch, action, app, policy, version, version trước đó, người xác nhận, run ID, thời điểm | Lưu lịch sử activate/rollback theo thứ tự. |
| `f03_audit_log` | ID, actor FK, sự kiện JSON, thời điểm | Snapshot sự kiện gồm giá trị trước/sau và loại thực thể. |

- T027 sẽ chọn bản giá có `effective_from` mới nhất tại hoặc trước thời điểm dispatch và ghim `model_price_id` cùng số tiền. Kho hiện có FK để kiểm tra giá thuộc đúng model. Startup dùng bảng giá rỗng và chi phí trả `NULL` khi chưa có nguồn giá T027.
- `snapshot_config` giữ các cấu hình hoặc định danh phiên bản bất biến cần để đọc lại quyết định, gồm tập model hợp lệ, cấu hình classifier/router, điều kiện retry/fallback và cấu hình bảo vệ. Tham chiếu model trong `rules` được kiểm tra khi validate policy. Giữ secret và dữ liệu nhạy cảm ngoài snapshot.
- F01 giữ một snapshot trong suốt lượt xử lý. Platform Admin xác nhận phiên bản hợp lệ rồi lưu gán và audit theo từng app. [Spec 011](../specs/011-split-routing-guardrail-policies/spec.md)

### F03 — Guardrail và migration policy dùng chung

| Bảng | Phạm vi |
| --- | --- |
| `guardrail_policies` | `application_id` nullable. Giá trị có app tiếp tục áp dụng ràng buộc duy nhất của policy cũ. Giá trị rỗng biểu thị guardrail dùng chung. |
| `guardrail_policy_versions` | Snapshot bất biến theo `version` và `policy_id`. `published_at` ghi thời điểm công bố độc lập với gán app. |
| `guardrail_active_policy` | Khóa chính `(application_id, policy_id)` giữ đúng một phiên bản của từng policy trên mỗi app. Khóa ngoại `(policy_id, version)` bảo đảm phiên bản thuộc đúng policy. |
| `guardrail_activations` | Ghi phiên bản, app, Admin và lý do cho mỗi lượt áp dụng, khôi phục hoặc gỡ. |

Migration `024_shared_policy_publication.sql` bổ sung timestamp và cho phép policy guardrail dùng chung có owner rỗng. Migration `025_guardrail_policy_assignments.sql` điền `policy_id` cho các gán guardrail hiện có và mở rộng khóa của bảng gán. Lịch sử, khóa ngoại trace và hash snapshot cũ được giữ nguyên. Routing tiếp tục dùng một gán riêng trên mỗi app, với Global Routing Policy phục vụ app chưa có gán.

### F01/F04 — Request và attempt

| Bảng | Cột | Ràng buộc và index |
| --- | --- | --- |
| `requests` | `id text PK`, `application_id text FK → applications.id`, `policy_version_id text NULL FK → routing_policy_versions.version`, `created_at` và `recorded_at timestamptz`, `status text`, metadata phân loại/định tuyến, `latency_ms integer NULL`, token counters và chi phí nullable | `status IN ('success', 'error', 'cancelled')`. Model đầu và model cuối tham chiếu `models.id`. Hai index history theo `(created_at DESC, id DESC)` có hoặc không có tiền tố `application_id`. |
| `request_attempts` | `request_id text FK → requests.id`, `attempt_number integer`, `model_id text FK → models.id`, `dispatched_at timestamptz`, `status text`, `latency_ms integer NULL`, mã lỗi, token counters, `model_price_id bigint NULL` và chi phí nullable | `PK(request_id, attempt_number)`, `CHECK(attempt_number > 0)`, `status IN ('success', 'timeout', 'error', 'cancelled')`. FK `(model_id, model_price_id)` bảo đảm giá thuộc model của attempt. |

Một request được router tiếp nhận có một dòng `requests` khi kết thúc. Chỉ ghi những attempt đã dispatch, theo thứ tự bắt đầu từ 1. Ghi request và toàn bộ attempt trong cùng giao dịch trước khi trả kết quả cuối nếu caller còn kết nối. Khi caller hủy sau lúc router tiếp nhận, lưu trạng thái `cancelled` theo contract. Các lỗi ở biên trước khi vào router vẫn có thể có mã tương quan HTTP mà chưa có trace. [Trace contract](Contracts.md#34-f04--monitoring--trace)

Replay cùng ID và cùng metadata giữ nguyên bản ghi. Replay khác nội dung bị từ chối. Lỗi khi ghi request hoặc attempt rollback cả hai, Gateway/Playground trả `503 SERVICE_UNAVAILABLE` cùng request ID khi còn kết nối. Trong ca caller đã hủy, lỗi lưu được ghi bằng request ID và vẫn giữ ngữ nghĩa hủy.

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
| F04 — Cảnh báo | `alert_thresholds` lưu chỉ số, ngưỡng, cửa sổ, trạng thái và phạm vi app hoặc hệ thống. `alerts` lưu ngưỡng đã áp dụng, giá trị đo, phạm vi và thời điểm. Chốt cửa sổ, cách chống trùng và retention trong plan F04. Tính metrics ban đầu từ request/attempt. |

[Spec F03](../specs/004-f03-model-routing-policy/spec.md) · [Spec F04](../specs/005-f04-observability-monitoring/spec.md) · [Spec F05](../specs/006-f05-evaluation-optimization/spec.md)

## 4. Thứ tự migration và điểm cần chốt

1. Startup áp dụng migration theo thứ tự tên file trong `migrations/` khi `DATABASE_URL` trỏ PostgreSQL. Bảng `schema_migrations` ghi checksum cho mỗi file. Advisory lock ngăn hai backend cùng áp dụng DDL. DB role dùng ở startup cần quyền tạo bảng trong schema được cấu hình. Thêm migration mới khi cần thay schema.
2. F02 dùng PostgreSQL cho user, app, quyền và key. Các bảng F03 đã có để kiểm tra FK trace. Ca tích hợp nạp catalog và snapshot tổng hợp qua fixture. API quản trị F03 dùng PostgreSQL cho catalog, phiên bản, active, lịch sử và audit. T025 kiểm chứng ghi và đọc trace trên PostgreSQL qua router F01 với provider tổng hợp.
3. Kiểm tra công bố và áp dụng bằng migration 024, gồm giữ nguyên phiên bản active và lịch sử cũ, xác nhận Admin, catalog hợp lệ và cập nhật đồng thời. F05 lưu dữ liệu benchmark riêng.
4. Chốt cửa sổ đo và thời gian lưu trace theo F04 rồi bổ sung bảng cảnh báo và job retention. Test thay đổi giá theo thời gian, dữ liệu thiếu và lọc theo quyền app.
