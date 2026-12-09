# Prompt giao Claude Code: đưa test benchmark vào bộ kiểm tra local và đo coverage

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh.

Mentor review 07/12 ghi hai thiếu sót:

- Test của bộ chạy benchmark Jev (`eval/test_jev_public_benchmark.py`) nằm ngoài bộ kiểm tra chuẩn, nên có thể hỏng mà không ai biết.
- Repo không đo coverage, nên không có con số nào để đưa vào hồ sơ nghiệm thu.

**Hiện trạng CI:** GitHub Actions của repo không chạy vì tài khoản chưa bật billing. Nhóm kiểm bằng `scripts/check_local.py` trên máy rồi merge tay. Vì vậy việc này làm ở `check_local.py`, không làm ở GitHub Actions. File `.github/workflows/ci.yml` chỉ gọi `check_local.py`, nên khi Actions chạy lại nó sẽ tự có các thay đổi này mà không cần sửa workflow.

Bạn là người triển khai: sửa cấu hình, sửa tài liệu và mở một PR vào `develop`.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md` và `CONTRIBUTING.md`. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c chore/eval-tests-coverage origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree bằng `git worktree add .worktrees/eval-tests-coverage -b chore/eval-tests-coverage origin/develop`. Trên Windows, không tạo junction `.venv` hay `client\node_modules` trong worktree.
3. Nếu trên GitHub có PR mở khác đang sửa `scripts/check_local.py`, `pytest.ini` hoặc `requirements.txt`, nêu ra trước khi sửa.

## Bối cảnh

Số dòng theo `origin/develop` tại `9de804d`; tìm lại theo tên nếu đã lệch.

- `pytest.ini` đặt `testpaths = tests`.
- `scripts/check_local.py` có các bước `secrets`, `lint`, `docs`, `tests`, `eval-gate`, `audit`, `frontend`. Bước `tests` (`step_tests`, dòng 283) chạy `python -m pytest tests -q -p no:cacheprovider` trong một bản sao sạch của repo (`make_clean_copy`).
- Ngoài `tests/` có hai file test: `eval/test_jev_public_benchmark.py` (mentor nêu tên) và `eval/test_public_router_benchmark.py` (cùng tình trạng). Không file nào nằm trong bước `tests`.
- `requirements.txt` có `pytest` và `pytest-asyncio`, chưa có `pytest-cov`.
- `CONTRIBUTING.md:36` mô tả các bước của `check_local.py`.

## Việc cần làm

### 1. Đưa hai file test trong `eval/` vào bước `tests`

- Trước tiên chạy riêng hai file trên `origin/develop` và ghi kết quả. Xác nhận chúng không gọi mạng, không cần API key, không cần Docker và không ghi đè file trong `eval/results/`.
- Nếu một test cần mạng, key hoặc Docker: không ép nó vào bước `tests`. Đánh dấu bỏ qua có điều kiện với lý do rõ ràng, hoặc để nguyên bên ngoài, và nêu tên test trong báo cáo.
- Nếu một test đang đỏ trên `develop`: không sửa code sản phẩm hay bộ chạy benchmark để nó xanh. Báo lại tên test, thông báo lỗi và dừng phần này để người phụ trách eval quyết định.
- Cách đưa vào: sửa `step_tests` để chạy cả `tests` lẫn hai file này. Cập nhật `pytest.ini` để lệnh `pytest` trần cũng thu thập chúng, miễn là không kéo theo các file `run_*.py` trong `eval/`.
- Lệnh `python -m pytest tests/ -v` mà tài liệu đang hướng dẫn vẫn phải chạy được như cũ.

### 2. Đo coverage cho `src/`

- Thêm `pytest-cov` vào `requirements.txt`, theo cùng kiểu ghim phiên bản với các dòng bên cạnh.
- Bước `tests` chạy thêm `--cov=src --cov-report=term --cov-report=xml`. Dòng tổng coverage phải hiện trong kết quả của `check_local.py`.
- Vì test chạy trong bản sao sạch, đưa file `coverage.xml` ra một đường dẫn cố định ở gốc repo sau khi chạy.
- Thêm `coverage.xml`, `.coverage` và `htmlcov/` vào `.gitignore` nếu chưa có.
- **Không** đặt ngưỡng chặn (`--cov-fail-under`) trong PR này. Mục tiêu là có con số trước; ngưỡng do nhóm quyết sau khi thấy số.
- Đo thời gian bước `tests` trước và sau khi bật coverage và ghi vào báo cáo.

### 3. Phạm vi không đổi

- Không sửa `.github/workflows/ci.yml` và không tìm cách làm GitHub Actions chạy lại.
- Không bỏ, nới hay đổi thứ tự bước nào của `check_local.py`.
- Không sửa code trong `src/` và không sửa bộ chạy benchmark trong `eval/`.
- Không chạy benchmark live, không gọi provider hay Jev.
- Không thêm Playwright, test khói trực tuyến hay việc báo SHA bản build ở `/health`. Nếu thấy nên làm, nêu thành đề xuất trong báo cáo.

### 4. Tài liệu

- `CONTRIBUTING.md`: cập nhật mô tả bước `tests` (gồm test trong `eval/` và coverage) và nơi xem báo cáo coverage. Nếu file đang viết như thể CI luôn chạy, thêm một câu nêu đúng hiện trạng: `check_local.py` trên máy là cổng kiểm trước khi merge.
- `CLAUDE.md`: nếu mục "Lệnh hay dùng" hay "Mock-first" có câu nào không còn đúng sau thay đổi thì sửa cho khớp.
- Không sửa `README.md` (một PR tài liệu khác đang sửa file này). Con số coverage ghi trong mô tả PR.

## Test

- Nếu repo đã có test cho `scripts/check_local.py` (tìm trong `tests/`), cập nhật hoặc thêm ca kiểm rằng bước `tests` gọi pytest với đủ đường dẫn mới và cờ coverage.
- Không có test sẵn cho script thì không cần dựng bộ test mới; chứng minh bằng kết quả chạy thật ở mục dưới.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`). Cài lại phụ thuộc sau khi sửa `requirements.txt`.

```
python -m pytest eval/test_jev_public_benchmark.py eval/test_public_router_benchmark.py -v --tb=short
python -m pytest tests/ -v --tb=short
python scripts/check_local.py --only tests
python scripts/check_local.py
```

- Lần đầu trên máy, chạy `python scripts/check_local.py --infra` để bật PostgreSQL/Redis và tạo database test (xem `CONTRIBUTING.md`). Test PostgreSQL phải chạy thật, không skip: coverage đo khi thiếu các test này sẽ thấp giả.
- Xác nhận sau khi chạy: `coverage.xml` xuất hiện đúng chỗ, `git status` không có file rác mới, và số test thu thập được bằng số cũ cộng số test trong hai file `eval/`.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: hai thiếu sót mentor nêu, thay đổi ở `check_local.py`, số test trước và sau, tổng coverage đo được cùng ba module thấp nhất, thời gian chạy trước và sau, và nguyên phần tóm tắt cuối của `check_local.py`.
- Không có CI kiểm PR này. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Kết quả chạy riêng hai file test `eval/` trên `develop` trước khi sửa.
- Tổng coverage của `src/` và các module dưới 60%; số test PostgreSQL đã chạy và bị skip khi đo.
- Số passed, skipped, failed thực tế của từng lệnh; thời gian bước `tests` trước và sau.
- Test nào phải để ngoài bước `tests` và vì sao.
- Đề xuất ngưỡng coverage và các việc tiếp theo, nếu có.
- Mọi chỗ bạn phải tự quyết.
