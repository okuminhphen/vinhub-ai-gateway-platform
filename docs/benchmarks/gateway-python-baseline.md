# Số đo gốc của một tiến trình Gateway Python

Đo ngày 24/12/2026 ở commit `e214444`, làm mốc so với bản Go trong [đặc tả 013](../../specs/013-go-gateway/spec.md). Hãng model và router đều là bản giả trong mạng kín, không có lượt gọi model thật.

## Kết quả

Một tiến trình Gateway, giới hạn 1 CPU. Mỗi ô là giá trị giữa của ba lượt, trong ngoặc là thấp nhất và cao nhất.

| Tình huống | CPU mỗi request (ms) | Thời gian thêm vào p50 (ms) | Thời gian thêm vào p95 (ms) | Tối đa (request/giây) |
|---|---:|---:|---:|---:|
| Model cụ thể | 22,1 (20,3–26,7) | 29,0 (28,5–33,5) | 41,0 (35,5–131,4) | 42,7 (29,0–45,5) |
| `auto` | 27,1 (26,3–31,0) | 33,4 (32,4–35,4) | 61,0 (39,7–89,9) | 27,4 (27,2–31,8) |
| `auto` có guardrail | 27,8 (25,5–32,6) | 33,9 (31,8–35,2) | 49,8 (49,4–97,2) | 27,2 (26,8–31,0) |

- RAM là 336 MiB khi rảnh và 346 MiB lúc cao nhất.
- Không request nào lỗi, và router giả không lần nào quá hạn.
- Riêng bước gọi hãng qua LiteLLM tốn 4,3 ms CPU. Gửi cùng nội dung bằng `httpx` tốn 4,0 ms. Phần CPU còn lại trải đều ở FastAPI, Pydantic, Redis, che PII và định tuyến, không có một điểm nóng riêng.

## Cách hiểu

- Thời gian thêm vào khoảng 30–60 ms, còn một câu trả lời của model thường mất vài giây. Người dùng cuối khó nhận ra khác biệt khi đổi sang Go.
- Lợi ích có thể đo được nằm ở số máy và RAM. Để giữ 65 request/giây `auto` như [bài đo tải tháng 12](load-tests-2026-12.md), cần ba tiến trình Python trên máy này.

## Cách đo

- Nhịp đều 16 request/giây trong 10 giây cho CPU và thời gian thêm vào. Đây là phần tải của một trong bốn tiến trình production khi cả cụm nhận 65 request/giây.
- 24 request giữ đồng thời trong 10 giây cho mức tối đa, sau 3 giây khởi động không tính.
- Thời gian thêm vào = thời gian client đo được trừ thời gian router và hãng giả giữ đúng request đó. Hãng giả chờ 300 ms, router giả chờ 20 ms.
- CPU gồm cả phần ghi trace theo lô sau request, đã trừ mức CPU khi rảnh (0,01 nhân).
- Mỗi request có system prompt, một email và một số điện thoại để bộ che PII làm việc.
- Cấu hình như production, trừ hạn mức request: pool PostgreSQL 10 kết nối, ghi trace bất đồng bộ, cache policy 5 giây.

Máy đo là laptop Intel Core i7-11800H chạy Docker 28.0.1 trên WSL2, có vài container khác đang mở nhưng gần như rảnh. Bản đo dùng Python 3.11.18, FastAPI 0.168.4, LiteLLM 1.110.2, uvicorn 0.58.0 và uvloop 0.24.0.

**Giới hạn**: p95 và mức tối đa dao động nhiều giữa các lượt vì máy đo không dành riêng. Khi so với Go, phải đo lại cả hai bản trong cùng một phiên, không so với con số tuyệt đối ở đây.

## Chạy lại

Lần đầu Docker build image backend khoảng 900 MB. Phép đo mất khoảng 5 phút.

```bash
docker compose -f eval/gateway_baseline.compose.yml up -d --build gateway
docker compose -f eval/gateway_baseline.compose.yml run --rm load
docker compose -f eval/gateway_baseline.compose.yml exec gateway python eval/run_gateway_baseline.py litellm
docker compose -f eval/gateway_baseline.compose.yml down -v
```
