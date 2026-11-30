# Đóng góp cho AI20K Agent Template

Cảm ơn bạn đã quan tâm. Repo này gồm hai phần với quy trình review khác nhau:

| Phần | Đường dẫn | Ai duyệt |
|------|-----------|----------|
| Code template | `src/`, `tests/`, `scripts/`, Dockerfile… | Maintainer bất kỳ |
| **Technical Book** | `docs/guide/**` | **Bắt buộc** @AI20K-Build-Phase/book-maintainers |

## Technical Book — lưu ý quan trọng

Thư mục `docs/guide/` là **nguồn** của Technical Book đăng tại
[phoenix.note.transformerlabs.ai/technical-book](https://phoenix.note.transformerlabs.ai/technical-book).
Nội dung được merge vào `main` sẽ đồng bộ lên trang đó.

Vì vậy mọi PR đụng vào `docs/guide/**` đều cần review của
[@AI20K-Build-Phase/book-maintainers](https://github.com/orgs/AI20K-Build-Phase/teams/book-maintainers)
— xem [`.github/CODEOWNERS`](.github/CODEOWNERS). GitHub tự gán reviewer, bạn
không cần làm gì thêm.

Khi sửa nội dung sách, mô tả rõ trong PR: **chương nào**, **sửa gì**, và **vì sao**.

## Quy trình

1. Fork repo, tạo nhánh từ `main`: `git checkout -b docs/sua-chuong-04`
2. Commit theo [Conventional Commits](https://www.conventionalcommits.org/):
   `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`
3. Chạy kiểm tra trước khi push — cùng lệnh CI dùng (xem mục dưới):
   ```bash
   python scripts/check_local.py
   ```
4. Mở PR vào `develop` (code P-135) hoặc `main` (Technical Book). CI (`.github/workflows/ci.yml`) phải xanh.

## Kiểm tra trên máy local trước khi push

`scripts/check_local.py` chạy đúng các bước của CI: quét secret, `ruff`, kiểm tra docs,
`pytest` (kể cả `tests/postgres`), cổng regression F05 trên fixture, audit phụ thuộc và mã (`pip-audit`,
`npm audit`, `bandit`) và lint/build/test frontend.
Backend test chạy trong bản sao tạm của các file git sẽ checkout, nên `.env` của bạn (key thật,
database dev) không bị đọc. Chỉ `P135_TEST_POSTGRES_URL` được lấy từ `.env`.

Cài đặt một lần:

1. `pip install -r requirements.txt -r requirements-security.txt` và `npm --prefix client ci`.
2. Docker: dùng Docker native, hoặc Docker Engine trong WSL2 trên Windows — script tự gọi
   `wsl docker` khi Windows không có lệnh `docker`, và giữ WSL không tự tắt trong lúc chạy.
3. Trong `.env`, đặt `P135_TEST_POSTGRES_URL` tới một database **riêng cho test** (xem `.env.example`).

```bash
python scripts/check_local.py --infra          # lần đầu: bật Postgres/Redis, tạo database test
python scripts/check_local.py                  # mọi bước
python scripts/check_local.py --only lint,tests
python scripts/check_local.py --skip frontend
```

Sau khi chạy stack (local hoặc server), kiểm tra nhanh bằng smoke test:

```bash
python scripts/smoke_test.py --base-url http://127.0.0.1:8000
# Kiểm tra cả đăng nhập — truyền mật khẩu qua biến môi trường, không qua tham số:
SMOKE_ADMIN_EMAIL=admin@example.com SMOKE_ADMIN_PASSWORD=... python scripts/smoke_test.py
```

## Không commit thông tin bí mật

Repo này là **public**. Tuyệt đối không commit API key, token, hay credential —
kể cả trong `.env.example`, comment, hay file docs.

- `.env.example` chỉ chứa **placeholder** (ví dụ `your-api-key-here`).
- Giá trị thật đặt trong `.env` — file này đã nằm trong `.gitignore`.
- Nếu lỡ commit, đọc [SECURITY.md](SECURITY.md): key coi như đã lộ và **phải
  được xoay (rotate)**, xoá commit thôi là chưa đủ.

## Báo lỗi

Mở [issue](https://github.com/AI20K-Build-Phase/starter-code-template/issues) kèm:
môi trường (OS, Python version), các bước tái hiện, log lỗi.

Lỗ hổng bảo mật thì **không** mở issue công khai — làm theo [SECURITY.md](SECURITY.md).

## Quy tắc ứng xử

Tham gia repo này đồng nghĩa với việc bạn đồng ý tuân thủ
[Quy tắc ứng xử](CODE_OF_CONDUCT.md).
