# So 1.000 request giữa Gateway Python và Gateway Go

Chạy ngày 25/12/2026 ở commit `4da6040`, cho SC-013-03 trong [đặc tả 013](../../specs/013-go-gateway/spec.md). Router IRT là thật, hãng model là máy chủ giả nên không tốn tiền.

## Kết quả

**Đạt.** Cả 1.000 request cho cùng model, cùng chuỗi dự phòng, cùng các lượt gọi hãng và cùng chi phí.

| Hạng mục | Số lượng |
|---|---:|
| Request gửi tới mỗi Gateway, gồm cả lượt gửi tiếp kết quả tool | 1.087 |
| Request Go phải chuyển sang Python | 0 |
| Câu hỏi gửi tới router | 828 |
| Request phải dùng model dự phòng | 269 |
| Lệch model, chuỗi dự phòng, lượt gọi hãng hoặc chi phí | 0 |
| Lệch ở chỗ khác | 6 |

Sáu request lệch đều gọi `gemini-4-neon`. Python gửi lời nhắc hệ thống cho model này dưới dạng tin nhắn của người dùng, còn Go gửi đúng chỗ. Đây là lỗi đã biết của bản Python, ghi trong [đặc tả](../../specs/013-go-gateway/spec.md#lỗi-của-bản-python-mà-go-không-lặp-lại).

Trong 1.000 request có 957 lượt thành công. Số còn lại là lỗi cố ý, và hai bản trả cùng mã: 60 lượt lỗi từ hãng model, 38 lượt không có model phù hợp (gồm cả app không được gửi ra ngoài), 12 lượt phản hồi rỗng hoặc bị cắt, 11 lượt chọn model app không được dùng, 9 lượt bị luật an toàn hoặc guardrail chặn.

## Lỗi tìm ra và đã sửa

Mã tool call do Go sinh ra ngắn hơn bản Python bốn ký tự. Client gửi lại mã này ở lượt sau, nên phần đầu vào ước lượng khác nhau và trần token đầu ra lệch một token (247 so với 248). Go giờ sinh mã dài bằng bản Python.

## Cách so

- 541 câu hỏi khác nhau từ bộ dữ liệu phát triển của router, trộn với tool, định dạng JSON, nội dung có PII và câu cố ý phá luật. Không dùng bộ held-out.
- Chín app với policy khác nhau: ưu tiên giá, ưu tiên chất lượng, có guardrail, giới hạn chi phí, một model, không được gửi ra ngoài.
- Hai Gateway dùng chung PostgreSQL, Redis, app và policy. Hãng giả gây cùng một sự cố cho cùng request và model: `429`, `5xx`, mất kết nối, sai key, phản hồi rỗng.
- Công cụ so toàn bộ câu trả lời, trace, nội dung gửi router và nội dung gửi hãng.
- Đã thử cố tình đặt sai chế độ router trong bản Go. Công cụ báo lệch ngay.

## Giới hạn

- Được bỏ qua khi so: mã ngẫu nhiên, thời gian đo, và khác biệt giữa `null` với trường vắng mặt hoặc `0.0` với `0`.
- Khi hai Gateway gửi cùng một nội dung tới router, chúng nhận chung một câu trả lời. Router thật có thể trả xác suất hơi khác nhau cho cùng một câu hỏi, nên hỏi hai lần sẽ tạo điểm lệch không phải do Gateway.
- Hãng quá giờ, ngắt mạch và phản hồi thiếu `usage` không nằm trong phép so này. `tests/contract` kiểm tra riêng các trường hợp đó.
- Không gọi model thật.

## Chạy lại

Cần Go 1.27.5, một database PostgreSQL và Redis chỉ dùng cho kiểm thử, và router local từ `infrastructure.yml`. Lần chạy này mất khoảng bốn phút.

```powershell
docker compose -f infrastructure.yml up -d --wait
$env:P135_TEST_POSTGRES_URL = "<địa chỉ database kiểm thử>"
$env:P135_TEST_REDIS_URL = "redis://127.0.0.1:6379/13"
.\.venv\Scripts\python.exe -m eval.compare_gateways --router-url http://127.0.0.1:8090 --count 1000 --out diffs.json
```

Lệnh kết thúc với mã 1 khi còn bất kỳ điểm lệch nào, kể cả sáu điểm đã biết ở trên.
