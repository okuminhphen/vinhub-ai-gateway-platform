# Hợp đồng F03 với F01 và F05

## Snapshot cho F01 T023

Sau khi xác thực Gateway key và quyền sử dụng app, F01 gọi `read_active_snapshot(database_url, application_id)` từ `src/services/postgres_policy_store.py` đúng một lần để chọn policy cho request. Hàm lấy phiên bản active của app trước, sau đó dùng bản toàn hệ thống. Hàm trả `None` khi app không tồn tại, đã tắt hoặc chưa có policy áp dụng. F01 giữ nguyên kết quả trong cả lượt chính và các lượt dự phòng. Bản local demo có cơ chế chọn cấu hình riêng.

Kết quả là `PolicyVersion` chứa `policy_id`, `version` và `snapshot`. Snapshot chứa scope, rules theo `task_type` và độ khó, thứ tự fallback, `fallback_on` (loại lỗi được fallback, mặc định đủ bốn loại khi bản lưu chưa có trường), constraints, hành vi khi hết tuyến, model và `config_hash`. Dùng tuyến `default/<difficulty>` khi task chưa được khai báo. Khi classifier thiếu tín hiệu, dùng `default/<uncertain_difficulty>`. Gắn `policy_id` và `version` vào metadata vận hành.

Mỗi model ghim `catalog_revision`, tên model, provider ID/kind, context limit và lịch sử giá. `ModelSnapshot.price_at(dispatched_at)` chọn bản giá có `effective_from` mới nhất không vượt thời điểm dispatch có múi giờ. Giá tính theo USD trên một triệu token, dùng bản mới ngay tại mốc hiệu lực. Ghi `id` của bản giá cho F04. Nếu thiếu giá hoặc usage, biểu diễn chi phí là chưa có dữ liệu.

| Trạng thái app và policy | Kết quả reader |
| --- | --- |
| App active, có policy active riêng | Bản active của app, kể cả khi đã có bản global |
| App active, chỉ có bản global | Bản global với `scope="global"` và `application_id=None` |
| App active, chưa có policy được áp dụng | `None`, kể cả khi đã lưu draft |
| App đã tắt hoặc không tồn tại | `None`, kể cả khi có bản global |

Ví dụ dùng snapshot ở T023 sau khi xác thực app. `task_type` và `difficulty` đến từ classifier hiện có.

```python
from src.services.postgres_policy_store import read_active_snapshot

record = read_active_snapshot(database_url, authenticated_app_id)
if record is None:
    # Trả NO_ROUTE theo hợp đồng Gateway khi app hợp lệ nhưng chưa có policy.
    ...
else:
    snapshot = record.snapshot
    # Nếu task_type chưa có tuyến ở độ khó này, route() thử default cùng độ khó.
    route = snapshot.route(task_type, difficulty)
    # Nếu classifier thiếu tín hiệu, chọn default ở độ khó cấu hình.
    if classification_uncertain:
        route = snapshot.route("default", snapshot.uncertain_difficulty)
    # Dùng route.primary_model và route.fallback_models theo thứ tự.
    # Giữ record, snapshot và route trong ngữ cảnh xử lý của request.
```

F01 kiểm tra binding catalog và trạng thái khả dụng trước dispatch. Khi chuẩn bị lượt gọi, F01 tính `catalog_revision(provider, model, prices=snapshot_model.prices)` với metadata hiện hành và lịch giá đã ghim. Việc thêm giá vào catalog không đổi tuyến, token budget hoặc bản giá trace của policy đang chạy. Để áp dụng lịch giá mới, lưu phiên bản policy mới và xác nhận với quyền Platform Admin. F01 chịu trách nhiệm làm sạch PII, hạn chế egress và đọc credential ở backend theo binding được tin cậy.

## Ứng viên và bằng chứng cho F05

F05 dùng `read_candidate_snapshot(database_url, policy_id, version)` để lấy chính xác ứng viên đã lưu. Hàm trả `None` khi cặp ID/version không tồn tại. API Admin tương đương là `GET /api/v1/admin/routing-policies/{policy_id}/versions/{version}/snapshot`. Sửa draft tạo version mới, nên một lượt eval đang chạy có thể tiếp tục dùng snapshot đã đọc.

| Trường consumer đọc | Ý nghĩa |
| --- | --- |
| `record.policy_id`, `record.version`, `record.seq` | Định danh policy, phiên bản bất biến và thứ tự phiên bản. Giữ cặp ID/version trong bằng chứng kể cả khi hash giống nhau. |
| `record.snapshot.config_hash` | SHA-256 của cấu hình F03 đã ghim. Đổi tên hiển thị có thể giữ nguyên hash. |
| `snapshot.scope`, `snapshot.application_id` | `application` đi với ID app. `global` dùng tập app trong profile F05 đã duyệt. |
| `snapshot.rules`, `constraints`, `uncertain_difficulty`, `on_exhausted`, `global_fallback_models`, `fallback_on` | Tuyến theo task và độ khó, thứ tự dự phòng, loại lỗi được fallback và các ràng buộc cần áp dụng khi chạy ứng viên. Runner dựng `PolicySnapshot` của router phải truyền `fallback_on`; bỏ trống sẽ chạy theo mặc định. |
| `snapshot.models[].id`, `model_name`, `provider_id`, `provider_kind`, `context_limit`, `catalog_revision` | Định danh model/provider và một fingerprint chung của cấu hình catalog đã lưu, gồm cả lịch giá. F05 lấy revision triển khai runtime và binding provider từ nguồn backend được tin cậy. |
| `snapshot.models[].prices[]` | Dãy tăng theo `effective_from` có `id`, `effective_from` UTC, `price_in` và `price_out` theo USD/triệu token. Dùng `price_at(dispatched_at)` cho mỗi attempt. |

Ví dụ ghim ứng viên và thông tin model/giá để dựng cấu hình một lượt eval.

```python
from src.services.postgres_policy_store import read_candidate_snapshot

candidate = read_candidate_snapshot(database_url, policy_id, policy_version)
if candidate is None:
    raise LookupError("Unknown F03 policy ID/version")

snapshot = candidate.snapshot
f03_binding = {
    "policy_id": candidate.policy_id,
    "policy_version": candidate.version,
    "f03_config_hash": snapshot.config_hash,
    "models": {
        model.id: {
            "provider_id": model.provider_id,
            "model_name": model.model_name,
            "catalog_revision": model.catalog_revision,
            "prices": [price.model_dump(mode="json") for price in model.prices],
        }
        for model in snapshot.models
    },
}
```

`catalog_revision` đổi khi endpoint, tham chiếu secret, cấu hình model hoặc lịch giá đổi. Giá trị secret đứng sau cùng một tên tham chiếu và revision triển khai phía provider thuộc nguồn runtime. Snapshot và ví dụ trên chỉ mang định danh, metadata và giá.

F05 kết hợp `config_hash` và phiên bản F03 với các revision runtime để dựng `candidate_snapshot_hash`. Cấu hình eval ghim scope, baseline Fixed Model, classifier/router, prompt/template, sampling/retry, safety/PII, model/provider revisions và lịch giá. Profile production cũng ghim dataset held-out, rubric/scorer, tiêu chí được duyệt và thời hạn hiệu lực. Với policy cấp app, scope bằng ID của app đó. Với policy toàn hệ thống, tập app do profile production đã duyệt xác định.

`src/services/f03_evidence.py` cung cấp `F05GateProvider` dùng `GateResolver` của F05. Backend cung cấp `RegressionApproval` cho đúng ứng viên, gồm thông số lượt chạy đã duyệt, binding và hash cấu hình F03. API nhận `evaluation_run_id` để tra bằng chứng trên server. `get_policy_gate` đọc factory đã đăng ký trong `EvaluationSources.production_gate` và truyền `PostgresPolicyStore` của giao dịch F03. Factory production dùng `store.conn` để đọc nguồn F05 và khóa thay đổi liên quan đến revoke cho tới khi ghi active, history và audit hoàn tất. Đường kiểm tra F05 này chỉ áp dụng khi caller cũ chủ động gửi `evaluation_run_id`.

Nguồn production và quality chưa được cấu hình trong nhánh này. Factory mặc định tạo nguồn rỗng. Một lượt eval fixture PASS bị từ chối ở resolver production. Kết quả quality floor bị chặn tại `constraints.quality_floor` cho tới khi có nguồn chất lượng F05 được nối và xác minh.

## Đối chiếu runtime với bằng chứng

F05 ghi `effective_config.f01_runtime_hash = ActiveRoutingSettings.fingerprint(...)` cho lượt chạy `live_f01_v1`. Fingerprint gồm cả `safety_rules` (`version`, `patterns_sha256`) từ `src/services/safety_rules.py`. `src/services/runtime_drift.py` chỉ đọc bản ghi này để báo trạng thái; `GateResolver` xác thực bằng chứng khi caller yêu cầu đối chiếu F05.

## Quản trị

- Dùng phiên F02 ở tất cả API quản trị. AI Engineer đọc `GET /api/v1/routing-policy/active?application_id=...` trong app được cấp. `GET /api/v1/models` chỉ trả model thuộc policy áp dụng trong các app được cấp và đang khả dụng.
- `POST /api/v1/admin/routing-policies/{policy_id}/activate` và `/rollback` nhận `{version, confirm, reason}`. Server kiểm tra quyền Admin và catalog. `evaluation_run_id` là trường tương thích tùy chọn. Chọn phiên bản cũ hơn active cùng scope để khôi phục. API `/activate` cũng giữ hành vi cũ khi áp dụng lại một phiên bản trước.
- `POST /api/v1/admin/routing-policies/{policy_id}/validate?version=...` trả `issues[].path` cho phiên bản được chỉ định. `GET /api/v1/admin/routing-policies/activations` trả lịch sử. `GET /api/v1/admin/f03/audit?limit=50` trả các sự kiện audit mới nhất. Màn Policies đọc `production_gate_available` từ danh sách policy.
- Trước F03-11, API tạo và sửa model cho phép bỏ `capabilities.max_output_tokens`. Khi có trường này, giá trị phải là số nguyên JSON dương. F03-11 yêu cầu trường này khi tạo hoặc gọi thử model. PATCH thông thường vẫn cho phép bỏ qua. Validate Policy báo `MODEL_OUTPUT_TOKEN_LIMIT_INVALID` tại `models[<model_id>].capabilities.max_output_tokens` cho cấu hình cũ sai kiểu hoặc ngoài miền.
- Startup PostgreSQL áp dụng migration `003_f03_active_and_audit.sql` và `006_f03_provider_credentials.sql`. Catalog F03 đọc `secret_ref` cũ từ cấu hình backend. Khi Admin nhập `api_key`, backend cấp tham chiếu phiên bản bất biến và lưu key đã mã hóa. F01, F05 và xác minh model đọc key qua cùng tham chiếu. Snapshot và audit giữ metadata cấu hình và loại trừ giá trị key.

## Xác minh catalog (F03-11)

Admin xác minh truy cập qua danh sách model của OpenAI, Gemini hoặc Groq, rồi gọi đúng model để kiểm tra quyền sinh văn bản. Request, response upstream và thông tin xác thực của probe không đi qua Gateway/F04. Catalog lưu thời điểm xác minh, chỉ dùng nó khi kiểm tra ứng viên chưa từng áp dụng. Metadata xác minh không tham gia fingerprint của model/provider hoặc contract snapshot F01/F05. Activate và rollback kiểm tra snapshot và catalog trong cùng giao dịch. F01 và F03 dùng chung `Model.supports_chat`. Model khai báo `capabilities.chat=false` bị loại kể cả khi đã có thời điểm xác minh. Cấu hình cũ bỏ trống trường này tiếp tục tương thích. Probe chạy ngoài giao dịch ghi catalog. Khi tạo hoặc xác minh lại, giao dịch ghi so sánh dữ liệu đã dùng để probe trước khi lưu. Xem các request, cặp endpoint/tham chiếu và mã lỗi tại [Contracts §3.3](../../../docs/Contracts.md#33-f03--provider-model--routing-policy).
