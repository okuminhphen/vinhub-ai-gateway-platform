# Đặc tả: Gateway Go cho `/v1`

**Mã**: `013-go-gateway`
**Ngày**: 2026-12-24
**Trạng thái**: Bản nháp, chờ chủ repo duyệt. Chưa có code Go.
**Nghiệp vụ**: F01 (định tuyến và gọi model), đọc cấu hình F02/F03, ghi trace F04

## Mục tiêu

Tách phần nhận và xử lý request của ứng dụng (`/v1`) thành một dịch vụ Go. FastAPI giữ phần AI và quản trị. Ứng dụng đang gọi VinHub không phải đổi gì.

Hoàn thành khi:

- Toàn bộ traffic `/v1` chạy qua Go, và cùng một bộ kiểm thử hợp đồng chạy xanh trên cả Python lẫn Go.
- Có số đo Python và Go trên cùng máy, cùng tải, để biết việc chuyển đổi được bao nhiêu.
- Quay lại Python được trong một phút, không phải khôi phục dữ liệu.

### Điều Go sẽ không giải quyết

Trong [bài đo tháng 12](../../docs/benchmarks/load-tests-2026-12.md), ở 65 request/giây máy router đã dùng 73,69% CPU. Ngoại suy tuyến tính, năm router hiện tại chạm trần quanh 88 request/giây. Gateway Go nhanh hơn vẫn phải chờ router với request `model=auto`.

Lợi ích đầy đủ chỉ có ở request chọn model cụ thể, request trúng cache, và khi streaming giữ nhiều kết nối mở. Muốn tăng thông lượng của `auto` thì phải tăng thêm router.

## Giả định

1. Chỉ chuyển `/v1/models` và `/v1/chat/completions`. `/api/v1` và Playground ở lại Python.
2. Python vẫn là nơi duy nhất chạy migration và quyết định policy nào hợp lệ.
3. PostgreSQL, Redis, Nginx và router IRT giữ nguyên.
4. Production chạy với `TRACE_ASYNC_ENABLED=true` và có Redis.

## Kiến trúc

```mermaid
flowchart LR
    App[Ứng dụng] --> N[Nginx]
    N -->|/v1, theo tỷ lệ| G[Gateway Go]
    N -->|/v1, phần còn lại| P[FastAPI]
    N -->|/api/v1| P
    G -->|cấu hình theo app| P
    G -->|request chưa hỗ trợ| P
    G -->|key, quyền app| DB[(PostgreSQL)]
    G -->|rate limit, trace| R[(Redis)]
    G -->|chọn model| I[Router IRT]
    G --> L[Các hãng model]
    R -->|ghi trace theo lô| P
    P --> DB
```

Ba quyết định định hình cách làm:

**Python tính cấu hình, Go chỉ dùng.** Luật chọn policy, đối chiếu catalog, khoảng giá và fingerprint nằm trong năm file Python dài khoảng 1.800 dòng và còn thay đổi. Viết lại bằng Go sẽ có hai bản luật dễ lệch nhau. Python mở một endpoint nội bộ trả gói cấu hình đã tính xong theo app. Go giữ gói đó trong bộ nhớ vài giây và xóa khi Redis báo policy đổi. Python không nằm trên đường đi của từng request.

**Trường hợp chưa hỗ trợ thì chuyển nguyên request sang Python.** Gói cấu hình ghi rõ app có dùng tính năng Go chưa làm hay không, ví dụ A/B routing hoặc policy đời cũ. Go chuyển request trước khi trừ rate limit và trước khi gọi model, nên không bị tính hai lần. Nhờ vậy đưa Go vào chạy sớm được, rồi mở rộng dần.

**Trace đi qua Redis Stream có sẵn.** Python đã có luồng đọc `vinhub:f04:traces` và ghi PostgreSQL theo lô. Go chỉ cần đẩy đúng JSON của `RequestTrace` vào stream đó.

### Phương án đã loại

| Phương án | Lý do loại |
|---|---|
| Viết lại toàn bộ backend | 99 endpoint. Phần lớn là quản trị và đánh giá, ít traffic và không cần Go. |
| Go đọc thẳng bảng policy rồi tự tính | Hai bản luật F03 phải giữ khớp, kể cả hash và làm tròn tiền. |
| Go chỉ chuyển tiếp, Python vẫn xử lý | Thêm một chặng mà không giảm tải cho Python. |

## Chia khối và thứ tự làm

| Khối | Trách nhiệm | Cần có trước |
|---|---|---|
| `contract-tests` | Kiểm thử HTTP chạy được với cả hai bản, và số đo gốc của Python | Không |
| `runtime-config` | Endpoint nội bộ của Python trả gói cấu hình theo app | Không |
| `gw-core` | HTTP, xác thực key, rate limit, kiểm tra schema, `/v1/models`, chuyển tiếp sang Python | `contract-tests`, `runtime-config` |
| `safety` | Che PII, nhận diện prompt injection, guardrail | `gw-core` |
| `providers` | Gọi OpenAI, Anthropic, DeepSeek, Qwen, Gemini | `gw-core` |
| `routing` | Lọc model, gọi router IRT, model dự phòng, ngắt mạch | `safety`, `providers` |
| `traces` | Tính chi phí, đẩy trace, dự phòng khi Redis lỗi | `routing` |
| `response-cache` | Đọc và ghi cache chung định dạng với Python | `routing` |
| `cutover` | So song song, tăng tỷ lệ, gỡ `/v1` khỏi Python | Tất cả khối trên |

**Điểm dừng sau `contract-tests`.** Bài đo trước gộp CPU của Gateway, PostgreSQL, Redis, Nginx và bộ phát tải, nên chưa biết riêng Gateway Python tốn bao nhiêu. Nếu đo riêng cho thấy phần này nhỏ, mục tiêu hiệu năng bên dưới phải sửa trước khi viết tiếp.

Streaming cần đặc tả riêng sau `cutover`. Gateway hiện khôi phục và lọc PII trên câu trả lời hoàn chỉnh. Khi phát từng đoạn, một số điện thoại có thể bị cắt đôi giữa hai đoạn, nên phải thiết kế lại phần này.

## Yêu cầu

### Hợp đồng HTTP

- **FR-013-01**: Go trả cùng mã HTTP, `error.type`, `error.code`, header và cấu trúc JSON với Python cho mọi trường hợp ở [Contracts mục 2.1 và 3.2](../../docs/Contracts.md). Được phép khác `request_id`, thời gian và độ trễ.
- **FR-013-02**: Go giữ nguyên thứ tự kiểm tra của Python (đã chạy thử ngày 24/12/2026). Bộ kiểm thử có ca vi phạm hai điều kiện cùng lúc để ghim thứ tự này:
  1. JSON hỏng: `422 SCHEMA_VALIDATION_ERROR`, kể cả khi key sai.
  2. Key sai: `401 UNAUTHORIZED`. App đã tắt: `403 FORBIDDEN`.
  3. Sai schema: `422 SCHEMA_VALIDATION_ERROR`, chưa trừ rate limit.
  4. Hết hạn mức: `429 RATE_LIMIT_EXCEEDED`.
  5. `stream: true`: `400 STREAM_NOT_SUPPORTED`.
  6. Tham số chưa hỗ trợ: `400 UNSUPPORTED_PARAMETER`. Sau đó mới kiểm tra tool và định tuyến.
- **FR-013-03**: Mọi phản hồi có `x-request-id`, kể cả lỗi trước khi định tuyến.

### Cấu hình và quyền

- **FR-013-04**: Python cung cấp `GET /internal/v1/gateway-config/{app_id}`, yêu cầu token nội bộ riêng. Nginx không mở đường dẫn này ra ngoài.
- **FR-013-05**: Gói cấu hình gồm phiên bản policy, `config_hash`, `activation_id`, guardrail đang gắn, các model đã qua đối chiếu catalog kèm khoảng giá, giới hạn, quyền egress, fingerprint và danh sách lý do Go chưa phục vụ được. Gói chỉ chứa tên tham chiếu của key provider, không chứa key.
- **FR-013-06**: Go dùng gói trong `POLICY_CACHE_TTL_S` giây. Khi không gọi được Python, Go dùng tiếp gói cũ tối đa `POLICY_STALE_MAX_S` giây, sau đó trả `503 SERVICE_UNAVAILABLE`.
- **FR-013-07**: Go kiểm tra Gateway key trong PostgreSQL ở mỗi request như Python, nên key bị thu hồi mất hiệu lực ngay. Tài khoản PostgreSQL của Go chỉ được `SELECT` trên `api_keys`, `applications` và `provider_credentials`.
- **FR-013-08**: Go dùng chung bộ đếm rate limit trong Redis với Python: cùng khóa, cùng đoạn Lua. App không được cộng thêm hạn mức khi traffic chia hai bên.

### An toàn dữ liệu

- **FR-013-09**: Prompt phải được che PII và khóa bí mật trước khi gửi tới router hoặc hãng model. Lỗi hoặc quá thời gian khi che thì chặn request, không gửi bản gốc.
- **FR-013-10**: Mẫu regex lấy từ một file xuất ra từ Python, kèm `SAFETY_RULES_VERSION` và SHA-256. Go từ chối khởi động nếu mã này khác với mã trong gói cấu hình.
- **FR-013-11**: Regex chuẩn của Go không có lookaround, trong khi luật hiện tại dùng nhiều. Go dùng `regexp2` có giới hạn thời gian. Kết quả che và cờ an toàn phải giống Python trên toàn bộ tập mẫu.
- **FR-013-12**: Log của Go không chứa prompt, câu trả lời, key hoặc nội dung lỗi gốc của provider.

### Định tuyến và gọi model

- **FR-013-13**: Với cùng gói cấu hình và cùng phản hồi của router, Go chọn cùng model, cùng thứ tự dự phòng và cùng lý do loại model như Python.
- **FR-013-14**: Chỉ thử model dự phòng theo `fallback_on`. Phản hồi rỗng luôn thử model tiếp theo. Hết giờ sau khi đã gọi ít nhất một model thì trả `504 GATEWAY_TIMEOUT`.
- **FR-013-15**: Router lỗi thì dùng `ROUTER_DEFAULT_MODEL`, sau đó xếp theo giá.
- **FR-013-16**: Go chỉ gọi endpoint chính thức của từng hãng và chỉ dùng key đúng hãng. Biến đổi địa chỉ provider để kiểm thử chỉ có tác dụng khi `APP_ENV=test`.

### Trace và chi phí

- **FR-013-17**: Mỗi request sinh đúng một trace. Python đọc được trace của Go bằng `RequestTrace` hiện tại, không đổi schema.
- **FR-013-18**: Chi phí tính bằng số thập phân chính xác và bằng Python về giá trị. Không dùng `float64` cho tiền.
- **FR-013-19**: Redis lỗi thì Go ghi trace ra file tạm rồi gửi lại. Không ghi được cả hai nơi thì trả `503 SERVICE_UNAVAILABLE` như Python.

## Công nghệ

| Việc | Lựa chọn |
|---|---|
| HTTP | `net/http` chuẩn, không framework |
| PostgreSQL | `jackc/pgx` v5 |
| Redis | `redis/go-redis` v9 |
| Regex có lookaround | `dlclark/regexp2` |
| Tiền | `shopspring/decimal` |
| Chuẩn hóa Unicode | `golang.org/x/text/unicode/norm` |
| Gọi model | HTTP trực tiếp, không dùng LiteLLM |

Phiên bản Go và thư viện được ghim trong `go.mod` lúc bắt đầu. Máy hiện chưa cài Go.

## Cấu trúc thư mục

```text
gateway/
  cmd/gateway/main.go      khởi động, đọc biến môi trường
  internal/httpapi/        handler, schema, lỗi
  internal/auth/           Gateway key, rate limit
  internal/runtimeconfig/  lấy và giữ gói cấu hình
  internal/safety/         PII, injection, guardrail
  internal/routing/        lọc model, router IRT, dự phòng
  internal/provider/       một file cho mỗi hãng
  internal/trace/          chi phí, stream, file tạm
  testdata/golden/         mẫu vào và ra sinh từ Python
src/api/internal_gateway.py   endpoint gói cấu hình
tests/contract/               kiểm thử HTTP cho cả hai bản
```

## Lệnh

```powershell
go -C gateway build ./...
go -C gateway test -race ./...
go -C gateway vet ./...
.\.venv\Scripts\python.exe -m pytest tests/contract -v --gateway-url http://127.0.0.1:8000
.\.venv\Scripts\python.exe -m pytest tests/contract -v --gateway-url http://127.0.0.1:8100
```

Python nghe cổng 8000, Go nghe cổng 8100. CI thêm một job Go và chạy `tests/contract` với cả hai bản.

## Phong cách code

Lỗi trả về là giá trị có mã, không phải chuỗi tự do. Context đi xuyên suốt để hủy đúng lúc. Phụ thuộc truyền qua struct, không dùng biến toàn cục.

```go
type Error struct {
	Status  int
	Code    string
	Message string
}

func (e *Error) Error() string { return e.Code }

func (h *Handler) complete(ctx context.Context, caller auth.Caller, req ChatRequest) (*Completion, error) {
	if req.Stream {
		return nil, &Error{http.StatusBadRequest, "STREAM_NOT_SUPPORTED", "Streaming is not supported"}
	}
	cfg, err := h.config.For(ctx, caller.AppID)
	if err != nil {
		return nil, fmt.Errorf("load config for app %s: %w", caller.AppID, err)
	}
	return h.router.Route(ctx, cfg, caller, req)
}
```

## Kiểm thử

| Tầng | Kiểm tra gì | Cách làm |
|---|---|---|
| Đơn vị | Từng gói Go | `go test`, bảng ca kiểm thử |
| Mẫu chuẩn | PII, injection, guardrail, chi phí, payload từng hãng | Python sinh cặp vào và ra, Go phải cho kết quả giống hệt |
| Hợp đồng | Hành vi HTTP | `tests/contract` với provider và router giả lập, PostgreSQL và Redis thật |
| So song song | Quyết định định tuyến | Phát cùng 1.000 request vào hai bản, so model, chuỗi dự phòng, chi phí |
| Tải | Hiệu năng | Bộ phát tải ở máy riêng, tắt điều tiết Nginx, đo CPU và RAM từng container |

Mọi bài kiểm thử tự động dùng provider giả lập. Gọi model thật chỉ để thử nhanh trước khi chuyển traffic và cần chủ repo đồng ý vì tốn tiền.

## Giới hạn

- **Luôn làm**: thêm ca vào `tests/contract` khi đổi hành vi `/v1`. Sinh lại mẫu chuẩn khi đổi luật an toàn. Chạy kiểm thử của cả hai bản trước khi push.
- **Hỏi trước**: đổi schema PostgreSQL, đổi hợp đồng `/v1`, thêm thư viện Go ngoài bảng trên, gọi model thật, tăng tỷ lệ traffic trên production.
- **Không làm**: gửi prompt chưa che ra ngoài, ghi key hoặc prompt vào log, chạy migration từ Go, xóa `/v1` của Python trước khi Go giữ 100% traffic ổn định trong bảy ngày.

## Tiêu chí hoàn thành

- **SC-013-01**: `tests/contract` xanh 100% trên Python và Go.
- **SC-013-02**: Không có sai khác nào trên tập mẫu PII, injection, guardrail và chi phí.
- **SC-013-03**: 1.000 request so song song cho cùng model và cùng chuỗi dự phòng.
- **SC-013-04**: Trên cùng máy và cùng tải, Go dùng không quá một phần ba CPU cho mỗi request so với Python.
- **SC-013-05**: Ở 65 request/giây, thời gian Gateway thêm vào có p95 không quá 15 ms, không tính router và provider. RAM mỗi tiến trình không quá 128 MiB.
- **SC-013-06**: Tăng traffic theo các mức 5%, 25%, 50%, 100%. Mỗi mức giữ ít nhất 24 giờ, tỷ lệ lỗi không cao hơn Python.
- **SC-013-07**: Đưa tỷ lệ về 0% bằng cấu hình Nginx mất không quá một phút.

SC-013-04 và SC-013-05 là mục tiêu đề xuất, chưa có số đo làm căn cứ. Chốt lại sau khối `contract-tests`.

## Rủi ro

| Rủi ro | Cách giảm |
|---|---|
| Che PII khác Python, làm lộ dữ liệu | File luật dùng chung, mẫu chuẩn, chặn khi lỗi |
| `\w` và chữ hoa thường của tiếng Việt khác nhau giữa hai ngôn ngữ | Mẫu chuẩn có tiếng Việt dạng dựng sẵn và dạng tổ hợp |
| LiteLLM đang xử lý ngầm khác biệt giữa các hãng, nhất là Gemini | Ghi lại payload LiteLLM gửi đi làm mẫu chuẩn cho từng hãng |
| Sửa luật ở Python mà quên Go | Go không khởi động khi SHA-256 lệch, CI kiểm tra cả hai |
| Regex do Admin tự viết không chạy được ở Go | Python kiểm tra trước và đánh dấu app đó đi qua Python |

## Câu hỏi còn mở

1. Langfuse hiện nhận dữ liệu từ Gateway Python. Đề xuất chuyển việc gửi sang luồng ghi trace của Python để Go không phải làm lại. Cần xác nhận trước khối `traces`.
2. Có app nào đang bật cache phản hồi không? Nếu không, `response-cache` có thể làm sau `cutover`.
3. Production hiện còn cần chạy không? Nếu đã tắt sau demo, `cutover` sẽ làm trên máy local bằng Docker Compose.
