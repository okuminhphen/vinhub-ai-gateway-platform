# Prompt giao Claude Code: đồng bộ `develop` vào ba nhánh PR #136, #137, #138 và chạy lại kiểm tra

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy đã tạo ba PR. Prompt tự đủ ngữ cảnh.

**Đây là vòng ghép thứ hai.** Vòng đầu (ghép `5325151`, lúc 20:00 ngày 08/12) đã làm đúng và đã được kiểm lại. Sau đó, lúc 21:37, `develop` nhận thêm PR #139 (dọn tài liệu triển khai, viết lại nhiều dòng của `CLAUDE.md`) và PR #140 (sửa các test đỏ sẵn của `develop`), hiện ở `b1de657`. Cả ba nhánh lại xung đột với `develop` ở đúng một file là `CLAUDE.md`.

Ba PR xếp chồng đã được review và phần code không có lỗi cần sửa. Việc của bạn là đưa `develop` vào ba nhánh, chạy lại bộ kiểm tra trên bản đã ghép, và báo kết quả. Bạn không sửa code sản phẩm trong lượt này.

| PR | Nhánh | Đích hiện tại | Head lúc review |
|---|---|---|---|
| #136 | `fix/f01-jev-pii-mask` | `develop` | `ff6bb6b` |
| #137 | `fix/f01-no-route-message` | `fix/f01-jev-pii-mask` | `732ccac` |
| #138 | `fix/f01-routing-reason` | `fix/f01-no-route-message` | `fee264e` |

Làm xong thì báo ngay để người phụ trách merge trong cùng buổi, trước khi `develop` đi tiếp lần nữa.

## Giới hạn

Các giới hạn này có để ba PR giữ nguyên nội dung đã review và để mọi bước đều lùi lại được.

- Chỉ dùng `git merge`. Không `rebase`, không `reset --hard`, không `commit --amend`, không force push dưới mọi dạng (kể cả `--force-with-lease`). Rebase làm đổi lịch sử của nhánh dưới và buộc force push cả ba nhánh.
- Không dùng `--no-verify`. Hook ghi log vào `.ai-log/` và hook `pre-push` phải chạy bình thường.
- Không sửa file nào ngoài `CLAUDE.md`, và ở `CLAUDE.md` chỉ gỡ đúng đoạn xung đột mô tả bên dưới. Không sửa lỗi lint, test đỏ hay tài liệu khác, kể cả khi thấy cách sửa rõ ràng: ghi vào báo cáo.
- Không đụng tới thay đổi chưa commit, file chưa theo dõi hay stash có sẵn trên máy. Không `git clean`, không `git stash drop`, không xóa nhánh.
- Không đổi đích PR, không merge PR, không đóng PR, không bật auto-merge. Ba việc đó do người phụ trách làm sau khi đọc báo cáo của bạn.
- Hỏi người dùng trước mỗi lần push.

## Bước 0: ghi lại hiện trạng

1. Chạy `git fetch origin`, `git status`, `git worktree list` và `git stash list`. Ghi lại kết quả.
2. Với từng nhánh trong ba nhánh, so `git rev-parse <nhánh>` với `git rev-parse origin/<nhánh>`.
   - Hai giá trị bằng nhau và bằng head trong bảng trên: tiếp tục.
   - Khác nhau, hoặc nhánh có thay đổi chưa commit: dừng, báo người dùng đúng sự khác biệt, đợi quyết định.
3. Ghi `git rev-parse origin/develop`. Prompt này viết khi `develop` ở `b1de657`. Nếu `develop` đã đi tiếp, vẫn ghép bản mới nhất, nhưng kết quả ghép có thể khác mô tả bên dưới.
4. Nhánh nào đang được checkout trong một worktree thì làm việc với nhánh đó ngay trong worktree ấy. Không tạo worktree mới cho ba nhánh này và không tạo junction `.venv` hay `client\node_modules`.

Ba head ghi ở bước này là điểm quay về. Trước khi push, mọi lượt ghép đều hủy được bằng `git merge --abort` (đang ghép dở) hoặc bằng cách báo người dùng (đã commit nhưng chưa push).

## Bước 1: ghép `develop` vào `fix/f01-jev-pii-mask`

1. Chuyển sang nhánh rồi chạy `git merge origin/develop`.
2. Kết quả mong đợi: `README.md` và `tests/postgres/test_active_policy_gateway.py` tự ghép; chỉ `CLAUDE.md` báo xung đột.
3. Nếu có file khác báo xung đột: chạy `git merge --abort`, dừng và báo tên file. Không tự chọn bên.
4. Gỡ `CLAUDE.md`. Đoạn xung đột nằm trong mục "Current Invariants" và gồm hai dòng liền nhau, "Egress và PII" và "Policy production (F03/F05)". PR #139 đã viết lại dòng "Policy production", nên phía `develop` mới là bản đúng của dòng đó:
   - Lấy **toàn bộ phía `develop`** của đoạn xung đột (cả hai dòng).
   - Trong dòng "Egress và PII" vừa lấy, đổi `kể cả classifier, fallback và eval live` thành `kể cả Jev, classifier, fallback và eval live`. Đây là thay đổi duy nhất của PR #136 ở file này.
   - Xóa toàn bộ phía nhánh PR của đoạn xung đột và ba dòng đánh dấu `<<<<<<<`, `=======`, `>>>>>>>`. Dòng "Policy production" phía nhánh PR (bản nói về "bằng chứng hồi quy F05 đạt") là bản cũ, không giữ.
   - Các phần khác của `CLAUDE.md` Git đã tự ghép theo `develop`, không sửa tay.

5. Kiểm trước khi commit:
   - `git diff origin/develop -- CLAUDE.md` chỉ khác đúng một dòng, và khác biệt duy nhất là thêm `Jev, `.
   - `git diff --check` không báo gì, và không còn dấu `<<<<<<<` hay `>>>>>>>` trong file nào đã theo dõi.
6. `git add CLAUDE.md` rồi `git commit` với thông điệp `merge: đồng bộ develop vào fix/f01-jev-pii-mask`. Chưa push.

## Bước 2: kéo lên hai nhánh trên

1. Chuyển sang `fix/f01-no-route-message`, chạy `git merge fix/f01-jev-pii-mask`. Thông điệp: `merge: đồng bộ fix/f01-jev-pii-mask vào fix/f01-no-route-message`.
2. Chuyển sang `fix/f01-routing-reason`, chạy `git merge fix/f01-no-route-message`. Thông điệp theo cùng mẫu.
3. Cả hai lượt này được mô phỏng trước là ghép sạch, không xung đột. Nếu lượt nào báo xung đột: `git merge --abort`, dừng và báo.
4. Đối chiếu sau khi ghép. Phạm vi của từng PR không được đổi:
   - `git diff --stat origin/develop <nhánh>` phải ra đúng: #136 `9 files changed, 249 insertions(+), 10 deletions(-)`; #137 `21 files changed, 644 insertions(+), 21 deletions(-)`; #138 `27 files changed, 963 insertions(+), 26 deletions(-)`.
   - `git diff --name-only fix/f01-jev-pii-mask fix/f01-no-route-message` và `git diff --name-only fix/f01-no-route-message fix/f01-routing-reason` phải giống danh sách file của PR #137 và #138 trước khi ghép. Lấy danh sách trước khi ghép bằng `git diff --name-only ff6bb6b 732ccac` và `git diff --name-only 732ccac fee264e`.
   - Con số hoặc danh sách lệch: dừng và báo, chưa push.

## Bước 3: chạy lại kiểm tra trên bản đã ghép

PR #140 sửa `src/services/postgres_observability.py`, `tests/fixtures/f03_catalog.py` và `tests/postgres/test_active_policy_gateway.py`; PR #139 sửa `src/main.py`. Git ghép sạch không chứng minh test còn xanh, và repo không có CI (GitHub Actions chưa bật billing), nên kết quả trên máy bạn là bằng chứng duy nhất.

Kết quả mong đợi đã khác vòng đầu. PR #140 có mục đích sửa các test đỏ sẵn của `develop`, và lint trên `develop` mới đã sạch (`ruff` báo "All checks passed" cả trên `develop` lẫn trên bản ghép mô phỏng của #138). Vì vậy **lint phải xanh**, và bốn test đỏ ở vòng đầu được kỳ vọng xanh. Test nào còn đỏ thì không được mặc định là "có sẵn từ trước": phải qua bước 4.

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`). Chạy lần lượt trên từng nhánh, từ dưới lên:

```
python scripts/check_local.py
```

- Test PostgreSQL phải chạy thật, không skip. Nếu database test chưa có, chạy `python scripts/check_local.py --infra` trước.
- Mỗi PR sẽ lần lượt trở thành trạng thái của `develop`, nên cả ba nhánh đều cần kết quả riêng. Lưu nguyên phần tóm tắt cuối của từng lần chạy.
- Với mỗi test đỏ, ghi tên đầy đủ (`đường_dẫn::tên_test`) và dòng lỗi chính.

## Bước 4: chứng minh phần đỏ có sẵn từ trước

Chỉ làm bước này nếu bước 3 còn test đỏ hoặc lint đỏ. Nếu chỉ còn `secrets` đỏ vì lý do đã biết (mục dưới), bỏ qua các mục 1, 2, 3, 5.

1. Tạo một worktree chỉ đọc của `develop` **bên ngoài thư mục repo**, ví dụ `git worktree add --detach ../p135-develop-baseline origin/develop`. Đặt ngoài repo vì `check_local.py` quét cả file chưa theo dõi trong thư mục repo. Không tạo `.venv` hay junction trong worktree này.
2. Trong worktree đó, dùng Python của venv ở repo chính (đường dẫn tuyệt đối) để chạy đúng các test đã đỏ ở bước 3, cùng biến `P135_TEST_POSTGRES_URL`. Ghi kết quả từng test.
3. Phân loại từng mục đỏ:
   - Đỏ ở cả `develop` lẫn nhánh PR, cùng thông báo lỗi: có sẵn từ trước.
   - Xanh ở `develop`, đỏ ở nhánh PR: do PR hoặc do ghép với #132. **Dừng, không push**, báo tên test và lỗi.
4. Riêng từng bước:
   - **lint:** `develop` hiện không còn lỗi lint. Bất kỳ lỗi nào trên nhánh PR đều là do PR hoặc do ghép.
   - **secrets:** vòng đầu bước này đỏ trên máy bạn vì mật khẩu trong `.env` trùng mật khẩu mẫu ở hai file đã theo dõi mà PR không sửa. Đó là do cấu hình máy, không chặn merge. Lượt này chỉ cần xác nhận danh sách file bị gắn cờ vẫn đúng hai file đó; có file mới thì báo tên file. Không in nội dung dòng bị gắn cờ và không sửa `.env` hay hai file kia.
   - **audit:** vòng đầu đã đạt. Nếu đỏ, báo tên gói và mã cảnh báo.
5. Gỡ worktree bằng `git worktree remove ../p135-develop-baseline`. Không xóa thư mục bằng lệnh xóa file.

## Bước 5: push và cập nhật PR

Chỉ làm khi bước 3 và 4 không phát hiện mục đỏ nào do PR.

1. Trình người dùng: ba head mới, bảng kết quả, danh sách mục đỏ đã phân loại. Hỏi có push không.
2. Được đồng ý thì push thường, từng nhánh, từ dưới lên: `git push origin fix/f01-jev-pii-mask`, rồi hai nhánh còn lại. Push bị từ chối vì nhánh trên máy chủ đã đi tiếp thì dừng và báo, không ép.
3. Sau khi push, kiểm trên GitHub rằng PR #136 không còn báo xung đột.
4. Hỏi người dùng trước khi sửa mô tả PR. Được đồng ý thì thêm vào cuối mô tả từng PR một mục "Sau khi đồng bộ develop" gồm head mới, phần tóm tắt `check_local.py` của nhánh đó và bảng mục đỏ đã phân loại. Giữ nguyên phần mô tả cũ.

## Báo cáo bàn giao

- Head trước và sau của ba nhánh, và head của `develop` đã ghép.
- File nào xung đột ở từng lượt ghép và cách gỡ.
- Kết quả ba phép đối chiếu ở bước 2.
- Số passed, skipped, failed thực tế của `check_local.py` trên từng nhánh; số test PostgreSQL đã chạy.
- Bảng mục đỏ: tên, lỗi, kết quả trên `develop`, kết luận có sẵn hay do PR.
- Đã push nhánh nào, đã sửa mô tả PR nào.
- Lệnh nào không chạy được và lý do. Không ghi "pass" cho bước chưa chạy.

## Thứ tự merge sau đó (cho người phụ trách, không phải việc của bạn)

Merge #136 bằng "Create a merge commit", không squash. Đổi đích #137 sang `develop` rồi merge. Đổi đích #138 sang `develop` rồi merge. Squash #136 sẽ làm #137 và #138 hiện lại các commit của #136.
