# Đóng góp cho VinHub

Cảm ơn bạn đã quan tâm. Mọi thay đổi đi qua pull request vào `main` và cần CI xanh.

## Quy trình

1. Fork repo, tạo nhánh từ `main`: `git checkout -b docs/sua-chuong-04`
2. Commit theo [Conventional Commits](https://www.conventionalcommits.org/):
   `feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`
3. Chạy kiểm tra trước khi push — cùng lệnh CI dùng (xem mục dưới):
   ```bash
   python scripts/check_local.py
   ```
4. Mở PR vào `develop` (code P-135) hoặc `main` (Technical Book). Hiện GitHub Actions không chạy, nên `check_local.py` trên máy là cổng kiểm trước khi merge: dán phần tóm tắt cuối của lệnh vào mô tả PR. Khi Actions chạy lại, `.github/workflows/ci.yml` gọi cùng script này.

## Kiểm tra trên máy local trước khi push

`scripts/check_local.py` chạy đúng các bước của CI: quét secret, `ruff`, kiểm tra docs,
`pytest` (kể cả `tests/postgres` và test bộ chạy benchmark Jev `eval/test_jev_public_benchmark.py`) có đo coverage cho `src/`,
cổng regression F05 trên fixture, audit phụ thuộc và mã (`pip-audit`,
`npm audit`, `bandit`), lint/build/test frontend và kiểm tra Gateway Go trong `gateway/`.
Backend test chạy trong bản sao tạm của các file git sẽ checkout, nên `.env` của bạn (key thật,
database dev) không bị đọc. Chỉ `P135_TEST_POSTGRES_URL` và `P135_TEST_REDIS_URL` được lấy từ `.env`.

Bước `tests` in bảng coverage của `src/` (dòng `TOTAL`) và ghi tổng phần trăm vào phần tóm tắt.
Báo cáo đầy đủ nằm ở `coverage.xml` tại gốc repo (đã gitignore), ghi đè sau mỗi lần chạy. Chưa có ngưỡng chặn.
Thiếu `P135_TEST_POSTGRES_URL` thì `tests/postgres` bị bỏ qua và con số coverage thấp hơn thực tế.
`tests/contract` (hợp đồng HTTP của Gateway, dùng chung cho bản Python và bản Go) cần thêm `P135_TEST_REDIS_URL`.
Mẫu request gửi từng hãng nằm ở `gateway/testdata/golden/providers/`. Đổi `litellm_provider.py` hoặc phiên bản
LiteLLM thì chạy `python -m scripts.export_provider_golden` và xem phần khác biệt trước khi commit.

`gateway/internal/safety/rules.json` và `gateway/testdata/golden/safety/` là luật an toàn và mẫu so kết quả mà Gateway Go
dùng. Đổi regex che PII, nhận diện prompt injection, guardrail hoặc thêm câu thử thì chạy
`python -m scripts.export_safety_golden`. Đổi luật viết bằng code, không phải regex, thì tăng `SAFETY_RULES_VERSION` trước.

`gateway/testdata/golden/completions.json` là các request đúng và sai kèm câu trả lời của Python. Đổi schema của
`/v1/chat/completions` thì sửa cả `gateway/internal/httpapi/schema.go` và chạy `python -m scripts.export_request_golden`.

`gateway/testdata/golden/budget/` và `routing/` ghi cách Python tính trần token, trần chi phí và chọn model. Đổi phần này ở
Python thì sửa cả `gateway/internal/routing/` và chạy `python -m scripts.export_routing_golden`.

Bước `go` chạy `go vet`, `go test`, `golangci-lint` và `sqlc diff` trong `gateway/`, rồi chạy `tests/contract` với Gateway Go
đứng trước Gateway Python. Máy chưa cài Go thì bước này hiện `SKIP` kèm lý do.
Đổi `gateway/queries/` hoặc `migrations/` thì chạy `sqlc generate` trong `gateway/`, không sửa tay file trong `internal/store/`.
CI chạy thêm `-race`, một lượt fuzz ngắn cho hàm che PII và `govulncheck`.

Danh sách đường dẫn test nằm ở `TEST_PATHS` trong script và `testpaths` trong `pytest.ini`, nên `pytest` trần
cũng thu thập cùng bộ test. `eval/test_public_router_benchmark.py` tạm để ngoài vì một ca đang đỏ trên `develop`.

Cài đặt một lần:

1. `pip install -r requirements.txt -r requirements-security.txt` và `npm --prefix client ci`.
2. Docker: dùng Docker native, hoặc Docker Engine trong WSL2 trên Windows — script tự gọi
   `wsl docker` khi Windows không có lệnh `docker`, và giữ WSL không tự tắt trong lúc chạy.
3. Nếu sửa `gateway/`: Go 1.27.5, `golangci-lint` 2.16.0 và `sqlc` 1.32.0, cả ba có trong `PATH`.
4. Trong `.env`, đặt `P135_TEST_POSTGRES_URL` và `P135_TEST_REDIS_URL` tới một database **riêng cho test** (xem `.env.example`).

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

Mở [issue](https://github.com/okuminhphen/vinhub-ai-gateway-platform/issues) kèm:
môi trường (OS, Python version), các bước tái hiện, log lỗi.

Lỗ hổng bảo mật thì **không** mở issue công khai — làm theo [SECURITY.md](SECURITY.md).

## Quy tắc ứng xử

Tham gia repo này đồng nghĩa với việc bạn đồng ý tuân thủ
[Quy tắc ứng xử](CODE_OF_CONDUCT.md).
