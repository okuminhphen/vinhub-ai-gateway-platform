# Đặc tả: Gateway service (Go) và AI service (FastAPI)

**Mã**: `013-go-gateway`
**Ngày**: 2026-12-24
**Trạng thái**: Chủ repo đã đồng ý hướng tách hai service. Đã xong chặng A–E và T26: Go tự trả lời `/v1`, và có cấu hình triển khai để chia traffic. Production chưa có request nào đi qua Go.
**Nghiệp vụ**: F01 (định tuyến và gọi model), đọc cấu hình F02/F03, ghi trace F04
**Triển khai**: [Kế hoạch](plan.md) · [Danh sách việc](tasks.md)

## Mục tiêu

Tách VinHub thành hai service:

| | Gateway service (Go) | AI service (FastAPI) |
|---|---|---|
| Việc chính | Nhận mọi request từ ứng dụng và dashboard, gọi model, trả kết quả | Chọn model, đánh giá chất lượng, đề xuất policy |
| Gồm | `/v1`, đăng nhập, Gateway key, app, catalog, policy, guardrail, theo dõi request | Router IRT, Evaluation, Policy Advisor, A/B, mô phỏng |
| Ai gọi được | Bên ngoài, qua Nginx | Chỉ Gateway service |

Ứng dụng và dashboard đang dùng VinHub không phải đổi gì. Việc chuyển làm theo hai giai đoạn:

1. **Giai đoạn 1: `/v1`.** Đây là phần có tải và được lợi nhiều nhất.
2. **Giai đoạn 2: phần quản trị**, khoảng 64 endpoint của `/api/v1`. Chỉ bắt đầu khi giai đoạn 1 giữ 100% traffic ổn định. Trước khi làm cần bổ sung yêu cầu chi tiết vào đặc tả này.

Giai đoạn 1 hoàn thành khi:

- Toàn bộ traffic `/v1` chạy qua Go, và cùng một bộ kiểm thử hợp đồng chạy xanh trên cả Python lẫn Go.
- Có số đo Python và Go trên cùng máy, cùng tải, để biết việc chuyển đổi được bao nhiêu.
- Quay lại Python được trong một phút, không phải khôi phục dữ liệu.

### Điều Go sẽ không giải quyết

Trong [bài đo tháng 12](../../docs/benchmarks/load-tests-2026-12.md), ở 65 request/giây máy router đã dùng 73,69% CPU. Ngoại suy tuyến tính, năm router hiện tại chạm trần quanh 88 request/giây. Gateway Go nhanh hơn vẫn phải chờ router với request `model=auto`.

Lợi ích đầy đủ chỉ có ở request chọn model cụ thể, request trúng cache, và khi streaming giữ nhiều kết nối mở. Muốn tăng thông lượng của `auto` thì phải tăng thêm router.

## Giả định

1. Trong giai đoạn 1, `/api/v1` và Playground vẫn ở Python.
2. Trong giai đoạn 1, Python là nơi duy nhất chạy migration và quyết định policy nào hợp lệ. Hai việc này sang Go ở giai đoạn 2.
3. PostgreSQL, Redis, Nginx, router IRT và dashboard Next.js giữ nguyên.
4. Hai service dùng chung một PostgreSQL. Mỗi bảng chỉ có một service được ghi.
5. Production chạy với `TRACE_ASYNC_ENABLED=true` và có Redis.

## Kiến trúc

Sơ đồ giai đoạn 1. Khi giai đoạn 2 xong, Nginx chỉ còn trỏ tới Go và FastAPI chỉ nhận request từ Go.

```mermaid
flowchart LR
    App[Ứng dụng] --> N[Nginx]
    N -->|"/v1, theo tỷ lệ"| G[Gateway Go]
    N -->|"/v1, phần còn lại"| P[FastAPI]
    N -->|"/api/v1"| P
    G -->|"cấu hình theo app"| P
    G -->|"request chưa hỗ trợ"| P
    G -->|"key, quyền app"| DB[(PostgreSQL)]
    G -->|"rate limit, trace"| R[(Redis)]
    G -->|"chọn model"| I[Router IRT]
    G --> L[Các hãng model]
    R -->|"ghi trace theo lô"| P
    P --> DB
```

Ba quyết định định hình cách làm:

**Giai đoạn 1: Python tính cấu hình, Go chỉ dùng.** Luật chọn policy, đối chiếu catalog, khoảng giá và fingerprint nằm trong năm file Python dài khoảng 1.800 dòng và còn thay đổi. Viết lại ngay bằng Go sẽ có hai bản luật chạy cùng lúc và dễ lệch nhau. Python mở một endpoint nội bộ trả gói cấu hình đã tính xong theo app. Go giữ gói đó trong bộ nhớ vài giây và bỏ đi khi mã phiên bản trong Redis đổi. Python không nằm trên đường đi của từng request.

Trần token đầu ra và chi phí giữ chỗ phụ thuộc độ dài từng request, nên Go tự tính phần này.

**Trường hợp chưa hỗ trợ thì chuyển nguyên request sang Python.** Gói cấu hình ghi rõ lý do, ví dụ A/B routing, policy đời cũ hoặc regex tự viết. Go chuyển request trước khi trừ rate limit và trước khi gọi model, nên không bị tính hai lần. App bật cache dùng quy tắc tương thích ở FR-013-28.

**Trace đi qua Redis Stream có sẵn.** Python đã có luồng đọc `vinhub:f04:traces` và ghi PostgreSQL theo lô. Go chỉ cần đẩy đúng JSON của `RequestTrace` vào stream đó. Luồng này chỉ chạy khi `TRACE_ASYNC_ENABLED=true`, nên khi biến này tắt hoặc Go không có `REDIS_URL` thì mọi request chat do Python phục vụ.

### AI service chạy thành hai tiến trình

Cùng một service nhưng tách tiến trình, vì tải khác hẳn nhau:

- **Router IRT**: mọi request `auto` đều đi qua và tốn nhiều CPU, nên chạy nhiều bản.
- **Phần còn lại**: ít người dùng, một bản là đủ. Một lượt đánh giá nặng không làm chậm request của khách.

### Xác thực giữa hai service

Gateway xác định người gọi là ai và có quyền gì. AI service chỉ xác nhận request đến từ Gateway, không giữ mật khẩu và không tự đăng nhập ai.

Hiện `/route`, `/latency` và `/models` của router không kiểm tra token, chỉ dựa vào mạng riêng. Đặc tả này bổ sung token cho các endpoint đó.

### Phương án đã loại

| Phương án | Lý do loại |
|---|---|
| Viết lại toàn bộ trong một lần | 99 endpoint. Lâu mới chạy được bản đầu tiên và khó tìm nguyên nhân khi lỗi. |
| chi thay cho Gin | chi gần thư viện chuẩn hơn, nhưng chủ repo ưu tiên framework phổ biến và dễ tìm người làm. |
| Fiber | Không chạy trên `net/http`, nên kém tương thích với thư viện chuẩn. |
| ORM như GORM | Repo đang dùng SQL thuần. `sqlc` giữ nguyên câu SQL và vẫn kiểm tra kiểu lúc biên dịch. |
| Go đọc thẳng bảng policy rồi tự tính | Hai bản luật F03 phải giữ khớp, kể cả hash và làm tròn tiền. |
| Go chỉ chuyển tiếp, Python vẫn xử lý | Thêm một chặng mà không giảm tải cho Python. |

## Chia khối và thứ tự làm

| Khối | Trách nhiệm | Cần có trước |
|---|---|---|
| `contract-tests` | Kiểm thử HTTP chạy được với cả hai bản, và số đo gốc của Python | Không |
| `internal-auth` | Token nội bộ giữa hai service, áp dụng cho cả router IRT | Không |
| `runtime-config` | Endpoint nội bộ của Python trả gói cấu hình theo app | `internal-auth` |
| `gw-core` | HTTP, xác thực key, rate limit, kiểm tra schema, `/v1/models`, chuyển tiếp sang Python | `contract-tests`, `runtime-config` |
| `safety` | Che PII, nhận diện prompt injection, guardrail | `gw-core` |
| `providers` | Gọi OpenAI, Anthropic, DeepSeek, Qwen, Gemini | `gw-core` |
| `routing` | Lọc model, gọi router IRT, model dự phòng, ngắt mạch | `safety`, `providers` |
| `traces` | Tính chi phí, đẩy trace, dự phòng khi Redis lỗi | `routing` |
| `response-cache` | Dùng chung hash Redis, HMAC, Fernet, TTL và thế hệ với Python theo spec 007 | `runtime-config`, `routing`, `traces` |
| `cutover` | So song song, tăng tỷ lệ, gỡ route `/v1` khỏi Python. Code phía sau giữ lại cho Playground tới giai đoạn 2. | Tất cả khối trên |
| `streaming` | Hỗ trợ `stream: true`, có đặc tả riêng | `cutover` |
| `admin-api` | Giai đoạn 2: đăng nhập, app, catalog, policy, guardrail, theo dõi request | `cutover` |

**Điểm dừng sau `contract-tests`.** Bài đo trước gộp CPU của Gateway, PostgreSQL, Redis, Nginx và bộ phát tải, nên chưa biết riêng Gateway Python tốn bao nhiêu. Nếu đo riêng cho thấy phần này nhỏ, mục tiêu hiệu năng bên dưới phải sửa trước khi viết tiếp.

Streaming cần đặc tả riêng vì Gateway hiện khôi phục và lọc PII trên câu trả lời hoàn chỉnh. Khi phát từng đoạn, một số điện thoại có thể bị cắt đôi giữa hai đoạn, nên phải thiết kế lại phần này.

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

- **FR-013-04**: Python cung cấp `GET /internal/v1/gateway-config/{app_id}`, yêu cầu token nội bộ. Nginx không mở đường dẫn này ra ngoài.
- **FR-013-05**: Gói cấu hình gồm phiên bản policy, `config_hash`, `activation_id`, guardrail đang gắn, các model đã qua đối chiếu catalog kèm khoảng giá, giới hạn, quyền egress, fingerprint và danh sách lý do Go chưa phục vụ được. Gói chỉ chứa tên tham chiếu của key provider, không chứa key.
- **FR-013-06**: Go dùng gói trong `POLICY_CACHE_TTL_S` giây. Mỗi request, Go so mã phiên bản cache trong Redis và lấy gói mới nếu mã đã đổi. Tên khóa Redis nằm trong gói, nên Go không cần cấu hình riêng. Khi không gọi được Python, Go dùng tiếp gói cũ tối đa `POLICY_STALE_MAX_S` giây, sau đó trả `503 SERVICE_UNAVAILABLE`.
- **FR-013-07**: Go kiểm tra Gateway key trong PostgreSQL ở mỗi request như Python, nên key bị thu hồi mất hiệu lực ngay. Khi PostgreSQL mất kết nối, key vừa kiểm tra xong được dùng tiếp tối đa `POLICY_STALE_MAX_S` giây, với điều kiện mã phiên bản trong Redis chưa đổi. Go áp dụng điều này cho cả `GET /v1/models`, còn Python chỉ áp dụng cho chat. Tài khoản PostgreSQL của Go chỉ được `SELECT` trên `api_keys`, `applications` và `provider_credentials`.
- **FR-013-08**: Go dùng chung bộ đếm rate limit trong Redis với Python: cùng khóa, cùng đoạn Lua. App không được cộng thêm hạn mức khi traffic chia hai bên. Mỗi request chỉ bị trừ một lần: Go trừ khi tự trả lời, Python trừ khi request được chuyển sang.

- **FR-013-24**: Go tính số token đầu vào ước lượng, trần token đầu ra và chi phí giữ chỗ cho từng request. Kết quả và cách làm tròn phải bằng Python, kể cả khi giá đổi giữa lúc request đang chạy.

### Cache phản hồi F01/F03/F04

- **FR-013-28**. Khi policy bật cache, FastAPI giữ `response_cache` trong `unsupported` cho Go cũ. Gói có thêm object `response_cache` gồm `ready`, `ttl_seconds`, `fingerprint` và `auto_fingerprint`. Python ghép fingerprint runtime với hash từng guardrail theo thứ tự áp dụng. Với `auto` dùng IRT, Python ghép thêm `:irt-attempt-timeout=<ms>`. Go mới chỉ gỡ riêng nhãn này nếu kho hai bên đã cấu hình, gói có đủ hai fingerprint, TTL hợp lệ, `policy_version` và `activation_id`. Gói cũ vẫn chuyển sang Python. App tắt cache giữ nguyên gói cũ.
- Sau xác thực, hạn mức, kiểm tra đầu vào, quyền model và guardrail, Go tra cache trước khi gọi router. Dùng HMAC và JSON UTF-8 như `ResponseCache.key`, gồm cả temperature, giới hạn token, lịch sử tool và tùy chọn khi có. Bỏ qua theo `Gateway._cache_bypass` và khi guardrail đã che PII. Chỉ ghi câu trả lời hoàn chỉnh, không bị lọc, không có PII, từ một lượt thành công của model chính.
- Hash `p135:f01:response:v1:<APP_ENV>:<app_id>` dùng ba script của `RedisCacheStore`, tối đa 128 mục, 65.536 byte mỗi bản mã, TTL 1–86.400 giây. Kiểm tra tuổi Fernet, khóa trong bản mã và quyền gọi model hiện tại. Xóa hash làm mất `@generation`, nên lượt miss đang chạy không thể ghi lại. Đọc Redis lỗi hoặc quá hạn thì gọi model với `bypass/store_unavailable`. Ghi lỗi vẫn giữ `miss`.
- Hit có ID mới, trace F04 và `gateway_metadata` liên kết `cache_source_request_id`, `usage=null`, chi phí 0, không có lượt gọi. Header `X-Gateway-Cache` phản ánh trạng thái. Client có thể gửi `bypass`.

| Biến dùng chung với FastAPI | Giá trị |
|---|---|
| `F01_RESPONSE_CACHE_KEY` | Cùng khóa Fernet base64url của 32 byte. Không đưa vào gói cấu hình hoặc log. |
| `F01_RESPONSE_CACHE_REDIS_URL` | Cùng database Redis ≥ 7.4 và cùng `APP_ENV`. Thiếu URL hoặc khóa thì Go chuyển app bật cache sang Python. |
| `F01_RESPONSE_CACHE_TIMEOUT_MS` | Mặc định 50 ms, từ 5 đến 500 ms, không thử lại. |

### Token nội bộ

- **FR-013-20**: Bên gọi ký token bằng khóa riêng Ed25519, bên nhận chỉ giữ khóa công khai. Mỗi bên gọi có khóa và mã khóa (`kid`) riêng. Trong giai đoạn 1, FastAPI cũng ký khi gọi router, vì Playground vẫn chạy ở đó.
- **FR-013-21**: Token có hạn tối đa 60 giây và ghi rõ service nhận. Khi request thay mặt một người dùng, token kèm mã người dùng, vai trò và app được phép.
- **FR-013-22**: AI service từ chối request thiếu token, sai chữ ký, hết hạn hoặc sai service nhận, trả `401`. Chỉ `/health` không cần token. Trong giai đoạn 1, yêu cầu này áp dụng cho router và các đường dẫn `/internal/` của FastAPI, vì dashboard vẫn gọi thẳng `/api/v1`.
- **FR-013-23**: Bên nhận chấp nhận nhiều khóa công khai cùng lúc để đổi khóa mà không phải dừng dịch vụ. Thiếu cấu hình khóa thì chỉ được bỏ qua kiểm tra ở `APP_ENV=development`.

### An toàn dữ liệu

- **FR-013-09**: Prompt phải được che PII và khóa bí mật trước khi gửi tới router hoặc hãng model. Lỗi hoặc quá thời gian khi che thì chặn request, không gửi bản gốc.
- **FR-013-10**: Mẫu regex lấy từ một file xuất ra từ Python, kèm `SAFETY_RULES_VERSION` và SHA-256. Mã này khác với mã trong gói cấu hình thì Go không tự phục vụ app đó mà chuyển request sang Python và ghi log lỗi, vì gói chỉ có theo từng app nên không kiểm tra được lúc khởi động.
- **FR-013-11**: Regex chuẩn của Go không có lookaround, trong khi luật hiện tại dùng nhiều. Go dùng `regexp2` có giới hạn thời gian. Số lần tìm chạy cùng lúc bằng số CPU, để giới hạn này không cắt nhầm request lành khi máy quá tải. Kết quả che và cờ an toàn phải giống Python trên toàn bộ tập mẫu.
- **FR-013-12**: Log của Go không chứa prompt, câu trả lời, key hoặc nội dung lỗi gốc của provider.

### Định tuyến và gọi model

- **FR-013-13**: Với cùng gói cấu hình và cùng phản hồi của router, Go chọn cùng model, cùng thứ tự dự phòng và cùng lý do loại model như Python.
- **FR-013-14**: Chỉ thử model dự phòng theo `fallback_on`. Phản hồi rỗng luôn thử model tiếp theo. Hết giờ sau khi đã gọi ít nhất một model thì trả `504 GATEWAY_TIMEOUT`.
- **FR-013-15**: Router lỗi thì dùng `ROUTER_DEFAULT_MODEL`, sau đó xếp theo giá.
- **FR-013-25**: Sau mỗi lượt gọi model, Go báo độ trễ cho router qua `POST /latency` như Python. Việc báo lỗi không ảnh hưởng câu trả lời.
- **FR-013-16**: Go chỉ gọi endpoint chính thức của từng hãng và chỉ dùng key đúng hãng. Biến đổi địa chỉ provider để kiểm thử chỉ có tác dụng khi `APP_ENV=test`.

### Trace và chi phí

- **FR-013-17**: Mỗi request sinh đúng một trace. Python đọc được trace của Go bằng `RequestTrace` hiện tại, không đổi schema.
- **FR-013-18**: Chi phí tính bằng số thập phân chính xác và bằng Python về giá trị. Không dùng `float64` cho tiền.
- **FR-013-19**: Redis lỗi thì Go ghi trace ra file tạm rồi gửi lại. Không ghi được cả hai nơi thì trả `503 SERVICE_UNAVAILABLE` như Python. Mỗi trace là một file trong `GATEWAY_TRACE_DIR`, nên nhiều tiến trình dùng chung được một thư mục và tiến trình chết giữa chừng không làm hỏng trace khác. Production bắt buộc đặt biến này, trỏ tới ổ đĩa còn nguyên sau khi khởi động lại. Gửi trùng thì Python nhận ra theo ID.
- **FR-013-26**: Một trace mà Python không đọc được thì chuyển sang stream `vinhub:f04:traces:rejected` và ghi log lỗi, các trace khác vẫn vào PostgreSQL.
- **FR-013-27**: FastAPI gửi metadata của trace do Go ghi sang Langfuse, sau khi trace đã vào PostgreSQL. Go đánh dấu trace bằng trường `source=go` trong stream và không giữ key Langfuse. Trace của Python không có dấu này vì Python gửi ngay khi xử lý request. Langfuse lỗi hoặc chậm không làm chậm việc ghi PostgreSQL. Trace gửi lỗi thì bỏ qua như bản Python, vì bản đầy đủ đã nằm trong PostgreSQL.

## Công nghệ

Phiên bản tra ngày 24/12/2026, ghim trong `gateway/go.mod` khi bắt đầu dùng từng thư viện.

| Việc | Lựa chọn | Phiên bản |
|---|---|---|
| Ngôn ngữ | Go | 1.27.5 |
| HTTP | `gin-gonic/gin`, chạy trên `net/http` | v1.12.0 |
| PostgreSQL | `jackc/pgx` | v5.13.0 |
| Truy vấn | `sqlc` sinh code Go từ SQL | v1.32.0 |
| Redis | `redis/go-redis` | v9.24.1 |
| Cấu hình | `caarlos0/env` đọc biến môi trường | v11.4.2 |
| Token nội bộ | `golang-jwt/jwt`, thuật toán EdDSA | v5.4.0 |
| Mật khẩu (giai đoạn 2) | `golang.org/x/crypto/scrypt`, đọc được hash hiện có | v0.62.0 |
| Regex có lookaround | `dlclark/regexp2` | v2.16.1 |
| Tiền | `shopspring/decimal` | v1.6.0 |
| Chuẩn hóa Unicode | `golang.org/x/text/unicode/norm` | v0.45.0 |
| Log | `log/slog` có sẵn, xuất JSON | |
| Số đo | `prometheus/client_golang` | v1.25.0 |
| Kiểm thử | `testing` có sẵn. PostgreSQL và Redis thật lấy từ `P135_TEST_POSTGRES_URL`, `P135_TEST_REDIS_URL` như test Python, không cần `testcontainers-go` | |
| Kiểm tra code | `golangci-lint`, `govulncheck` | v2.16.0, v1.11.0 |
| Đóng gói | Docker nhiều bước, image distroless, chạy không cần root | |

Gọi model bằng HTTP trực tiếp, không dùng LiteLLM hoặc SDK của hãng. Ngắt mạch provider tự viết để giống hành vi hiện tại.

Schema `/v1` kiểm tra bằng code viết tay, không dùng `ShouldBindJSON` của Gin, vì phải trả đúng mã lỗi và thứ tự lỗi như Python.

`*gin.Context` chỉ xuất hiện trong `internal/httpapi/`. Các gói khác nhận `context.Context` chuẩn, nên kiểm thử không cần Gin và sau này đổi framework chỉ sửa một thư mục. Gin chạy ở chế độ `release`, tạo bằng `gin.New()` và dùng `slog` thay cho log mặc định, vì log mặc định ghi cả query string.

## Cấu trúc thư mục

```text
gateway/                       Gateway service (Go)
  cmd/gateway/main.go          khởi động, tắt êm
  internal/config/             đọc biến môi trường
  internal/httpapi/            route Gin, middleware, schema, lỗi
  internal/auth/               Gateway key, rate limit, token nội bộ
  internal/runtimeconfig/      lấy và giữ gói cấu hình
  internal/cache/              cache phản hồi F01 dùng chung với Python
  internal/fernet/             mã hóa cache và giải mã key hãng
  internal/safety/             PII, injection, guardrail
  internal/routing/            lọc model, chi phí, gọi router IRT, dự phòng
  internal/provider/           một file cho mỗi hãng
  internal/completion/         luồng của một request chat, dựng trace
  internal/trace/              stream, file tạm
  internal/store/              code do sqlc sinh ra
  queries/                     câu SQL cho sqlc
  testdata/golden/             mẫu vào và ra sinh từ Python
  sqlc.yaml, .golangci.yml, Dockerfile
src/                           FastAPI, thu gọn dần thành AI service
src/api/internal_gateway.py    endpoint gói cấu hình
router/                        Router IRT, thuộc AI service
tests/contract/                kiểm thử HTTP cho cả hai bản
```

`internal/` là quy ước của Go: code trong đó không cho dự án khác import.

## Lệnh

```powershell
go -C gateway build ./...
go -C gateway test ./...
go -C gateway vet ./...
Push-Location gateway; golangci-lint run; Pop-Location
.\.venv\Scripts\python.exe -m pytest tests/contract -v --gateway python
.\.venv\Scripts\python.exe -m pytest tests/contract -v --gateway go
```

Python nghe cổng 8000, Go nghe cổng 8100. CI thêm một job Go và chạy `tests/contract` với cả hai bản. Kiểm tra tranh chấp dữ liệu (`go test -race`) chạy trong CI trên Linux, vì trên Windows cần cài thêm trình biên dịch C.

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
| Mẫu chuẩn | PII, injection, guardrail, chi phí, payload từng hãng, khóa và bản mã cache | Python sinh cặp vào và ra, Go phải cho kết quả giống hệt |
| Hợp đồng | Hành vi HTTP | `tests/contract` với provider và router giả lập, PostgreSQL và Redis thật |
| So song song | Quyết định định tuyến | Phát cùng 1.000 request vào hai bản, so model, chuỗi dự phòng, chi phí |
| Tải | Hiệu năng | Python và Go chạy container Linux với cùng mức CPU, router và provider giả. Đo CPU và RAM của riêng container Gateway. |

Mọi bài kiểm thử tự động dùng provider giả lập. Gọi model thật chỉ để thử nhanh trước khi chuyển traffic và cần chủ repo đồng ý vì tốn tiền.

## Giới hạn

- **Luôn làm**: thêm ca vào `tests/contract` khi đổi hành vi `/v1`. Sinh lại mẫu chuẩn khi đổi luật an toàn. Chạy kiểm thử của cả hai bản trước khi push.
- **Hỏi trước**: đổi schema PostgreSQL, đổi hợp đồng `/v1`, thêm thư viện Go ngoài bảng trên, gọi model thật, tăng tỷ lệ traffic trên production.
- **Không làm**: gửi prompt chưa che ra ngoài, ghi key hoặc prompt vào log, chạy migration từ Go trong giai đoạn 1, xóa `/v1` của Python trước khi Go giữ 100% traffic ổn định trong bảy ngày.

## Tiêu chí hoàn thành

- **SC-013-01**: `tests/contract` xanh 100% trên Python và Go.
- **SC-013-02**: Không có sai khác nào trên tập mẫu PII, injection, guardrail và chi phí.
- **SC-013-03**: 1.000 request so song song cho cùng model và cùng chuỗi dự phòng.
- **SC-013-04**: Đo bằng `eval/run_gateway_baseline.py` trong cùng một phiên, Go dùng không quá một phần ba CPU cho mỗi request so với Python ở cả ba tình huống. Theo số đo gốc, mức này là khoảng 9 ms với `auto`.
- **SC-013-05**: Một tiến trình Go với 1 CPU giữ được 65 request/giây `auto`, thời gian Gateway thêm vào có p95 không quá 15 ms, không tính router và provider. RAM không quá 128 MiB.
- **SC-013-06**: Tăng traffic theo các mức 5%, 25%, 50%, 100%. Mỗi mức giữ ít nhất 24 giờ, tỷ lệ lỗi không cao hơn Python.
- **SC-013-07**: Đưa tỷ lệ về 0% bằng cấu hình Nginx mất không quá một phút.
- **SC-013-08**: Router trả `401` cho mọi endpoint ngoài `/health`, và FastAPI trả `401` cho `/internal/`, khi không có token hợp lệ. Phần còn lại của FastAPI áp dụng ở giai đoạn 2.

SC-013-04 và SC-013-05 đã chốt theo [số đo gốc của Gateway Python](../../docs/benchmarks/gateway-python-baseline.md): một tiến trình Python tối đa khoảng 27 request/giây `auto`, thêm vào 61 ms ở p95 khi nhận 16 request/giây, và dùng 346 MiB RAM.

Kết quả ngày 25/12/2026: SC-013-03 đạt ([báo cáo](../../docs/benchmarks/gateway-go-same-answers.md)). SC-013-04 và SC-013-05 đạt trên laptop khi máy không bận việc khác ([báo cáo](../../docs/benchmarks/gateway-go-vs-python.md)). Cần đo lại trên máy chủ trước khi chuyển traffic.

## Rủi ro

| Rủi ro | Cách giảm |
|---|---|
| Che PII khác Python, làm lộ dữ liệu | File luật dùng chung, mẫu chuẩn, chặn khi lỗi |
| `\w` và chữ hoa thường của tiếng Việt khác nhau giữa hai ngôn ngữ | Mẫu chuẩn có tiếng Việt dạng dựng sẵn và dạng tổ hợp |
| LiteLLM đang xử lý ngầm khác biệt giữa các hãng, nhất là Gemini | Ghi lại payload LiteLLM gửi đi làm mẫu chuẩn cho từng hãng |
| Hai bản hiểu `\w`, `\b` và khoảng ký tự khác nhau | File luật ghi rõ từng lớp ký tự, không dùng ký hiệu tắt. Mỗi lần sửa `scripts/export_safety_golden.py` thì so thêm một tập ngẫu nhiên lớn. |
| Sửa luật ở Python mà quên Go | Go chuyển request sang Python khi SHA-256 lệch, CI kiểm tra cả hai |
| `regexp2` v2 còn mới | Đã chạy ở T11 và T12, kết quả giống Python trên toàn bộ mẫu và có giới hạn thời gian. Không cần quay về v1.12.0. |
| Regex do Admin tự viết không chạy được ở Go | Python kiểm tra trước và đánh dấu app đó đi qua Python |

## Lỗi của bản Python mà Go không lặp lại

Dòng đầu tìm ra khi so cách gọi model ở T17 và T18. Dòng cuối tìm ra khi rà soát bảo mật sau T22.
Các dòng còn lại là body hỏng hoặc hiếm gặp, tìm ra khi so schema ở T15.

| Bản Python | Bản Go |
|---|---|
| Hãng trả đối số tool dưới dạng object thì LiteLLM viết chữ có dấu thành mã `\u`. Tool call tên `multi_tool_use.parallel` được tách thành nhiều tool call. | Giữ nguyên chữ có dấu. Tên có dấu chấm là sai hợp đồng nên chuyển sang model dự phòng. |
| Body có byte không phải UTF-8, lồng quá sâu hoặc có số dài hơn 4.300 chữ số thì trả `400` với khung `{"detail": …}`. | Hai trường hợp đầu trả `422 SCHEMA_VALIDATION_ERROR`. Số dài đọc bình thường. |
| Nhận body UTF-16 và UTF-32, nhận `NaN`, `Infinity` và nửa cặp mã Unicode như `\ud83d` trong JSON Schema của tool. | Trả `422 SCHEMA_VALIDATION_ERROR`, vì đó không phải JSON hợp lệ hoặc không gửi tiếp cho hãng được. |
| Nhận tên trường nội bộ `schema_` thay cho `schema` trong `response_format`. | Trả `422 SCHEMA_VALIDATION_ERROR`. |
| Không giới hạn kích thước body, chỉ dựa vào Nginx. | Body lớn hơn 8 MiB trả `400 INPUT_TOO_LARGE`. |
| Che PII toàn bộ nội dung rồi mới xét trần đầu vào của app. | Bản gốc đã vượt trần thì từ chối ngay. Vẫn là `400 INPUT_TOO_LARGE`, riêng số byte trong thông báo có thể nhỏ hơn khi nội dung có PII. |

## Câu hỏi còn mở

1. Production có app nào đang bật cache phản hồi và đã cấu hình kho chung cho hai Gateway chưa?
2. Production hiện còn cần chạy không? Nếu đã tắt sau demo, `cutover` sẽ làm trên máy local bằng Docker Compose.
