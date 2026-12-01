---
description: "Triển khai F05 theo story, fixture trước và tích hợp theo phụ thuộc"
---

# Tasks — F05 Evaluation & Optimization

**Đầu vào** — [spec](spec.md), [plan](plan.md), [research](research.md), [data-model](data-model.md), [API](contracts/evaluation-api.md), [integration](contracts/integration.md), [quickstart](quickstart.md).

**Cách đọc** — **Fixture** chạy được bằng dữ liệu tổng hợp và dependency giả lập. **Nhóm khác** cần đầu vào hoặc review liên nhóm, kể cả khi contract test dùng double. **Provider thật** cần credentials server, dữ liệu/quyền và budget đã chốt. **Quyết định** cần người giao việc duyệt các mục D01–D08. Test được đưa vào vì spec yêu cầu các ca độc lập, gate và quyền. Viết test trước logic tương ứng, chỉ đánh dấu task khi đạt điều kiện kiểm tra.

## Phase 1 — Setup

- [X] T001 **Fixture.** Tạo manifest/case/result/config mẫu ở `tests/fixtures/f05/` và fixture nạp trong `tests/conftest.py` theo quickstart. Có development/held-out tách input/lineage, hai app, baseline/candidate, giá đổi hiệu lực, fallback/error, số 0 và thiếu số đo. **Trước** — Không có. **Kiểm tra** — Bốn case mỗi split và hai strategy/repetition, expected PASS/FAIL/insufficient khớp các giá trị quickstart; không có credential hoặc PII thật.
- [X] T002 [P] **Fixture.** Sửa mô tả hiện trạng trong `eval/README.md` và bổ sung test tương thích ở `tests/test_eval_scripts.py`. Ghi đúng JSONL default, report path, YAML adapter tương lai và ngưỡng prototype. **Trước** — Không có. **Kiểm tra** — CLI judge thiếu arg giữ exit 2; import script an toàn; cách gọi `make eval`/`make eval-strict` hiện tại còn hợp lệ, không thực thi provider trong test.

## Phase 2 — Foundational

**Mục tiêu** — Dataset/config version và kho thử có thể dùng chung cho cả ba story. Fixture giá trị business được phép thử cơ chế, decision thật vẫn theo D01–D08.

- [X] T003 **Fixture.** Thêm DatasetVersion/EvaluationCase trong `src/models/evaluation.py`, test ở `tests/test_services/test_evaluation_datasets.py`. Giữ “dataset_id/version là duy nhất; published version bất biến; content_hash dùng SHA-256 trên JSON canonical UTF-8.” và “case_id duy nhất trong version; messages không rỗng; reference_ref hoặc predicate refs phải có; difficulty là easy/medium/hard hoặc null; application_id bắt buộc.” **Trước** — T001. **Kiểm tra** — Từ chối case trùng, messages rỗng, label sai và thiếu reference/predicate.
- [X] T004 **Fixture.** Thêm CandidateSnapshot/BaselineSnapshot/RubricVersion/RegressionCriteria trong `src/models/evaluation.py`, test ở `tests/test_services/test_evaluation_configs.py`. Giữ “snapshot và config version bất biến; hash bao phủ cấu hình hiệu lực; secret không thuộc snapshot.”, “rubric dimension có scale và normalization; quality_score hữu hạn trong [0,1] hoặc null; judge dùng calibration_ref đã duyệt cho production.” và “criteria có đủ quality/cost/latency/safety checks, min_samples và TTL dương; chỉ approved trước started_at được dùng cho evidence production.” **Trước** — T003. **Kiểm tra** — Fixture config parse được, scale/NaN/TTL/check thiếu và credential bị từ chối.
- [X] T005 **Fixture.** Tạo giao diện và kho memory cho dataset/config ở `src/services/evaluation_repository.py`, test ở `tests/test_services/test_evaluation_repository.py`. Khóa version và transaction publish dataset/config. **Trước** — T004. **Kiểm tra** — Cùng payload dedup, khác payload conflict, publish lỗi rollback và published/approved version không bị ghi đè.
- [X] T006 **Fixture.** Viết test import/publish trong `tests/test_services/test_evaluation_datasets.py`. Kiểm JSONL F05, adapter legacy JSONL/YAML được chọn tường minh, canonical hash ổn định và cross-split. Giữ “development và held_out không trùng input_hash hoặc lineage_group trong corpus đã khóa; held_out chỉ evaluator đọc nội dung.” **Trước** — T005. **Kiểm tra** — Bắt được đổi bytes có ý nghĩa, trùng input/lineage, format sai và đọc held-out bằng caller UI.
- [X] T007 **Fixture.** Implement import, publish và kiểm split trong `src/services/evaluation_datasets.py`. Import legacy tạo manifest mới có lineage; version publish đóng băng và artifact được lọc trước ghi. **Trước** — T006. **Kiểm tra** — Qua T006, publish lặp cùng nội dung trả version cũ, sửa published version trả conflict.
- [X] T008 **Fixture.** Thêm dependency auth/repository/execution fixture và routes dataset ở `src/api/evaluations.py`, test ở `tests/test_api/test_evaluations.py`. Reuse scope/role semantics hiện có, expose `GET/POST datasets` và publish theo contract. **Trước** — T007. **Kiểm tra** — Tối thiểu 3 ca API gồm 401, Engineer 403 và Admin publish version; không đọc raw held-out qua Management API.

**Checkpoint** — Dataset/config và kho thử đủ cho story tests, các version còn đọc lại được.

## Phase 3 — US1 Chạy benchmark có thể đối chiếu (P1, MVP)

**Mục tiêu** — Chạy hai chiến lược trên cùng dataset version và lưu report có quality/cost/latency/source/coverage.

**Kiểm thử độc lập** — Execution/scorer/price/clock giả lập, bốn case development, đối chiếu cặp input và toàn bộ metrics. Case lỗi vẫn có row và mẫu số.

- [X] T009 [US1] **Fixture.** Viết tests paired runner ở `tests/test_services/test_evaluation_runner.py`. Assert cùng case IDs/input hash/rubric/settings/repetitions, Fixed Model revision và candidate frozen, mỗi lỗi provider giữ result. **Trước** — T008. **Kiểm tra** — Test phát hiện lệch case/order, dùng active snapshot thay ứng viên và bỏ mất case lỗi; corpus A+B với snapshot chỉ app A bị từ chối trước provider call.
- [X] T010 [P] [US1] **Fixture.** Viết test scoring ở `tests/test_services/test_evaluation_scoring.py`. Cover reference predicate, missing/zero, normalization 0–1, judge schema/calibration ref và untrusted response có chỉ dẫn chấm điểm. **Trước** — T008. **Kiểm tra** — Judge output sai scale/schema không biến thành điểm hợp lệ; fixture source được ghi rõ.
- [X] T011 [P] [US1] **Fixture.** Viết test số đo ở `tests/test_services/test_evaluation_metrics.py`. Fallback một result/nhiều attempt, giá trước/tại mốc, classifier billing, zero/missing, latency end-to-end khác judge overhead và imported latency thiếu. **Trước** — T008. **Kiểm tra** — Partial totals có coverage, case cost đầy đủ khi mọi billed call tính được, percentile nearest-rank và paired sample count đúng.
- [X] T012 [US1] **Fixture.** Thêm Run/CaseResult/Measurement/Report schema trong `src/models/evaluation.py`. Giữ “kind là benchmark/regression; execution_mode là fixture/live/imported_benchmark; status là pending/running/completed/failed.”, “khóa result là (run_id, case_id, strategy, repetition); hai strategy là fixed_model và intelligent_router; repetition bắt đầu từ 1.” và “missing measurement là null kèm reason/source; measured zero giữ 0; available <= expected; tiền không âm dùng Decimal.” **Trước** — T009–T011. **Kiểm tra** — Test schema kiểm invalid enum, duplicate key, repetition 0 và null khác 0.
- [X] T013 [US1] **Fixture.** Implement execution port và cặp runner trong `src/services/evaluation_runner.py`. Giữ “run/report giữ dataset, baseline, candidate, rubric, criteria và execution settings snapshots; completed report bất biến.” và “mọi case application_id thuộc run scope và phạm vi baseline/candidate do server resolve; ngoài scope bị từ chối trước execution.” **Trước** — T012. **Kiểm tra** — Qua T009, request ID riêng từng execution, cùng input/rubric và lỗi giữ result; input/response được lọc trước artifact.
- [X] T014 [US1] **Fixture.** Implement scorer interface và rule-based fixture scorer ở `src/services/evaluation_scoring.py`. Ghi rubric/scorer/source, giữ chất lượng thiếu là null và lỗi provider riêng success rate. **Trước** — T013. **Kiểm tra** — Qua T010, hai strategy dùng cùng scoring revision và normalization.
- [X] T015 [US1] **Fixture.** Tính metrics và report strategy summary ở `src/services/evaluation_reports.py`, reuse `VersionedPricing` từ `src/services/observability.py` qua adapter, giữ price snapshot ở result. **Trước** — T014. **Kiểm tra** — Qua T011, thay giá/rubric/catalog sau completed không đổi report cũ, tổng cost gồm billing execution và judge cost tách riêng.
- [X] T016 [US1] **Fixture.** Nối lifecycle/job checkpoint trong `src/services/evaluation_runner.py`, thêm conditional claim/result key/atomic report publish vào `src/services/evaluation_repository.py`, mở rộng `tests/test_services/test_evaluation_runner.py`. **Trước** — T015. **Kiểm tra** — pending/running/completed/failed đúng, hai worker không cùng claim, re-delivery dùng result đã ghi, unresolved dispatch có safe outcome, publish lỗi rollback và chỉ có một report.
- [X] T017 [US1] **Fixture.** Thêm POST runs, GET run và Idempotency-Key ở `src/api/evaluations.py`, đăng ký trong `src/main.py` sau review điểm chung, thêm tests `tests/test_api/test_evaluations.py`. Tạo `tests/fixtures/f05/preview.py` nạp auth/execution/scorer fixture và worker memory cho API loopback theo quickstart. **Trước** — T016. **Kiểm tra** — 202 trước worker, progress/report sau worker, cùng key/body cùng run, khác body 409, Engineer 403 và không có provider call.
- [X] T018 [US1] **Fixture.** Tạo `eval/run_routing_eval.py` gọi chung service F05 và bổ sung `tests/test_eval_scripts.py`. CLI chọn mode tường minh, output run-specific theo quickstart. **Trước** — T017. **Kiểm tra** — Fixture chạy offline, report hai strategy khớp API, không ghi đè report prototype và giữ exit code hiện có.

**Checkpoint MVP** — US1 demo được qua CLI/API fixture, còn gate và app sharing theo các story sau.

## Phase 4 — US3 Kiểm tra ứng viên trước khi áp dụng (P1)

**Mục tiêu** — Gate held-out với snapshot binding và read port evidence cho F03.

**Kiểm thử độc lập** — Dùng result fixture của US1, criteria fixture và clock cố định cho pass/fail/insufficient, expired và chỉ một config revision khác nhau.

- [X] T019 [US3] **Fixture.** Viết test gate trong `tests/test_services/test_evaluation_gate.py` theo quickstart. Cover PASS/FAIL/missing, số mẫu, thiếu safety/latency, criteria duyệt sau started_at, dataset development, snapshot/scope sai, expiry và revoke. **Trước** — T018. **Kiểm tra** — Thiếu required metric không pass, required violation làm fail và missing check vẫn được giữ.
- [X] T020 [US3] **Fixture.** Thêm GateEvidence/GateCheck trong `src/models/evaluation.py`. Giữ “regression.status là pass/fail/insufficient_data; thiếu check bắt buộc hoặc dữ liệu không so sánh được không thể pass.” và “evidence gắn đúng snapshot/scope, held_out hash, baseline, rubric và criteria; hiệu lực khi completed_at <= now < valid_until và chưa revoked.” **Trước** — T019. **Kiểm tra** — Parse evidence fixture, missing TTL có valid_until null/eligible false và mode fixture luôn bị chặn ở context production.
- [X] T021 [US3] **Fixture.** Implement gate ở `src/services/evaluation_gate.py`, thêm evidence transaction trong `src/services/evaluation_repository.py` và nối publish evidence với complete run. **Trước** — T020. **Kiểm tra** — Qua T019, publish evidence lỗi rollback cả trạng thái complete/report, benchmark không có evidence, failed run không cấp evidence, fixture pass đủ thử cơ chế nhưng eligible production false; sửa một config làm mismatch.
- [X] T022 [US3] **Fixture.** Thêm quản lý/approve rubric và criteria, trả regression/evidence summary ở `src/api/evaluations.py`, bổ sung tests `tests/test_api/test_evaluations.py`. **Trước** — T021. **Kiểm tra** — Version approved bất biến, Admin-only, live admission thiếu tiêu chí từ chối, fixture criteria chỉ đi từ fixture dependency.
- [X] T023 [US3] **Fixture.** Thêm `resolve_gate` theo contract vào `src/services/evaluation_gate.py` và consumer tests ở `tests/test_services/test_evaluation_consumers.py`. Dùng F03 double dựng expected binding từ server. **Trước** — T022. **Kiểm tra** — Test activation/rollback semantics, source fixture bị chặn production, live-source double kiểm hết hạn/mismatch/confirm; resolver không gọi thao tác đổi active.

## Phase 5 — US2 Báo cáo và nhóm cần điều chỉnh (P2)

**Mục tiêu** — Đọc report có lịch sử, filter/insight có số liệu hỗ trợ, share app và công bố quality F04.

**Kiểm thử độc lập** — Nạp completed report fixture hai app, gồm một case thiếu latency. Engineer A chỉ có grant A, Engineer B grant B. So report projection/export với case gốc.

- [X] T024 [US2] **Fixture.** Viết tests report/query/share ở `tests/test_services/test_evaluation_reports.py`. Cover task/model/outcome filters, group denominators, cursor trùng timestamp, app projection và export/lookup ngoài quyền. **Trước** — T018. **Kiểm tra** — Không có aggregate app B trong response A, case thiếu latency cho N/A/coverage, insight có case/trace ref.
- [X] T025 [US2] **Fixture.** Thêm ReportGrant và projection metadata trong `src/models/evaluation.py`. Giữ “report/app grant duy nhất còn hiệu lực; lọc quyền và application_id trước aggregate, case lookup hoặc export.” **Trước** — T024. **Kiểm tra** — Grant lặp cùng report/app idempotent, revoke ngừng đọc, report chưa completed không share được.
- [X] T026 [US2] **Fixture.** Thêm nhóm và truy vấn có scope ở `src/services/evaluation_reports.py`. Group theo task/difficulty/actual model; chi phí attempt phân đúng model, outcome và quality theo response được chấm. **Trước** — T025. **Kiểm tra** — Qua T024, insight chỉ chọn nhóm có số đo và case refs, không diễn giải missing thành chất lượng thấp bằng 0.
- [X] T027 [US2] **Fixture.** Thêm GET cases/export, POST/DELETE shares và app report GET trong `src/api/evaluations.py`, test `tests/test_api/test_evaluations.py`. **Trước** — T026. **Kiểm tra** — 401/403/404 đúng, filter/cursor/ID không mở rộng quyền, held-out content không rò qua report/share/export.
- [X] T028 [US2] **Fixture.** Thêm QualityObservation vào `src/models/evaluation.py`, test ở `tests/test_services/test_evaluation_quality.py`. Giữ “observation chỉ xuất từ development report completed đã share/publish cho đúng app; score hữu hạn [0,1] hoặc null; source là Identifier truy về provenance.” và “quality gắn model trả response được chấm; không gán điểm response cuối cho attempt timeout hoặc model khác; revoke grant ngừng projection.” **Trước** — T027. **Kiểm tra** — Sai split/app/model revision, null/NaN, thiếu source và grant bị revoke không được công bố.
- [X] T029 [US2] **Fixture.** Implement quality publication/resolver trong `src/services/evaluation_quality.py`, POST quality-publications chọn strategy ở `src/api/evaluations.py` và test consumer F04 trong `tests/test_services/test_evaluation_quality.py`. **Trước** — T028. **Kiểm tra** — Projection về bốn field QualityScore F04, đúng source/strategy/scale/revision/scope, giữ 0 và N/A, publication idempotent; baseline/router cùng model khác điểm vẫn chọn đúng strategy và không trộn rubric.
- [X] T030 [US2] **Fixture.** Soạn 2–3 preview S6/report chia sẻ tại `specs/006-f05-evaluation-optimization/ui-preview.md`, dùng shell/component F04 đã duyệt. **Trước** — T027. **Kiểm tra** — Người giao việc chọn phương án trước full UI theo `client/AGENTS.md`, gồm running/completed/failed, gate insufficient và N/A.
- [X] T031 [US2] **Fixture.** Thêm typed client `client/src/lib/evaluations.ts` cho dataset/run/report/share/export theo contract. **Trước** — T027. **Kiểm tra** — Đối chiếu 202/progress/completed/failed, null, cursor và 404 với fixture API; Idempotency-Key giữ khi retry submit.
- [X] T032 [US2] **Fixture.** Dựng S6 tại `client/src/app/evaluations/page.tsx` và components trong `client/src/app/evaluations/`. Dataset/version, baseline/candidate, run state, metric/source/coverage, group/case và export; rubric/criteria/gate hiện đúng version. **Trước** — T030, T031, T022. **Kiểm tra** — Lint/build, browser đối chiếu fixture, preview và nhận xác nhận UI trước khi chốt.
- [X] T033 [US2] **Fixture.** Dựng report app tại `client/src/app/applications/[app_id]/evaluation-reports/[report_id]/page.tsx`. **Trước** — T031, T032. **Kiểm tra** — Engineer chỉ đọc shared app projection, trạng thái 404 cùng nội dung an toàn, không có thao tác chạy; browser preview và nhận xác nhận UI.

## Phase 6 — Tích hợp, provider và nghiệm thu chung

Bắt đầu T034 và thiết kế kho lưu cho T038 ngay khi có migration nền G1. Triển khai T038 sau khi chốt D01–D07 và kiểm tra T035. Làm rõ snapshot, fingerprint và lịch sử giá với F03 cho T036, rồi nối F01 cho T037. T039 cần cả kho lưu và cổng thực thi. T040 kiểm hợp đồng evidence với F03, T041 kiểm nguồn quality với F04. Mốc local một model chỉ kiểm tra đường Gateway và trace. Nghiệm thu held-out dùng T043–T044. [Mốc tích hợp chung](../001-aip-01-gateway/feature-map.md#tích-hợp-luồng-thật)

- [ ] T034 **Quyết định.** Ghi xác nhận D01–D07 vào `specs/006-f05-evaluation-optimization/plan.md` trước live regression đủ điều kiện production. **Trước** — Thiết kế hiện tại và người giao việc review. **Kiểm tra** — Có owner/source/split, rubric/calibration, baseline/settings/budget, từng ngưỡng/sample/safety, TTL/scope và retention/artifact policy cụ thể, cùng thời điểm hiệu lực.
- [X] T035 **Nhóm khác — F02.** Nối auth/app grants vào `src/api/evaluations.py` và shell/navigation chung của F02 tại `client/src/app/(dashboard)/layout.tsx` và `client/src/components/AppShell.tsx` sau review F02; mở rộng `tests/test_api/test_evaluations.py`. **Trước** — T033 và F02 cung cấp dependency/shell. **Kiểm tra** — Bộ 401/403/404 và share revoke đạt với token/grants thử thật, UI Engineer A không lộ app B.
- [x] T036 **F03 snapshots và lịch sử giá.** Đã kiểm candidate/baseline, catalog revision, giá theo dispatch, hash và binding. Lượt v18 live dùng snapshot ghim và giữ v15 active. Test kiểm evidence sai cấu hình, classifier/prompt/safety hoặc model revision bị từ chối. [Test F03](../../tests/postgres/test_f03_catalog.py) · [Test consumer](../../tests/test_services/test_evaluation_consumers.py) · [Biên bản live](validation.md)
- [x] T037 **Cổng thực thi F01.** Fixed và Router dùng cùng executor F01, egress theo app, che PII, ghi attempt và usage đã có. V2 live có 180 lượt đo đủ phí, kể cả 60 lượt classifier. Test giả lập bao phủ đường lỗi, timeout, fallback, thiếu usage và tách metrics traffic. [Test executor](../../tests/test_services/test_evaluation_live.py) · [Biên bản live](validation.md)
- [ ] T038 **Kho PostgreSQL và artifact.** Migration 008 và repository đã kiểm vòng đời, unique, rollback publish và grants. Kho hồi quy live lưu số đo lọc, có test retention 90 ngày. Còn chờ T034 xác nhận D07, kiểm lịch purge triển khai và chính sách kho artifact/hạn mức. [Test repository](../../tests/postgres/test_evaluation_postgres.py) · [Test retention F05](../../tests/postgres/test_f03_catalog.py) · [T034](plan.md)
- [ ] T039 **Worker/job.** Đã lưu job, claim và checkpoint. Test kiểm re-delivery, chống nhân bản và xử lý dispatch chưa xác định. Live hiện dùng worker trong tiến trình API. Chưa có bằng chứng restart trên tiến trình độc lập và cơ chế outbox vận hành. [Test worker](../../tests/test_services/test_evaluation_runner.py) · [Kiến trúc](../../ARCHITECTURE.md)
- [x] T040 **Consumer gate F03.** Contract activate/rollback dùng expected binding, TTL, revoke, catalog và xác nhận Admin. Test PostgreSQL kiểm trình tự trong giao dịch và test consumer kiểm mã lỗi. Resolver đọc được evidence v18 live với fingerprint đã duyệt. Thao tác áp dụng và khôi phục thật thuộc T044. [Contract](../../docs/Contracts.md) · [Test PostgreSQL](../../tests/postgres/test_f03_catalog.py) · [Biên bản v2](validation.md)
- [X] T041 **Quyết định và nhóm khác — F04.** Chốt D08 trong `specs/006-f05-evaluation-optimization/plan.md`, nối quality resolver vào `src/api/observability.py` và `src/services/evaluation_quality.py`, mở rộng `tests/test_services/test_observability_metrics.py`. **Trước** — T029, T035, T036, T038 và F04 review publication policy. **Kiểm tra** — Đúng app/model revision/source/coverage, grant revoke/hết freshness giữ N/A, model timeout không nhận điểm fallback, UI hiện nhãn nguồn.
- [ ] T042 **Provider thật.** Thêm typed calibrated judge adapter trong `src/services/evaluation_scoring.py`, chỉnh `eval/judge.py` dùng `get_llm("judge")` với F05 rubric schema, mở rộng `tests/test_services/test_evaluation_scoring.py` và `tests/test_eval_scripts.py`. **Trước** — T034, T037, T039 và calibration dataset được duyệt. **Kiểm tra** — Mock tests không gọi mạng; live calibration ghi judge revision/score agreement theo D03, sai schema/input injection không có điểm hợp lệ, lỗi an toàn được lọc.
- [x] T043 **Chạy live cho profile PhungAPP.** Paired benchmark dev và held-out v2 hoàn tất qua F01 với rule scorer ghim. Run v2 `eval_dba77ad8a3094ea29b217f2e39e6a153` qua `src.manage_regression` đo đủ 60 cặp và đạt gate. T042 tiếp tục chỉ áp dụng cho LLM judge có calibration. [Biên bản F05](validation.md) · [Báo cáo G1](../../eval/results/report.md) · [PR #36](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/36)
- [ ] T044 **Nghiệm thu.** Chạy `quickstart.md`, toàn bộ pytest/lint/build và luồng S6 → report/gate → F03 activate/rollback, F04 quality theo hai vai trò; ghi `specs/006-f05-evaluation-optimization/validation.md`. **Trước** — T033, T035–T043. **Kiểm tra** — API tối thiểu 3 ca, mọi test đạt, có xác nhận UI, ghi dataset size/mode/provider budget, số đo và bất kỳ phần chưa xác minh.

**Trạng thái Phase 6 ngày 30/11/2026.** PR #33 nối D08 và hồi quy PhungAPP, #34 đưa Pareto vào Evaluation, còn #35 thống nhất nguồn usage classifier với Gateway. [Biên bản F05](validation.md)

| Task | Đã có trong code hoặc đã kiểm chứng | Còn thiếu để nghiệm thu |
| --- | --- | --- |
| T034 | Bảng D01–D07 tổng hợp thông số đã áp dụng cho PhungAPP. [Plan](plan.md) | Chờ người giao việc xác nhận và chốt phần áp dụng ngoài PhungAPP |
| T036–T037 | Snapshot/giá ghim và executor F01 qua kiểm thử. Lượt v2 live đủ 120 kết quả và 180 lượt có phí. [Validation](validation.md) | Đo lợi ích định tuyến sau khi chốt hiệu chuẩn classifier trên dev |
| T038 | PostgreSQL, kiểm soát grant và retention 90 ngày đã kiểm thử | Xác nhận D07, vận hành purge và kho artifact |
| T039 | Có claim/checkpoint và test xử lý giao lại job. Worker chạy trong tiến trình API | Outbox và kiểm chứng restart tiến trình độc lập |
| T040 | F03 đọc evidence đúng binding, đã kiểm luồng consumer trên test PostgreSQL và resolver với v2 live | Kích hoạt và khôi phục vận hành thuộc T044 |
| T041 | D08 đã duyệt. Quality từ benchmark dev live có rubric ghim, grant theo app, đủ độ phủ và TTL 7 ngày. Overview hiện nhãn nguồn hoặc N/A | Nghiệm thu dashboard trên môi trường production |
| T042 | Rule scorer đã dùng trên PhungAPP | Judge có calibration độc lập |
| T043 | V1 đã đóng. Held-out v2 hoàn tất 60 cặp, gate PASS và đủ coverage theo profile PhungAPP | Đo bộ xác nhận mới chỉ khi team duyệt phương án đã hiệu chuẩn |
| T044 | Pareto đã duyệt UI desktop và mobile. Dashboard fixture đạt A → B → A, bốn ca chặn và kiểm quyền hai vai trò. Preflight dev xác nhận v15 sai fingerprint. [Biên bản](validation.md#t044--cổng-f03-và-hai-vai-trò-dashboard-ngày-30112026) | Chờ Admin áp dụng v18 trên dev, đối chiếu audit/trace và kiểm F04 Quality theo hai vai trò live. |

## Dependencies & Execution Order

- Setup T001/T002 → nền T003–T008 → US1 T009–T018.
- US3 P1 T019–T023 dùng report US1, không cần UI US2.
- US2 P2 T024–T033 dùng report US1. T032 dùng gate response T022. Các service tests US2 nạp report fixture nên độc lập provider và F03 consumer.
- T034 có thể review ngay sau thiết kế, chặn live/production và persistence policy. T035/T036 là hai đường F02 và F03; T037 nối F01, T038 lưu bền vững, T039 worker. T040/T041 nối consumer, T042 calibration, T043 live và T044 nghiệm thu chung.

```mermaid
flowchart TD
  Setup[T001–T008 nền fixture] --> US1[T009–T018 US1 benchmark]
  US1 --> US3[T019–T023 US3 gate]
  US1 --> US2[T024–T033 US2 report và UI]
  Review[T034 D01–D07] --> Persist[T038 persistence]
  US2 --> Auth[T035 F02]
  Auth --> Persist
  US3 --> Config[T036 F03 snapshots và giá]
  Config --> Routing[T037 F01]
  Routing --> Worker[T039 job]
  Persist --> Worker
  Worker --> Consumers[T040 F03 và T041 F04]
  Worker --> Judge[T042 calibration]
  Consumers --> Live[T043 provider]
  Judge --> Live
  Live --> Accept[T044 nghiệm thu]
```

## Parallel Opportunities

| Story | Có thể làm đồng thời khi đủ phụ thuộc | Lý do |
| --- | --- | --- |
| Setup | T001 và T002 | Fixture corpus và tài liệu/CLI regression ở tệp khác nhau. |
| US1 | T009, T010, T011 sau T008 | Ba nhóm test runner/scoring/metrics độc lập. Các task cùng models/API chạy tuần tự. |
| US3 và US2 | T019 gate tests và T024 report tests sau T018 | Tệp test khác nhau, cùng dùng report mẫu. Implementation chung models/API phải tuần tự. |
| US2 | T030 preview và T031 client sau T027 | File thiết kế UI và typed client độc lập, full UI T032 chờ chọn phương án. |
| Tích hợp | T035 F02 và T036 F03 khi nhóm cung cấp | Điểm nối khác nhau nhưng phối hợp trước khi sửa chung API/layout. |

Marker [P] chỉ đặt cho task có thể cùng chạy ở phase của nó sau các phụ thuộc ghi rõ. Các ví dụ ở bảng cho biết thêm lịch chia người, không cho phép bỏ phụ thuộc hoặc sửa cùng tệp đồng thời.

## Implementation Strategy

MVP là T001–T018, tập trung US1 bằng fixture. Tiếp theo US3 để kiểm hợp đồng gate trước UI. US2 bổ sung báo cáo có quyền và quality projection. Mỗi task chạy ca kiểm tra của nó rồi mới đánh dấu. T001–T033 đã hoàn thành, bao gồm duyệt UI Admin và Engineer. Xem [validation](validation.md). T035 đã hoàn thành trên nhánh tích hợp F02. Lượt live PhungAPP đã có số đo v2 cho T043 và resolver F03. Các mục chưa đóng xem bảng Phase 6.

### Trạng thái trên nhánh tích hợp G1

- **T035** — Đã tái sử dụng phần F02 từ `8b4ac6c` và kiểm thử trên nền `develop` bằng token login, hai Engineer và Admin.
- **T036/T040** — Có fixture, test PostgreSQL và evidence live v18 đọc được bằng đúng runtime hash. Thao tác thực tế trên Policies theo T044. [Kết quả tích hợp G1](validation.md#nghiệm-thu-tích-hợp-g1-trên-develop)
