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

## Tài khoản thử (dữ liệu seed, chỉ dùng cục bộ)

| Vai trò | Email | Mật khẩu |
| --- | --- | --- |
| Platform Admin | `admin@example.test` | `admin-pass-123` |
| AI Engineer A (app IT Helpdesk) | `engineer.a@example.test` | `engineer-a-pass` |
| AI Engineer B (app HR Assistant) | `engineer.b@example.test` | `engineer-b-pass` |

Dữ liệu lưu trong bộ nhớ: khởi động lại server sẽ về trạng thái seed.

## Kịch bản kiểm tra tay

1. Đăng nhập Engineer A → `Applications & Keys` chỉ thấy `IT Helpdesk`.
2. `Generate Key` → key đầy đủ hiện một lần. Reload trang: chỉ còn prefix và trạng thái.
3. `Revoke` → key chuyển `Revoked`. Gateway (`resolve_key`) từ chối key này.
4. `Playground` → chọn app, nhập prompt, `Send Request` → thấy Answer và Routing Decision. Thêm `[fallback]` vào prompt để thấy ca fallback (adapter giả lập).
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
| Playground đi qua cổng routing và hiển thị metadata F01 | `test_playground.py`; Playground UI |
| Playground mở trace F04 bằng mã request | **Chưa**: chờ F04 (nút View Trace đang khóa) |
| Request qua ví dụ tích hợp vào Gateway | **Chưa**: chờ Gateway F01 (`/v1/chat/completions`) |

## Giới hạn hiện tại

- Lưu trữ trong bộ nhớ, chưa nối PostgreSQL.
- Playground dùng `RoutingPort`. Demo tích hợp inject adapter fixture theo [quickstart G1](../006-f05-evaluation-optimization/quickstart.md#2-khởi-động-preview). Cấu hình mặc định trả 503 cho Playground đến khi có adapter F01.
- `GET /applications/{id}/integration` là endpoint bổ sung ngoài Contracts 3.1.
