# Checklist triển khai Next.js client

> Tài liệu lịch sử của prototype. Hợp đồng Gateway hiện tại nằm trong [Contracts](../docs/Contracts.md).

## 1. Khởi tạo `client/`

- [x] Từ thư mục gốc `P-135`, chạy `npx.cmd --yes create-next-app@latest client --ts --tailwind --eslint --app --src-dir --use-npm --disable-git --no-agent-feedback --yes`.
- [x] Kiểm tra `client/package.json` và `client/package-lock.json`. Chạy `npm.cmd --prefix client run dev` và mở `http://localhost:3000`.

## 2. Kết nối màn hình chat với FastAPI

- [x] Sau bước 1, tạo trang chat trong `client/src/app/` và mã gọi API trong `client/src/lib/api.ts`. Gửi `{message, session_id?}` tới `POST /api/v1/chat`. Hiển thị `response` và giữ `session_id` trong cuộc chat hiện tại.
- [x] Hiển thị trạng thái chờ, chặn gửi trùng khi đang đợi và báo lỗi khi backend không phản hồi. Giữ phần người dùng đã nhập để họ có thể gửi lại.
- [x] Khởi động FastAPI và xác nhận lượt chat đầu tiên và các lượt tiếp theo qua trình duyệt với LLM giả lập. Kiểm tra `/health` qua bộ test Python.
- [ ] Xác nhận phản hồi của nhà cung cấp LLM. Lượt thử thực tế tới được FastAPI nhưng gặp giới hạn sử dụng từ nhà cung cấp.

## 3. Thêm bước duyệt hành động

- [x] Sau bước 2, khi API trả `analysis` là `HITL interrupt`, hiển thị hai nút **Duyệt** và **Từ chối**. Gọi `POST /api/v1/chat/resume` với cùng `session_id` và `resume` là `approve` hoặc `reject`.
- [x] Kiểm tra cả hai lựa chọn với dữ liệu thử. Nếu agent tạm dừng lần nữa, giao diện tiếp tục hiển thị yêu cầu duyệt mới.

## 4. Kiểm tra bản đầu tiên

- [x] Chạy `npm.cmd --prefix client run lint` và `npm.cmd --prefix client run build`.
- [x] Kiểm tra giao diện ở kích thước desktop và mobile, gồm chat qua FastAPI với LLM giả lập và trạng thái hiển thị khi backend tắt.
