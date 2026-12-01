# Implementation Plan — F02 Application, API Key & Playground

**Branch**: feature/f02-app-apikey-playground | **Date**: 2026-11-17 | **Spec**: [F02](spec.md)

**Input** — Đăng nhập, quản lý application theo quyền, cấp/thu hồi Gateway key (hiện plaintext một lần), Playground gọi cùng luồng routing với Gateway. [Contract 3.1](../../docs/Contracts.md) · [DB F02](../../docs/Database_Design.md) · [Wireframe S0/S2/S3](../../docs/g1/Wireframe_UI_Flow.md)

## Summary

Backend FastAPI cung cấp `auth`, `applications`, `keys`, `playground` dưới `/api/v1`, dùng envelope lỗi chung (mục 2.1 Contracts). Quyền kiểm tra ở backend cho từng thao tác, tài nguyên ngoài phạm vi trả `404`. Key lưu hash SHA-256 + prefix, plaintext chỉ có ở response tạo. Playground dựng `CallerContext` từ token người dùng rồi gọi cổng `RoutingPort` (F01 `route_prompt`). Khi F01 chưa merge, dùng adapter giả lập từ fixture chung. Frontend Next.js có Login, Applications & Keys, Playground theo layout LiteLLM-inspired, FE chạy được độc lập bằng fixture.

## Quyết định chốt trong plan (Contracts mục 2 yêu cầu chốt)

| Chủ đề | Quyết định |
| --- | --- |
| Đăng nhập | Login nội bộ email + mật khẩu (`scrypt` từ thư viện chuẩn). Không OAuth trong G2. |
| Access token | Token ký HMAC-SHA256 (stdlib), thời hạn 60 phút, không refresh token. Secret từ `AUTH_SECRET` trong `.env`. |
| Phân quyền app | Bảng `application_members` (`can_read`, `can_manage`, `can_use_playground`). Người tạo app nhận đủ ba quyền cùng giao dịch. Admin toàn quyền. |
| Lưu trữ | Lớp repository có interface. Bản đầu in-memory + seed fixture, thay bằng PostgreSQL khi BE chốt migration. |
| Gateway key | `gw_` + 32 byte ngẫu nhiên base64url. Lưu `sha256`, `prefix` = 7 ký tự đầu. Thu hồi = set `revoked_at`. |
| Playground | `GET /api/v1/applications/{app_id}/playground/models` lấy model được phép theo policy đang kích hoạt. `POST /api/v1/applications/{app_id}/playground` nhận `messages`, `temperature` và `model` mặc định `auto`. Chọn model thủ công bỏ qua classifier. App `disabled` trả `409`. |

## Technical Context

| Mục | Quyết định |
| --- | --- |
| Backend | Python 3.11, FastAPI, Pydantic v2, pytest + httpx (đã có trong requirements). Không thêm dependency mới. |
| Frontend | Next.js 16 + Tailwind trong `client/`, gọi API qua `client/src/lib/`. |
| Testing | Unit + API test với `TestClient`. Ca nghiệm thu: ngoài phạm vi app, app tắt, key sai/thu hồi (provider spy = 0 lượt), key không lộ ở list/log. |
| Constraints | Không log hoặc trả lại key đầy đủ. Credential Dashboard và Gateway key tách biệt. |

## Project Structure

~~~text
specs/003-f02-application-integration/{spec.md, plan.md, tasks.md}
src/
├── models/f02.py            # User, Application, Member, ApiKey, CallerContext, schema request/response
├── services/
│   ├── auth.py              # hash mật khẩu, ký/xác thực token
│   ├── applications.py      # repository + quyền app + key lifecycle
│   └── playground.py        # RoutingPort + adapter giả lập
└── api/
    ├── errors.py            # envelope lỗi 2.1
    ├── deps.py              # get_current_user, kiểm tra quyền app
    └── f02_routes.py        # auth, applications, keys, playground
tests/test_f02/              # auth, quyền app, key, playground
client/src/
├── lib/f02Api.ts            # API client + fixture mock
├── components/              # AppShell, SidebarNav, DataTable, StatusBadge, ConfirmDialog, RoutingDecisionPanel
└── app/{login,applications,playground}/page.tsx
~~~

## Implementation Sequence

1. Nền tảng: model, envelope lỗi, auth + token, repository + seed (Engineer A, B, Admin).
2. US1: login, `auth/me`, CRUD application + phân quyền.
3. US2: tạo/liệt kê/thu hồi key, xác thực key cho Gateway (`resolve_key`).
4. US3: Playground backend với `RoutingPort`.
5. FE: shell + Login → Applications & Keys → Playground, ban đầu bằng fixture, sau nối API thật.
6. Nghiệm thu: lint, pytest, đối chiếu SC, cập nhật README/quickstart.

## Phụ thuộc với feature khác

- **F01 (người 1)**: chốt response mẫu cho Playground và chữ ký `route_prompt`. F02 dùng `RoutingPort` để đổi adapter không sửa route.
- **F04 (người 4)**: `gateway_metadata.request_id` mở trace `GET /api/v1/requests/{request_id}`.
