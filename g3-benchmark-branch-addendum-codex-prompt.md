# Prompt Codex — Phụ lục cho `g3-benchmark-branch-codex-prompt.md`

Claude đã review worktree `.worktrees/g3-benchmark` (nền `dde245f`).

**Đã đạt:**

- 6 dòng mới trong `.gitattributes`.
- Diff `plan.md` chỉ thêm hai mục ở cuối file, nên các anchor vẫn dẫn đúng.
- Trong `run_clean_benchmark.py`, ba thay đổi đã được áp lại đúng trên bản develop: hai cột độ trễ, ngưỡng đã lưu và `render`.
- 4 test đã được chuyển sang file test của develop.

Tiếp tục theo prompt gốc, có thêm hai điểm dưới đây.

## 1. Không hiện bảng trống "Cắt đầu ra và độ ổn định"

Renderer trên develop luôn in tiêu đề và header của mục `## Cắt đầu ra và độ ổn định` (khoảng dòng 1904–1913), kể cả khi report không có `dev_generator_diagnostics`. Vì vậy, khi render `report.json` ngày 29/11, báo cáo có một bảng không có dòng nào. Đây là cùng loại lỗi với bảng ngưỡng đã sửa: renderer phải hiển thị đúng dữ liệu mà report có.

- Chỉ in cả mục, gồm tiêu đề, header và các dòng, khi `report.get("dev_generator_diagnostics")` có ít nhất một phần tử. Không đổi định dạng của các dòng khi có dữ liệu.
- Thêm test vào `tests/test_eval_clean_benchmark.py`:
  - Report không có khóa này hoặc có `{}` thì không có chuỗi `Cắt đầu ra và độ ổn định`.
  - Report có một model thì vẫn in đúng dòng như hiện tại.
- Chạy lại `python -m eval.run_clean_benchmark render`. Sau khi chuẩn hóa xuống dòng về LF, `REPORT.md` phải **trùng hoàn toàn** với bản đã review trong checkout gốc. SHA của `report.json` trước và sau phải bằng nhau. Nếu khác, dừng và gửi diff.

## 2. Lỗi pip đọc `requirements.txt` bằng cp1252

`requirements.txt` có chú thích tiếng Việt UTF-8, nên pip trên Windows đọc theo cp1252 thì lỗi. Tạo venv riêng ngoài repo và cài với UTF-8 mode:

```powershell
$env:PYTHONUTF8 = "1"
python -m venv $env:TEMP\p135-g3-venv
& $env:TEMP\p135-g3-venv\Scripts\python.exe -m pip install -r requirements.txt matplotlib==3.11.2 scikit-learn==1.9.1
```

- Không sửa `requirements.txt` và không cài thêm gói vào `.venv` gốc.
- Nếu pip vẫn lỗi vì lý do khác, dừng và báo cáo nguyên văn lỗi.
- Dùng venv này **chỉ** để chạy `python -m eval.run_benchmark_g3 b1`.
- pytest và `check_local` vẫn chạy bằng `.venv` gốc, để chứng minh test không cần matplotlib hay scikit-learn.

Sau khi chạy B1, đối chiếu số liệu theo điều kiện dừng ở mục 3 của prompt gốc. Sau đó làm tiếp các bước còn lại:

- pytest và check_local
- commit, với `.gitattributes` được add trước các file B2/B3
- kiểm tra SHA ba lớp
- push và mở PR, **không merge**
