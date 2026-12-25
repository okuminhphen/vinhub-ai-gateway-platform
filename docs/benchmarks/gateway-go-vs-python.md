# Đo Gateway Go so với Gateway Python

Đo ngày 25/12/2026 ở commit `4da6040`, cho SC-013-04 và SC-013-05 trong [đặc tả 013](../../specs/013-go-gateway/spec.md). Hai bản được đo xen kẽ trong cùng một phiên. Hãng model và router đều là bản giả trong mạng kín.

## Kết luận

| Tiêu chí | Mục tiêu | Đo được | Kết quả |
|---|---|---|---|
| SC-013-04, CPU mỗi request so với Python | Không quá 33% | 25% model cụ thể, 29% `auto`, 26% `auto` có guardrail | Đạt |
| SC-013-05, giữ 65 request/giây `auto` với 1 CPU | Không lỗi | Không lỗi, tối đa 160 request/giây | Đạt |
| SC-013-05, thời gian thêm vào ở p95 | Không quá 15 ms | 8,8 ms, một trong ba lượt là 137 ms | Đạt khi máy không bận việc khác |
| SC-013-05, RAM | Không quá 128 MiB | 64 MiB lúc cao nhất | Đạt |

Trên một CPU, Go nhận được gấp 5–6 lần số request của Python và dùng chưa tới một phần năm RAM.

## So hai bản

Mỗi Gateway chạy một tiến trình, giới hạn 1 CPU. Mỗi ô là giá trị giữa của ba lượt, trong ngoặc là thấp nhất và cao nhất.

CPU và thời gian thêm vào đo ở nhịp đều 16 request/giây:

| Tình huống | Bản | CPU mỗi request (ms) | Thêm vào p50 (ms) | Thêm vào p95 (ms) | Tối đa (request/giây) |
|---|---|---:|---:|---:|---:|
| Model cụ thể | Python | 21,9 (21,7–37,9) | 29,3 (28,4–46,3) | 91,2 (42,2–120,1) | 29,9 (29,7–39,7) |
| | Go | 5,4 (5,4–6,1) | 5,9 (5,8–6,0) | 7,5 (7,3–9,8) | 154,3 (131,6–160,9) |
| `auto` | Python | 24,2 (23,4–25,5) | 31,9 (31,8–32,4) | 38,0 (36,8–43,2) | 27,0 (26,1–29,4) |
| | Go | 6,9 (6,6–7,3) | 7,4 (7,2–7,7) | 11,6 (10,8–12,2) | 160,5 (158,3–186,0) |
| `auto` có guardrail | Python | 29,7 (24,6–38,4) | 36,2 (32,6–37,1) | 54,0 (38,1–2.036,8) | 25,9 (10,0–28,8) |
| | Go | 7,6 (7,5–7,8) | 8,2 (8,2–8,3) | 12,5 (12,3–13,5) | 152,3 (65,3–155,0) |

Go ở nhịp 65 request/giây, mức mà bản Python không giữ được với một tiến trình:

| Tình huống | CPU mỗi request (ms) | Thêm vào p50 (ms) | Thêm vào p95 (ms) |
|---|---:|---:|---:|
| Model cụ thể | 4,8 (4,7–4,9) | 5,3 (5,2–5,5) | 6,9 (6,7–7,4) |
| `auto` | 5,8 (5,5–8,6) | 6,7 (6,3–9,3) | 8,8 (8,3–137,2) |
| `auto` có guardrail | 6,8 (6,6–8,4) | 7,5 (7,5–9,6) | 11,5 (11,0–13,7) |

- RAM khi rảnh: Python 338 MiB, Go 31 MiB. Lúc cao nhất: Python 357 MiB, Go 64 MiB.
- FastAPI vẫn làm một phần việc cho request của Go: lưu trace và cấp cấu hình. Phần này tốn 0,5–0,6 ms CPU mỗi request ở nhịp 16 request/giây. Cộng cả vào thì Go vẫn dưới một phần ba Python: 27%, 31% và 28%.
- Không request nào lỗi ở cả hai bản. Cả phiên có 30.493 request, và PostgreSQL có đúng 30.493 trace.

## Mức dao động do máy đo

Máy đo là laptop đang dùng hằng ngày. Windows Defender thỉnh thoảng quét và chiếm từ một tới năm CPU, làm p95 của cả hai bản tăng vọt.

| Lần đo Go, 65 request/giây `auto` | p95 thêm vào (ms) |
|---|---|
| Phiên chính, ba lượt | 8,8 · 137,2 · 8,3 |
| Đo thêm, sáu lượt đầu lúc máy yên | 12,0 · 10,5 · 10,2 · 12,5 · 14,1 · 10,2 |
| Đo thêm, ba lượt sau khi Defender chạy lại | 37,6 · 17,1 · 15,4 |

Trước phiên chính có một phiên bị bỏ vì Defender quét gần như suốt lúc đo. Ở phiên đó Go dùng 14–20% CPU so với Python, nhưng p95 của `auto` ở 65 request/giây là 16,4 ms, vượt mục tiêu. Một lần đo thêm khác bị bỏ vì máy chạy 100% CPU, p95 từ 29 tới 448 ms.

Vì vậy, 15 ms là mức đạt được khi máy còn CPU trống. Trên máy chủ production cần đo lại trước khi chuyển traffic.

## Lỗi tìm ra khi đo và đã sửa

- **Go từ chối request lành khi quá tải.** Với 200 request cùng lúc trên 1 CPU, lần thử đầu có 9 request lỗi `500` và 14 request lỗi `503`. Mỗi luật an toàn có hạn 500 ms tính theo giờ thực, nên luật bị ngắt để nhường CPU sẽ quá hạn dù chỉ cần vài mili giây. Giờ số luật chạy cùng lúc bằng số CPU, phần còn lại chờ tới lượt. Sau khi sửa không còn lỗi.
- **Trace ghi sai lý do khi hết giờ.** Hết giờ chờ router đúng lúc đang che PII thì trace ghi `invalid_request`. Giờ ghi `IRT_DEADLINE_EXCEEDED`.

## Cần biết trước khi chuyển traffic

- **App có guardrail dùng regex tự viết vẫn do Python phục vụ**, nên không nhanh hơn. Guardrail trong phép đo này chỉ dùng từ khóa cấm. Phép đo gốc ngày 24/12 có một regex, nên không so trực tiếp hai con số "có guardrail" được.
- **Người dùng cuối khó nhận ra khác biệt.** Go bớt khoảng 23–28 ms mỗi request, còn model thường trả lời trong vài giây. Lợi ích nằm ở số tiến trình và RAM.
- **Router vẫn là điểm nghẽn của `auto`.** Router ở đây là bản giả, chờ 20 ms. Theo [bài đo tháng 12](load-tests-2026-12.md), cụm router production chạm trần quanh 88 request/giây.
- Khi 200 request cùng dồn vào 1 CPU, Go có lúc chờ Redis quá 250 ms. Nó tạm đếm hạn mức trong bộ nhớ và giữ trace trên đĩa rồi gửi lại, không mất trace nào. Hạn mức của app trong khoảng đó có thể lỏng hơn.

## Cách đo

- Nhịp đều trong 10 giây cho CPU và thời gian thêm vào. Mức tối đa đo trong 10 giây sau 3 giây khởi động: 24 request cùng lúc với Python, 200 với Go, đủ để mỗi tiến trình dùng hết 1 CPU. Request lỗi được đếm cả lúc khởi động.
- Thời gian thêm vào = thời gian client đo được trừ thời gian router và hãng giả giữ request đó. Hãng giả chờ 300 ms.
- CPU gồm cả phần ghi trace sau request, đã trừ mức CPU khi rảnh.
- Các điều kiện còn lại giống [số đo gốc của Gateway Python](gateway-python-baseline.md#cách-đo). Bản Python dùng cùng phiên bản thư viện với lần đo đó và cho số gần bằng: `auto` tốn 24,2 ms CPU so với 27,1 ms.

## Chạy lại

Đóng các chương trình nặng trước khi đo. Phép đo mất khoảng 11 phút, chưa tính lần đầu build image.

```bash
docker compose -f eval/gateway_baseline.compose.yml up -d --build gateway gateway-go
docker compose -f eval/gateway_baseline.compose.yml run --rm load
docker compose -f eval/gateway_baseline.compose.yml down -v
```
