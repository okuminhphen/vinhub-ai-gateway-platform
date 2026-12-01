# Data Model — F05

Thiết kế logic theo spec và Contracts §5. Các bảng PostgreSQL vật lý được review với đầu mối migration G1 trước triển khai. ID dùng opaque string ở API, backend cấp. Thời gian UTC, tiền USD dạng Decimal và JSON string.

## Dataset và cấu hình

| Entity | Trường chính | Quan hệ và quy tắc |
| --- | --- | --- |
| DatasetVersion | dataset_id, version, kind, content_hash, status, owner_id, source/license ref, artifact_ref, case_count, published_at | kind development/held_out. draft → published → retired. Khóa dataset_id/version, publish đóng băng nội dung. |
| EvaluationCase | dataset ref, case_id, lineage_group, input_hash, messages_ref, reference_ref hoặc predicate refs, task_type, difficulty, safety tags, application_id | Một case thuộc một app trong fixture/G1 report projection. Mã task/difficulty từ D01, label thiếu giữ null. Safety cases do rubric chỉ định. |
| CandidateSnapshot | policy_id/version, candidate_snapshot_hash, scope, effective_config | Hash canonical của cấu hình hiệu lực do F03 sở hữu. Bao gồm version router/classifier, prompt/template, model/provider revision, sampling/retry và safety/PII. Credential thô ngoài snapshot. |
| BaselineSnapshot | baseline_model_id/revision, baseline_snapshot_hash, effective_config | Fixed route, cùng bảo vệ input/output và tham số chung. |
| RubricVersion | rubric_id/version/hash, dimensions, scale, normalization, scorer_type/version, calibration_ref, status | draft/approved/retired. Mapping 0–1, weights và applicability ghi rõ. Calibration có human-label dataset ref tách held-out, judge identity và kết quả agreement. |
| RegressionCriteria | criteria_version/hash, required_checks, group selectors, min_samples, TTL, accepted_dataset ref, baseline ref, rubric ref, status, approved_at | approved trước run. Immutable sau approved. Giá trị production theo D05/D06. |

Các ràng buộc dùng nguyên văn khi chia task.

- **C01** — `dataset_id/version là duy nhất; published version bất biến; content_hash dùng SHA-256 trên JSON canonical UTF-8.`
- **C02** — `case_id duy nhất trong version; messages không rỗng; reference_ref hoặc predicate refs phải có; difficulty là easy/medium/hard hoặc null; application_id bắt buộc.`
- **C03** — `development và held_out không trùng input_hash hoặc lineage_group trong corpus đã khóa; held_out chỉ evaluator đọc nội dung.`
- **C04** — `snapshot và config version bất biến; hash bao phủ cấu hình hiệu lực; secret không thuộc snapshot.`
- **C05** — `rubric dimension có scale và normalization; quality_score hữu hạn trong [0,1] hoặc null; judge dùng calibration_ref đã duyệt cho production.`
- **C06** — `criteria có đủ quality/cost/latency/safety checks, min_samples và TTL dương; chỉ approved trước started_at được dùng cho evidence production.`

Canonical encoding sắp object keys, giữ thứ tự array, Decimal thành chuỗi đã chuẩn hóa, cấm NaN/Infinity, normalize Unicode theo cùng phiên bản schema. Hash policy do F03 cung cấp là authority. Import legacy tạo manifest mới, ghi input format và lineage. Case/task labels không suy từ quality output.

## Run và kết quả

| Entity | Trường chính | Quan hệ và lifecycle |
| --- | --- | --- |
| EvaluationRun | id, kind, execution_mode, scope, dataset refs/hash, baseline/candidate refs, rubric/criteria refs, execution_settings_hash, expected_pairs, status, actor_id, started/completed_at | pending → running → completed/failed. Admission lưu snapshots và job cùng transaction. kind benchmark/regression. execution_mode fixture/live/imported_benchmark. |
| CaseResult | run_id, case_id, strategy, repetition, request_id, input_hash, outcome, actual_model/revision, attempts, auxiliary_calls, response_ref, safe_error_code, quality, cost, latency, safety | Một result cho mỗi case/strategy/repetition, kể cả lỗi. response_ref là artifact đã lọc. outcome success/error/timeout/cancelled. |
| Measurement | value hoặc null, unit, source, valid_samples, expected_samples, missing_reason | source fixture/measured/imported; quality có rubric/scorer refs, cost có price refs, latency có clock/provenance. |
| EvaluationReport | id/run_id, frozen bindings, results hai strategy, coverage, paired deltas, group summaries, failure refs, routing distribution, artifacts, report_hash | Publish một report bất biến khi run completed. Case lỗi có thể tồn tại trong completed report. Hỏng run/manifest/worker không bảo đảm cặp kết quả thì run failed. |
| ReportGrant | report_id, application_id, shared_at, shared_by, revoked_at | Admin quản lý; app scope được kiểm lại mỗi lần đọc. Thu hồi ngừng đọc và projection quality. |

Claim của job (`f05_run_claims`) giữ `owner`, `claimed_at`, `heartbeat_at`; `heartbeat_at` quá 2 phút thì claim được nhận lại. `f05_runs.resumable` đánh dấu run failed do lỗi hạ tầng và được phép chuyển failed → pending qua resume (migration 013). Run failed trước migration giữ false.

- **C07** — `kind là benchmark/regression; execution_mode là fixture/live/imported_benchmark; status là pending/running/completed/failed.`
- **C08** — `khóa result là (run_id, case_id, strategy, repetition); hai strategy là fixed_model và intelligent_router; repetition bắt đầu từ 1.`
- **C09** — `missing measurement là null kèm reason/source; measured zero giữ 0; available <= expected; tiền không âm dùng Decimal.`
- **C10** — `run/report giữ dataset, baseline, candidate, rubric, criteria và execution settings snapshots; completed report bất biến.`
- **C11** — `report/app grant duy nhất còn hiệu lực; lọc quyền và application_id trước aggregate, case lookup hoặc export.`
- **C16** — `mọi case application_id thuộc run scope và phạm vi baseline/candidate do server resolve; ngoài scope bị từ chối trước execution.`

Report success rate lấy success/expected case executions của strategy, gồm provider lỗi ở mẫu số. Quality lấy các điểm chấm hợp lệ, coverage ghi số đã chấm/expected và scorer áp dụng. Provider lỗi giữ quality null. D02 cần duyệt cách dùng metric này cho production và D05 đặt success/coverage criteria để tránh suy diễn điểm chỉ trên các ca thành công.

Outcome timeout của CaseResult là mapping nội bộ từ request F01 error với mã GATEWAY_TIMEOUT. Request G1 vẫn dùng success/error/cancelled và attempt có trạng thái timeout. Một attempt timeout sau đó fallback thành công tạo CaseResult success.

Cost execution gồm mọi dispatch model và classifier có billing usage của strategy, tách judge overhead. Attempt fallback/retry có usage được cộng. Chi phí từng result chỉ đầy đủ khi mọi billed call có usage/giá hoặc có chứng cứ zero-call. Tổng report có thể là phần tính được, kèm coverage. Latency execution là thời gian end-to-end của strategy gồm routing, retry/fallback, loại thời gian judge. P50/P95 nearest-rank với ceil(p×n). Imported benchmark thiếu latency trả null. Paired delta chỉ xuất khi hai phía có giá trị tương đương theo metric/source và ghi paired sample count.

## Gate và quality

| Entity | Trường chính | Quy tắc |
| --- | --- | --- |
| GateEvidence | schema_version, evidence_id, evaluation_run_id, binding refs/hash/scope, execution_mode, checks, regression.status, reason_codes, completed_at, valid_until, revoked_at, eligible_for_production | Run regression completed trên held-out. Eligibility production cần live và cấu hình đã duyệt, đủ provenance và checks pass. |
| GateCheck | metric, selector, comparator, threshold, value/null, unit, available/expected, required, status, reason_code | Comparator ge/le/eq. Định nghĩa quality_delta là candidate − baseline. Kiểm cả overall và nhóm bắt buộc theo criteria. |
| QualityObservation | id/report/run refs, app/model/revision/hash, strategy, rubric/dataset refs, score_scale, score/null, coverage, source_type/label, evaluated_at, valid_until, published_by | Chỉ kết quả final response của đúng model. Source ID tra được về report có quyền. |

- **C12** — `regression.status là pass/fail/insufficient_data; thiếu check bắt buộc hoặc dữ liệu không so sánh được không thể pass.`
- **C13** — `evidence gắn đúng snapshot/scope, held_out hash, baseline, rubric và criteria; hiệu lực khi completed_at <= now < valid_until và chưa revoked.`
- **C14** — `observation chỉ xuất từ development report completed đã share/publish cho đúng app; score hữu hạn [0,1] hoặc null; source là Identifier truy về provenance.`
- **C15** — `quality gắn model trả response được chấm; không gán điểm response cuối cho attempt timeout hoặc model khác; revoke grant ngừng projection.`

Không có evidence khi run pending/running/failed. Benchmark trả regression null. Regression fixture completed có thể cho pass để thử cơ chế nhưng eligible_for_production false. Nếu đã có required check đo được và vi phạm thì fail, đồng thời ghi missing checks. Nếu chưa có violation xác định và còn required check thiếu thì insufficient_data. Mọi required check đủ và đạt mới pass.

Publication quality có khóa report_id/application_id/strategy/model revision/rubric/publication_policy_version. Chỉ dùng case results của strategy đã chọn để tính score/coverage cho đúng final model. Hai strategy cùng gọi một model vẫn giữ observation tách theo nguồn.

Khi criteria chưa approved hoặc TTL chưa có, production eligibility false và valid_until null. Contract F03 yêu cầu đủ timestamp trước khi chấp nhận evidence. Identity, scoping và resolver chi tiết trong [integration contract](contracts/integration.md).
