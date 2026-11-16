<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

## Mẫu dashboard G1

- Dùng [LiteLLM Dashboard tại commit `6a1f81b9f8`](https://github.com/BerriAI/litellm/tree/6a1f81b9f8bd365718e781c50141fd3164721dbb/litellm/ui/litellm-dashboard) làm tham chiếu bố cục. Thư mục tương ứng trong checkout LiteLLM là `litellm/ui/litellm-dashboard/`. Dùng [wireframe G1](../docs/g1/Wireframe_UI_Flow.md) cho menu, quyền, dữ liệu và luồng của P-135.
- Bắt đầu với **Overview**. Tham chiếu layout và sidebar của LiteLLM, cùng cách trang **Usage** bố trí KPI, bộ lọc và biểu đồ. Với **Request Traces**, tham chiếu cách trang **Logs** tổ chức bảng và chi tiết. Tái hiện bố cục bằng component của P-135, với dữ liệu từ contract P-135.
- Khi mẫu Overview đã được duyệt, dùng lại layout, sidebar, header, KPI card và các trạng thái chung từ code P-135. Khi cần thay đổi mẫu dùng chung, gửi preview theo quy trình duyệt UI bên dưới.

## Duyệt UI với người giao việc

1. Với màn hình mới hoặc thay đổi lớn về bố cục hay luồng tương tác, đưa 2–3 phương án kèm preview hoặc mockup. Chờ người giao việc chọn hướng trước khi triển khai đầy đủ.
2. Với mọi thay đổi nhìn thấy được, gửi ảnh chụp hoặc link preview chạy được và hỏi **“UI này ổn chưa?”**. Đưa hai lựa chọn **Duyệt, tiếp tục** và **Chưa, cần sửa**. Chờ phản hồi rõ ràng trước khi chốt UI hoặc tiếp tục phần việc phụ thuộc vào UI.
3. Nếu người giao việc chọn **Duyệt, tiếp tục**, tiếp tục phần việc còn lại. Nếu họ chọn **Chưa, cần sửa** mà chưa nêu lý do, hỏi một câu cụ thể về phần cần chỉnh. Nếu đã có góp ý đủ rõ, sửa theo góp ý. Gửi lại preview và lặp bước duyệt đến khi họ xác nhận.

## Kiểm tra frontend

- Chạy `npm run lint` và `npm run build` từ `client/` khi thay đổi code frontend. Kiểm tra trên trình duyệt với kích thước màn hình phù hợp và thử luồng qua API nếu thay đổi ảnh hưởng đến luồng đó.
