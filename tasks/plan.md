# Kế hoạch tạo Next.js client cho P-135

> Tài liệu lịch sử của prototype. Hợp đồng Gateway hiện tại nằm trong [Contracts](../docs/Contracts.md).

Bản đầu tiên là một màn hình chat dùng API FastAPI hiện có. Dự án Next.js nằm ở `client/`, cùng cấp với `src/`. FastAPI tiếp tục chạy agent LangGraph và giữ API key của LLM trong cấu hình backend.

## Quyết định kỹ thuật

- Dùng Next.js App Router, TypeScript, Tailwind CSS, ESLint và npm. Máy hiện có Node.js `v24.14.1`. Dùng `--disable-git` để `client/` thuộc repo `P-135`. [Tài liệu create-next-app](https://nextjs.org/docs/app/api-reference/cli/create-next-app)
- Dùng Webpack và Tailwind PostCSS cho `dev` và `build`. Loader Tailwind của Turbopack không khởi động được worker khi build trên máy Windows này.
- Giao diện chạy ở `http://localhost:3000`. Mã gọi API dùng `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` trong `client/.env.local`. FastAPI đã mặc định cho phép origin `http://localhost:3000`. [Cấu hình biến môi trường Next.js](https://nextjs.org/docs/app/guides/environment-variables)
- Tích hợp `POST /api/v1/chat` với dữ liệu JSON. Lưu `session_id` do API trả về trong trạng thái của cuộc chat và gửi lại ở các lượt sau. Dùng `POST /api/v1/chat/resume` cho yêu cầu duyệt của agent ở bước tiếp theo. [Hợp đồng Gateway hiện tại](../docs/Contracts.md)

## Thứ tự thực hiện

1. Tạo app trong `client/` và mở trang ở cổng `3000`.
2. Hoàn thiện một lượt chat thật, gồm nhập tin nhắn, chờ kết quả, hiển thị phản hồi và báo lỗi.
3. Nối luồng duyệt và từ chối khi agent tạm dừng để chờ người dùng.
4. Chạy lint, build và kiểm tra thủ công trên desktop và mobile.

Checkpoint đầu tiên là một lượt chat chạy xuyên suốt từ trình duyệt qua FastAPI tới agent. Checkpoint cuối là hai nhánh duyệt và từ chối hoạt động, cùng với lint và build sạch. Chi tiết ở [checklist thực hiện](./todo.md).

Streaming, đăng nhập và lưu lịch sử qua các lần tải lại trang để sau bản đầu tiên. API hiện tại trả JSON theo từng lượt và xử lý trạng thái agent trong bộ nhớ.

## Kết quả kiểm tra

Edge đã chạy qua luồng chat, giữ phiên, duyệt và từ chối với FastAPI và LangGraph dùng LLM giả lập. Kiểm tra desktop 1440 px, mobile 390 px và trạng thái khi tắt backend đều qua. Lint, production build và 55 test Python đều qua.

Lượt thử với LLM đã cấu hình tới được FastAPI, nhưng nhà cung cấp trả lỗi giới hạn sử dụng. Sau khi tài khoản LLM có lại hạn mức, cần xác nhận một phản hồi từ nhà cung cấp thật.
