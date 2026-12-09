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

#### Runtime F01 cho PhungAPP · đã duyệt ngày 29/11/2026

PhungAPP dùng GPT‑5.4 nano `gpt-5.4-nano-2026-03-17` (0,20/1,25 USD mỗi triệu token input/output), prompt v4, confidence 0,70. Timeout classifier/attempt/request lần lượt 2.500/4.500/12.000 ms. Giới hạn input/output 2.048/1.024 token, reasoning `none` cho GPT‑5.4 mini. Cap `F01_MAX_COST_USD=0.01` dự phòng tối đa **1,20 USD** cho 60 ca chạy theo cặp.

Ứng viên tạo từ v17 giữ easy/medium trên Gemini 3.5 Flash-Lite, hard và không chắc trên GPT‑5.4 mini. Dự phòng cho hard là Gemini 3.5 Flash-Lite. Giữ cả bốn lỗi mặc định trong `fallback_on` (timeout, rate limit, server error, connection). Dùng đúng fingerprint runtime, catalog, egress và quy tắc an toàn khi tạo bằng chứng. F03 vẫn yêu cầu Admin xác nhận trên Policies trước khi áp dụng. [Kết quả kiểm chứng](validation.md)

| ID | Cần chốt | Đề xuất để review | Phần phụ thuộc |
| --- | --- | --- | --- |
| D01 | Dataset, owner, quyền dùng, taxonomy, split và số mẫu | Prompt tổng hợp của nhóm trước. Khóa development/held-out theo nhóm câu tương đương. Chốt nhóm task/safety và số mẫu. | Publish thật và gate. |
| D02 | Rubric, thang điểm, trọng số và lỗi provider/refusal | Quality chuẩn hóa 0–1 với dimension/phép chuẩn hóa có version. Lỗi provider giữ quality null và success rate riêng. Chốt cách diễn giải quality production. | Scorer và criteria thật. |
| D03 | Judge và calibration | Judge revision khác model đang chấm. Tập calibration human-labeled tách held-out. Chốt agreement, human review và hạn calibration. | Judge/gate production. |
| D04 | Baseline, sampling, repetitions, provider và ngân sách | Chỉ định Fixed Model revision. Cùng message/template/output cap và tham số chung. Chốt seed, retries/timeouts, concurrency và trần chi phí gồm judge. | Port F01 và provider. |
| D05 | Công thức và ngưỡng gate | Quality floor/delta, max cost, p95 latency, success floor, safety suite và điều kiện từng case, coverage/min sample. `eval/thresholds.yaml` là ví dụ prototype. | Criteria/evidence production. |
| D06 | Hiệu lực evidence và phạm vi kích hoạt | TTL, baseline chuẩn, held-out/criteria được chấp nhận, cách thu hồi và scope toàn hệ thống/theo app. | Resolver và F03 activate/rollback. |
| D07 | Lưu trữ, bảo vệ và chia sẻ | Retention dataset/case output/report/evidence, kho artifact, evaluator access và hạn mức upload. Held-out raw giữ trong evaluator. F04 T030 áp dụng cho trace/cảnh báo F04. | Persistence và chia sẻ thật. |
| D08 | Công bố quality F04 | Đã duyệt ngày 29/11/2026. Dùng benchmark dev live đã hoàn tất, rubric/scorer ghim, độ phủ 100% và hiệu lực 7 ngày. | Quality production. |

Tham số thử mang tên `fixture_v1`. T001–T018 triển khai benchmark; T019–T023 bổ sung gate/evidence fixture và consumer contract tests. Evidence fixture chỉ dùng nghiệm thu cơ chế; phần tích hợp thật thuộc các task sau.

T024–T029 bổ sung query/share/quality fixture. Chính sách thử D08 là source fixture, một rubric/strategy cụ thể, coverage 100%, ít nhất một final-response measurement, TTL một giờ và chọn publication hợp lệ mới nhất. Chia sẻ lại có grant generation mới; publication cũ không tự hồi hiệu lực. Held-out sharing mặc định tắt chờ D07, quality export held-out luôn bị chặn. T041 áp dụng quyết định D08 cho dữ liệu live.

### D08 — Công bố quality trên F04 · đã duyệt ngày 29/11/2026

- **Nguồn** — Benchmark development live đã hoàn tất, có rubric đã duyệt với version, hash, phiên bản scorer ghim. Judge dùng hiệu chuẩn đã duyệt khi áp dụng. Admin chia sẻ đúng app và công bố qua policy phía server.
- **Cách tính** — Trung bình điểm 0–1 của các phản hồi cuối thành công của model thực tế, theo app, model và strategy. Cần đủ điểm 100% trong nhóm, tối thiểu một phản hồi có điểm. Timeout, lỗi và attempt trước fallback giữ số đo riêng.
- **Hiệu lực** — 7 ngày từ lúc benchmark hoàn tất. Công bố lại giữ nguyên hạn. Đổi revision/cấu hình model hoặc thu hồi chia sẻ làm điểm mất hiệu lực. Chia sẻ lại cần công bố theo grant mới.
- **Chọn lượt** — Trong tập publication hợp lệ cho app/model, dùng benchmark hoàn tất gần nhất, sau đó ngày công bố và mã nguồn để phân xử đồng hạng. Khi thiếu điểm hợp lệ, Overview hiện `N/A`.
- **Vận hành** — Nạp `QualityPublicationPolicy` đã duyệt vào registry phía server theo rubric/hash và strategy áp dụng, đặt `allowed_execution_modes=["live"]`, `minimum_coverage=1` và `ttl_seconds=604800`. Publication từ CLI cũ không có đủ nguồn gốc D08 nên không được đưa lên Overview. Dùng benchmark lưu từ Evaluation API để công bố.

### Đọc báo cáo Pareto · đã duyệt ngày 29/11/2026

G1 cho phép xem biên chi phí × P95 × quality trên báo cáo benchmark lưu tại Evaluation, theo quyền hiện tại của báo cáo. Tối ưu tự động, thay đổi định tuyến và phát lại trace thật vẫn ngoài phạm vi. [Đặc tả 008](../008-routing-pareto/spec.md)

## Complexity Tracking

Chưa có ngoại lệ constitution. Adapter PostgreSQL, worker và artifact store theo stack G1 đã thống nhất. Tách module theo dataset, execution, scoring, reports và consumer để từng task có thể kiểm chứng riêng.

## Pilot benchmark công khai với ngân sách giới hạn

**Mục tiêu F05-02 đến F05-07.** Đo mức chênh chất lượng, chi phí và độ trễ khi thay một model cố định bằng policy Router trên ba loại tác vụ. Dùng bản ghi F05 development để sàng lọc ứng viên. Gate production tiếp tục theo F05-09 và bộ held-out theo ứng dụng.

| Bộ đề | Ca pilot | Cách lấy mẫu | Cách chấm |
| --- | ---: | --- | --- |
| MMLU-Pro | 60 | Dùng tập 420 câu nếu có danh sách ID và nguồn kiểm tra được. Lấy 4 câu mỗi lĩnh vực khi có đủ 14 lĩnh vực, rồi lấy thêm 4 câu ở nhóm sát ứng dụng đã chọn. Nếu dùng split test gốc, ghi rõ nguồn thay cho tập 420. | Trích phương án cuối và đối chiếu nhãn đúng. |
| HumanEval+ | 30/164 | Lấy 30 ID với seed cố định. Giữ nguyên mô tả hàm và bộ test mở rộng theo revision EvalPlus đã ghim. | Một lời giải mỗi câu. Tính pass@1 bằng test EvalPlus trong môi trường cô lập, không mạng, không credential, có giới hạn thời gian và tài nguyên. |
| MATH-500 | 30/500 | Lấy mẫu phân tầng theo chủ đề và giữ độ phủ nhiều mức khó. Chốt seed và ID trước khi chạy. | Trích đáp án cuối, chuẩn hóa và kiểm tra tương đương toán học. |

Nguồn dữ liệu và cách chấm tham chiếu. [MMLU-Pro](https://github.com/TIGER-AI-Lab/MMLU-Pro) · [EvalPlus](https://github.com/evalplus/evalplus) · [MATH-500](https://github.com/openai/prm800k#math-splits)

### Thứ tự thực thi

1. **Khóa cấu hình và tập mẫu.** Lưu manifest gồm dataset revision, split, seed, case ID, nhóm, hash dữ liệu và phiên bản cách chấm. Chỉ định app thử, policy ID/version, hai model ID/revision cho Always Cheap và Always Strong, tham số sinh theo từng bộ và trần USD cộng dồn. Ghim các thiết lập dùng chung để ba chiến lược nhận cùng câu và cấu hình tương đương. Dùng F01 egress theo quyền app và vô hiệu hóa cache phản hồi cho lượt đo.
2. **Kiểm tra scorer offline.** Dùng đáp án mẫu đúng, sai và thiếu kết quả. MMLU-Pro cần xử lý đáp án mơ hồ. HumanEval+ cần kiểm tra bài pass, fail và timeout trong môi trường cô lập. MATH-500 cần đối chiếu cặp biểu thức tương đương và cặp sai. `RuleScorer` hiện so khớp text hoặc predicate. Tái sử dụng luồng đo F05 và bổ sung bộ chấm chuyên biệt ở lớp benchmark development để chạy HumanEval+ và MATH-500.
3. **Chạy smoke live trên 5 ca mỗi bộ.** Chạy cả Always Cheap, Always Strong và Router, tối đa **45 request benchmark**. Dùng sổ ngân sách theo mẫu `eval/run_clean_benchmark.py` để tính classifier, lượt sinh và fallback, đồng thời chặn dispatch nếu chi phí dự trù vượt trần. Kiểm tra đầu ra chấm được, dấu vết model đã gọi và chi phí thực tế trước khi tiếp tục.
4. **Chạy các ca còn lại.** Tổng tối đa **360 request benchmark**, đã tính 45 request smoke. Tiếp tục từ kết quả hợp lệ đã ghi theo cặp case và chiến lược. Ghi riêng câu trả lời sai, lỗi provider và lượt thiếu dữ liệu. Router chạy end-to-end với đúng policy ứng viên; báo cáo ghi model được chọn và model trả lời cuối.
5. **Xuất kết quả theo từng bộ.** Báo số đúng trên số ca dự kiến, độ phủ chấm, tỷ lệ lỗi, tổng phí USD và độ trễ p95 theo chiến lược. Tách phí classifier và generator khi có số đo. So từng cặp kết quả trên cùng ID để thấy Router được hay mất những câu nào so với Strong. Nếu cần Random hoặc Oracle trong pilot, tính offline từ kết quả Fixed đã thu và ghi rõ phạm vi hai model. Oracle dùng model rẻ nhất trong số model trả lời đúng ở mỗi câu. Chỉ mở rộng số mẫu ở bộ còn khó kết luận.

**Điểm bắt đầu.** Chuẩn bị manifest và scorer offline trước. Lượt live cần app thử, policy/version, cặp model đối chứng và trần USD cụ thể.

### Mở rộng benchmark công khai cho P-135

Team chọn đánh giá cả **MMLU-Pro, HumanEval+ và MATH-500**. Dùng cùng danh sách câu cho Fixed-cheap, Fixed-strong và Router. Giữ Rules-only làm đối chứng định tuyến không dùng classifier AI. Khi luật chỉ chọn giữa hai model cố định, có thể replay từ hai bảng câu trả lời đã chấm. Ghi riêng kết quả replay và số đo live.

| Bộ đề | Tập mở rộng dự kiến | Request cho ba chiến lược live |
| --- | ---: | ---: |
| MMLU-Pro | 420 câu | 1.260 |
| HumanEval+ | Đủ 164 bài | 492 |
| MATH-500 | Đủ 500 bài | 1.500 |
| Tổng | 1.084 | 3.252 |

420 câu là một tập con MMLU-Pro. Dùng tập của cohort3 khi có danh sách ID đã ghim. Nếu dùng 420 câu do P-135 lấy mẫu từ split test chính thức, khóa ID, seed và revision trước khi chạy, rồi ghi rõ nguồn của tập đó. Kết quả từng bộ có mẫu số và thước đo riêng. Báo tỷ lệ giữ điểm, tiết kiệm so với Fixed-strong, tỷ lệ gọi model mạnh và fallback. Có thể đối chiếu với ngưỡng G3 đã ghi trước lượt đo. Báo riêng mỗi bộ, kể cả khi Router trượt ngưỡng.

Chạy smoke live trước để đo token, độ phủ chấm và chi phí theo bộ. Dùng số đo này để quyết định quy mô lượt mở rộng và ngân sách riêng. 3.252 là số request benchmark nếu chạy đủ ba chiến lược trên cả ba tập mở rộng. Classifier và fallback có thể phát sinh thêm lượt gọi provider.

### Cấu hình đã chốt cho benchmark công khai

- **Always Cheap** dùng `gemini-3.5-flash-lite` cho mọi câu. **Always Strong** dùng `gpt-5.4-mini-2026-03-17` cho mọi câu.
- **Router** dùng `gpt-6-luna` để phân loại, rồi dùng policy benchmark hai tuyến để chọn giữa hai model trả lời trên. Ghim model ID, prompt classifier, ngưỡng confidence, snapshot policy và fallback trước khi chạy. Kiểm tra JSON phân loại, usage và tham số `reasoning_effort=none` ở smoke. Dùng cấu hình thử cô lập ở dev.
- Trần đã chốt cho smoke là **0,50 USD** cho tối đa **45 request benchmark**, gồm classifier, generator và fallback. Chạy 1 ca mỗi bộ qua ba chiến lược trước (9 request), kiểm tra số đo rồi chạy 36 request còn lại. Dừng trước lượt dispatch có chi phí dự trù vượt ngân sách còn lại.
- Đơn giá Standard tham chiếu theo USD trên một triệu token input/output gồm Gemini 3.5 Flash-Lite ở 0,30/2,50, GPT-5.4 mini ở 0,75/4,50 và GPT-6 Luna ở 0,10/0,50. Ghim lại giá khi chạy. Nếu số token và tỷ lệ chọn model giữ như dự toán trước, tổng tham chiếu cho lượt chạy đủ ba chiến lược khoảng **9,90 USD** trước retry và fallback. Dự toán lượt full tiếp tục dựa trên số đo smoke. [Giá Gemini](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite) · [Giá GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [Giá GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna)
- Smoke offline đã khóa **120 ID** và kiểm tra 5 ca mỗi bộ. [Kết quả và manifest](../../eval/results/f05-public-benchmark-smoke/REPORT.md)

## Benchmark G3 theo phản hồi mentor

Thứ tự ưu tiên trước Demo Day là replay đường chi phí–chất lượng, mở rộng RouterBench và kiểm tra Router v2 trên held-out mới. Ngưỡng giữ chất lượng và tiết kiệm được ghi trước lượt đo. P-135 mở rộng B4 thành benchmark bổ sung trên cả ba bộ công khai. [Kế hoạch G3](benchmark-g3-plan.md) · [Báo cáo G3](../../eval/results/f05-g3-benchmark/REPORT.md)
