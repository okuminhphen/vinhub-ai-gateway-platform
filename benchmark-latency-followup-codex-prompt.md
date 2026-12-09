# Prompt Codex — Lượt sửa tiếp cho p50/p95 benchmark F05

Tiếp nối `benchmark-latency-codex-prompt.md`. Lượt trước đã được review. Giữ nguyên các phần sau:

- `replay_labels()` cộng độ trễ classifier và generator.
- Test `test_replay_latency_requires_both_measurements`.
- Phần tách hai cột độ trễ ở Bước 2 của Clean dev cùng test `test_step_two_displays_end_to_end_and_classifier_latency`.

Lượt này sửa ba việc còn lại. Tất cả đều offline, không tạo phí API.

## 1. B1: ghi rõ model của từng dòng và thêm baseline cheap của Router

**Vấn đề.** Theo `eval/run_heldout_e2e.py:42` (`CHEAP, STRONG, FIXED_CHEAP = "oss120", "mini54", "oss20"`):

- Fixed-cheap trong bảng B1 là `oss20`.
- Router và Rules-only dùng `oss120` làm model cheap.
- Oracle chọn trong cả ba model.

Bảng hiện không ghi điều này, nên người đọc sẽ hiểu Router được so với chính model cheap của nó.

**Cần làm.**

- Trong `run_b1()` (`eval/run_benchmark_g3.py`), thêm dòng `Fixed-cheap (oss120)` dùng `arms[CHEAP]`, đặt ngay sau `Fixed-cheap`. Đổi nhãn dòng cũ thành `Fixed-cheap (oss20)`. Ghi tên model ở cả JSON, CSV và bảng. Đổi nhãn cho cả `Fixed-strong (mini54)`.
- Chạy lại `python -m eval.run_benchmark_g3 b1` để ghi lại `b1-replay.json`, `b1-cost-quality.csv` và `b1-cost-quality.png`. CSV và PNG hiện còn từ lượt 16:25.
- **Điều kiện dừng:**
  - `plot_case_ids` phải còn đủ 64 ca.
  - Mọi số của các dòng đã có (số đúng, phí, fallback, p50/p95) phải giữ nguyên.
  - Nếu một trong hai điều trên không đạt, dừng và báo cáo, không sửa tiếp.
- Cập nhật bảng B1 trong `eval/results/f05-g3-benchmark/REPORT.md`:
  - Thêm cột `Model`. Fixed ghi một model. Rules-only và Router ghi `oss120 / mini54`. Router thêm classifier `nano54`. Oracle ghi `oss20 / oss120 / mini54`.
  - Lấy model ID đầy đủ từ manifest hoặc từ answers của `eval/results/f05-heldout-e2e/` và ghi một lần dưới bảng. Không tự đặt tên model.
  - Thêm dòng `Fixed-cheap (oss120)` với số liệu lấy từ JSON mới.
- Sửa đoạn giải thích các ca chậm:
  - Giữ phần 4 ca 429 của `oss20`.
  - Thêm 4 ca 429 của `oss120`, gồm `cs-226_decision`, `it-101_extract`, `it-119_urgency` và `it-138_decision`, mỗi ca khoảng 21 giây. Đây là nguồn kéo p95 của Router 0,50–0,60 lên 21.677 ms. Kiểm tra lại số ms từ `answers_oss120.jsonl` trước khi ghi.
  - Ghi p95 của `Fixed-cheap (oss120)` khi bỏ 4 ca này, chỉ để tham khảo. Bảng chính vẫn tính đủ 64 ca.
- Kiểm tra lại các câu trong mục B1 có nhắc tới Fixed-cheap, đặc biệt câu so sánh "Mức 0,80 giữ 96,4% điểm Strong …". Các câu đó vẫn phải đúng sau khi đổi nhãn.

**Test** trong `tests/test_benchmark_g3.py`: thêm ca kiểm tra báo cáo B1 có cả hai dòng Fixed-cheap, mỗi dòng lấy đúng arm (`oss20` và `oss120`). Dùng fixture nhỏ tương tự các test hiện có, không đọc dữ liệu thật.

## 2. Clean dev: renderer phải đọc được report cũ

**Vấn đề.** `render_markdown_report()` lặp qua toàn bộ `THRESHOLDS` (khoảng dòng 1613–1629). Gọi hàm này với `eval/results/f05-clean-2domain-dev/report.json` hiện có sẽ lỗi `KeyError: '0.90'`, vì report ngày 29/11 chỉ có ba ngưỡng 0,60 / 0,70 / 0,80.

**Cần làm.**

- Bảng độ nhạy chỉ hiển thị những ngưỡng có trong `report["threshold_sensitivity"]`, xếp theo thứ tự của `THRESHOLDS`. Nếu một classifier thiếu ngưỡng mà classifier khác có, ô đó hiển thị `—` và không báo lỗi.
- Thêm subcommand `render` vào `main()`. Lệnh này đọc `report.json` trong `--output-dir` và ghi lại `REPORT.md` bằng `render_markdown_report()`.
  - Không gọi `compute_report` và không đọc dataset.
  - Không đồng bộ key provider.
  - Không ghi `report.json` hoặc file lock.

**Test** trong `tests/test_eval_clean_benchmark.py`:

- Report chỉ có ba ngưỡng: bảng độ nhạy có đúng ba cột và không lỗi.
- Hai classifier có tập ngưỡng khác nhau: ô thiếu hiển thị `—`.
- `render` không ghi `report.json`: SHA trước và sau khi chạy phải bằng nhau. Dùng `tmp_path`.

## 3. Tạo lại báo cáo Clean dev từ JSON có sẵn

- Chạy `python -m eval.run_clean_benchmark render`. **Không** chạy `compute`.
- **Lý do không chạy `compute`.** Code hiện tại tính lại sẽ chọn `easy_only` với mức tiết kiệm −3,6%. Kết quả đó mâu thuẫn với ứng viên `2_tiers` ngưỡng 0,60 đã khóa và đã PASS heldout. Lượt này không xử lý chuyện đó.
- Diff mong đợi của `eval/results/f05-clean-2domain-dev/REPORT.md` chỉ gồm:
  - Hai cột độ trễ ở Bước 2.
  - Thay đổi chữ trong tiêu đề hoặc nhãn cột của mục độ nhạy do renderer hiện tại sinh ra.
- **Điều kiện dừng:**
  - Mọi con số khác phải giữ nguyên, gồm số đúng, phí, tiết kiệm, ngưỡng và ứng viên `2_tiers` 0,60.
  - `report.json` phải không đổi.
  - Nếu diff có thay đổi khác, khôi phục `REPORT.md`, dừng và báo cáo.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_benchmark_g3.py tests/test_eval_clean_benchmark.py -v
.\.venv\Scripts\python.exe scripts/check_local.py --only lint,tests
```

## Giới hạn

- Không gọi provider. Không chạy `compute`, `answers`, `label`, `all`, `heldout-regression`, `b2`, `b3-*` hoặc `run_benchmark_g3_live`.
- Không sửa dữ liệu gốc, manifest hoặc file lock. Không sửa `eval/results/f05-clean-2domain-heldout/`.
- Working tree đang có thay đổi G3 metrics (UI, API, `src/config.py`, `src/services/evaluation_g3.py`) và thay đổi F03 không thuộc lượt này. Không đụng vào các file đó. Chỉ sửa:
  - `eval/run_benchmark_g3.py`
  - `eval/run_clean_benchmark.py`
  - `tests/test_benchmark_g3.py`
  - `tests/test_eval_clean_benchmark.py`
  - `eval/results/f05-g3-benchmark/{REPORT.md,b1-replay.json,b1-cost-quality.csv,b1-cost-quality.png}`
  - `eval/results/f05-clean-2domain-dev/REPORT.md`
- Không stage, commit hoặc push.

## Bàn giao

Gửi lại:

1. Bảng B1 mới, có cột Model và dòng `Fixed-cheap (oss120)`, kèm model ID đầy đủ.
2. Đoạn giải thích các ca 429 sau khi sửa.
3. Diff đầy đủ của `eval/results/f05-clean-2domain-dev/REPORT.md`.
4. SHA-256 của `report.json` trước và sau khi chạy `render`.
5. Lệnh đã chạy, kết quả pytest và check_local.
6. Bước nào chưa xác minh được.
