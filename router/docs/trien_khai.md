# Triển khai: Docker, chia sẻ cho người khác, AWS

Router chỉ trả **tên model** và P; không gọi LLM, không cần khóa API. Người dùng dịch vụ tự gọi model theo `api_model`/`vendor` nhận được. Vì vậy ảnh Docker có thể giao cho bất kỳ ai.

## Yêu cầu máy

| | Tối thiểu | Khuyên dùng |
|---|---|---|
| RAM | 1,5 GB trống (encoder ~470 MB + LightGBM + Python) | 2 GB cho container |
| CPU | 1 vCPU (p50 ≈ 125 ms, p95 ≈ 460 ms) | 2 vCPU |
| Đĩa | ảnh ~2,5 GB (torch CPU + encoder) | 5 GB |
| Mạng | không cần khi chạy (encoder đã nằm trong ảnh) | |

## Docker cục bộ

```powershell
docker compose up -d --build
curl http://localhost:8090/health
```

`docker-compose.yml` mở cổng 8090, giới hạn 2 GB RAM, mount `./logs` và `./artifacts/registry` (đổi sổ model không cần build lại: sửa file rồi `POST /admin/reload`). Đặt `IRT_ROUTER_ADMIN_TOKEN` trong `.env` để bật hai điểm cuối admin; để trống thì chúng tắt.

Biến môi trường ghi đè `configs/service.yaml`: `IRT_ROUTER_HOST`, `IRT_ROUTER_PORT`, `IRT_ROUTER_BACKEND` (`torch`|`onnx`), `IRT_ROUTER_LOG_TEXT`, `IRT_ROUTER_NUM_THREADS`.

`IRT_ROUTER_INFERENCE_CAPACITY` giới hạn tổng số lượt Auto đang chạy và chờ mỗi tiến trình (mặc định 32). `IRT_ROUTER_INFERENCE_TIMEOUT_MS` giới hạn tổng thời gian chờ và suy luận (mặc định 1800 ms). Giữ ngân sách này thấp hơn timeout của Gateway để Gateway nhận được mã lỗi từ IRT. Model chỉ định trực tiếp không dùng hàng chờ suy luận.

Đặt `IRT_ROUTER_INFERENCE_BATCH_SIZE` lớn hơn 1 để bật microbatch, tối đa 16 request một lô. `IRT_ROUTER_INFERENCE_BATCH_WAIT_MS` giới hạn thời gian gom, mặc định 5 ms. `GET /health` trả thêm cấu hình đang dùng và số lô đã dispatch theo từng kích thước trong `inference.batches_by_size`.
Khi chạy encoder, IRT gom các prompt có độ dài gần nhau để giảm số token đệm.

## Giao cho người khác dùng

Cách 1, gửi ảnh:

```powershell
docker build -t irt-router:2.0.0 .
docker save irt-router:2.0.0 | gzip > irt-router-2.0.0.tar.gz
```

Người nhận: `docker load < irt-router-2.0.0.tar.gz` rồi `docker run -d -p 8090:8090 --memory 2g --restart unless-stopped irt-router:2.0.0`.

Cách 2, đẩy lên registry (Docker Hub, GHCR, ECR) rồi họ `docker pull`.

Cách 3, chạy một bản trên máy chủ của bạn và cho họ URL (phần AWS dưới). Đặt reverse proxy (Caddy/Nginx) có HTTPS nếu để lộ ra Internet. Mọi đường dẫn trừ `/health` cần token nội bộ, nên người gọi phải có khóa riêng được đăng ký trong `IRT_ROUTER_AUTH_PUBLIC_KEYS` (xem [README](../README.md#2-api)). Chạy thử trên máy thì đặt `APP_ENV=development`.

Client tích hợp: gửi `POST /route` với body OpenAI-format (`messages`, tùy chọn `tools`, `response_format`, `mode`, `candidates`), hoặc header `x-router-mode`, `x-router-max-latency-ms`, `x-router-max-cost-usd`, `x-router-allowed-providers`. Dùng `model`/`api_model` trả về để gọi LLM; nếu lỗi thì đi tiếp `fallback_chain`. Sau khi gọi, báo `POST /latency {model, latency_s, ttfat_s}` để router dùng số đo thật thay ước tính.

## AWS

Router là một container CPU, 2 GB RAM, không trạng thái (log ghi file, có thể bỏ). Ba cách, từ rẻ và đơn giản nhất:

### 1. EC2 hoặc Lightsail (khuyên dùng để bắt đầu)

- Lightsail 2 GB RAM / 1 vCPU (~12 USD/tháng) hoặc EC2 `t3.small` (2 GB, ~15 USD/tháng theo giá on-demand us-east-1; `t3.medium` 4 GB nếu muốn thoải mái). `t3.micro`/Lightsail 1 GB **không đủ** RAM.
- Cài Docker, kéo ảnh (ECR hoặc `docker load`), `docker run -d -p 8090:8090 --memory 2g --restart unless-stopped ...`.
- Mở cổng 443 qua Caddy (tự lấy chứng chỉ Let's Encrypt), chỉ mở 8090 nội bộ. Security group chỉ cho phép IP bạn/bạn của bạn nếu không muốn công khai.
- Ưu: một máy, một lệnh, giá cố định. Nhược: tự vá hệ điều hành, một điểm lỗi.

### 2. AWS App Runner

- Đẩy ảnh lên ECR, tạo service App Runner 1 vCPU / 2 GB, cổng 8090, health check `/health` (start-period dài, nạp ~15–30 s).
- Có HTTPS, autoscale, không quản máy. Giá theo giờ hoạt động (~25–30 USD/tháng nếu chạy liên tục; có thể cấu hình tạm dừng khi không có traffic).

### 3. ECS Fargate

- Task 1 vCPU / 2 GB, ALB phía trước, autoscale theo CPU. Phù hợp khi đã có VPC/ALB sẵn trong tổ chức. Giá ~30 USD/tháng cho một task chạy liên tục + ALB (~16 USD).

Ghi chú chung:

- Ảnh ~2,5 GB; build trên máy có ≥ 4 GB RAM hoặc build trên EC2 rồi đẩy ECR.
- Đặt `IRT_ROUTER_ADMIN_TOKEN` qua Secrets Manager / biến môi trường của service, không nướng vào ảnh.
- Log: mount volume hoặc để stdout; `log_text=false` mặc định nên log không chứa câu hỏi.
- Muốn giảm RAM/trễ: `IRT_ROUTER_BACKEND=onnx` (xuất ONNX một lần bằng `embedding.encoder.export_onnx`, mount vào `artifacts/onnx/`).
