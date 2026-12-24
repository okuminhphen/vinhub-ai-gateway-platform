# Kết quả đo tải Gateway, tháng 12/2026

Trang này tổng hợp các bài đo ngày 13–14/12/2026 của Gateway Python (FastAPI). Dùng làm mốc khi so với bản Gateway viết lại.

Mọi bài đo dùng **provider giả lập trả lời sau 2 giây** (40 token vào, 20 token ra) và router IRT thật. Không có lượt gọi LLM thật, chi phí LLM là 0 USD. Một request chỉ tính là thành công khi trả HTTP 200 đúng nội dung. "CCU" là số request đồng thời, gồm cả request đang chờ ở Nginx.

## Cấu hình

| | Máy Gateway | Máy router |
|---|---|---|
| Phần cứng | AWS `m7i-flex.large`, 2 vCPU, 7,6 GiB | GCP `n4-custom-6-12288`, 6 vCPU, 12 GiB |
| Chạy gì | Nginx, 4 Gateway, PostgreSQL 17, Redis, bộ phát tải | 5 router IRT v3, mỗi router 1 luồng |

Hai máy ở Sydney, nối bằng mạng riêng. Nginx điều tiết 80 request/giây cho `POST /v1/chat/completions`, hàng chờ 1.500.

## Tải duy trì

| Bài đo | Thành công | E2E p95 | Router p95 |
|---|---:|---:|---:|
| 30 request/giây trong 60 phút (4 router) | 108.000/108.000 | 2,059 s | 37,88 ms |
| 65 request/giây trong 15 phút (5 router) | 58.499/58.500 | 2,248 s | 163,99 ms |

Ở mức 65 request/giây, một request lỗi 502 và một request phải dùng model mặc định. CPU trung bình là 65,14% trên máy Gateway và 73,69% trên máy router.

## Quét số request đồng thời

| CCU | Thành công | Request/giây | p95 |
|---:|---:|---:|---:|
| 100 | 800/800 | 43,39 | 2,97 s |
| 200 | 800/800 | 58,92 | 4,40 s |
| 500 | 800/800 | 64,92 | 8,07 s |
| 1.000 | 1.999/2.000 | 72,76 | 13,87 s |
| 1.500 (3 lượt xác nhận) | 9.000/9.000 | 74,15–74,75 | 19,52–20,05 s |

Từ 500 CCU trở lên, thông lượng gần như đứng yên quanh 65–75 request/giây và phần tăng thêm chỉ nằm chờ ở Nginx.

## Ghi trace và dashboard khi có 500.000 dòng lịch sử

| Bài đo | Chat thành công, trước → sau | Chat p95, trước → sau |
|---|---:|---:|
| 50 request/giây, kèm 16 luồng đọc dashboard | 5.005/6.000 → 6.000/6.000 | 41,69 s → 2,60 s |
| 40 request/giây, kèm 40 luồng đọc dashboard | 1.306/2.400 → 2.400/2.400 | 49,44 s → 2,45 s |
| Tắt PostgreSQL giữa chừng | 1.478/2.250 → 2.250/2.250 | 6,60 s → 2,06 s |

"Sau" là bản có connection pool, ghi trace bất đồng bộ qua Redis Stream và cache số liệu dashboard.

## Giới hạn của số liệu

- **CPU của máy Gateway gồm cả bộ phát tải, PostgreSQL, Redis và Nginx**, nên chưa biết riêng tiến trình Gateway tốn bao nhiêu.
- Nginx điều tiết ở 80 request/giây, nên bảng quét không cho biết trần thật của Gateway.
- Provider giả lập luôn mất đúng 2 giây. Model thật chậm hơn và dao động nhiều hơn.
- Chưa đo độ trễ Internet và TLS từ phía khách hàng.

Muốn so công bằng với một bản Gateway khác, cần đặt bộ phát tải ở máy riêng, bỏ điều tiết của Nginx, rồi đo CPU và RAM theo từng container.

Số đo nội bộ của một node (không qua router và provider) nằm ở [gateway-infra-benchmark](../../eval/results/gateway-infra-benchmark/REPORT.md).
