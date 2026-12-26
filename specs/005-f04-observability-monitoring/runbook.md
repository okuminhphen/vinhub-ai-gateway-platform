# Runbook F04 · Alerts, retention và Langfuse

## Chạy định kỳ

Chạy trên cùng phiên bản code với API, bằng worker riêng. Đặt `DATABASE_URL` của môi trường cần xử lý trong cấu hình server. Khi thử `purge-expired`, dùng database PostgreSQL thử nghiệm riêng. Chạy migration theo quy trình repo trước khi bắt đầu. Worker dùng CLI có sẵn.

```sh
python scripts/run_f04_jobs.py schedule
```

Khi bắt đầu, worker chạy hai job một lần rồi đánh giá alert mỗi 300 giây và dọn retention mỗi 86.400 giây. Alert vẫn dùng cửa sổ UTC 1 hoặc 24 giờ, chờ thêm 10 phút sau khi đóng và chạy bù theo checkpoint. Job purge dùng retention 30 ngày cho trace/attempt và alert. Các biến `F04_ALERT_LATE_GRACE_MINUTES` và `F04_RETENTION_DAYS` đặt trong môi trường tiến trình job, theo chính sách [T030](plan.md#t030--chính-sách-production-đã-duyệt).

Chạy thử hai lần mỗi job trên PostgreSQL test.

```sh
python scripts/run_f04_jobs.py schedule --alert-every-seconds 1 --purge-every-seconds 2 --runs 2
```

Mỗi kết quả là một dòng JSON có `command`, `run_at` UTC và số alert tạo hoặc số bản ghi dọn. Nếu một lượt lỗi, dòng JSON ghi loại lỗi và worker vẫn chạy job còn lại. Chế độ có `--runs` trả mã 1 nếu có lượt lỗi. Dùng Dashboard hoặc `GET /api/v1/alerts` để đối chiếu alert theo app với cửa sổ và giá trị đo trong log.

Có thể giao lịch cố định cho bộ lập lịch của môi trường deploy. Chọn chạy CLI trực tiếp mỗi 5 phút cho alert và ngay trước snapshot hằng ngày cho purge. Hai lệnh thủ công tương ứng cũng dùng được để chạy lại khi vận hành.

```sh
python scripts/run_f04_jobs.py evaluate-alerts
python scripts/run_f04_jobs.py purge-expired
```

Khi deploy, cấu hình supervisor hoặc scheduler để chạy lại tiến trình khi khởi động lại, thu log và báo lỗi job. Với snapshot hằng ngày, chỉ tạo snapshot sau khi purge thành công theo T030. Giữ snapshot mã hóa bảy ngày và thực hiện purge sau khi khôi phục, trước khi mở API.

## Kiểm chứng telemetry Langfuse

Dùng project test local hoặc staging đã được cấp. Đặt `LANGFUSE_ENABLED=true`, `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` và `LANGFUSE_ENVIRONMENT` ở **backend**. Khởi động lại API. Exporter dùng HTTP JSON, Basic Auth và header ingestion v4 tới `/api/public/otel/v1/traces`. HTTP 200 và không có rejection chỉ xác nhận collector đã nhận yêu cầu. [Thiết lập OTLP Langfuse](https://langfuse.com/integrations/native/opentelemetry)

Gửi prompt tổng hợp qua Playground sau khi app test đã có quyền egress và ngân sách. Mở View Trace rồi ghi request ID, policy version, trạng thái từng attempt và model thực thi. Trong project Langfuse, tìm trace qua OTel trace ID là 32 ký tự hex đầu của SHA-256 trên chuỗi request ID. Đối chiếu metadata `gateway_request_id` cùng span classifier, routing decision và từng attempt. Kiểm tra trường input/output trống. Không ghi key hoặc nội dung prompt/response vào hồ sơ. Nếu provider attempt đầu dùng timeout giả lập, ghi mã `SIMULATED_TIMEOUT` và xác định attempt gọi thật.

Trace do Gateway Go trả lời được FastAPI gửi sau khi đã lưu vào PostgreSQL, nên chậm hơn tối đa một chu kỳ `TRACE_FLUSH_INTERVAL_S`. Trace này không có span classifier vì Gateway Go không dùng classifier. Key Langfuse chỉ đặt ở FastAPI.

Exporter chạy nền. Nếu collector lỗi kết nối hoặc timeout, đối chiếu loại lỗi trong log backend và mở lại trace PostgreSQL theo ID. Kết quả loopback dùng kiểm chứng wire format và metadata. Ghi nghiệm thu instance thật sau khi thấy trace tương ứng trong giao diện Langfuse.
