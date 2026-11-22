# Evaluation scripts

## Bằng chứng nghiệm thu thủ công G1

[Manual evidence](results/manual-evidence.md) tổng hợp 5 ca đã chạy qua Playground và Gateway API. Mỗi ca ghi thao tác, kỳ vọng, output quan sát được và nguồn đối chiếu. Báo cáo này được lưu riêng để giữ kết quả khi chạy lại `make eval`.

## Agent prototype

`run_eval.py` nạp `datasets/golden_sample.jsonl`, chạy graph agent và giữ kết quả từng case kể cả lỗi. Khi thiếu key, runner dùng injected offline graph và rule judge. Khi có key trong cấu hình backend, runner có thể gọi provider.

```powershell
python eval/run_eval.py --help
python eval/run_eval.py
python eval/run_eval.py --strict
```

Output hiện tại là `eval/results/report.md`, được ghi lại sau mỗi lần chạy. `--threshold` mặc định 0.8. `--strict` trả exit 1 khi pass rate dưới threshold. `make eval` và `make eval-strict` gọi cùng script.

`judge.py` đọc JSONL có id/query/response, trả raw judge output trong `judge_output.json`. Phiên bản prototype hiện gọi model mặc định của `get_llm()`. Tích hợp judge F05 có task riêng để dùng rubric/structured output và calibration.

`golden_dataset.yaml` có schema riêng với JSONL default. `thresholds.yaml` chứa ngưỡng ví dụ của prototype và hiện chưa được runner/judge nạp. `cost_benchmark.py` ước ngân sách từ giá static và số token giả định, chạy offline.

## Routing benchmark F05

`run_routing_eval.py` là CLI fixture của F05 theo [quickstart](../specs/006-f05-evaluation-optimization/quickstart.md). Nó dùng chung dịch vụ benchmark với API, execution/scorer/clock/price giả lập và output theo run ID.

```powershell
python eval/run_routing_eval.py --mode fixture --kind benchmark --dataset-id team_synthetic --dataset-version development_fixture_v1 --baseline-model-id model_strong --policy-version policy_fixture_v1 --rubric-version rubric_fixture_v1 --output-dir eval/results/f05-preview
```

Report F05 ghi source và coverage cho quality/cost/latency, kể cả case provider lỗi hoặc thiếu số đo. Fixture chứng minh cơ chế pipeline. Các quyết định rubric/ngưỡng production nằm trong plan F05.

CLI trả exit 0 khi run completed, exit 2 nếu tham số/cấu hình hoặc ghi file không hợp lệ. Mỗi lượt ghi `<output-dir>/<run_id>/report.json` và `cases.json`. T019–T023 thêm `--kind regression --criteria-version criteria_fixture_v1 --strict` trên `heldout_fixture_v1`: strict trả exit 0 khi gate pass, exit 1 khi fail/insufficient_data. `--fixture-scenario pass|fail|insufficient_data` chọn biến thể offline; artifact held-out bỏ response. Fixture không đủ điều kiện production. Live thuộc giai đoạn tích hợp/provider. Legacy JSONL/YAML có adapter import tường minh trong `DatasetService.import_text`; predicate YAML chưa được hỗ trợ đầy đủ sẽ bị từ chối.
