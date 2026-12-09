# Prompt Codex: Đưa benchmark G3 và sửa độ trễ lên nhánh mới từ develop

## Bối cảnh

Checkout gốc `C:\Users\FPT\OneDrive\Documents\Code\P-135` đang ở `feature/f04-classifier-cost`. Nhánh này chậm `origin/develop` 278 commit và có nhiều thay đổi chưa commit của các luồng khác. Toàn bộ benchmark G3 nằm trong checkout này nhưng **git chưa theo dõi**, nên chưa có trên remote. Hai lượt sửa độ trễ p50/p95 vừa xong cũng ở đây và đã được review đạt (`benchmark-latency-codex-prompt.md`, `benchmark-latency-followup-codex-prompt.md`).

Mục tiêu: tạo nhánh `eval/g3-benchmark` từ `origin/develop`, đưa đúng các file G3 và phần sửa độ trễ vào, xác minh lại trên nền develop, rồi mở PR vào `develop`. **Không merge.** PR kết quả eval phải chờ Claude review.

Đọc `AGENTS.md`, `CLAUDE.md` và `specs/006-f05-evaluation-optimization/benchmark-g3-plan.md` trước khi làm.

## Quy tắc với checkout gốc

- **Chỉ đọc** checkout gốc. Không `checkout`, `stash`, `reset`, `clean`, `add` hay `commit` ở đó. Các thay đổi chưa commit của F03 và G3 metrics phải giữ nguyên.
- Làm trong worktree mới:

```powershell
git fetch origin
git worktree add -b eval/g3-benchmark .worktrees/g3-benchmark origin/develop
```

- **Không tạo junction `.venv`** trong worktree. Ngày 03/12, việc xóa một worktree có junction đã làm hỏng venv gốc. Gọi Python bằng đường dẫn tuyệt đối `C:\Users\FPT\OneDrive\Documents\Code\P-135\.venv\Scripts\python.exe` và đặt thư mục làm việc là worktree.

## 1. Chép nguyên các file chưa có trên develop

Chép byte-for-byte từ checkout gốc sang worktree. Đã kiểm tra: các file này chưa có trên `origin/develop`. Các module chúng import đều đã có trên develop và giống bản ở checkout gốc, gồm:

- `eval/outcomes.py`, `eval/pilot_data.py`, `eval/run_heldout_e2e.py`, `eval/run_route_quality.py`
- `eval/results/f05-heldout-e2e/`
- dữ liệu dev Clean v1

File cần chép:

- `eval/run_benchmark_g3.py`
- `eval/run_benchmark_g3_live.py`
- `eval/export_routerbench_g3.py`
- `eval/datasets/g3_heldout_v1/cases.jsonl`
- `eval/results/f05-g3-benchmark/`: toàn bộ thư mục, **trừ** `b1-replay.json`, `b1-cost-quality.csv`, `b1-cost-quality.png`. Ba file này sẽ được tạo lại ở bước 3.
- `eval/results/f05-public-benchmark-smoke/` (`REPORT.md`, `manifest.json`)
- `specs/006-f05-evaluation-optimization/benchmark-g3-plan.md`
- `tests/test_benchmark_g3.py`

Các file sau **phải giữ nguyên byte**, không chạy lại `b2`, `b3-fit` hoặc `b3-freeze`:

- `b2-manifest.json`, `b2-router-lock.json`, `b2-replay.json`
- `b3-router-lock.json`, `b3-heldout-manifest.json`

Lý do: `b3-heldout-manifest.json` ghi SHA của `b3-router-lock.json`, và cả `b3-report` lẫn runner live đều dừng nếu SHA không khớp. So SHA-256 các file đã chép với bản gốc và ghi vào phần bàn giao.

### 1b. Giữ byte qua Git bằng `.gitattributes`

Máy này đặt `core.autocrlf=true` ở mức system, nên chép đúng byte vẫn chưa đủ: Git có thể đổi byte khi đưa file vào index hoặc khi checkout. Claude đã kiểm tra:

| File | Byte trên đĩa | SHA đang được ghim | Kiểm tra ở |
| --- | --- | --- | --- |
| `b3-router-lock.json` | CRLF | `559a7c05…`, là SHA của bản CRLF | `b3-heldout-manifest.json` → `run_benchmark_g3.py` `b3-report` và `run_benchmark_g3_live.py:132` |
| `g3_heldout_v1/cases.jsonl` | LF | `ac5737b7…`, là SHA của bản LF | như trên |
| `b2-manifest.json`, `b2-router-lock.json`, `b2-replay.json`, `b3-heldout-manifest.json` | CRLF | chưa có code nào kiểm tra, nhưng cần giữ nguyên byte cho nhất quán | — |

Trên develop, `.gitattributes` đã có quy ước cho đúng trường hợp này: `text eol=lf` cho dataset và `-text whitespace=cr-at-eol` cho file kết quả bị ghim SHA. Thêm các dòng sau vào cuối `.gitattributes` của worktree, ngay dưới các dòng F05 có sẵn:

```
eval/datasets/g3_heldout_v1/*.jsonl text eol=lf
eval/results/f05-g3-benchmark/b2-manifest.json -text whitespace=cr-at-eol
eval/results/f05-g3-benchmark/b2-router-lock.json -text whitespace=cr-at-eol
eval/results/f05-g3-benchmark/b2-replay.json -text whitespace=cr-at-eol
eval/results/f05-g3-benchmark/b3-router-lock.json -text whitespace=cr-at-eol
eval/results/f05-g3-benchmark/b3-heldout-manifest.json -text whitespace=cr-at-eol
```

- Phải commit hoặc ít nhất `git add` `.gitattributes` **trước khi** `git add` các file trên, vì Git áp thuộc tính tại lúc đưa file vào index.
- Không đổi thuộc tính của file nào đã có trên develop.
- Sau khi commit và **trước khi push**, kiểm tra ba lớp:
  1. **Nội dung đã commit.** Hash `git cat-file blob HEAD:<path>` phải bằng SHA ghim, với 6 file ở bảng trên. Với các file B2, so với SHA của bản gốc.
  2. **Checkout mới.** Chạy `git worktree add --detach <thư mục tạm ngoài repo> eval/g3-benchmark`, tính lại SHA của 6 file. Chạy thêm một đoạn Python gọi `file_sha` của `run_benchmark_g3` để so `b3-heldout-manifest.json` (`dataset_sha256`, `router_lock_sha256`) với file trong checkout đó. Phải khớp. Sau đó gỡ worktree tạm bằng `git worktree remove`.
  3. **Thuộc tính.** `git ls-files --eol` của 6 file phải cho thấy `cases.jsonl` là `i/lf w/lf attr/text eol=lf`, và các file B2/B3 là `-text` với `i/crlf w/crlf`.
- Nếu một trong ba lớp không khớp, dừng trước khi push và báo cáo.

**Ghi chú provenance, không sửa file.** `training_provenance` trong `b3-router-lock.json` ghi SHA bản CRLF của ba file `answers_*`/`judge_reviews.jsonl` trong `f05-clean-2domain-dev/`. Trên develop, ba file này được lưu LF trong index, nên checkout trên Linux sẽ cho SHA khác. Hiện không có code nào kiểm tra trường này. Ghi một câu vào phần "Chạy lại" của REPORT.md G3 và vào mô tả PR. Không thêm thuộc tính cho ba file đó trong PR này.

## 2. Áp lại phần sửa vào các file develop đã đổi

Các file dưới đây trên develop **khác** bản ở checkout gốc. **Không chép đè cả file.** Chỉ áp lại đúng phần thay đổi.

**`eval/run_clean_benchmark.py`.** Develop đã đổi 464 dòng ở các phần answers, judge và cost. Áp lại ba thay đổi:

1. Bảng Bước 2 của `render_markdown_report()` có hai cột `p50 / p95 end-to-end (ms)` (lấy từ `report["strategies"][key]`) và `p50 / p95 classifier (ms)` (lấy từ `report["labels"][key]`, hiển thị `—` khi không có).
2. Bảng độ nhạy chỉ hiển thị các ngưỡng có trong `report["threshold_sensitivity"]`, xếp theo thứ tự `THRESHOLDS`. Ô thiếu hiển thị `—`.
3. Thêm subcommand `render` đọc `report.json` trong `--output-dir` và chỉ ghi `REPORT.md`. Thêm một dòng mô tả `render` vào docstring đầu file.

Xem diff gốc bằng `git -C <checkout gốc> diff -- eval/run_clean_benchmark.py`.

**`tests/test_eval_clean_benchmark.py`.** Chuyển bốn test mới sang file trên develop:

- `test_step_two_displays_end_to_end_and_classifier_latency`
- `test_sensitivity_renders_only_the_three_saved_thresholds`
- `test_sensitivity_displays_missing_classifier_threshold`
- `test_render_writes_only_markdown_from_saved_report`

Chuyển cả fixture `sensitivity_report` đi kèm. Sửa cho khớp với API trên develop nếu cần, nhưng không làm yếu assert.

**`specs/006-f05-evaluation-optimization/plan.md`.** Develop đã thêm 34 dòng so với checkout gốc. Thêm hai mục `## Pilot benchmark công khai với ngân sách giới hạn` (gồm ba mục con) và `## Benchmark G3 theo phản hồi mentor` từ checkout gốc, không xóa nội dung mới của develop. Các anchor sau phải vẫn dẫn đúng:

- `plan.md#pilot-benchmark-công-khai-với-ngân-sách-giới-hạn`, dùng trong smoke `REPORT.md`
- `plan.md#cấu-hình-đã-chốt-cho-benchmark-công-khai`, dùng trong `benchmark-g3-plan.md`

**`eval/results/f05-clean-2domain-dev/REPORT.md`.** Không chép. Tạo lại ở bước 3.

## 3. Xác minh trên nền develop và tạo lại kết quả

Tất cả các lệnh dưới đây đều offline, 0 USD.

**Clean dev.** Chạy `python -m eval.run_clean_benchmark render` trong worktree.

- `8ae77413…` là SHA của bản CRLF trên Windows. Vì vậy hãy so SHA của `report.json` **trước và sau** `render` trên cùng worktree, không so với số này. `git status` cũng không được báo `report.json` thay đổi.
- `REPORT.md` mới phải có cùng nội dung với `eval/results/f05-clean-2domain-dev/REPORT.md` trong checkout gốc, tức bản đã review. So sau khi chuẩn hóa xuống dòng về LF.
- Nếu khác, dừng và gửi diff.

**B1.** Chạy `python -m eval.run_benchmark_g3 b1` để ghi lại `b1-replay.json`, CSV và PNG. Lượt chạy cần matplotlib, nhưng `.venv` không có matplotlib và scikit-learn.

- Tạo venv riêng **ngoài repo** (ví dụ `%TEMP%\p135-g3-venv`), cài `requirements.txt` cùng `matplotlib==3.11.2` và `scikit-learn==1.9.1` theo REPORT.md.
- **Không** thêm hai gói này vào `requirements.txt`.

So với `b1-replay.json` trong checkout gốc:

- `plot_case_ids` phải giống hệt.
- Mọi khối `all`, `plot`, `fallback`, `without_fallback` và `fallback_reasons` của 15 chiến lược phải giống hệt.
- Chỉ `code_base_sha` và `runner_sha256` được phép khác.
- Nếu có khác biệt nào khác, dừng và báo cáo.

**Provenance.** `b2-manifest.json` và `b3-router-lock.json` ghi `code_base_sha` là `87e7b06…`. Commit này chỉ có ở máy local và chưa có trên remote. Ghi rõ điều này trong phần "Chạy lại" của `eval/results/f05-g3-benchmark/REPORT.md` và trong mô tả PR. Nêu luôn rằng B2 và B3 được giữ nguyên byte, không chạy lại. Không sửa nội dung hai file đó.

**Test.** Test phải pass trong `.venv` không có matplotlib và scikit-learn, vì CI dùng Python 3.11 với `requirements.txt`. Nếu có test cần scikit-learn, dùng `pytest.importorskip`.

```powershell
C:\Users\FPT\OneDrive\Documents\Code\P-135\.venv\Scripts\python.exe -m pytest tests/test_benchmark_g3.py tests/test_eval_clean_benchmark.py -v
C:\Users\FPT\OneDrive\Documents\Code\P-135\.venv\Scripts\python.exe scripts/check_local.py --only lint,tests
```

## 4. Commit, push và mở PR

- Dùng commit tiếng Việt, chia hai hoặc ba commit hợp lý, ví dụ: (a) runner G3, dữ liệu và spec; (b) p50/p95 end-to-end cho B1 và Clean dev; (c) kết quả B1 tạo lại.
- Kiểm tra `git status` trước mỗi commit: chỉ có file trong danh sách dưới đây.
- Push `eval/g3-benchmark` và mở PR vào `develop`. Mô tả PR gồm:
  - Phạm vi (B1, B2, B3 đã khóa nhưng chưa chạy live, smoke B4).
  - Bảng B1.
  - Các SHA đã đối chiếu.
  - Ghi chú provenance `87e7b06`.
  - Lệnh đã chạy và kết quả test.
  - Những gì chưa xác minh.
- **Không merge.** Không dùng `--admin`.

## Ngoài phạm vi, không đưa vào PR này

- G3 metrics UI/API: `src/services/evaluation_g3.py`, `src/api/evaluations.py`, `src/config.py`, `client/src/app/evaluations/*`, `client/src/lib/evaluations.ts`, `tests/test_api/test_evaluations.py` và đoạn thêm vào `specs/006-…/spec.md`. Phần này sẽ làm PR riêng sau.
- Mọi thay đổi F03/policies (`activation.py`, `admin_policy.py`, `f03_evidence.py`, `policy.py`, `policies-panel.tsx`, `f03Api.ts`, `docs/Contracts.md`, `specs/004…`, `specs/009…`) và các file prompt hoặc review ở gốc repo.
- Không gọi provider, không chạy `compute`, `b2`, `b3-*` hoặc `run_benchmark_g3_live`.

## Danh sách file được phép trong PR

```
.gitattributes   (chỉ thêm 6 dòng ở mục 1b)
eval/run_benchmark_g3.py
eval/run_benchmark_g3_live.py
eval/export_routerbench_g3.py
eval/run_clean_benchmark.py
eval/datasets/g3_heldout_v1/cases.jsonl
eval/results/f05-g3-benchmark/**
eval/results/f05-public-benchmark-smoke/**
eval/results/f05-clean-2domain-dev/REPORT.md
specs/006-f05-evaluation-optimization/benchmark-g3-plan.md
specs/006-f05-evaluation-optimization/plan.md
tests/test_benchmark_g3.py
tests/test_eval_clean_benchmark.py
```

## Bàn giao

Gửi lại:

1. Link PR và SHA commit.
2. Bảng SHA-256 của các file đã chép byte-for-byte, gồm bản gốc, blob đã commit và checkout mới, cùng kết quả `git ls-files --eol`.
3. Kết quả đối chiếu `render` của Clean dev và đối chiếu số liệu B1.
4. Diff của `plan.md` so với `origin/develop`.
5. Lệnh đã chạy, kết quả pytest và check_local.
6. Đường dẫn worktree, để Claude review trước khi dọn.
