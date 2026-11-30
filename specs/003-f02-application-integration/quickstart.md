# Quickstart — F02 Application, API Key & Playground

[Spec](spec.md) · [Plan](plan.md) · [Tasks](tasks.md)

## Chạy cục bộ

```bash
# Backend (từ thư mục gốc)
python -m venv .venv
PYTHONUTF8=1 .venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m uvicorn src.main:app --port 8000

# Frontend
cd client && npm install && npm run dev      # http://localhost:3000/login
```

Biến môi trường: `AUTH_SECRET` (đặt chuỗi ngẫu nhiên dài trong `.env`), `NEXT_PUBLIC_API_BASE_URL` (mặc định `http://localhost:8000`). Đặt `NEXT_PUBLIC_F02_MOCK=true` để chạy giao diện bằng fixture, không cần backend.

## Chạy với PostgreSQL

Cấu hình `DATABASE_URL` bằng URL PostgreSQL của môi trường trong `.env`. Khởi động `uvicorn src.main:app` như trên. Backend tự áp dụng migration và dùng PostgreSQL cho login, app, quyền app và Gateway key. Vai trò DB phải có quyền tạo bảng trong schema được cấu hình. `APP_ENV=production` yêu cầu PostgreSQL và `AUTH_SECRET` riêng dài ít nhất 32 ký tự.

Tạo người dùng từ thư mục gốc repo. Lệnh hỏi mật khẩu qua terminal và lưu hash scrypt.

```powershell
.venv/Scripts/python.exe -m src.manage_user --email engineer@example.test --role ai_engineer
.venv/Scripts/python.exe -m src.manage_user --email admin@example.test --role platform_admin
```

Đăng nhập bằng tài khoản vừa tạo, tạo app và cấp key. Sau khi khởi động lại backend, app và key giữ nguyên. Với Gateway chưa cấu hình nguồn routing, `GET /v1/models` dùng key hợp lệ nhận `503 NO_ROUTE` sau bước xác thực. App bị tắt nhận `403`. Key sai hoặc thu hồi nhận `401`, kể cả sau lần khởi động lại tiếp theo.

Ca kiểm thử dưới đây khởi động lại Uvicorn thật ba lần. Dùng database PostgreSQL riêng cho test. Fixture tạo và dọn schema riêng trong database đó.

```powershell
$env:P135_TEST_POSTGRES_URL = "<PostgreSQL URL của database kiểm thử>"
.venv/Scripts/python.exe -m pytest tests/postgres/test_f02_persistence.py -v
```

Test đã qua trên PostgreSQL 16. Phạm vi app và quyền Admin/Engineer lấy từ dữ liệu bền vững. Query trực tiếp xác nhận DB chỉ lưu hash và prefix của key. [Ca restart](../../tests/postgres/test_f02_persistence.py) · [Thiết kế database](../../docs/Database_Design.md)

## Tài khoản thử (chế độ bộ nhớ cục bộ)

| Vai trò | Email | Mật khẩu |
| --- | --- | --- |
| Platform Admin | `admin@example.test` | `admin-pass-123` |
| AI Engineer A (app IT Helpdesk) | `engineer.a@example.test` | `engineer-a-pass` |
| AI Engineer B (app HR Assistant) | `engineer.b@example.test` | `engineer-b-pass` |

Các tài khoản bên trên chỉ có ở chế độ bộ nhớ dev/test khi không cấu hình PostgreSQL hoặc khi gọi launcher demo. Database PostgreSQL mới bắt đầu với danh sách người dùng rỗng.

## Kịch bản kiểm tra tay

1. Đăng nhập Engineer A → `Applications & Keys` chỉ thấy `IT Helpdesk`.
2. `Generate Key` → key đầy đủ hiện một lần. Reload trang: chỉ còn prefix và trạng thái.
3. `Revoke` → key chuyển `Revoked`. Gateway (`resolve_key`) từ chối key này.
4. `Playground` → chọn app, nhập prompt và gửi với **Auto routing** để xem Answer và Routing Decision. Thêm `[fallback]` vào prompt để thử fallback trong mock. Chọn một model trong dropdown và gửi lại để xem **Chọn thủ công**. Đổi app để kiểm tra dropdown tải lại và trở về **Auto routing**.
5. Đăng nhập Engineer B, gọi `GET /api/v1/applications/<id app của A>` → `404`.

## Kiểm thử tự động

```bash
PYTHONUTF8=1 .venv/Scripts/python.exe -m pytest tests -q     # backend (gồm tests/test_f02)
.venv/Scripts/python.exe -m ruff check src tests/test_f02
cd client && npm run lint && npm run build
```

## Đối chiếu Success Criteria

| Tiêu chí | Kiểm chứng bằng |
| --- | --- |
| Đúng quyền, ngoài app, app tắt, key sai/thu hồi: provider 0 lượt | `tests/test_f02/test_applications.py`, `test_keys.py`, `test_playground.py` |
| Không lộ key sau khi tạo (reload, chi tiết, log) | `test_keys.py::test_list_keys_has_no_secret_fields`, `test_key_not_written_to_logs` |
| Playground hỗ trợ Auto routing và chọn thủ công theo policy app, hiện metadata F01 | `test_playground.py`, `tests/postgres/test_active_policy_gateway.py` và Playground UI |
| Playground mở trace F04 bằng mã request | Demo Gateway và kiểm thử PostgreSQL xác nhận cùng request ID và quyền app. |
| Request qua ví dụ tích hợp vào Gateway | `/v1/chat/completions` đã thử với provider tổng hợp. F01 T022 nối một provider local, T023 nghiệm thu nhiều model với nguồn policy active. |

## Giới hạn hiện tại

- Playground dùng `RoutingPort`. Demo tích hợp inject adapter fixture theo [quickstart G1](../006-f05-evaluation-optimization/quickstart.md#2-khởi-động-preview). Cấu hình mặc định trả 503 cho Playground đến khi nối nguồn policy và provider F01 theo T022.
- `GET /applications/{id}/integration` là endpoint bổ sung ngoài Contracts 3.1.

## Mốc live local T023–T024 — 2026-11-20

Đã tạo Admin, Engineer và app IT Helpdesk live demo trong PostgreSQL, xác nhận login hai vai trò và quyền còn sau khi khởi động lại. Thông tin đăng nhập của lượt nghiệm thu được lưu ngoài Git tại data/local-demo-accounts.json trong worktree develop. CLI hỏi mật khẩu và dùng PostgresApplicationStore.add_user.

Playground và Gateway đã dùng chung một model thật theo app. Key hợp lệ trả OK., key thu hồi nhận 401, app tắt bị chặn trước dispatch và Engineer ngoài quyền nhận 404. Giao diện Playground trả 120 rồi View Trace mở req_ea84fa38642c4272a0951e1d015b3e1b đã lưu trong PostgreSQL. Hướng dẫn cấu hình và kết quả chi tiết nằm trong [quickstart F01](../002-f01-prompt-routing/quickstart.md#demo-một-model-thật-local--2026-11-20). Test bổ sung dùng PostgreSQL và provider giả lập tại [test_local_model_demo.py](../../tests/postgres/test_local_model_demo.py).

Kiểm tra cuối mốc demo đạt 468 test backend, gồm PostgreSQL schema thử; ruff check src/ tests/ đạt. Các test tự động dùng provider giả lập. Ba phản hồi live thành công có tổng chi phí ước tính 0.00001475 USD.
