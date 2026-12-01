# HTTP Contract — F05

Thiết kế đề xuất để BE/FE/F02/F03/F04 review trước tích hợp. Giữ các endpoint và enum đã có trong [Contracts §3.5](../../../docs/Contracts.md#35-f05--evaluation). Các endpoint quản lý version, criteria, chia sẻ và công bố quality dưới đây bổ sung phần quản lý được yêu cầu trong spec. Task tích hợp cập nhật hợp đồng chung, caller và tests cùng nhau.

## Auth, lỗi và projection

Dashboard dùng Bearer user access token của F02. Admin quản lý dataset/config/run/share/publication. Engineer chỉ đọc report đã chia sẻ cho app được cấp. Caller thiếu/sai token trả 401, Engineer gọi admin route trả 403. App/report ngoài quyền và tài nguyên không tồn tại cùng 404. Backend kiểm quyền trước lookup có dữ liệu, tổng hợp, export và provider call.

Lỗi dùng envelope `{error:{code,message,details},request_id}` tại Contracts §2.1. Schema sai trả 422, dataset/snapshot/criteria không phù hợp nghiệp vụ trả 400, trùng version hoặc xung đột Idempotency-Key trả 409. Thông báo lỗi chỉ có mã/lý do an toàn. Trạng thái provider lỗi nằm trong CaseResult nếu run vẫn tạo được report đủ cặp.

Engineer report là projection của app trong path. Tính lại totals/groups/distribution từ case thuộc app đó, không đưa số tổng của app khác vào response. Dataset held-out không đưa prompt, reference, scorer reasoning hoặc case output vào report chia sẻ. Detail raw held-out chỉ đi qua evaluator identity. Admin UI nhận aggregate và mã case an toàn cho regression, bảo vệ nội dung phục vụ kiểm định riêng.

## Endpoint

Tất cả path sau bắt đầu bằng `/api/v1`.

| Method | Path | Role và response |
| --- | --- | --- |
| GET | `/admin/evaluations/datasets` | Admin, 200 items/next_cursor của metadata/version. |
| POST | `/admin/evaluations/datasets` | Admin, 201 draft version. Body manifest và cases theo schema F05 đã lọc. |
| POST | `/admin/evaluations/datasets/{dataset_id}/versions/{version}/publish` | Admin, 200 immutable version/hash sau kiểm split/lineage. |
| POST | `/admin/evaluations/rubrics` | Admin, 201 draft rubric. |
| POST | `/admin/evaluations/rubrics/{version}/approve` | Admin, 200 rubric approved cùng calibration refs nếu yêu cầu. |
| POST | `/admin/evaluations/criteria` | Admin, 201 draft criteria. |
| POST | `/admin/evaluations/criteria/{version}/approve` | Admin, 200 criteria approved trước run. |
| POST | `/admin/evaluations/runs` | Admin, 202 run_id/status pending. |
| GET | `/admin/evaluations/runs/{id}` | Admin, 200 lifecycle, `resumable` và report nếu completed. |
| POST | `/admin/evaluations/runs/{id}/resume` | Admin, 202 run_id/status. Chạy tiếp run đang treo hoặc failed do lỗi hạ tầng; không đủ điều kiện trả 409. |
| GET | `/admin/evaluations/runs/{id}/cases` | Admin, 200 items/next_cursor. Lọc task/model/outcome/strategy, nội dung held-out được giới hạn như trên. |
| GET | `/admin/evaluations/runs/{id}/export` | Admin, 200 JSON report đã lọc. History bất biến theo run. |
| POST | `/admin/evaluations/reports/{report_id}/shares` | Admin, 201 grant body application_id. Chỉ app có result trong report. |
| DELETE | `/admin/evaluations/reports/{report_id}/shares/{app_id}` | Admin, 204 revoke grant và ngừng quality projection. |
| GET | `/applications/{app_id}/evaluation-reports/{report_id}` | Engineer có grant hoặc Admin, 200 report app projection. |
| POST | `/admin/evaluations/reports/{report_id}/quality-publications` | Admin, 201 observation theo app/model/rubric đã chọn. |
| GET | `/admin/evaluations/runs/{id}/cases/{case_id}` | Admin, 200 case an toàn, query strategy/repetition. |
| GET | `/applications/{app_id}/evaluation-reports/{report_id}/cases` | App projection có grant, cùng filters/cursor và scope như report. |
| GET | `/applications/{app_id}/evaluation-reports/{report_id}/cases/{case_id}` | App projection có grant, ngoài scope hoặc mã không tồn tại cùng 404. |
| GET | `/applications/{app_id}/evaluation-reports/{report_id}/export` | App projection có grant, JSON report/cases cùng phạm vi như GET. |

Danh sách dùng cursor từ cặp (created_at, id) giảm dần, `limit` mặc định 25, từ 1 đến 100. Cursor chỉ là vị trí, mọi trang áp dụng lại filter/quyền. Hạn dataset bytes/case count và artifact retention phải chốt D07. Import CLI chỉ đọc file local được truyền tường minh; HTTP nhận dữ liệu/managed artifact ID và không nhận URL tải tùy ý.

Draft config chứa ID/version duy nhất. Publish/approve lặp cùng nội dung trả cùng resource, nội dung khác cùng version trả 409. Thay đổi tạo version mới.

T019–T023: body tạo rubric/criteria chỉ nhận trạng thái draft, không nhận timestamp approval hoặc cờ eligibility từ client. Approve lấy timestamp server và khóa version; create lại draft cùng ID sau approved trả 409. Rubric judge cần calibration_ref khớp scorer revision trong registry đã duyệt do server cung cấp; client không tự tạo calibration approval. Backend chưa expose live execution trong mốc fixture này.

## Bắt đầu run

Body giữ fields hợp đồng chung, bổ sung rubric và settings.

```json
{
  "kind": "regression",
  "dataset_id": "team_synthetic",
  "dataset_version": "heldout_fixture_v1",
  "strategies": ["fixed_model", "intelligent_router"],
  "baseline_model_id": "model_strong",
  "policy_id": "policy_001",
  "policy_version": "policy_fixture_v1",
  "criteria_version": "criteria_fixture_v1",
  "rubric_version": "rubric_fixture_v1",
  "execution_profile": "fixture_v1",
  "repetitions": 1
}
```

`strategies` chứa đúng hai giá trị trên, `repetitions` là số nguyên dương trong execution profile. Body không mang credential, app grants hoặc cờ production eligibility. Backend resolve snapshot/hash/scope/model revision/giá từ các dependency tin cậy. Mọi case app phải thuộc run scope và phạm vi baseline/candidate, kiểm trước khi dispatch. Benchmark chọn development. Regression chọn held-out theo approved criteria. Fixture profile được inject ở test/preview, deployment production chỉ expose profile đã được duyệt.

POST nhận header `Idempotency-Key`, scope theo actor + operation. Cùng key và canonical body trả cùng run ID, khác body trả 409. Khi không truyền key, server cấp run mới. Lưu job và snapshots trước trả 202.

```json
{"run_id":"eval_fixture_001","status":"pending"}
```

GET pending/running trả `run_id`, `status`, immutable bindings và progress completed_pairs/expected_pairs. Failed trả safe error code và tiến độ, regression/evidence null. Case provider lỗi không bị loại khỏi report hoặc giảm expected_pairs.

GET run có `report`, `regression`, `evidence`; cả ba null khi chưa completed hoặc failed. Benchmark có report khi completed và regression/evidence null. Regression completed có report cùng regression và evidence schema 1 theo [integration contract](integration.md#biểu-diễn-đã-triển-khai-t019t023), gồm binding/checks/TTL/eligibility. Không đưa messages/reference/response held-out vào response quản lý. Run và evidence được đọc cùng một snapshot repository.

## Heartbeat và chạy tiếp run

Worker giữ claim của run kèm danh tính riêng và gia hạn heartbeat sau mỗi case result được lưu. Claim không có heartbeat quá 2 phút được worker khác nhận lại. Worker cũ đã mất claim dừng ở lần gia hạn kế tiếp, không đánh failed và không nhả claim của worker mới.

Lỗi ngoài luồng xử lý từng case (kho dữ liệu, dựng executor, công bố report) đưa run về `failed`, nhả claim và đánh dấu chạy tiếp được. Run failed vì kết quả không hợp lệ không chạy tiếp được. `safe_error_code` của cả hai vẫn là `INVALID_RESULTS`; client phân biệt bằng `resumable`.

GET run trả `resumable: boolean`, nghĩa là resume được chấp nhận tại thời điểm đọc. Run `completed` luôn false; run `failed` true khi dừng vì lỗi hạ tầng; run `pending`/`running` true khi không còn claim có heartbeat trong 2 phút.

POST resume không có body, chỉ Platform Admin (401/403 như route admin khác). Run không tồn tại trả 404. Run completed, failed vì kết quả không hợp lệ, còn worker giữ claim, hoặc run live có `f01_runtime_hash` khác runtime hiện tại trả 409 `CONFLICT`. Khi nhận, run failed trở về `pending` và job được lên lịch. Case đã có result không chạy lại; case đã ghi dispatch mà thiếu result được lưu `UNRESOLVED_DISPATCH` và không gọi provider lần hai.

Dashboard hỏi lại run đang chạy mỗi 750 ms và ngừng sau 10 phút không đổi trạng thái hoặc số cặp hoàn tất, hiện “Chưa có tiến độ mới” và nút “Chạy tiếp”. Run failed có `resumable: true` cũng có nút này.

## Completed report

Giữ top-level fields `run_id`, `kind`, dataset_id/version, policy_id/version, criteria_version, completed_at, valid_until, status, results và regression. Bổ sung report_id, snapshot refs, source, coverage và links. Timestamp UTC và USD string. `results` chứa đúng hai strategy. Chỉ regression có object regression, benchmark trả null.

Mỗi strategy summary có cấu trúc sau.

```json
{
  "strategy":"intelligent_router",
  "quality_score":0.9,
  "total_cost_usd":"0.0051",
  "average_latency_ms":11620,
  "p50_latency_ms":11620,
  "p95_latency_ms":11620,
  "success_rate":1.0,
  "total_cases":1,
  "successful_cases":1,
  "failed_cases":0,
  "routing_distribution":[{"model_id":"model_balanced","count":1}],
  "source":{"execution":"fixture","quality":"rubric_fixture_v1","latency":"fixture"},
  "coverage":{
    "quality":{"available":1,"expected":1},
    "cost":{"available":1,"expected":1},
    "latency":{"available":1,"expected":1}
  },
  "judge_cost_usd":null
}
```

Đây là số liệu fixture minh họa schema. Chi phí execution gồm billed generation/classification calls khi có. Judge cost tách riêng. Tổng chi phí một phần có coverage, chi phí case thiếu bất kỳ billed call giữ null. Group/task/model drilldown dùng cùng nguyên tắc. `quality_delta` là candidate − baseline, chỉ tính trên paired score có rubric/source phù hợp, ghi số cặp và expected. Cửa sổ rỗng không tạo report gate pass.

Case result response gồm case_id/strategy/repetition, outcome, request_id, actual_model, attempts/auxiliary calls đã lọc, measurement/source, rubric refs và safe_error_code. API chỉ trả nội dung case theo visibility policy. Link trace eval nằm trong report/cases. Link Gateway trace chỉ xuất khi F04 resolver xác nhận request ID tồn tại và caller có quyền.

Case result và tiến độ JSONL có `routing` khi F01 tạo trace. Object gồm `task_type`, `difficulty` hiệu lực, `confidence`, `difficulty_source`, `classifier_status` (`ok`, `low_confidence`, `error`, `skipped`), `classifier_error_code` và `classifier_predicted_difficulty` trước khi áp ngưỡng, cùng `selected_model` là model đầu tuyến. Mã lỗi gồm `CLASSIFIER_TIMEOUT`, `CLASSIFIER_INVALID_SCHEMA` và `CLASSIFIER_PROVIDER_ERROR`. Các trường nhãn của bộ dữ liệu vẫn ở cấp case. Fixed Model có nguồn `explicit` và độ khó hiệu lực null. Kết quả cũ hoặc không có trace trả `routing=null`.

Mỗi chiến lược có thể có `routing_distribution_by_difficulty` với `difficulty`, `model_id`, `count`. Phân bố đếm model được chọn theo độ khó hiệu lực, gồm cả ca có quyết định nhưng thực thi lỗi. `routing_distribution` tiếp tục đếm model trả câu trả lời thành công. Phân bố theo độ khó là null khi không có số đo độ khó hiệu lực.

Tệp tiến độ JSONL từ CLI hồi quy ghi `latency_ms`, `cost_usd`, `quality` và `estimated_cost_usd` của từng lượt dưới dạng số JSON. Số thập phân được ghi trực tiếp từ Decimal. Dữ liệu thiếu dùng null và điểm 0 dùng số 0. Đọc lại chi phí chính xác bằng bộ phân tích JSON hỗ trợ Decimal.

`results[].execution_errors` đếm theo mã lỗi trong phạm vi báo cáo. Báo cáo cũ có thể trả `null`. `EGRESS_DENIED` là ca bị chặn egress trước khi gọi provider. `NOT_DISPATCHED` là ca được xác nhận chưa gọi provider vì nguyên nhân khác, `UNRESOLVED_DISPATCH` là checkpoint đã ghi nhưng thiếu kết quả, còn `EXECUTION_ERROR` là lỗi executor chưa xác định được đã gọi hay chưa. `PROVIDER_ERROR` và `GATEWAY_TIMEOUT` giữ nhóm lỗi riêng. Ca thiếu phản hồi để `quality.value: null` và `NO_RESPONSE`. Giá trị quality 0 vẫn là phản hồi đã chấm. `results[].zero_score_cases` đếm đúng các ca có điểm 0 trong phạm vi báo cáo. Báo cáo cũ hoặc chưa có ca được chấm có thể trả `null`.

Với lượt chạy mới, `attempts[].error_code` giữ mã chi tiết đã phân loại từ F01, ví dụ `PROVIDER_RATE_LIMITED`, `PROVIDER_SERVER_ERROR`, `PROVIDER_CONNECTION_ERROR`, `OUTPUT_TOKEN_LIMIT` hoặc `ATTEMPT_TIMEOUT`. `safe_error_code` vẫn là mã ở cấp ca. Biên bản đã lưu giữ mã lịch sử.

## Chia sẻ và công bố quality

POST share body `{"application_id":"app_001"}`. Share trùng grant đang active trả grant hiện có. App rỗng/ngoài report hoặc chưa tồn tại trả 404. Report đã complete mới chia sẻ được, regression chỉ aggregate được duyệt theo policy D07.

POST quality-publications body chứa application_id, model_id, strategy, rubric_version và publication_policy_version đã chốt D08. Backend resolve model revision, kiểm development report complete, grant active, source, freshness và coverage. Score/coverage chỉ tính từ results của strategy đã chọn. Một observation là một app/model revision/strategy/rubric/source đã chọn. Score null không xuất thành QualityScore. Resolver và idempotency của công bố ghi ở [integration contract](integration.md#f05--f04-quality).

### Biểu diễn T024–T029

GET run giữ nguyên `report` đã đóng băng và thêm `analysis` từ tập case đã lọc. App report GET trả trực tiếp ReportProjection, gồm application_ids, is_app_projection, filters, results, groups, insights và paired quality coverage; không trả config toàn hệ thống hoặc gate toàn cục của app khác. Query nhận task_type/difficulty/model_id/outcome/strategy, group_by task_type/difficulty/actual_model. `model_id` lọc model trả response cuối; cost của case vẫn gồm mọi billed call. Empty projection có null cho chất lượng/chi phí/latency/success rate.

Group có response_metrics và attempt_cost_usd/attempt_cost_coverage riêng. Khi group_by actual_model, quality/outcome/latency chỉ lấy final response của model đó, cost đặt ở attempt_cost_usd theo từng call model; response_metrics.total_cost_usd null để tránh cộng lại cost fallback. Insight là thứ hạng trong tập nhìn thấy, kèm coverage và case/request refs có số đo, không chứa ngưỡng production hoặc link Gateway chưa được kiểm quyền.

Cases dùng limit 1–100, mặc định 25. Cursor chứa created_at của run và khóa case_id/strategy/repetition giảm dần để phân định case cùng timestamp; mọi trang scope/filter lại từ đầu. Export trả `{report: projection, cases: [...]}`. Held-out bỏ messages/reference/response và input_hash riêng từng case ở cases/detail/export. Chia sẻ held-out mặc định trả 409 tới khi có policy D07; publication held-out trả 400.

Share lặp active trả cùng grant; revoke 204. Share lại cấp grant_id mới, không khôi phục các publication của grant đã thu hồi. Publication cùng business key trong cùng grant generation trả observation cũ. Policy chọn qua version đã được server nạp, không nhận score/coverage/TTL hoặc eligibility do client tự cấp.

## Ma trận kiểm chứng

| Tình huống | Kỳ vọng |
| --- | --- |
| Hai POST cùng Idempotency-Key/body | Một run/job, cùng run ID. |
| Body cùng key khác snapshot version | 409. |
| Regression dùng development hoặc criteria chưa được duyệt production | 400 ở live admission, fixture chỉ chạy cấu hình thử được inject và ghi eligible false. |
| Engineer POST run hoặc đọc admin route | 403, không gọi provider. |
| Engineer A GET report shared cho B hoặc ép app qua query/cursor/export | 404 hoặc kết quả chỉ A theo route hợp lệ, không có aggregate B. |
| Provider timeout một case | Run có result lỗi, success denominator không đổi, gate cost/latency/quality thiếu được thể hiện. |
| Sửa dataset/policy/rubric sau completed | Report cũ giữ snapshots và số đo cũ. |
