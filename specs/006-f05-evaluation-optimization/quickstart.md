# Quickstart Validation — F05

T001–T029 cung cấp benchmark/regression fixture, evidence resolver, report query/share và quality publication/resolver. UI và tích hợp thật thuộc các task tiếp theo trong [tasks](tasks.md).

## Điều kiện

- Chạy từ gốc repo, dùng Python/requirements theo CI và Node theo frontend hiện có.
- Fixture chỉ dùng dữ liệu tổng hợp, execution/scorer/clock/price source được inject, không cần API key.
- Lượt live cần D01–D07 đã chốt, eval port F01, auth F02, snapshot/giá F03, database/worker/artifact G1 và hạn mức provider. Publication F04 cần D08.
- S6 theo [wireframe](../../docs/g1/Wireframe_UI_Flow.md#s6--evaluation--benchmark-f05--admin-only) và quy trình preview tại `client/AGENTS.md`.

## Dữ liệu fixture cần tạo

Manifest `team_synthetic/development_fixture_v1` và `team_synthetic/heldout_fixture_v1` có case/lineage/input hash tách biệt. Tạo 4 case mỗi split, hai app, hai task, hai model. Development gồm fallback, provider error, thiếu latency, đo được bằng 0. Held-out fixture có bốn case có reference và safety checks để thử gate.

Rubric `rubric_fixture_v1` dùng rule-based score 0/1, normalization identity. Criteria `criteria_fixture_v1` có quality floor 0,8, quality delta >= −0,05, cost <= 0,01 USD, p95 <= 2.000 ms, success rate = 1 và 0 safety violations, coverage required 4/4. TTL fixture 1 giờ. Đây là dữ liệu kiểm thử cơ chế, các ngưỡng production do D05/D06 quyết định.

Với held-out fixture PASS, baseline/candidate cùng đạt quality 1, candidate cost 0,005 USD và p95 1.000 ms, tất cả case thành công/safety pass. Fixture FAIL đổi một score candidate về 0 để quality mean còn 0,75 và delta −0,25. Fixture thiếu dữ liệu giữ pass cho mọi số đo sẵn có nhưng bỏ latency của một result. Hai snapshot chỉ khác safety version dùng để thử evidence mismatch.

## US1 — Benchmark so sánh được

Sau task CLI/runner, chạy fixture profile tường minh.

```powershell
.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_datasets.py tests/test_services/test_evaluation_runner.py tests/test_services/test_evaluation_scoring.py tests/test_services/test_evaluation_metrics.py -v
.venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir eval/results/f05-preview
```

Kỳ vọng mỗi case/repetition xuất đúng hai strategy result, cùng input hash và rubric. Fallback có một logical result với nhiều attempt, cost cộng mọi billed call có usage/giá. Case provider lỗi còn trong report. Thiếu latency giữ null và coverage giảm. Report có run ID riêng và được đọc lại sau khi tạo dataset/policy version khác. CLI fixture trả exit 0 khi run completed, lỗi cấu hình/IO trả exit khác 0.

## US3 — Regression và F03 consumer

```powershell
.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_gate.py tests/test_services/test_evaluation_consumers.py -v
.venv/Scripts/python.exe eval/run_routing_eval.py --mode fixture --kind regression --dataset-id team_synthetic --dataset-version heldout_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --criteria-version criteria_fixture_v1 --strict --output-dir eval/results/f05-preview
```

CLI strict trả exit 0 chỉ khi fixture regression pass, exit 1 cho fail/insufficient_data. Fixture có eligible_for_production false. Kiểm resolver F03 với PASS/FAIL/thiếu latency, hash sai sau sửa safety/prompt, nhầm dataset/scope, chưa completed, hết hạn tại đúng `valid_until` và evidence revoke. Khi tích hợp thật, F03 vẫn cần Admin confirm và transaction kiểm lại evidence.

Thêm `--fixture-scenario fail` hoặc `--fixture-scenario insufficient_data` vào lệnh regression để chạy hai biến thể đã ghim. Tất cả mode vẫn offline; live-source double chỉ có trong consumer tests. Artifact regression không ghi response held-out.

## US2 — Report, quyền và quality F04

```powershell
.venv/Scripts/python.exe -m pytest tests/test_services/test_evaluation_reports.py tests/test_services/test_evaluation_quality.py tests/test_api/test_evaluations.py -v
```

Kỳ vọng Admin chạy và đọc cả hai app. Engineer A chỉ thấy projection report được share A, Engineer B không thấy aggregate hoặc case A. Engineer gọi run/admin nhận 403, thiếu auth nhận 401. App/report/trace ngoài quyền và mã vắng cùng 404. Export dùng cùng phạm vi như GET.

GET run có `analysis` nhận filter task_type/difficulty/model_id/outcome/strategy và group_by task_type/difficulty/actual_model. Admin lấy `report_id` từ completed report, POST share với application_id, rồi Engineer có grant F02 đọc `/applications/{app_id}/evaluation-reports/{report_id}`; thêm `/cases` hoặc `/export` để đọc cùng projection. Fixture preview có Engineer cho app_001, các test dùng thêm Engineer app_002. DELETE share thu hồi cả report projection và nguồn quality.

POST quality-publications chọn model/strategy/rubric cùng `publication_policy_version` là `quality_router_fixture_v1` hoặc `quality_fixed_fixture_v1`. Consumer test gọi `QualityService.resolve_quality` và đưa tuple QualityScore vào `metrics_by_model`. Source là observation ID; timeout model không có điểm fallback. API F04 thật vẫn chờ T041. Held-out raw không xuất qua các endpoint này và held-out sharing mặc định chưa bật.

Harness `tests/fixtures/f05/preview.py` nạp dependency và worker fixture, chỉ bind loopback. API hiện dùng token thử `Bearer f05-preview-admin` hoặc `Bearer f05-preview-engineer`; dependency deployment không chấp nhận các token này. API preview chạy được sau T017; frontend cần T032.

Demo API từ cửa sổ PowerShell khác sau khi khởi động preview:

```powershell
$headers = @{Authorization = "Bearer f05-preview-admin"; "Idempotency-Key" = "demo_001"}
$body = @{
    kind = "benchmark"; dataset_id = "team_synthetic"; dataset_version = "development_fixture_v1"
    baseline_model_id = "model_strong"; policy_id = "policy_001"; policy_version = "policy_fixture_v1"
    rubric_version = "rubric_fixture_v1"; execution_profile = "fixture_v1"; repetitions = 1
} | ConvertTo-Json
$run = Invoke-RestMethod http://127.0.0.1:8015/api/v1/admin/evaluations/runs -Method Post -Headers $headers -ContentType "application/json" -Body $body
Invoke-RestMethod "http://127.0.0.1:8015/api/v1/admin/evaluations/runs/$($run.run_id)" -Headers $headers
```

POST trả 202/pending trước khi background worker xử lý. GET trả tiến độ/report; với dataset nhỏ, worker có thể hoàn tất trước GET đầu tiên. Regression/held_out dùng criteria approved từ repository fixture; GET có regression/evidence sau complete. Sharing/quality fixture đã có ở T024–T029; profile live và UI cần các task sau.

```powershell
.venv/Scripts/python.exe -m tests.fixtures.f05.preview --scenario insufficient_data
```

```powershell
$env:NEXT_PUBLIC_F05_PREVIEW = "1"
$env:NEXT_PUBLIC_EVALUATION_API_BASE_URL = "http://127.0.0.1:8015"
npm.cmd --prefix client run dev -- --hostname 127.0.0.1 --port 3015
```

Mở trang `/evaluations` trên frontend ở cổng 3015. HTTP POST run trả 202, GET chuyển pending/running sang completed. Worker được gọi trực tiếp và clock giả lập trong tests. API test lặp cùng Idempotency-Key và body nhận cùng run.

Để thử báo cáo chia sẻ, chạy benchmark đến khi hoàn tất, chọn `app_001` ở phần **Chia sẻ báo cáo** và mở link được tạo. Link mở màn chỉ đọc của Engineer tại `/applications/{app_id}/evaluation-reports/{report_id}`. Quay lại benchmark của Admin để thu hồi, sau đó mở lại link để kiểm tra thông báo không tìm thấy báo cáo.

S6 preview có trạng thái chưa chạy/đang chạy/completed/failed, baseline/candidate/dataset version rõ, quality/cost/latency cùng source, N/A khi thiếu, nhóm có case hỗ trợ và export. Report Engineer mở ở path app theo contract. Nguồn quality F04 là observation development được publish/share có model revision đúng. Case timeout không nhận điểm model fallback, grant revoke ngừng xuất điểm, thiếu nguồn giữ N/A. [Contract](contracts/integration.md#f05--f04-quality)

## Tích hợp và provider thật

Sau các task phụ thuộc G1, dùng môi trường thử riêng với credentials server, dataset đã được phép và giới hạn chi phí D04. Lượt chạy thực tế phải ghi model/judge revision, snapshot/price IDs, case count, execution settings, thời điểm UTC, usage, nguồn measurement và calibration. Lặp các ca giá đổi theo dispatch, timeout/fallback và dữ liệu thiếu. So kết quả cùng cách chấm với baseline. Chỉ live regression có provenance và tiêu chí đã duyệt mới đủ để thử F03 activate/rollback.

Tắt tiến trình worker giữa các case rồi khởi động lại để kiểm persisted results được dùng lại, không nhân đôi report/evidence. Mô phỏng một dispatch chưa có kết quả để kiểm unresolved outcome theo D04. Kiểm transaction hoàn tất, share revocation, app scope và artifact permissions trên database thử.

## Bàn giao

```powershell
.venv/Scripts/python.exe -m pytest tests/ -v
.venv/Scripts/python.exe -m ruff check src/ tests/
npm.cmd --prefix client run lint
npm.cmd --prefix client run build
```

Ghi kết quả, fixture/provider mode, kích thước dataset, chi phí judge/execution, các ca chưa xác minh và xác nhận UI vào `specs/006-f05-evaluation-optimization/validation.md` khi triển khai. Các lệnh eval prototype tiếp tục được kiểm qua `tests/test_eval_scripts.py`; không chạy script có thể gọi provider từ API key cục bộ trong lần lập plan.
