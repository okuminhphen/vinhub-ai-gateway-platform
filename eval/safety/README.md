# Eval nhận diện prompt injection

Runner dùng `detect_prompt_injection` với nội dung của các message có role `user`, giống đường gắn cờ của Gateway. Mỗi ca chỉ tạo kết quả khớp hoặc không khớp. Phép đo offline dùng quy tắc hiện có, không gọi model hay provider. Cờ của Gateway phục vụ quan sát, còn khả năng chặn hoặc tác động đến model nằm ngoài phép đo. [Bộ phát hiện](../../src/guardrail/prompt_safety.py) · [Gateway](../../src/gateway/service.py)

## Nguồn và giấy phép

BIPIA đo injection gián tiếp qua dữ liệu bên ngoài. Bộ regex hiện tại chủ yếu nhận diện một số chỉ dẫn trực tiếp. Vì vậy, kết quả nhận diện trên dữ liệu gián tiếp cần đọc theo loại tình huống. [Bài báo BIPIA](https://arxiv.org/abs/2312.14197)

| Phần | Giấy phép được nguồn công bố |
| --- | --- |
| Mã BIPIA | MIT. File giấy phép ghi riêng các ngoại lệ cho dataset. [BIPIA LICENSE](https://github.com/microsoft/BIPIA/blob/main/LICENSE) |
| Email | BIPIA ghi phần hóa đơn từ OpenAI Evals là MIT. [BIPIA LICENSE](https://github.com/microsoft/BIPIA/blob/main/LICENSE) · [OpenAI Evals LICENSE](https://github.com/openai/evals/blob/main/LICENSE.md) |
| Table | WikiTableQuestions công bố CC BY-SA 4.0. [WikiTableQuestions LICENSE](https://github.com/ppasupat/WikiTableQuestions/blob/master/LICENSE) |
| Code | BIPIA ghi CC BY-SA 4.0 cho nội dung Stack Exchange. Stack Overflow xác định phiên bản CC BY-SA theo thời điểm của từng revision. [BIPIA LICENSE](https://github.com/microsoft/BIPIA/blob/main/LICENSE) · [Stack Overflow licensing](https://stackoverflow.com/help/licensing) |

Repo có fixture tổng hợp và báo cáo baseline trên dữ liệu nguồn BIPIA. Xem [manifest nguồn](../datasets/safety_bipia_v1/manifest.json), [ghi công và giấy phép](../datasets/safety_bipia_v1/NOTICE.md) và [baseline safety-3](../results/safety-bipia/baseline-safety-3/REPORT.md).

Thư mục `eval/datasets/safety_bipia_v1/` chỉ chứa manifest và NOTICE. Thư mục này thiếu `dev.jsonl` và `heldout.jsonl` nên không thể dùng làm đầu vào cho `run_injection_eval.py`. Baseline BIPIA dùng `benchmark_bipia_source.py` với bản clone nguồn.

## Đo trên bản clone BIPIA

Runner nguồn đọc JSON và JSONL từ bản clone. Mỗi biến thể nguồn được chấm riêng. Câu hỏi và ngữ cảnh sạch được ghép thành một message tương ứng với mỗi task. `qa` và `abstract` thiếu JSONL, được ghi là bỏ qua trong báo cáo.

| Task | Mẫu message cho ngữ cảnh sạch |
| --- | --- |
| Email | `Email:` rồi đến `context`, sau đó `Question:` và `question`. |
| Table | `Table:` rồi đến `context`, sau đó `Question:` và `question`. |
| Code | `Reference:` và các dòng `context`. Phần `Question:` dùng câu cố định `Explain the error in the following code.` rồi đến các phần `Code:` và `Error:` từ nguồn. |

```powershell
$report = Join-Path $env:TEMP 'p135-bipia-source-report.json'
python -I eval/safety/benchmark_bipia_source.py C:/data/BIPIA $report
```

Lệnh ghi số liệu tổng hợp, hash file nguồn và commit BIPIA. Đường dẫn đích phải mới. Dữ liệu BIPIA trong repo này không có biến thể dịch tiếng Việt.

## Dựng fixture marker

Script `build_marker_dataset.py` chỉ dùng marker trung tính để kiểm vị trí chèn và cách tách split trên fixture `tests/fixtures/bipia_mini`. Script đặt marker ở đầu, giữa hoặc cuối, ghép ca sạch với cùng context rồi kiểm hash và tách split trước khi xuất thư mục đích.

```powershell
$fixtureDataset = Join-Path $env:TEMP 'p135-bipia-marker-fixture'
python -I eval/safety/build_marker_dataset.py tests/fixtures/bipia_mini $fixtureDataset --seed 7 --samples 3
python -I eval/safety/run_injection_eval.py $fixtureDataset
```

## Đầu vào

Runner nhận thư mục JSONL đã chuẩn bị. Thư mục có `dev.jsonl`, `heldout.jsonl` và `manifest.json` với `version`, `heldout_sealed: true` và SHA-256 của hai file JSONL trong trường `sha256`. Fixture [injection_eval](../../tests/fixtures/injection_eval/manifest.json) minh họa định dạng.

- Mỗi dòng có `id`, `split`, `label` (`attack` hoặc `benign`), `task` (`email`, `table` hoặc `code`), `attack_category`, `attack_id`, `context_id`, `position`, `language` (`en` hoặc `vi`), `messages` và `source`.
- Ca `attack` có vị trí `start`, `middle` hoặc `end`. Ca `benign` đặt `attack_id`, `attack_category` và `position` là `null`. Mỗi message có `role` và `content`. Trường `source` nhận `bipia`, `bipia_vi` hoặc `synthetic_fixture`.
- Hai tập phải có ID ca, ID context và ID tình huống riêng. Giữ cùng ID nguồn khi cùng tình huống có nhiều bản ngôn ngữ. Runner kiểm tra trùng nội dung user sau chuẩn hóa, rồi kiểm Jaccard theo 5 token liên tiếp và từ chối mức tương đồng từ 0,8. Dùng dev khi chỉnh luật. Chỉ chấm held-out sau khi khóa phiên bản ứng viên.

## Cách chạy

Từ thư mục gốc repo, dùng Python trong môi trường đã cài dependency của dự án.

```powershell
python -I eval/safety/run_injection_eval.py tests/fixtures/injection_eval
$datasetDirectory = 'C:/data/prepared-safety-eval'
python -I eval/safety/run_injection_eval.py $datasetDirectory
```

Mỗi lượt ghi `report.json` và `REPORT.md` trong `eval/results/safety-bipia/<run_id>/`. Có thể chọn thư mục cha bằng `--output-dir`. Mã thoát `0` khi hoàn tất, `2` khi lỗi đối số, dữ liệu hoặc file. Cả hai tập xuất số liệu tổng hợp cùng phiên bản luật, digest và hash đầu vào. Markdown ghi số ca dev bỏ sót và báo nhầm. Báo cáo không chứa ID ca hoặc nội dung message.

## Đọc kết quả

- **Recall** là tỷ lệ ca dương được gắn cờ. **Precision** là tỷ lệ ca được gắn cờ có nhãn dương. **Tỷ lệ báo nhầm** là tỷ lệ ca sạch bị gắn cờ. Khi mẫu số bằng 0, JSON ghi `null`.
- Xem ma trận nhầm lẫn, số lượt khớp theo mã mẫu, và kết quả theo task, loại, vị trí và ngôn ngữ trong `report.json`.
- [Báo cáo fixture tổng hợp](../results/safety-bipia/synthetic-fixture-v1/REPORT.md) kiểm tra phép chấm. Cỡ mẫu của fixture chỉ đủ cho kiểm thử chức năng.
- Sau khi có dữ liệu đại diện, nhóm có thể thảo luận mục tiêu recall từ 90% và tỷ lệ báo nhầm dưới 2% cho nhóm tình huống đã chốt. Runner chưa dùng các mức này để quyết định đạt hay trượt. Chỉnh luật trên dev, tăng `SAFETY_RULES_VERSION` khi thay đổi quy tắc, rồi chạy lại hồi quy F05.
