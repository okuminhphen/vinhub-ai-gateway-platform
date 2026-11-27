# Integration Contract — F05 với F01, F02, F03, F04

Đây là contract đề xuất để các nhóm review trước khi nối code. F05-09 và [Contracts §3.3–3.5](../../../docs/Contracts.md) là nguồn hành vi. Các ví dụ dùng fixture, không xác định rubric/ngưỡng production.

## F02 → F05 danh tính và quyền app

F05 lấy user đã xác minh từ dependency F02 `get_current_user` và nạp quyền `read` từ `AppStore` mỗi request. Admin sở hữu các route quản lý. Engineer cần đồng thời có quyền đọc app và grant chia sẻ còn hiệu lực cho report. Cùng kiểm tra này áp dụng khi đọc report, danh sách case, chi tiết case và export. App ngoài phạm vi, report chưa chia sẻ hoặc đã thu hồi dùng cùng envelope 404. Dashboard dùng token phiên F02, cùng API origin, và menu Evaluation chỉ có ở phiên Admin.

## F01/F03 → F05 execution

Backend F05 kiểm Admin và scope trước khi lấy snapshots từ F03. Execution port nhận context nội bộ đã xác thực, run/case/strategy/repetition IDs, messages đã validate, baseline hoặc candidate snapshot bất biến, common execution settings và request ID do server cấp.

- Mọi case app thuộc run scope và phạm vi baseline/candidate do server resolve. Dataset có case ngoài scope bị từ chối trước execution. Mỗi lần gửi F01 vẫn mang context của app tương ứng và kiểm lại model/egress grants.
- Hai strategy chạy cùng case IDs/input hash/rubric/repetitions. Baseline cố định model revision. Candidate dùng router snapshot trong run, giữ active policy đang vận hành.
- F01 áp dụng egress/PII trước từng provider/classifier/fallback call và lọc output. Eval namespace tách traffic vận hành, không cộng số request benchmark vào metrics F04.
- Kết quả cấp request từ F01 dùng success/error/cancelled theo contract G1. Attempt dùng success/timeout/error/cancelled. Kết quả mang actual_model/revision, safe error, attempts đã dispatch theo thứ tự, usage input/output, dispatched_at UTC, latency end-to-end và measurement source. Auxiliary classifier calls có usage/giá được ghi riêng để cost đầy đủ.
- CaseResult nội bộ F05 có outcome timeout để drilldown. Adapter chỉ gán outcome này khi request kết thúc error với mã GATEWAY_TIMEOUT. Một attempt timeout rồi fallback success vẫn là case outcome success.
- Khi thiếu dữ liệu billing/classifier hoặc model price, execution cost chưa đầy đủ. F05 dùng coverage để chặn required cost check. F04 `VersionedPricing` được dùng qua adapter với input/price snapshot đã ghim.
- F01 router giả lập ở nhánh `feature/f01-gateway-routing` dùng clock đơn điệu và cost_units. Port tích hợp cần timestamp UTC, usage và price mapping theo contract G1 trước khi nghiệm thu provider thật.

Worker lưu một result trên khóa run/case/strategy/repetition. Re-delivery dùng result đã commit. Dispatch chưa xác nhận hoàn tất có trạng thái lỗi chờ xử lý theo D04, không tự coi là zero-call. Publish report/evidence sau khi mọi expected pair đã có terminal result hoặc fail run với chẩn đoán an toàn.

## F05 → F03 Gate Evidence

### Cổng nội bộ

`resolve_gate(evaluation_run_id, expected_binding, now_utc)` là read port server-side. F03 gọi khi kiểm kích hoạt/rollback. Resolver trả evidence bất biến hoặc mã từ chối an toàn. F03 không lấy pass/hash từ body client làm bằng chứng. Activation request vẫn là `{version, evaluation_run_id, confirm:true}`.

`expected_binding` do F03 dựng từ phiên bản cần áp dụng và các phiên bản được chấp nhận trong scope hiện tại.

Khi cấu hình nguồn production, backend truyền `RegressionApproval` vào runner F05 và tra cấu hình đã duyệt tương ứng trong factory `EvaluationSources.production_gate`. Runner chỉ gắn quyền cấp evidence production cho lượt regression live khớp toàn bộ thông số đã duyệt, gồm số lần lặp, hash cấu hình F03 và binding. F03 kiểm lại cùng cấu hình duyệt khi áp dụng. Việc đăng ký nguồn production yêu cầu kho F05 bền vững và cấu hình D01–D07 đã duyệt.

| Nhóm | Fields bắt buộc để dùng production |
| --- | --- |
| Định danh | schema_version, evidence_id, evaluation_run_id, report_id, kind regression, run_status completed |
| Cấu hình | policy_id/version, candidate_snapshot_hash, scope, baseline_model_id/revision, baseline_snapshot_hash, execution_settings_hash |
| Dataset | dataset_id/version/content_hash, split held_out, accepted_dataset binding |
| Chấm điểm | rubric_version/hash, scorer_version, calibration_ref khi judge, criteria_version/hash và approved_at |
| Kết luận | execution_mode, eligible_for_production, regression.status, checks và reason_codes |
| Hiệu lực | completed_at, valid_until, revoked_at hoặc null |

Candidate fingerprint do F03/F01 chốt canonical schema bao gồm cấu hình classifier/router, prompt/template, model/provider revision, sampling/retry và safety/PII. Cùng policy ID nhưng đổi một thành phần có ảnh hưởng tạo hash/version mới. Hash không chứa credential thô. F05 giữ hash gốc và bản snapshot đã lọc để audit.

### Check và kết luận

```json
{
  "metric":"quality_delta",
  "selector":{"task_type":null},
  "comparator":"ge",
  "threshold":-0.05,
  "value":-0.02,
  "unit":"score_0_1",
  "available":4,
  "expected":4,
  "required":true,
  "status":"pass",
  "reason_code":null
}
```

Ngưỡng ví dụ này chỉ thuộc criteria fixture. Criteria thật cần quality floor/delta, cost, latency, safety, sample/coverage và baseline do D05/D06 duyệt. Check status pass/fail/insufficient_data. Required violation xác định được cho overall fail dù còn check thiếu. Nếu chưa có violation và còn required check thiếu/incompatible thì insufficient_data. Mọi required check đủ và đạt mới pass.

F03 kiểm đầy đủ các điều kiện sau tại thời điểm đổi active.

1. Admin được phép trong đúng scope và confirm true.
2. Run regression completed, evidence chưa revoke, eligible production true, execution live với nguồn được duyệt.
3. Candidate hash/version/scope đúng cấu hình hiện tại, baseline/rubric/criteria/dataset nằm trong bộ được chấp nhận.
4. Held-out hash/version chính xác, tiêu chí đã approved trước started_at, mọi required check pass và đủ sample/coverage.
5. `completed_at <= now < valid_until`. TTL chưa có hoặc nguồn fixture/imported không cấp eligibility production.
6. F03 kiểm lại snapshot và evidence trong giao dịch activate/rollback để tránh thay đổi giữa kiểm và ghi. Audit người xác nhận, version cũ/mới, evidence ID và thời điểm.

Resolver có các reason code `EVIDENCE_MISSING`, `RUN_NOT_COMPLETED`, `NOT_REGRESSION`, `UNAPPROVED_CRITERIA`, `SNAPSHOT_MISMATCH`, `SCOPE_MISMATCH`, `DATASET_MISMATCH`, `BASELINE_MISMATCH`, `SCORER_MISMATCH`, `GATE_FAILED`, `INSUFFICIENT_DATA`, `EVIDENCE_EXPIRED`, `EVIDENCE_REVOKED`, `NON_PRODUCTION_SOURCE`. F03 ánh xạ từ chối bằng chứng thành 409 theo hợp đồng chung. F05 không thực hiện activate.

### Biểu diễn đã triển khai T019–T023

Read port là `GateResolver(repository).resolve_gate(evaluation_run_id, expected_binding, now_utc)` trong `src/services/evaluation_gate.py`. Context mặc định là production. `production=False` chỉ do server test context chọn, không phải field HTTP. Từ chối dùng `GateRejectedError.reason_code` theo danh sách trên. `now_utc` bắt buộc có timezone.

`GateEvidence.schema_version="1"`; nhóm field cấu hình/dataset/scoring đặt trong object `binding: GateBinding`, còn định danh/lifecycle/source/expiry đặt ở top level. Dataset dùng `dataset_content_hash` và `dataset_split`. `criteria_approved_at` nằm trong binding. `regression` giữ status/checks/reason_codes. Check có `source`, selector task_type null cho overall, coverage available/expected và reason_code `MISSING_METRIC`, `INSUFFICIENT_SAMPLES` hoặc `INCOMPATIBLE_SOURCE` khi thiếu/không so sánh được. Min samples đếm case khác nhau, không tăng bởi repetitions.

Safety là số vi phạm đo được kèm source từ execution port; trường vắng không được suy thành 0. Sáu check áp dụng cho candidate, quality delta dùng cặp baseline/candidate có cùng scorer. Vi phạm đã xác định ở safety vẫn fail dù còn safety sample thiếu; coverage/reason giữ phần thiếu. Report/evidence/status completed cùng commit. Revoke thay metadata `revoked_at` trong repository; report lịch sử giữ nguyên, mọi lần resolve đọc lại trạng thái thu hồi mới nhất.

Fixture runner luôn tạo execution_mode fixture/eligibility false. Eligibility live còn cần approval server và các phụ thuộc production ở plan. Live-source double trong test chỉ kiểm contract, không phải bằng chứng provider thật. Resolver kiểm đồng thời run/report/evidence và binding mà F03 cấp; confirm và giao dịch đổi active vẫn thuộc F03/T040.

### Ca bắt buộc cho consumer

Fixture PASS đúng candidate được resolver test chấp nhận trong test context, nhưng production context từ chối do mode fixture. Live-source double ở test mô phỏng resolver production để kiểm binding. Thử đổi đúng một version của prompt/model/safety và xác nhận mismatch. Thử thiếu report, pending, failed, gate fail, thiếu metric, hết hạn ngay mốc valid_until, bị revoke và thiếu confirm. Rollback chạy cùng điều kiện.

## F05 → F04 Quality

F04 hiện nhận `QualityScore` bốn field. F05 lưu đầy đủ `QualityObservation` và cung cấp port `resolve_quality(caller, app_ids, model_bindings, publication_policy, now_utc)`. Adapter gọi trước `metrics_by_model`, giữ API F04 hiện có.

```json
{
  "application_id":"app_001",
  "model_id":"model_balanced",
  "score":0.9,
  "source":"eval_quality_fixture_001"
}
```

Source là Identifier không quá 128 ký tự, tra về observation/report có quyền. Provenance gồm run/report, dataset/version/hash/split, rubric/scorer/calibration, model revision/hash, strategy, scale, coverage, evaluated_at và valid_until. Giữ full provenance trong F05. Khi UI cần hiển thị thêm, tạo thay đổi hợp đồng F04 cùng models, tests và client.

### Resolver và publication

- Admin công bố observation từ development report completed đã share cho app. Held-out giữ khỏi quality export để hạn chế lộ dữ liệu tuning.
- Kiểm caller có app grant và report grant còn hiệu lực trước khi đọc observation. Publication cùng report/app/strategy/model revision/rubric/publication policy version trả cùng observation. Chỉ tính score/coverage từ strategy được chọn trong request công bố, kể cả khi hai strategy dùng cùng model.
- Điểm phải gắn response được chấm của đúng final model/revision. Router strategy score không gán cho tất cả model trong fallback chain. Timeout attempt không nhận điểm của model trả kết quả cuối.
- Kiểm rubric/scale, model configuration, coverage và freshness theo D08. Có nhiều nguồn thì chọn nguồn đã công bố theo publication policy, không tự cộng/trộn rubric khác nhau.
- Benchmarked score được ghi nhãn nguồn eval, không suy thành chất lượng mọi production request trong cửa sổ traffic. Nếu deployment chưa resolve được model revision/hash tương ứng, giữ quality null.
- Missing/không đủ coverage/source bị revoke hoặc hết hạn không tạo projection. F04 tiếp tục hiển thị N/A. Điểm đo được bằng 0 được giữ.
- F04 `ObservabilitySources.quality` hiện là tuple static. Task tích hợp thay phần chuẩn bị sources bằng resolver có scope và giữ tương thích `QualityScore`, `ModelMetrics` và client. Thêm test cũ/mới, hai app và model khác revision.

### Biểu diễn đã triển khai T028–T029

Port là `QualityService(repository, clock).resolve_quality(caller, app_ids, model_bindings, publication_policy, now_utc)`. Đầu vào model_bindings là tuple QualityModelBinding(application_id, model_id, revision, configuration_hash) do server F03/F04 resolve. Policy là QualityPublicationPolicy đã có trong registry server; version/hash/rubric/strategy/source phải khớp, không lấy policy do client dựng để nới coverage hoặc freshness. Port trả tuple QualityScore bốn field hiện có, thiếu dữ liệu trả tuple rỗng để F04 giữ N/A. `observation(caller, source)` tra provenance theo quyền và grant còn hiệu lực.

QualityObservation giữ model_configuration_hash, rubric/dataset hashes, source_type, score_scale 0_1, coverage, evaluated/published/valid_until, published_by và policy version/hash. Source bằng observation_id, là Identifier. Chỉ final responses của model/revision/strategy đã chọn được tính; score null vẫn lưu provenance khi coverage available=0, và không tạo QualityScore. Điểm 0 được giữ. Resolver chọn publication còn hiệu lực, đủ coverage và tương thích mới nhất theo completed_at/published_at/id, không trộn score giữa run/rubric/strategy.

Uniqueness business key được scope thêm theo grant_id để share lại sau revoke không tự làm sống lại publication cũ; Admin phải công bố lại trong grant generation mới. Repository kiểm lại active grant khi ghi publication và khi resolve. Đọc observation của app khác hoặc grant đã thu hồi trả cùng NotFoundError.

Fixture server nạp `quality_router_fixture_v1` và `quality_fixed_fixture_v1`: coverage 100%, ít nhất một final-response measurement, source fixture, một rubric, TTL một giờ từ completed_at. Các giá trị chỉ thử cơ chế D08. ModelBinding có configuration_hash do adapter server cung cấp; khi thiếu, chỉ fixture được suy fingerprint từ model_id/revision. Nguồn thật phải có fingerprint đầy đủ từ F03. T041 mới nối resolver vào nguồn API F04; consumer tests hiện đưa tuple resolver vào metrics_by_model và giữ nguyên schema quality dạng danh sách của F04.

## Phụ thuộc cần nhóm chốt

| Chủ sở hữu | Đầu vào/điểm review |
| --- | --- |
| F01 | Eval execution port chấp nhận snapshot, response/attempt/classifier usage, timestamp, safety và provider failure mapping. |
| F02 | Auth/App context, quyền chạy/xem, shell và shared-report route. |
| F03 | Snapshot fingerprint, price versions, accepted evidence binding và transaction activate/rollback. |
| F04 | Quality resolver, publication provenance, tránh đưa eval traffic vào metrics vận hành. |
| G1 integration | Migration path/FK, job claim/outbox, storage và backup/retention F05 theo D07. |
