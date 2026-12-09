# Prompt Codex — Bổ sung p50/p95 end-to-end cho bảng benchmark F05

## Bối cảnh

Nhóm cần một bảng so sánh Always cheap, Always strong, Router và Oracle với accuracy, cost, p50 và p95. Dữ liệu đã có trong hai lượt offline, nhưng báo cáo đang hiển thị thiếu hoặc sai độ trễ:

1. **B1 của G3** (`eval/run_benchmark_g3.py`, `eval/results/f05-g3-benchmark/`).
   - `b1-replay.json` đã có `p50_ms`, `p95_ms`, `latency_cases` cho mọi chiến lược, nhưng bảng B1 trong `REPORT.md` chỉ có số đúng, phí và fallback.
   - `replay_labels()` (khoảng dòng 65–85) dùng `replace(answer, ...)` nên độ trễ Router chỉ là độ trễ generator. Phí đã cộng phí classifier, còn độ trễ chưa cộng. Nhãn trong `eval/results/f05-heldout-e2e/labels_nano54.jsonl` đều có `latency_ms` (64/64).
2. **Clean 2 miền dev** (`eval/run_clean_benchmark.py`, `eval/results/f05-clean-2domain-dev/`).
   - `_route_outcomes` đã cộng độ trễ classifier và generator (khoảng dòng 733–737). `report.json["strategies"][<classifier>]` có p50/p95 end-to-end, ví dụ `gpt54_nano_v1` là 1751 / 9781 ms.
   - `render_markdown_report()` ở bảng Bước 2 (khoảng dòng 1605–1610) lại ưu tiên `report["labels"][key]["p50_ms"]`, tức độ trễ riêng classifier. Bảng hiện ghi 969 / 1094 ms cho `gpt54_nano_v1`, thấp hơn cả Fixed-strong, nên dễ đọc sai.

Đọc `AGENTS.md`, `CLAUDE.md` và `specs/006-f05-evaluation-optimization/benchmark-g3-plan.md` trước khi sửa.

## Việc cần làm

### 1. B1: cộng độ trễ classifier vào Router và đưa p50/p95 vào báo cáo

- Sửa `replay_labels()` để `latency_ms` của Router bằng `answer.latency_ms + row["latency_ms"]` khi cả hai có giá trị, và bằng `None` khi thiếu một trong hai. Làm theo cùng quy tắc của `run_clean_benchmark._route_outcomes`. Ca classifier lỗi vẫn tính độ trễ classifier nếu nhãn có `latency_ms`. Không đổi `status`, phí, lý do fallback hoặc cách chọn model.
- Chạy lại `python -m eval.run_benchmark_g3 b1`. Lượt này chỉ replay, không gọi provider. Sau khi chạy:
  - Số đúng và phí của mọi chiến lược phải giữ nguyên.
  - p50/p95 của Fixed-cheap, Fixed-strong, Rules-only và Oracle phải giữ nguyên (577/20697, 1037/1458, 773/2744, 627/2744).
  - Chỉ p50/p95 của các dòng Router thay đổi.
  - Nếu có thay đổi khác, dừng lại và báo cáo, không sửa thêm.
- Cập nhật bảng B1 trong `eval/results/f05-g3-benchmark/REPORT.md` (file này viết tay):
  - Thêm cột `Accuracy` dạng phần trăm và cột `p50 / p95 (ms)` lấy từ `strategies[*].all` trong `b1-replay.json` mới.
  - Giữ thứ tự dòng và định dạng số kiểu Việt Nam đang dùng (dấu phẩy thập phân).
  - Thêm một câu ngắn: độ trễ Router gồm classifier và generator, cộng từ số đo đã lưu của từng lượt, không đo song song qua F01.
- p95 của Fixed-cheap là 20.697 ms. Tìm các ca có `latency_ms` > 10.000 trong nhánh cheap của `f05-heldout-e2e`. Ghi vào báo cáo số ca, `status` hoặc lý do nếu dữ liệu có, và p95 khi bỏ các ca đó. Chỉ ghi để tham khảo, không loại ca khỏi bảng chính.

### 2. Clean dev: hiển thị độ trễ end-to-end ở bảng Bước 2

- Trong `render_markdown_report()`, tách cột độ trễ hiện tại thành hai cột:
  - `p50 / p95 end-to-end (ms)`, lấy từ `report["strategies"][key]`.
  - `p50 / p95 classifier (ms)`, lấy từ `report["labels"][key]`, hiển thị `—` với `rules_only`.
- Nếu `policy_comparison` đã có sẵn p50/p95 thì thêm cột tương ứng vào bảng "Chọn policy trên dev". Nếu chưa có thì không tính thêm và ghi rõ trong phần bàn giao.
- Tạo lại báo cáo bằng `python -m eval.run_clean_benchmark compute`, **không** truyền `--lock-candidate`. Lệnh này offline.
  - Diff mong đợi trong `REPORT.md` chỉ là các cột độ trễ.
  - `report.json` phải không đổi.
  - Nếu `report.json` hoặc các bảng khác thay đổi, khôi phục hai file, dừng và báo cáo khác biệt.

## Test

Thêm test theo `docs/guide/testing/writing-tests.md`:

- `tests/test_benchmark_g3.py`:
  - `replay_labels` cộng độ trễ classifier và generator.
  - Trả `None` khi nhãn thiếu `latency_ms`.
  - Ca classifier lỗi đi tuyến Strong vẫn có độ trễ cộng.
- `tests/test_eval_clean_benchmark.py`: dòng classifier trong bảng Bước 2 hiển thị p50/p95 end-to-end từ `strategies` và p50/p95 classifier từ `labels`. Dòng `rules_only` có `—` ở cột classifier.

Chạy:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_benchmark_g3.py tests/test_eval_clean_benchmark.py -v
.\.venv\Scripts\python.exe scripts/check_local.py --only lint,tests
```

## Giới hạn

- Không gọi provider và không tạo phí API. Không chạy `answers`, `label`, `all`, `heldout-regression`, `b2`, `b3-*` hoặc `run_benchmark_g3_live`.
- Không sửa dữ liệu gốc (`answers_*.jsonl`, `labels_*.jsonl`, `cases.jsonl`, manifest, các file lock).
- Nhánh hiện tại đang có nhiều thay đổi chưa commit không liên quan (F03 activation, policies panel, Contracts). Chỉ sửa:
  - `eval/run_benchmark_g3.py`
  - `eval/run_clean_benchmark.py`
  - `tests/test_benchmark_g3.py`
  - `tests/test_eval_clean_benchmark.py`
  - các file kết quả trong `eval/results/f05-g3-benchmark/` (`b1-*`, `REPORT.md`)
  - `eval/results/f05-clean-2domain-dev/REPORT.md`
- Không commit, không push. Không stage file của người khác.

## Bàn giao

Gửi lại:

1. Danh sách file đã đổi.
2. Bảng B1 mới với 4 chiến lược (Fixed-cheap, Fixed-strong, Oracle, Rules-only) và các dòng Router 0,60 / 0,80 / 0,95.
3. Diff của bảng Bước 2 Clean dev.
4. Kết quả các ca chậm của Fixed-cheap.
5. Lệnh đã chạy và kết quả pytest/check_local.
6. Bước nào chưa xác minh được.
