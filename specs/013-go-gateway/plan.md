# Kế hoạch triển khai: Gateway service bằng Go

**Đặc tả**: [spec.md](spec.md) · **Danh sách việc**: [tasks.md](tasks.md)
**Ngày**: 2026-12-24 · **Trạng thái**: Chờ chủ repo duyệt
**Nhánh làm việc**: tách từ `develop`, vì `develop` đã có phần báo độ trễ về router (`POST /latency`) mà `main` chưa có

## Tóm tắt

Làm giai đoạn 1 của đặc tả: chuyển `/v1` sang Go với Gin, giữ nguyên hành vi. Thứ tự việc theo ba nguyên tắc:

1. **Đo trước, viết sau.** Bộ kiểm thử và số đo gốc của Python có trước dòng Go đầu tiên.
2. **Phần dễ hỏng làm sớm.** Che PII và gọi Gemini là hai chỗ dễ lệch nhất, nên kiểm chứng trước khi xây phần còn lại.
3. **Luôn có đường lui.** Go chưa phục vụ được request nào thì chuyển request đó sang Python.

## Những gì tìm được khi đọc code

Các điểm này làm thay đổi cách chia việc. Đặc tả đã được sửa theo.

| Phát hiện | Ảnh hưởng |
|---|---|
| Trần token và chi phí giữ chỗ phụ thuộc độ dài từng request (`_token_plan`, `input_token_bound`) | Python không tính sẵn được phần này. Go phải tính, và so với Python bằng mẫu chuẩn. |
| Python đã gom sẵn policy, guardrail, catalog và quyền egress trong `Approved` | Gói cấu hình dựng từ đó, không viết lại truy vấn. |
| Mỗi request, Python so mã phiên bản cache trong Redis, không chỉ chờ thông báo | Go làm giống vậy để policy mới có hiệu lực ngay cả khi lỡ thông báo. |
| Khi PostgreSQL mất kết nối, key vừa kiểm tra xong vẫn được dùng trong thời gian ngắn | Go cần có hành vi này, nếu không sẽ kém chịu lỗi hơn Python. |
| FastAPI vẫn tự gọi router cho Playground và phần `/v1` chưa chuyển | Mỗi bên gọi router cần một khóa ký riêng, không chỉ Go. |
| Gemini đi qua API riêng của Google, bốn hãng còn lại đi qua API kiểu OpenAI | Gemini là một việc riêng. App dùng `auto` thường có model Gemini, nên thiếu Gemini thì hầu hết traffic vẫn phải về Python. |
| Playground dùng chung `src/services/gateway.py` với `/v1` | Sau khi chuyển xong chỉ gỡ được route `/v1`. Phần code phía sau giữ tới giai đoạn 2. |
| Địa chỉ của từng hãng được ghim trong code | Bản Python để kiểm thử đổi địa chỉ sang provider giả ở tiến trình test, không sửa code production. |

## Quyết định kỹ thuật

- **Kiểm thử hợp đồng gọi qua HTTP thật.** Cùng một bộ test, chọn bản cần thử bằng tham số `--gateway python` hoặc `--gateway go`. Provider và router là máy chủ giả ghi lại request nhận được, nên kiểm tra được cả nội dung đã che PII hay chưa.
- **Đo trong Docker, giới hạn CPU như nhau.** Python và Go chạy container Linux với cùng mức CPU. Router giả, để số đo chỉ nói về Gateway. Dùng lại bộ đo ở nhánh `feature/scale-benchmark-irt`, bổ sung CPU và RAM của riêng Gateway.
- **Token nội bộ dùng PyJWT ở phía Python.** Backend và router chưa có thư viện JWT. Tự viết phần kiểm tra chữ ký rủi ro hơn thêm một thư viện phổ biến.
- **Bật kiểm tra token theo hai bước.** Bên gọi ký trước, router bắt buộc sau. Làm ngược lại sẽ làm hỏng production đang chạy.
- **Chia traffic theo request.** Dùng `split_clients` của Nginx với `$request_id`. Hệ thống ít app, nên chia theo app sẽ lệch xa tỷ lệ mong muốn.

## Đối chiếu nguyên tắc dự án

| Nguyên tắc | Cách tuân thủ |
|---|---|
| I. Spec dẫn dắt | Đặc tả sửa trước code. Mỗi việc ghi rõ yêu cầu nào được đáp ứng. |
| II. Phân tầng | [Nguyên tắc](../../.specify/memory/constitution.md) đang ghi frontend gọi FastAPI. Giai đoạn 1 không đổi điều này. Giai đoạn 2 phải sửa nguyên tắc trước. |
| III. Người dùng duyệt | Gọi model thật, triển khai lên server và mỗi mức tăng traffic đều chờ chủ repo đồng ý. |
| IV. Kiểm tra bằng dữ liệu thử | Provider và router giả, PostgreSQL và Redis thật, mẫu chuẩn sinh từ Python. |
| V. Dữ liệu | Che PII trước mọi lượt gửi ra ngoài. Key không nằm trong gói cấu hình và log. |

[Spec chung](../../docs/team-spec.md) đang ghi LiteLLM trên đường gọi provider. Cập nhật tài liệu này ở việc T28.

## Các chặng

```mermaid
flowchart LR
    A["A. Kiểm thử chung và số đo gốc"] --> B["B. Nền và phần rủi ro"]
    B --> C["C. Đường vào /v1"]
    C --> D["D. Gọi model và định tuyến"]
    D --> E["E. So sánh hai bản"]
    E --> F["F. Chuyển traffic"]
```

| Chặng | Việc | Xong chặng thì có gì |
|---|---|---|
| A | T01–T05 | Biết Gateway Python tốn bao nhiêu CPU cho mỗi request. Bộ test mô tả đúng hành vi hiện tại. |
| B | T06–T12 | Hai service xác thực nhau. Go chạy được, che PII giống Python. |
| C | T13–T16 | Mọi request `/v1` đi qua Go được. Go tự xử lý lỗi, key, hạn mức, còn lại chuyển sang Python. |
| D | T17–T23 | Go tự phục vụ trọn một request, có trace và chi phí. |
| E | T24–T25 | Bằng chứng hai bản chọn giống nhau, và số đo Go so với Python. |
| F | T26–T28 | `/v1` chạy hoàn toàn trên Go. |

### Điểm dừng để quyết định

- **Sau chặng A.** Nếu Gateway Python chỉ chiếm phần nhỏ CPU thì Go không giúp nhiều về hiệu năng. Khi đó chọn: sửa mục tiêu, hoặc dừng và chỉ tối ưu router.
- **Sau T11.** Nếu `regexp2` không cho kết quả giống Python trên toàn bộ mẫu, đổi sang bản v1. Nếu vẫn lệch, tách phần che PII thành lời gọi sang Python và tính lại lợi ích. Kết quả ngày 24/12/2026: v2 giống Python trên toàn bộ mẫu, giữ v2.
- **Sau chặng E.** Có đủ số liệu để quyết định có chuyển traffic hay không.

## Việc làm song song được

- T02 và T03, sau khi có T01.
- T06–T08 (xác thực và gói cấu hình) và T09–T12 (khung Go và luật an toàn).
- T17 và T19, vì hai phần không dùng chung file.

Các việc còn lại làm lần lượt vì dùng chung file hoặc cần kết quả của nhau.

## Rủi ro

| Rủi ro | Mức | Cách giảm |
|---|---|---|
| Go che PII thiếu, lộ dữ liệu ra ngoài | Cao | Làm sớm ở T11. Mẫu chuẩn có tiếng Việt. Lỗi thì chặn request. |
| Payload Gemini tự viết khác bản LiteLLM | Cao | Ghi lại payload thật LiteLLM gửi ở T04 rồi so từng trường ở T18. |
| Python đổi hành vi trong lúc đang viết Go | Vừa | Test hợp đồng chạy trên cả hai bản trong CI. Đổi `/v1` phải sửa cả hai. |
| Bật token nội bộ làm router từ chối bản Python đang chạy | Vừa | Hai bước: ký trước, bắt buộc sau. |
| Hai bản cùng chạy làm ngắt mạch provider mở lệch nhau | Thấp | Chấp nhận. Python hiện cũng đếm riêng từng tiến trình. |

## Cần chủ repo quyết định

Không câu nào chặn chặng A.

| Câu hỏi | Cần trước | Đề xuất |
|---|---|---|
| Cài Go 1.27.5 và `golangci-lint` lên máy này? | T09 | Đã đồng ý và đã cài ngày 24/12/2026 |
| Thêm PyJWT vào backend và router? | T06 | Đã đồng ý ngày 24/12/2026 |
| Tải image `golang` và `distroless`, cùng `govulncheck`? | Hết T09 | Đã đồng ý và đã tải ngày 24/12/2026 |
| Chuyển việc gửi Langfuse sang luồng ghi trace của Python? | T22 | Đã chốt 25/12/2026: có, cho trace của Go (FR-013-27) |
| Có app nào đang bật cache phản hồi? | T23 | Database local không có, T23 để sau giai đoạn 1 |
| Production còn cần chạy không? | T26 | Nếu không, chặng F làm trên máy bằng Docker Compose |
