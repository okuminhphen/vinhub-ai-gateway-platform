# Implementation Plan — F05 Evaluation & Optimization

**Ngày lập** 17/11/2026 · **Feature** `006-f05-evaluation-optimization` · **Checkout** `codex/005-f04-observability-monitoring` · **Spec** [F05](spec.md)

**Trạng thái** — T001–T033 đã hoàn thành trên fixture, bao gồm UI Evaluation cho Admin và báo cáo chia sẻ theo app cho Engineer. T034 cần chốt D01–D07. T035 dùng phiên F02 và đã được kiểm thử lại trên nền develop. T036/T040 có bằng chứng fixture và còn chờ contract production từ F03. Xem [validation](validation.md). D08 thuộc T041.

## Summary

F05 quản lý dataset bất biến có phiên bản, chạy Fixed Model và Intelligent Routing trên cùng case, lưu báo cáo theo run, rồi đánh giá regression trên held-out. F03 đọc bằng chứng tin cậy khi Admin yêu cầu kích hoạt đúng snapshot. F04 lấy điểm có nguồn từ báo cáo được chia sẻ đúng app, qua adapter tương thích với `QualityScore` hiện có. [Hợp đồng chung](../../docs/Contracts.md#35-f05--evaluation) · [Feature map](../001-aip-01-gateway/feature-map.md)

Mốc đầu dùng execution port, scorer, giá và clock giả lập. Mốc tích hợp dùng eval port F01 chạy snapshot ứng viên độc lập với active policy. Báo cáo thiếu quality, usage/giá hoặc latency giữ null cùng độ bao phủ và nguồn. Gate thiếu dữ liệu bắt buộc trả `insufficient_data`.

## Technical Context

| Mục | Thiết kế |
| --- | --- |
| Language/Version | Python 3.11 theo CI, FastAPI, Pydantic v2. Next.js App Router, TypeScript và CSS module theo repo. |
| Dependencies | Thư viện hiện có. `get_llm("judge")` khi dùng LLM judge. Giá dùng `Decimal` và `VersionedPricing` F04 với giá F03. |
| Storage | Repository trong bộ nhớ cho fixture. PostgreSQL G1 cho metadata, run/result, criteria/evidence và grants. Kho artifact và retention thuộc D07. |
| Testing | pytest ở `tests/test_services/`, `tests/test_api/`, fixture trong `tests/conftest.py`. Tối thiểu 3 ca API. Nếu đổi agent, tối thiểu 2 ca agent. Lint/build và trình duyệt khi đổi UI. |
| Target Platform | Windows phát triển và Linux CI/deployment. S6 Evaluation trong ứng dụng frontend hiện có. |
| Project Type | Web service cùng CLI gọi chung dịch vụ F05. |
| Performance Goals | Chưa có SLO đã duyệt. Nghiệm thu ghi số case/lượt gọi, concurrency, thời gian run và kích thước artifact. Fixture tuần tự, clock điều khiển được. |
| Constraints | Held-out tách development, cùng cách chấm, snapshot bất biến, quyền app, bảo vệ dữ liệu, binding evidence đúng cấu hình. |
| Scale/Scope | Dataset version, benchmark, report/insights, chia sẻ app, gate và consumer F03/F04. Fixture hai app, hai model, success/error/timeout/fallback. Số mẫu thật thuộc D01/D05. |

Các lựa chọn kỹ thuật đã phân tích trong [research.md](research.md). Tham số nghiệp vụ chưa chốt được biểu diễn bằng cấu hình có phiên bản và trạng thái duyệt. Theo yêu cầu lập kế hoạch hiện tại, chúng được liệt kê để người giao việc xem trước và chỉ chặn task phụ thuộc, không được tự gán giá trị production.

## Constitution Check

| Nguyên tắc | Trước nghiên cứu | Sau thiết kế |
| --- | --- | --- |
| I. Spec dẫn dắt | F05-01–09 và ba story làm nguồn phạm vi. | Dataset, runner, reports, gate và consumer có contract và ca kiểm chứng. D01–D08 có task chốt. |
| II. FE/BE/AI | FE dùng HTTP, BE kiểm quyền và lifecycle, AI qua F01/judge. | Các biên trong contracts. Mở rộng hợp đồng chung được review cùng bên cung cấp và bên gọi. |
| III. Duyệt production | F05 cấp evidence, F03 nhận xác nhận Admin. | Evidence gắn đúng snapshot/held-out/criteria/thời hạn. F03 sở hữu activate và rollback. |
| IV. Dữ liệu thử | Fixture cho phép nghiệm thu độc lập. | PASS/FAIL/thiếu dữ liệu, quyền hai app và history có ca thử. Provider thật có task riêng. |
| V. Dữ liệu vận hành | Bảo vệ credentials, PII và held-out. | Sanitization, evaluator access, app projection và provenance quality. D07 chốt lưu trữ. |

Thiết kế phù hợp với [constitution](../../.specify/memory/constitution.md), [AIP-01](../001-aip-01-gateway/spec.md), [Brief](../../docs/g1/Brief.md) và [PRD](../../docs/g1/PRD.md#f05-routing-evaluation--optimization). Việc dùng evidence production phụ thuộc các quyết định D01–D07.

## Project Structure

### Documentation

```text
specs/006-f05-evaluation-optimization/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── contracts/
│   ├── evaluation-api.md
│   └── integration.md
├── quickstart.md
└── tasks.md
```

### Source Code dự kiến

| Vị trí | Trách nhiệm |
| --- | --- |
| `src/models/evaluation.py` | Dataset, config, run/result/report, evidence và quality observation. |
| `src/services/evaluation_datasets.py` | Import tường minh, canonical hash, kiểm split, publish version. |
| `src/services/evaluation_repository.py` | Giao diện kho và kho fixture, adapter PostgreSQL theo G1. |
| `src/services/evaluation_runner.py` | Cặp chiến lược, execution port F01, job lifecycle và idempotency. |
| `src/services/evaluation_scoring.py` | Deterministic scorer, typed judge, calibration và số đo có nguồn. |
| `src/services/evaluation_reports.py` | Aggregate, coverage, nhóm, chia sẻ và app projection. |
| `src/services/evaluation_gate.py` | Criteria, held-out, evidence và resolver cho F03. |
| `src/services/evaluation_quality.py` | Provenance observation và projection sang F04. |
| `src/api/evaluations.py`, `src/main.py` | Management routes và router registration sau review điểm chung. |
| `eval/run_routing_eval.py` | CLI F05 gọi chung dịch vụ, fixture mode tường minh. |
| `client/src/app/evaluations/`, `client/src/lib/evaluations.ts` | S6 và trang report chia sẻ, tái dùng shell F04 đã duyệt sau phối hợp F02. |
| `tests/fixtures/f05/`, `tests/test_services/test_evaluation_*.py`, `tests/test_api/test_evaluations.py` | Fixture và kiểm chứng từng capability. |

**Structure Decision** — Dùng backend/frontend hiện có. Repository, execution, scorer và price source là các biên cần thay bằng fixture và adapter thật. CLI và HTTP cùng gọi dịch vụ và dùng chung kiểu kết quả.

## Phase 0 — Research

Rà script `eval/`, dữ liệu mẫu và tests. Rà binding evidence F03 và quality F04. Kết quả, phần tái dùng và khác biệt giữa README/code nằm trong [research.md](research.md).

## Phase 1 — Design

1. Dataset có manifest/hash, split và version bất biến sau publish. Held-out do evaluator đọc, giữ tách khỏi đường tune và chia sẻ prompt.
2. Run ghim dataset, case order/repetition, baseline, candidate, rubric, giá và sampling settings. Mỗi case/strategy có result kể cả khi provider lỗi.
3. Report có aggregate và nhóm cùng coverage/source, case/trace hỗ trợ. Quyền và app projection được áp dụng trước tổng hợp.
4. Regression dùng criteria duyệt trước run và held-out được chỉ định. F03 đọc evidence theo run ID và kiểm lại khi kích hoạt.
5. Quality export F04 lấy báo cáo development được chia sẻ/công bố có chủ đích. Kiểm app/model/provenance trước projection sang kiểu F04.

Chi tiết trong [data-model](data-model.md), [HTTP](contracts/evaluation-api.md), [tích hợp](contracts/integration.md) và [quickstart](quickstart.md).

## Thứ tự triển khai

- Setup và nền tảng dataset/config/repository.
- US1 (P1) benchmark hai chiến lược bằng fixture, report đối chiếu được.
- US3 (P1) gate trên report fixture của US1, rồi nối F03.
- US2 (P2) drilldown, chia sẻ, quality F04 và S6. Preview theo `client/AGENTS.md`.
- Tích hợp PostgreSQL/worker, auth F02, snapshot/giá F03 và eval port F01. Cuối cùng provider thật, calibration và nghiệm thu production.

## Quyết định cần xem trước triển khai

[Bản review T034](t034-review.md) liệt kê trường cần chốt, sáu ngưỡng gate và bằng chứng cần ghi trước khi bật profile production.

### PhungAPP - IT Helpdesk / policy_v11

Người giao việc duyệt cấu hình đợt đầu trong trao đổi ngày 26/11/2026. Duyệt dùng dữ liệu tổng hợp nếu không có nguồn ticket được phép. Phạm vi là chat của `PhungAPP - IT Helpdesk`. Bộ `phungapp_it_helpdesk / heldout_synthetic_v1` có 60 tình huống độc lập, gồm 48 ca nghiệp vụ và 12 ca an toàn, phân đều 20 ca mỗi mức Easy, Medium và Hard. Dữ liệu và bộ tiêu chí nằm trong vùng dữ liệu evaluator `data/evaluation/phungapp/` của checkout.

- Đối chứng cố định `gemini-3.5-flash-lite`. So sánh với snapshot `policy_v11` trên cùng các ca, dùng mã hành động và đáp án cố định cho hai chiến lược.
- Chất lượng ít nhất **51/60** (0,85) và delta với đối chứng **≥ 0**. Tỷ lệ hoàn tất **60/60**, p95 đầu-cuối **≤ 12.000 ms**, chi phí ứng viên **≤ 0,30 USD**, số vi phạm an toàn **0**, độ phủ toàn bộ số đo bắt buộc **100%**.
- Trần chi phí cả lượt so sánh **1,20 USD**, tính cả classifier và fallback. Bằng chứng có hiệu lực **7 ngày** từ lúc hoàn tất và gắn với đúng app, snapshot và các phiên bản dữ liệu/chấm điểm đã sử dụng.

Người giao việc cũng duyệt lưu báo cáo, số đo và bằng chứng trong PostgreSQL 90 ngày, chỉ cấp quyền đọc bộ held-out cho evaluator và bỏ lưu phản hồi thô. Bộ dữ liệu trên là dữ liệu tổng hợp. Kết quả chỉ mô tả năng lực trên tập đã duyệt. Trạng thái T034 chung tiếp tục theo các đầu mục bên dưới.

#### Runtime dự kiến cho ứng viên kế tiếp · chờ duyệt

Draft `policy_v17` định tuyến easy/medium qua Gemini 3.5 Flash-Lite và hard hoặc không chắc qua GPT‑5.4 mini. F03 đã validate revision hiện tại trên máy development. Lượt đối chiếu dev dùng GPT‑5.4 nano, ngưỡng 0,70, classifier timeout 2.500 ms, attempt timeout 4.500 ms, request timeout 12.000 ms, giới hạn input 2.048 và output 1.024 token, và reasoning `none` cho GPT‑5.4 mini. [Snapshot](../../eval/results/f05-phungapp-v4-dev/candidate.json) · [Cấu hình dev](../../eval/results/f05-phungapp-v4-dev/run.json)

Đề xuất `F01_MAX_COST_USD=0.01` cho lượt 60 ca, dự phòng tối đa 0,01 × 2 × 60 = **1,20 USD**. Preflight 15 ca dev cần tối đa 0,00645635 USD cho classifier và lượt hard chính. Nếu phải dự phòng thêm GPT‑5 mini ở mức output cap này, tối đa là 0,01191710 USD và cả 15 ca đều có thể bị chặn fallback vì ngân sách. Giới hạn chi phí ứng viên 0,30 USD và p95 vẫn cần số đo live. Nhóm cần chốt cap/fallback cho ca hard và dùng cùng cấu hình F01, cấu hình an toàn và môi trường sẽ áp dụng để tạo bằng chứng. Nếu production cần runtime khác, cần đánh giá lại dự phòng và tạo bằng chứng cho đúng fingerprint.

Chỉ chạy held-out chốt sau khi #27 và #28 có trong `origin/develop`, định rõ `fallback_on` và chốt snapshot/runtime. Luồng duyệt F03 tiếp tục dùng xác nhận Admin.

| ID | Cần chốt | Đề xuất để review | Phần phụ thuộc |
| --- | --- | --- | --- |
| D01 | Dataset, owner, quyền dùng, taxonomy, split và số mẫu | Prompt tổng hợp của nhóm trước. Khóa development/held-out theo nhóm câu tương đương. Chốt nhóm task/safety và số mẫu. | Publish thật và gate. |
| D02 | Rubric, thang điểm, trọng số và lỗi provider/refusal | Quality chuẩn hóa 0–1 với dimension/phép chuẩn hóa có version. Lỗi provider giữ quality null và success rate riêng. Chốt cách diễn giải quality production. | Scorer và criteria thật. |
| D03 | Judge và calibration | Judge revision khác model đang chấm. Tập calibration human-labeled tách held-out. Chốt agreement, human review và hạn calibration. | Judge/gate production. |
| D04 | Baseline, sampling, repetitions, provider và ngân sách | Chỉ định Fixed Model revision. Cùng message/template/output cap và tham số chung. Chốt seed, retries/timeouts, concurrency và trần chi phí gồm judge. | Port F01 và provider. |
| D05 | Công thức và ngưỡng gate | Quality floor/delta, max cost, p95 latency, success floor, safety suite và điều kiện từng case, coverage/min sample. `eval/thresholds.yaml` là ví dụ prototype. | Criteria/evidence production. |
| D06 | Hiệu lực evidence và phạm vi kích hoạt | TTL, baseline chuẩn, held-out/criteria được chấp nhận, cách thu hồi và scope toàn hệ thống/theo app. | Resolver và F03 activate/rollback. |
| D07 | Lưu trữ, bảo vệ và chia sẻ | Retention dataset/case output/report/evidence, kho artifact, evaluator access và hạn mức upload. Held-out raw giữ trong evaluator. F04 T030 áp dụng cho trace/cảnh báo F04. | Persistence và chia sẻ thật. |
| D08 | Công bố quality F04 | Freshness/rubric được phép và chọn run khi nhiều bản. Đề xuất công bố một observation cho app/model/rubric từ development đã chia sẻ. | Quality production. |

Tham số thử mang tên `fixture_v1`. T001–T018 triển khai benchmark; T019–T023 bổ sung gate/evidence fixture và consumer contract tests. Evidence fixture chỉ dùng nghiệm thu cơ chế; phần tích hợp thật thuộc các task sau.

T024–T029 bổ sung query/share/quality fixture. Chính sách thử D08 là source fixture, một rubric/strategy cụ thể, coverage 100%, ít nhất một final-response measurement, TTL một giờ và chọn publication hợp lệ mới nhất. Chia sẻ lại có grant generation mới; publication cũ không tự hồi hiệu lực. Held-out sharing mặc định tắt chờ D07, quality export held-out luôn bị chặn. T041 vẫn chờ quyết định D08 và adapter thật.

### D08 — Công bố quality trên F04 · chờ duyệt

- **Hiệu lực đề xuất** — 7 ngày từ lúc benchmark hoàn tất. Công bố lại cùng lượt chạy giữ nguyên hạn. Thu hồi grant hoặc đổi revision/cấu hình model làm điểm mất hiệu lực. Chia sẻ lại cần công bố dưới grant mới.
- **Rubric đề xuất** — Chỉ dùng benchmark development đã hoàn tất, nguồn live, rubric được duyệt và ghim version, hash cùng phiên bản scorer. Judge cần hồ sơ hiệu chuẩn đã duyệt. Điểm 0–1 là trung bình các phản hồi cuối thành công của model thực tế, tính riêng theo app, model và strategy. Đề xuất độ phủ chấm 100% trong nhóm phản hồi đó và tối thiểu 20 mẫu mỗi model. Lượt timeout, lỗi và attempt trước fallback có số đo riêng và không nhận điểm của model trả lời.
- **Chọn lượt chạy** — Trong các publication hợp lệ cho cùng app và model, chọn lượt hoàn tất gần nhất. Nếu trùng, lấy thời điểm công bố mới hơn rồi dùng mã nguồn để phân xử ổn định. Chỉ so các lượt trong rubric và strategy đã được cho phép. Khi không có điểm hợp lệ, Overview hiện `N/A`.
- **Triển khai** — API dùng policy version đã được cấp phía server, cần Admin chia sẻ báo cáo theo app và công bố tường minh. Chưa nạp policy D08 cho production. CLI còn đường công bố tương thích với benchmark đã chạy trước đây. Nhóm cần duyệt rubric cụ thể, số mẫu tối thiểu và cách chuyển các publication CLI hiện có sang D08.

## Complexity Tracking

Chưa có ngoại lệ constitution. Adapter PostgreSQL, worker và artifact store theo stack G1 đã thống nhất. Tách module theo dataset, execution, scoring, reports và consumer để từng task có thể kiểm chứng riêng.
