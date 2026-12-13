# VinHub · Next.js client

Giao diện web VinHub dùng các endpoint FastAPI của dự án P-135.

## Chạy trên Windows PowerShell

Cài dependencies và chạy Next.js từ thư mục gốc.

~~~powershell
npm.cmd --prefix client ci
npm.cmd --prefix client run dev
~~~

Trong một cửa sổ PowerShell khác, khởi động FastAPI với môi trường Python của repo.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn src.main:app --reload
~~~

Mở [http://localhost:3000](http://localhost:3000). Frontend mặc định gọi FastAPI qua `http://localhost:8000`. Nếu backend dùng URL khác, đặt biến sau trong `client/.env.local`.

~~~dotenv
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
~~~

Nếu thay đổi origin của frontend, cập nhật `CORS_ORIGINS` trong `.env` của backend. Cấu hình khóa LLM ở backend như hướng dẫn trong [README của repo](../README.md).

## Kiểm tra

~~~powershell
npm.cmd --prefix client run lint
npm.cmd --prefix client run build
~~~
