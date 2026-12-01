# Evaluation scripts

[Bàn giao eval classifier và định tuyến AIP-01](handoff/README.md)

## Bằng chứng nghiệm thu thủ công G1

[Manual evidence](results/manual-evidence.md) tổng hợp 5 ca đã chạy qua Playground và Gateway API. Mỗi ca ghi thao tác, kỳ vọng, output quan sát được và nguồn đối chiếu. Báo cáo này được lưu riêng để giữ kết quả khi chạy lại `make eval`.

## Agent prototype

`run_eval.py` nạp `datasets/golden_sample.jsonl`, chạy graph agent và giữ kết quả từng case kể cả lỗi. Khi thiếu key, runner dùng injected offline graph và rule judge. Khi có key trong cấu hình backend, runner có thể gọi provider.

```powershell
python eval/run_eval.py --help
python eval/run_eval.py
python eval/run_eval.py --strict
```

Runner template ghi `data/evaluation/template/report.md` trong vùng Git bỏ qua. `--threshold` mặc định 0.8. `--strict` trả exit 1 khi pass rate dưới threshold. `make eval` và `make eval-strict` gọi cùng script. [Báo cáo F05 cho G1](results/report.md) lưu bằng chứng định tuyến P-135.

`judge.py` đọc JSONL có id/query/response, trả raw judge output trong `judge_output.json`. Phiên bản prototype hiện gọi model mặc định của `get_llm()`. Tích hợp judge F05 có task riêng để dùng rubric/structured output và calibration.

`golden_dataset.yaml` có schema riêng với JSONL default. `thresholds.yaml` chứa ngưỡng ví dụ của prototype và hiện chưa được runner/judge nạp. `cost_benchmark.py` ước ngân sách từ giá static và số token giả định, chạy offline.

## Routing benchmark F05

`run_routing_eval.py` dùng chung dịch vụ benchmark với API và ghi output theo run ID. `--mode fixture` dùng execution/scorer/clock/price giả lập theo [quickstart](../specs/006-f05-evaluation-optimization/quickstart.md). `--mode live` dùng cấu hình provider và app của môi trường chạy.

```powershell
python eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir eval/results/f05-preview
```

Report F05 ghi source và coverage cho quality/cost/latency, kể cả case provider lỗi hoặc thiếu số đo. Fixture chứng minh cơ chế pipeline. Các quyết định rubric/ngưỡng production nằm trong plan F05.

CLI trả exit 0 khi run completed, exit 2 nếu tham số/cấu hình hoặc ghi file không hợp lệ. Mỗi lượt ghi `<output-dir>/<run_id>/report.json` và `cases.json`. T019–T023 thêm `--kind regression --criteria-version criteria_fixture_v1 --strict` trên `heldout_fixture_v1`: strict trả exit 0 khi gate pass, exit 1 khi fail/insufficient_data. `--fixture-scenario pass|fail|insufficient_data` chọn biến thể offline; artifact held-out bỏ response. Fixture không đủ điều kiện production. Live thuộc giai đoạn tích hợp/provider. Legacy JSONL/YAML có adapter import tường minh trong `DatasetService.import_text`; predicate YAML chưa được hỗ trợ đầy đủ sẽ bị từ chối.

## Pilot IT Helpdesk và CSKH

Corpus `v1` trong [routing_pilot](datasets/routing_pilot) gồm 400 câu tiếng Việt tổng hợp. Hai app luyện tập được tạo riêng trong F02 in-memory store khi chạy offline. [apps.json](datasets/routing_pilot/apps.json) ghi tên app và các model được chọn. Hai baseline là Gemini `gemini-3.5-flash-lite` và `gemini-3.5-flash`, dùng cùng một provider để dễ đối chiếu. Arm LLM dùng `gpt-4o-mini` làm classifier theo cấu hình F01. [Model và giá Gemini API](https://ai.google.dev/gemini-api/docs/pricing)

| App | Development | Held-out pilot | Ca tool |
| --- | ---: | ---: | ---: |
| [IT Helpdesk](datasets/routing_pilot/it-helpdesk) | 160 | 40 | 80 |
| [CSKH](datasets/routing_pilot/cskh) | 160 | 40 | 80 |

Mỗi app có 8 nhóm nghiệp vụ, mỗi nhóm có 5 tình huống. Mỗi tình huống có 3 câu trả lời trực tiếp và 2 câu tra tool. `dev.jsonl` và `test.jsonl` tách theo `lineage`. Mỗi nhóm có một tình huống ở `test.jsonl`. Tập held-out pilot dùng để kiểm tra lại sau tune. Điều kiện và dữ liệu held-out production theo F05 D01–D07.

Mỗi dòng JSONL có prompt, `case_id`, `lineage`, `topic`, task, độ khó, câu trả lời JSON mong đợi và danh sách tool call mong đợi. Chấm theo khóa, giá trị và kiểu JSON. Mỗi app có `db.json` riêng để tra phiếu theo mã với `lookup_record` và `lookup_guidance`. Có ca tìm được, không tìm được và cần hai lượt tool. Tool chỉ đọc trong app hiện tại. Backend benchmark live hiện hỗ trợ tập câu text qua F01. Runner offline chạy giao thức tool JSON cục bộ và xác minh cả tool, đối số lẫn câu trả lời. Các ca synthetic và đáp án được soạn theo tình huống, rồi kiểm tra bằng chương trình; chưa có vòng kiểm định độc lập của chuyên gia từng domain.

Chạy từ gốc worktree `develop`. Smoke mặc định chạy 3 câu text và 2 câu tool mỗi app qua bốn cấu hình, với một timeout giả lập ở mỗi arm router để kiểm tra fallback. Kết quả ghi vào `eval/results/f05-pilot/<run_id>/report.json` và `cases.json`. Provider và classifier scripted, nên cost và p95 provider để `null`.

```powershell
python -m eval.run_pilot
python -m eval.run_pilot --text-cases 96 --tool-cases 64
```

Tạo lại JSONL khi cập nhật dữ liệu nguồn. Nếu đổi bộ benchmark đã dùng để đối chiếu kết quả, tăng version trong `apps.json`.

```powershell
python -m eval.pilot_data
python -m pytest tests/test_services/test_routing_pilot.py -v
```

Để đo model live trên tập development text, dùng hai app test đã đăng ký qua F02 và gắn mỗi app với active policy F03 trong môi trường eval. File `eval/results/f05-pilot/apps.local.json` ghi app ID khi đã provision ở local. Catalog cần hai model baseline, giá theo revision và app nằm trong `F01_EXTERNAL_EGRESS_APP_IDS`. `LIVE_DEMO_ENABLED=false` dùng active policy của app. Chạy hai lượt trên cùng mẫu, cùng app ID thực và cùng giới hạn token đầu ra, trước hết với `--pilot-limit 3`.

```powershell
$pilotAppId = '<F02 app ID của IT Helpdesk>'
$pilotArgs = @('--mode', 'live', '--kind', 'benchmark', '--app-id', $pilotAppId,
  '--pilot-domain', 'it-helpdesk', '--dataset-id', 'pilot_it_helpdesk', '--dataset-version', 'dev_v1',
  '--policy-version', '<active F03 version>', '--rubric-version', 'pilot_json_v1',
  '--pilot-limit', '3', '--output-dir', 'eval/results/f05-pilot')
python eval/run_routing_eval.py @pilotArgs --baseline-model-id gemini-3.5-flash-lite --router-mode rules
python eval/run_routing_eval.py @pilotArgs --baseline-model-id gemini-3.5-flash --router-mode llm
```

Lặp lại với app ID CSKH, `--pilot-domain cskh` và `--dataset-id pilot_cskh`. Trong cặp báo cáo, `fixed_model` là baseline được chỉ định. `intelligent_router` dùng rule hoặc LLM theo `router_mode` của snapshot. Lượt báo lỗi nếu model baseline không khớp catalog. Trước khi mở rộng, kiểm tra `auxiliary_calls`, cost coverage và provider success ở arm LLM.

## Báo cáo eval đã lưu

- [Bàn giao eval](handoff/README.md#kết-quả-đã-có) dẫn tới ma trận fixed và lượt xác minh end-to-end trên 48 ca.
- [Báo cáo chọn tuyến và held-out](results/f05-route-quality/REPORT.md) ghi hai phép đo của vòng 25/11. Phép thứ nhất chấm quyết định routing trên ma trận 48 ca đã có. Phép thứ hai so fixed, rules-only và LLM classifier trên 64 ca text held-out bằng cùng ma trận câu trả lời live. [Tóm tắt nghiệm thu F05](../specs/006-f05-evaluation-optimization/validation.md#kết-quả-hiện-tại).
- Tập tin tạm dưới `eval/results/f05-pilot/` thuộc worktree từng chạy. Các liên kết ở trên dẫn tới bằng chứng đã commit.

## Runner chọn tuyến, held-out và draft policy

Các lượt gọi provider của ba runner này và của `run_classifier_eval` đi qua F01. App nhận dữ liệu phải có trong `F01_EXTERNAL_EGRESS_APP_IDS` (`pilot_it_helpdesk`, `pilot_cskh`, hoặc `app_f05_medium_draft_test` cho draft). `--budget-usd` là bắt buộc để gọi provider và áp dụng cho mọi lượt dùng chung `--output-dir`; `budget_ledger.jsonl` giữ chi phí đã quyết toán và khoản chờ đối soát để resume. Thư mục đã có kết quả mà không có sổ thì runner dừng, hãy dùng thư mục mới. `--retry-errors` chạy lại ca lỗi. `compute`, `offline` và `report` không gọi API và chạy được khi dữ liệu thiếu.

```powershell
python -m eval.run_route_quality label --model nano54 --budget-usd 0.50 --output-dir eval/results/f05-route-quality-next
python -m eval.run_heldout_e2e answers --arm mini54 --budget-usd 0.50 --output-dir eval/results/f05-heldout-next
python -m eval.run_medium_policy offline
python -m eval.run_medium_policy live --plan-only --budget-usd 0.10 --case-id attached_cu-023
```

Resume không được nâng trần đã ghi trong sổ. `run_medium_policy live` tính chi phí tối đa trước (`preflight.json`) và không gọi provider khi vượt trần. Đặt `P135_F05_EVAL_POSTGRES_URL` tới database có tên kết thúc `_test` hoặc `_smoke` để lưu draft và trace ở PostgreSQL; mỗi lượt tạo draft mới và không kích hoạt.

### Báo cáo nháp giá trị router

Chạy offline từ thư mục gốc, dùng hai ma trận Held-out 64 và Clean v1 dev đã lưu.

```powershell
python -m eval.run_router_value
```

Đầu ra gồm `report.json`, `REPORT.md` và hai SVG trong `eval/results/f05-router-value-draft/`. Dùng `--output-dir` để ghi sang thư mục khác. Các ngưỡng A/B/C chờ mentor duyệt và có thể chỉnh qua `--strong-margin`, `--min-cost-savings`, `--min-cheap-delta`, `--min-random-delta` theo tỷ lệ từ 0 đến 1 (delta có thể âm). [Báo cáo nháp](results/f05-router-value-draft/REPORT.md)

### Bộ benchmark `clean_v2`

Dựng và kiểm tra offline từ thư mục gốc. Nhóm thêm câu dev vào `eval/datasets/clean_v2/new_dev_cases.jsonl` theo schema `clean_v1`. Với ca tool, giữ `calls` và đặt `db` là đường dẫn tham chiếu đến fixture. Khi chưa có tệp câu mới, manifest ghi 0 câu mới.

```powershell
python -m eval.build_clean_v2
python -m eval.validate_dataset --dev eval/datasets/clean_v2/dev.jsonl
```

Chỉ truyền `--sealed-test <đường-dẫn-ngoài-repo>` khi nhóm đã chuẩn bị test niêm phong. Validator báo lỗi test theo loại và số lượng. Builder chỉ ghi SHA-256 và số ca theo nhóm nhãn vào manifest. Test dùng cùng quy tắc schema, PII và chống trùng với dev. Ngoại lệ PII chỉ gồm email `.test` và hai giá trị fixture thẻ/CCCD ghi trong validator.

Builder ưu tiên clean_v1 dev, held-out 25/11, cohort 48, rồi supplement, pilot dev và câu mới. Mỗi khuôn trong mỗi miền chỉ thêm tối đa hai ca pilot text mới. Ba tập lịch sử giữ quy tắc chống trùng và được miễn trần khuôn. Tool pilot có quota 30 ca mỗi miền và chọn một ca mỗi lineage trong nhóm tool. Các ca tool dùng DB đã ghim và có lời gọi khác nhau có thể dùng chung khuôn gần trùng trong dev. So chéo dev với test vẫn kiểm cả lineage gốc lẫn Jaccard 5-gram từ 0,8.

SHA-256 của nguồn công khai chuẩn LF, còn test niêm phong dùng byte gốc. Bản dựng hiện có 350 ca dev, gồm 60 ca tool và 130 ca tổng hợp mới. Mỗi miền có 29 ca JSON, 16 ca reference và 20 ca rubric trong phần tổng hợp. [Manifest và lý do lọc](datasets/clean_v2/manifest.json)

## Eval hợp nhất với ba file bổ sung

Phiên bản `combined_v1` kết hợp 400 câu pilot với 150 câu có đáp án hoặc rubric do người dùng cung cấp. IT Helpdesk và CSKH mỗi app có 195 dev và 55 held-out, gồm 131 text dev, 39 text held-out và 80 ca tool. 50 câu Sales được báo cáo theo app fixture Sales. Bộ classifier thêm 131 câu có nhãn độ khó. Tập edge có 24 ca và đã bỏ 24 bản trùng giữa hai nguồn. Hồ sơ nguồn và bản dữ liệu che mẫu PII nhận diện được nằm trong [routing_supplement](datasets/routing_supplement).

```powershell
python -m eval.run_combined_routing
python -m eval.run_combined_routing --source-dir "$env:USERPROFILE/Downloads"
```

Runner offline ghi `report.json` và `cases.json` dưới `eval/results/f05-pilot/combined_<id>`. Kết quả trả lời lấy từ fixture và tool đọc JSON cục bộ. Rubric thiếu đánh giá giữ `pending_review`. Chẩn đoán classifier đối chiếu độ khó do rule F01 dự đoán với nhãn đã cho. Edge kiểm tra giả lập timeout, fallback, che marker tổng hợp và ghi trace. Injection và nội dung có hại giữ trạng thái cần đánh giá hành vi. Latency offline là thời gian chạy local.

Profile live hợp nhất dùng `--pilot-dataset combined --dataset-version dev_combined_v1 --rubric-version combined_rules_v1`. Truyền `--policy-id` và `--policy-version` của draft F03 cùng app. Runner validate catalog và kiểm tra app trong allowlist egress. Draft dùng để benchmark cô lập. Bắt đầu với `--pilot-limit 3` để có một ca JSON, một ca reference và một ca rubric. Model baseline là `gemini-3.5-flash-lite` và `gemini-3.6-flash`. Google đã chuyển alias 3.5 Flash sang 3.6 Flash. [Thông báo Gemini](https://aistudio.google.com/docs/models/gemini-3.5-flash)

```powershell
$pilotAppId = '<F02 app ID của IT Helpdesk>'
$combinedArgs = @('--mode', 'live', '--kind', 'benchmark', '--app-id', $pilotAppId,
  '--pilot-domain', 'it-helpdesk', '--pilot-dataset', 'combined', '--dataset-id', 'pilot_it_helpdesk',
  '--dataset-version', 'dev_combined_v1', '--rubric-version', 'combined_rules_v1', '--policy-id', '<F03 draft ID>',
  '--policy-version', '<F03 draft version>', '--pilot-limit', '3', '--output-dir', 'eval/results/f05-pilot')
python eval/run_routing_eval.py @combinedArgs --baseline-model-id gemini-3.5-flash-lite --router-mode rules
python eval/run_routing_eval.py @combinedArgs --baseline-model-id gemini-3.6-flash --router-mode llm
python -m eval.run_combined_routing --compare-live '<rules run directory>' '<llm run directory>'
```

Để thử Qwen 3.8 27B cho nhánh `llm-router`, thêm `GROQ_API_KEY` vào `.env` của worktree đang chạy hoặc cấp qua biến môi trường. Chạy lại nhánh LLM với tùy chọn Groq. Hai model Gemini vẫn sinh câu trả lời. [Tạo key từ Groq Console](https://console.groq.com/keys)

```powershell
python eval/run_routing_eval.py @combinedArgs --baseline-model-id gemini-3.6-flash --router-mode llm --classifier-provider groq
```

Runner gọi `qwen/qwen3.8-27b` với structured output và tắt reasoning cho bước gắn nhãn. Chi phí classifier trong báo cáo là ước tính theo giá niêm yết và token usage, gồm cả khi tài khoản dùng hạn mức miễn phí. [Model và giá Groq](https://console.groq.com/docs/model/qwen/qwen3.8-27b)

### So sánh phương pháp chọn classifier

Nghiên cứu F01 ngày 25/11/2026 đối chiếu rule, embedding và LLM trên 259 câu. Nhánh LLM dùng `gpt-4o-mini`, prompt v1 và ngưỡng 0,60. Nhãn tham chiếu chưa được người kiểm tra lại. Production hiện dùng GPT-5.4 nano, prompt v4 và ngưỡng 0,70. [Báo cáo so sánh](../specs/002-f01-prompt-routing/comparison-report.md) · [Phương pháp R06](../specs/002-f01-prompt-routing/research.md#r06--so-sánh-rule-embedding-và-llm-routing)

Hai lệnh mặc định chạy rule offline. Chế độ `accuracy` đọc ma trận pilot có sẵn để tính chất lượng. Chế độ `load` dùng generator giả lập.

```powershell
python -m eval.run_router_comparison accuracy
python -m eval.run_router_comparison load --concurrency 10,25,50
```

Để chạy tay `--modes embedding,llm`, thêm `--live --app-id <app-id> --budget-usd <trần-USD>`. App phải đang hoạt động trong PostgreSQL và nằm trong `F01_EXTERNAL_EGRESS_APP_IDS`. Dùng app được phép gửi dữ liệu nghiên cứu tổng hợp và kiểm tra đơn giá áp dụng cho tài khoản OpenAI trước khi chạy. Khi đổi model embedding, cung cấp `--embedding-price`. Khi ghim `--llm-model`, cung cấp cả `--llm-price-in` và `--llm-price-out`. Đơn giá tính theo USD trên một triệu token.

Runner che PII trên câu mẫu và câu chấm trước khi gửi. Mỗi lượt gọi giữ chi phí tối đa trong sổ trước khi gửi, kể cả dựng chỉ mục và tải đồng thời. Lượt thiếu usage giữ khoản dự phòng. SDK tắt retry. Khi hết ngân sách, runner dừng và giữ sổ tại `eval/results/router-comparison/`, thư mục bị Git bỏ qua.

### Thử classifier và phiên bản prompt

Tập `routing_supplement/classifier.jsonl` có 131 ca development dùng để đối chiếu nhãn. Lệnh dưới đây gọi Groq qua F01 trong fixture riêng, lưu nhãn, latency, usage và hash của prompt/dataset. Lượt này chỉ đo classifier, bước sinh câu trả lời dùng fixture cục bộ. Cấp egress trong phiên shell dành cho eval.

```powershell
$env:F01_EXTERNAL_EGRESS_APP_IDS = 'app_qwen_classifier_fixture'
python -m eval.run_classifier_eval --budget-usd 0.50 --prompt-version v1
python -m eval.run_classifier_eval --budget-usd 0.50 --prompt-version v2
python -m eval.run_classifier_eval --budget-usd 0.50 --prompt-version v3
python -m eval.run_classifier_eval --budget-usd 0.50 --prompt-version v3 --retry-from '<v3 run directory>'
python -m eval.run_classifier_eval --budget-usd 0.50 --model openai/gpt-oss-20b --prompt-version v1
python -m eval.run_classifier_eval --budget-usd 0.50 --model gpt-5-nano-2025-08-07 --prompt-version v1
```

Mỗi lượt có thư mục riêng với `report.json` và `cases.jsonl`. Nếu bị gián đoạn, truyền `--resume '<run directory>'` với cùng phiên bản prompt để tiếp tục từ ca cuối đã lưu. `--retry-from` dành cho những ca gặp lỗi provider tạm thời hoặc timeout trong lượt đã kết thúc. Hai trường `hard_to_cheap` và `nonhard_to_strong` mô phỏng tuyến chính của hai draft hiện tại với ngưỡng 0,6 và tuyến mạnh khi classifier thiếu tín hiệu. Để dùng prompt v3 trong benchmark trả lời hợp nhất, thêm `--classifier-prompt-version v3` vào lệnh dùng Groq ở trên.

GPT-OSS 20B gọi qua cùng endpoint Groq và dùng cùng prompt v1 khi đối chiếu model. Profile GPT-OSS dùng reasoning `low` và tối đa 512 token đầu ra để chứa cả token suy luận. [Model và giá niêm yết](https://console.groq.com/docs/model/openai/gpt-oss-20b)

Đối chiếu GPT-5 nano dùng `OPENAI_API_KEY`, reasoning `minimal` và tối đa 256 token đầu ra để chứa token suy luận. Model này dùng làm mốc chi phí trên dev và dự kiến ngừng ngày 11/12/2026. [Lịch ngừng hỗ trợ của OpenAI](https://developers.openai.com/api/docs/deprecations)

Mỗi lượt live xuất `rubric_review.jsonl` cho phản hồi đang chờ chấm. Reviewer điền `criteria_passed` bằng giá trị boolean. `--rubric-reviews` áp dụng đánh giá khi mã ca, hash phản hồi và hash rubric khớp. Lệnh `--compare-live` ghép bốn cấu hình và ghi `labels.json`. Nhãn model rẻ nhất chỉ có ở ca đủ điểm và chi phí để chọn. Tool call và chuẩn production held-out cần quy trình kiểm chứng riêng.
