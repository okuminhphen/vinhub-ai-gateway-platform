# Quickstart — Nghiệm thu F01 bằng provider giả lập

## Chuẩn bị và chạy

Chạy từ gốc repo sau khi triển khai các test mô tả trong [kế hoạch](plan.md). Dùng Python theo CI và cài dependencies của repo nếu môi trường chưa có. Bộ thử chỉ dùng dữ liệu tổng hợp, policy trong bộ nhớ và provider giả lập. Không cần cấu hình key, khởi động server hay kết nối tới provider.

~~~powershell
.\.venv\Scripts\Activate.ps1
python -X utf8 -m pip install -r requirements.txt
python -m pytest tests/test_services/test_prompt_routing.py tests/test_services/test_prompt_routing_integration.py -v
python -m pytest tests/ -v
~~~

Bước cài dependencies cần nguồn gói sẵn có. Các lệnh pytest chạy offline sau khi cài xong. Tên tệp test là đích triển khai của kế hoạch.

## Bộ thử chuẩn

- Fixture cấp quyền ứng dụng cho kỹ sư AI và quyền toàn hệ thống cho admin. Dùng thêm một danh tính ngoài phạm vi. P1 đặt `easy` theo A1 → B1 → A2, còn `medium` và `hard` có hai mục riêng cùng đặt A2 → B1 → A1. P2 đổi tuyến `easy` thành B1 → A1 → A2. P3 đặt `uncertain_difficulty` là `medium` và đổi tuyến `medium` thành B1 → A2 → A1. A1 và B1 ở hai provider ngoài. A2 là model nội bộ.
- Dùng đúng prompt có nhãn trong T01–T04 và T12. Cho mỗi provider trả chuỗi khác nhau để xác nhận kết quả thực sự đến từ model mong đợi. Spy của provider ghi thứ tự, mốc thời gian và payload thực nhận. Mọi adapter không đăng ký làm test thất bại. [Spec F01](spec.md)
- Clock bắt đầu tại 0 ms và bộ chờ giả lập tăng thời gian theo kịch bản. Công đoạn tức thời trong fixture tiêu 0 ms. Mặc định 100 ms mỗi lượt, 350 ms toàn request, tổng 100 đơn vị chi phí và 30 đơn vị hạch toán mỗi lượt, gồm lượt timeout. Các ca biên chỉ đổi giá trị liên quan. Không dùng thời gian ngủ thật để phân biệt 39 và 40 ms.
- Unit test chạy từng quy tắc phân loại, điều kiện model, kiểm tra quyền, ranh giới ngân sách và bộ che PII. Integration test chạy điểm vào dịch vụ và kiểm tra đồng thời kết quả cuối, call log độc lập của adapter và trace đã lọc. [Hợp đồng dịch vụ](contracts/f01-routing.md)

## Ma trận nghiệm thu

| Ca | Thiết lập và kích hoạt | Kết quả cần xác nhận |
| --- | --- | --- |
| T01–T04 và T12, FR-002–003, SC-001 | Gửi prompt có độ khó `easy`, `medium`, `hard` và prompt thiếu ngữ cảnh. Chạy lại T01 khi đổi P1 sang P2 rồi trở về P1. Với prompt thiếu ngữ cảnh, thử P1 và P3. | T01 chỉ A1, T02 và T12 chỉ A2 với hai nhãn khác nhau, T03 chỉ B1 với P2 rồi chỉ A1 với P1. T04 gọi A2 theo `hard` ở P1 và gọi B1 theo `medium` ở P3. Trace ghi đúng nhãn và policy. |
| Biên prompt rỗng | Gửi chuỗi rỗng và chuỗi chỉ chứa khoảng trắng từ app được phép. | Trả `invalid_prompt` với 0 lần phân loại và 0 lượt gọi provider. |
| T05, FR-004–005, FR-007, SC-002 | A1 tại 0 ms hết hạn ở 100 ms. B1 bắt đầu lúc 100 ms và trả sau 40 ms. Cho A1 trả muộn trong lúc chờ B1 hoặc sau khi đã chốt. | A1 → B1, mỗi model một lượt, A2 không được gọi. Chốt đúng một kết quả của B1 tại 140 ms, chi phí cộng dồn 60 đơn vị. Trace vẫn ghi A1 timeout và B1 thành công sau cả phản hồi muộn. |
| T06, FR-004, SC-002 | Sau khi A1 timeout, lần lượt cấu hình B1 bị cấm, không an toàn, cần 80 đơn vị khi chỉ còn 70, hoặc cần 100 ms khi chỉ còn 50 ms. Với ca thời gian, đặt deadline 150 ms, A2 cần 40 ms và trả trong 30 ms. | A1 → A2 ở mọi biến thể, B1 không nhận payload hoặc bị tính phí. Ở ca thời gian, kết quả đến lúc 130 ms và trong deadline. |
| Biên thời gian và chi phí, FR-004–005, SC-002 | Biến thể T06 với deadline 140/139 ms và A2 cần 40 ms. Kiểm tra riêng B1 cần 70 đơn vị với 70/69 còn lại. Đặt riêng deadline toàn request 100 ms, cho A1 trả lúc 100 ms hoặc muộn hơn. | A2 bắt đầu khi còn 40 ms và bị bỏ qua khi còn 39 ms, B1 bắt đầu khi còn đúng 70 đơn vị và bị bỏ qua khi còn 69. Khi kết quả đến đúng hạn chót hoặc muộn hơn, chỉ gọi A1 và trả một lỗi request_deadline. |
| Kiểm tra lại trước gửi, FR-004 | Sau khi A1 timeout ở 100 ms, cho B1 cần 50 ms và hết hạn request ở 150 ms. Chuẩn bị payload B1 tốn thêm 1 ms. A2 cần 40 ms và trả sau 30 ms. | B1 đủ thời gian khi bắt đầu chuẩn bị nhưng bị loại trước khi gọi. Chỉ gọi A1 → A2 và hạch toán hai lượt. |
| T07 và tuyến trống/trùng, FR-003–005, SC-002 | Loại mọi ứng viên trước lượt đầu. Lặp lại với chỉ A1 timeout và phần fallback trống hoặc không hợp lệ. Sau cùng cho cả ba timeout và chèn một ID model lặp trong tuyến. | Theo từng ca, thứ tự thực gọi là rỗng, chỉ A1 hoặc A1 → B1 → A2. Ca cả ba kết thúc ở 300 ms với 90 đơn vị. Mỗi ca có một lỗi no_route, không gọi lại model. |
| T08, FR-005, SC-002 | A1 trả lỗi khác timeout với chuỗi lỗi có bí mật mẫu. | Chỉ gọi A1. Trả provider_error công khai. Không lộ chuỗi lỗi thô trong kết quả, trace hoặc log F01. |
| Hủy từ caller | Caller hủy khi A1 đang chờ và request còn ngân sách. | Hủy dừng luồng chờ. Danh sách gọi chỉ có A1 và không ghi một lần fallback. |
| T09, FR-006–007, SC-003 | Dùng prompt hợp lệ có mai@example.test. A1 timeout, B1 thành công. | Spy của A1 và B1 đều thấy [EMAIL] và không thấy địa chỉ gốc. Kiểm tra bộ che nhận payload riêng của từng lượt ngay trước khi gửi. |
| T10, FR-006, SC-003 | Bộ che báo không an toàn ngay từ đầu. Lặp lại với biến thể A1 được gửi bản đã che và timeout, còn bộ che từ chối ở lượt B1. Thử cả khi A2 được cấp quyền nội bộ và khi bị cấm. | Ca đầu không có lượt ngoài. Ca biến thể không gửi B1, A1 chỉ nhận bản đã che. Nếu được phép, chỉ A2 còn được xét. Nếu bị cấm và không có model nội bộ hợp lệ, nhận lỗi no_route. |
| T11, FR-001 và FR-007, SC-003 | Gửi và đọc trace bằng danh tính ngoài phạm vi. Lặp lại bằng danh tính được phép, có key và PII tổng hợp ở dữ liệu thử. Cho A2 phản hồi nhắc lại địa chỉ gốc. | Truy cập ngoài quyền có 0 lượt gọi và 0 trace bị lộ. Trace được phép đọc khớp thứ tự và trạng thái từng lượt. Kết quả, trace và log F01 không chứa key, PII gốc hoặc nội dung lỗi nhạy cảm. |

Các ca biên bổ sung bằng fixture phải giữ mọi điều kiện còn lại hợp lệ để lỗi quan sát được chỉ do điều kiện đang thử. Ghi kết quả thực tế theo SC-001–SC-003 khi triển khai. Bộ thử ở đây xác minh hành vi với dữ liệu tổng hợp, còn policy production cần ngưỡng và bằng chứng hồi quy theo AIP-01.

## Kết quả nghiệm thu `002` (2026-11-17)

Chạy trên nhánh `feature/f01-gateway-routing`, Windows, venv Python 3.13.

| Lệnh | Kết quả |
| --- | --- |
| `ruff check src/ tests/` | Sạch |
| `python -m pytest tests/ -v` | 175 passed. Baseline trước thay đổi là 58 passed. |
| Ba file test F01 | 117 passed: `test_routing_models.py`, `test_prompt_routing.py` và `test_prompt_routing_integration.py` |

| Tiêu chí | Kết quả |
| --- | --- |
| SC-001 | Đạt. T01–T04 và T12 trả đúng nhãn, đúng model và đúng phiên bản policy với P1/P2/P3. Bộ thử gọi A1, A2, B1 trên ba provider giả lập. |
| SC-002 | Đạt. T05 trả kết quả B1 tại 140 ms với chi phí 60, bỏ qua phản hồi muộn của A1 ở 120 ms và 200 ms. T06 đạt ở các biến thể cấm, không an toàn, chi phí và thời gian, gồm biên 40/39 ms và 70/69 đơn vị. T07 có số lượt 0/1/3, ca cả ba timeout kết thúc ở 300 ms với chi phí 90. T08 có đúng một lượt và không lộ chuỗi lỗi. |
| SC-003 | Đạt. A1 và B1 chỉ nhận payload đã che. Khi che không an toàn, không có lượt gọi ra ngoài. Truy cập ngoài quyền có 0 lượt gọi và 0 trace. Trace, kết quả và log không chứa key hoặc PII gốc. |

T11 phát hiện bộ che mặc định chỉ che email, nên key nằm trong prompt vẫn được gửi ra ngoài. Đã sửa `redact_pii` để che cả bí mật nhận diện được.

Các mục còn lại thuộc [nghiệm thu tích hợp G1](spec.md#nghiệm-thu-tích-hợp-g1) và chưa làm trong `002`: Gateway API `POST /v1/chat/completions` và `GET /v1/models`, Small LLM classifier, tích hợp LiteLLM và danh sách lỗi retry, metadata gửi Playground F02 và Trace F04. Phạm vi PII và quyền egress production vẫn chờ team chốt.

## Demo một model thật local — 2026-11-20

Mốc đã chạy theo thứ tự F02 T023 → F03 T010 → F01 T022 → F02 T024 trên worktree develop local. Backend có PostgreSQL và API key riêng ở server. Lệnh bên dưới chạy từ gốc worktree develop. Với checkout này, Python nằm tại gốc repo chính, dùng đường dẫn tuyệt đối tới .venv/Scripts/python.exe hoặc kích hoạt môi trường đó trước.

### 1. F02 — Tài khoản và ứng dụng

Đặt DATABASE_URL và AUTH_SECRET riêng dài ít nhất 32 ký tự trong .env. Khởi động PostgreSQL. Với hạ tầng local đang dùng, container là p135-infra-postgres-1, cổng host 5433.

~~~powershell
docker start p135-infra-postgres-1
python -m src.manage_user --email demo.admin@example.test --role platform_admin
python -m src.manage_user --email demo.engineer@example.test --role ai_engineer
python -m uvicorn src.main:app --host 127.0.0.1 --port 8019
~~~

CLI hỏi mật khẩu qua terminal rồi dùng PostgresApplicationStore.add_user để lưu hash. Đăng nhập Engineer và tạo app IT Helpdesk live demo qua Applications. Lấy ID app để cấu hình bước sau. Tài khoản và app đã tồn tại có thể dùng lại. CLI giữ lỗi rõ ràng khi trùng email. Tài khoản tạo trong lượt nghiệm thu này có thông tin đăng nhập riêng tại data/local-demo-accounts.json của worktree, được Git bỏ qua.

### 2. F03 — Nạp catalog thử theo app

Xác nhận key server truy cập được model và cho phép thử quota trước lượt sinh phản hồi. Lượt này người giao việc cho phép thử với chi phí tối thiểu. Chọn gpt-5-nano sau khi kiểm tra endpoint model bằng key của dự án. Giá dùng cho lần nghiệm thu là 0.05 USD/triệu input token và 0.40 USD/triệu output token. Ghi cấu hình sau trong .env, thay APP_ID bằng app đã tạo.

~~~dotenv
APP_ENV=development
LIVE_DEMO_ENABLED=false
LIVE_DEMO_APP_ID=APP_ID
LIVE_DEMO_MODEL=gpt-5-nano
LIVE_DEMO_PRICE_IN=0.05
LIVE_DEMO_PRICE_OUT=0.40
LIVE_DEMO_QUOTA_CONFIRMED=true
LIVE_DEMO_EGRESS_CONFIRMED=true
LIVE_DEMO_MAX_COST_USD=0.01
LIVE_DEMO_MAX_INPUT_TOKENS=2048
LIVE_DEMO_MAX_OUTPUT_TOKENS=64
LIVE_DEMO_REASONING_EFFORT=minimal
LIVE_DEMO_ATTEMPT_TIMEOUT_MS=15000
LIVE_DEMO_REQUEST_TIMEOUT_MS=20000
~~~

~~~powershell
python -m src.manage_demo --admin-email demo.admin@example.test
python -m src.manage_demo --admin-email demo.admin@example.test
~~~

Cùng cấu hình giữ nguyên model ID, policy ID và version. Catalog lưu secret_ref=OPENAI_API_KEY. Ba nhãn easy/medium/hard cùng trỏ một model, mỗi route chỉ có một ứng viên. Snapshot gắn đúng app, giữ ngân sách USD và giới hạn token đã cấu hình. Thao tác nạp dùng các bảng nền hiện có, khóa giao dịch khi cấp số phiên bản và giữ nguyên luồng kích hoạt policy của F03.

[Giá model đã đối chiếu](https://developers.openai.com/api/docs/models/gpt-5-nano) · [Tham số giới hạn output](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) · [Retry và timeout của SDK](https://github.com/openai/openai-python#retries)

### 3. F01 — Khởi động Gateway và Playground

Dừng backend tạm ở bước 1 rồi khởi động lại với demo được bật. Cấu hình môi trường của tiến trình ưu tiên hơn .env. Nếu shell có OPENAI_API_KEY cũ, xóa giá trị ở tiến trình để backend đọc đúng .env của worktree.

~~~powershell
Remove-Item Env:OPENAI_API_KEY -ErrorAction SilentlyContinue
$env:LIVE_DEMO_ENABLED = "true"
$env:CORS_ORIGINS = "http://localhost:3019,http://127.0.0.1:3019"
python -m uvicorn src.main:app --host 127.0.0.1 --port 8019
~~~

Mở terminal frontend riêng.

~~~powershell
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8019"
$env:NEXT_PUBLIC_F02_MOCK = "false"
npm.cmd --prefix client run dev -- --hostname 127.0.0.1 --port 3019
~~~

Mở http://127.0.0.1:3019/login, đăng nhập Engineer, chọn app trong Playground và gửi “Convert 2 hours to minutes. Reply with the number only.”. Bấm View Trace để xem đúng request trong F04.

Backend kiểm tra app scope, key/egress và giá đã xác nhận khi bật demo. Mỗi request giữ một snapshot và dùng cùng Gateway cho Playground/API. Dự phòng chi phí bằng toàn bộ giới hạn input/output trước dispatch. Input dùng chặn trên theo byte UTF-8 cộng phần framing, tối đa 2048 token dự phòng. Mốc đang chạy đặt output 64 token, reasoning minimal, SDK max_retries=0, attempt 15 giây và request 20 giây. Với giá trên, chi phí dự phòng là 0.000128 USD/request. Model reasoning dùng sampling mặc định của provider. Bộ che email và bí mật hiện có được chạy ở biên gửi. Phạm vi che PII của production vẫn theo nghiệm thu G1.

### 4. F02 — Key và nghiệm thu trace

Tạo key trong Applications, dùng một lần với /v1/chat/completions, kiểm tra model=auto và đọc request_id từ gateway_metadata hoặc x-request-id. Tra GET /api/v1/requests/{request_id} bằng phiên Dashboard của người có quyền. Sau khi thu hồi key, gửi lại phải nhận 401 trước dispatch. App tắt trả 403 ở Gateway và 409 ở Playground. Người ngoài app nhận 404 ở Playground và trace.

| Ca nghiệm thu local | Kết quả |
| --- | --- |
| Admin/Engineer đăng nhập, Engineer tạo app, khởi động lại | PASS, app và quyền lưu trong PostgreSQL |
| Seed F03 hai lần | PASS, version local_v_e8e993653d774d8f3c78c22f giữ nguyên |
| Playground HTTP → model thật → PostgreSQL | PASS, trả 120, req_9a31486d0ba0404cbb8036163c1b516e, 19 input + 10 output = 29 token, 2219 ms, 0.00000495 USD |
| Playground trên trình duyệt → View Trace | PASS, trả 120, req_ea84fa38642c4272a0951e1d015b3e1b, một attempt success, 29 token, 1359 ms, 0.00000495 USD |
| Gateway key hợp lệ | PASS, req_f6012809de414dee999ad10b6e44869d, trả OK., 20 token, 0.00000485 USD |
| Key thu hồi / app tắt / app ngoài quyền | PASS, lần lượt 401 / 403 hoặc 409 / 404, số trace mới bằng 0 |
| Lưu trace | PASS, request và attempt cùng ID trong PostgreSQL, cost đã tính được lưu trước response, trace API đọc được ngay |
| Quota và cấu hình key | Key dự án truy cập được model và sinh phản hồi thành công. Trước đó key thừa kế từ shell trả 429, key cũ trong .env worktree trả 401 khi kiểm tra model. Đã chọn đúng key dự án cho backend nghiệm thu. |

Ba phản hồi thành công dùng tổng chi phí ước tính 0.00001475 USD theo usage và giá đã cấu hình. Các lỗi 429 trước đó thiếu usage nên giữ số đo chi phí null. Kết quả này xác nhận quota đủ cho các lượt đã thực hiện, không cung cấp số dư tài khoản.

### Kiểm thử chạy lại

Các test tự động dùng provider HTTP giả lập và PostgreSQL schema tách riêng. Đặt P135_TEST_POSTGRES_URL tới database test đã được cho phép tạo/dọn schema. Khi dùng database local như lượt này, fixture tạo schema g1_test_* riêng rồi dọn sau ca.

~~~powershell
$env:LIVE_DEMO_ENABLED = "false"
python -m pytest tests/test_services/test_live_demo.py tests/postgres/test_local_model_demo.py -v
python -m pytest tests/ -v
python -m ruff check src/ tests/
~~~

Bộ test bao phủ cấu hình thiếu, quota chưa xác nhận, token/cost vượt trần, timeout một attempt, usage, PII tại provider, quyền app, key thu hồi sau khởi động lại, seed lặp và trace PostgreSQL. Khi chạy trong shell đang có cấu hình khác, kiểm tra DATABASE_URL và LIVE_DEMO_* của tiến trình trước. Kết quả cuối ngày 2026-11-20 đạt 468 passed trong 78.29 giây, gồm các schema PostgreSQL thử tách riêng. Lệnh ruff check src/ tests/ và git diff --check đều đạt. Suite được chạy qua pytest.main với tham số tests/ -v để lấy DATABASE_URL từ cấu hình server và đặt P135_TEST_POSTGRES_URL mà không in credential. Runtime frontend đã được kiểm tra bằng trình duyệt ở Playground và View Trace.

## Fallback Gemini local

Provider chính là OpenAI `gpt-5-nano`. Khi OpenAI timeout, Gateway gọi `gemini-3.5-flash-lite` trong thời gian và ngân sách còn lại. Cấu hình mặc định 20 giây cho request dành tối đa 8 giây cho mỗi provider. Dùng prompt tổng hợp. Google công bố giá Standard theo triệu token là 0,30 USD input và 2,50 USD output, gồm token suy luận. [Gemini API](https://aistudio.google.com/api-reference/generate-content) · [Bảng giá Google](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)

1. Với setup mới, nạp catalog cho app demo bằng `python -m src.manage_demo --admin-email demo.admin@example.test --with-gemini`. Với catalog đã nạp, dùng version hiện tại.
2. Điền `GEMINI_API_KEY` trong `.env` của worktree backend. Khởi động lại Uvicorn theo bước 3 để đọc key. API key của app trong Playground vẫn được cấp riêng ở F02.
3. Dùng Playground của app demo và mở View Trace. Một lần OpenAI timeout và Gemini trả lời thành công tạo hai attempt theo thứ tự `timeout` rồi `success`. Lỗi xác thực hoặc quota kết thúc request theo policy F01 hiện hành.

Kiểm tra luồng fallback có thể lặp qua `python -m pytest tests/postgres/test_local_model_demo.py -k gemini -v` với PostgreSQL test. Test dùng hai biên HTTP giả lập, đối chiếu che email, usage Gemini và hai attempt PostgreSQL. Xác minh Google API thật sau khi có key.

## Demo Small LLM classifier và fallback giả lập (T023, một phần) — 2026-11-21

Mốc này thêm Small LLM classifier và định tuyến theo độ khó giữa hai model OpenAI. Khi không có key Gemini, demo dùng một lượt timeout giả lập để minh hoạ fallback. Phần còn lại của T023 vẫn mở: nối policy active F03, hiệu chuẩn ngưỡng trên tập có nhãn và nghiệm thu ba model qua nhiều provider trên staging.

### Hành vi

- Classifier `gpt-4o-mini` nhận prompt đã che PII và trả `task_type`, `difficulty`, `confidence` theo JSON schema strict. Prompt nằm ở `prompts/prompt_classifier.md`.
- Khi confidence đạt ngưỡng 0,6, router dùng nhãn của classifier. Khi dưới ngưỡng, router dùng nhãn an toàn của policy (`hard`). Khi classifier timeout, lỗi hoặc trả sai schema, router dùng rubric cục bộ. Policy chặn egress thì classifier không chạy.
- Thời gian phân loại tính vào deadline của request. Classifier chờ tối đa 4 giây theo cấu hình demo.
- `easy` gọi `gpt-5-nano` trước, `medium` và `hard` gọi `gpt-5-mini` trước. Model còn lại là fallback.
- Model hard có giới hạn output riêng 1536 token. Với giới hạn 256, `gpt-5-mini` dùng hết token cho suy luận dù `reasoning_effort=minimal` và trả nội dung rỗng. Provider demo coi phản hồi rỗng là lỗi provider, không công bố câu trả lời trống.
- Prompt chứa `[simulate-timeout]` làm lượt đầu báo timeout sau 1,5 giây mà không gọi provider. Gateway bỏ thẻ này khỏi prompt trước khi phân loại và gửi. Trace ghi lượt đó với `error_code=SIMULATED_TIMEOUT` và usage 0 token vì không có token nào được gửi, lượt fallback gọi model thật.

### Cấu hình

Thêm vào `.env` sau cấu hình demo một model ở trên. Giá `gpt-5-mini` là 0,25 USD input và 2,00 USD output mỗi triệu token theo [trang model](https://developers.openai.com/api/docs/models/gpt-5-mini). Model này đang ở trạng thái deprecated nhưng vẫn nhận request, có thể đổi sang model khác qua biến môi trường.

~~~dotenv
LIVE_DEMO_MAX_OUTPUT_TOKENS=256
LIVE_DEMO_HARD_MODEL=gpt-5-mini
LIVE_DEMO_HARD_PRICE_IN=0.25
LIVE_DEMO_HARD_PRICE_OUT=2.00
LIVE_DEMO_HARD_MAX_OUTPUT_TOKENS=1536
LIVE_DEMO_CLASSIFIER_MODEL=gpt-4o-mini
LIVE_DEMO_CLASSIFIER_TIMEOUT_MS=4000
LIVE_DEMO_CONFIDENCE_THRESHOLD=0.6
LIVE_DEMO_FAULT_INJECTION=true
LIVE_DEMO_FAULT_DELAY_MS=1500
~~~

Nạp catalog mới bằng `python -m src.manage_demo --admin-email demo.admin@example.test`, rồi khởi động lại backend. Biến classifier, ngưỡng và fault injection không đổi version catalog. Catalog đã nạp trước đó giữ ID model cũ. Catalog mới dùng ID dễ đọc như `openai-gpt-5-nano` và `openai-gpt-5-mini`.

### Kịch bản trình bày

Đăng nhập Engineer, mở Playground, chọn app demo. Sau mỗi prompt, xem Routing Decision rồi bấm View Trace.

| Bước | Prompt | Kỳ vọng |
| --- | --- | --- |
| 1 | `Convert 2 hours to minutes. Reply with the number only.` | `task_type=conversion`, `easy`, confidence cao. Model `openai-gpt-5-nano`, chi phí thấp. |
| 2 | `Compare PostgreSQL and MongoDB for an internal ticketing system and recommend one in 5 short bullet points.` | `reasoning`, `medium` hoặc `hard`. Model `openai-gpt-5-mini`. Yêu cầu trả lời ngắn để giữ độ trễ dưới khoảng 6 giây. |
| 3 | `[simulate-timeout] Convert 2 hours to minutes. Reply with the number only.` | Trace có hai attempt: `openai-gpt-5-nano` timeout `SIMULATED_TIMEOUT`, sau đó `openai-gpt-5-mini` success. `fallback_used=true`. |
| 4 | `Translate to French: hello, please contact me at mai@example.test` | `translation`, `easy`. Câu trả lời chứa `[EMAIL]` vì classifier và model chỉ nhận bản đã che. |

Request Traces và Overview hiển thị cả ba request với chi phí theo từng model. Trước khi chạy pytest, đặt `LIVE_DEMO_ENABLED=false` trong shell vì `.env` của demo bật chế độ live.

### Kiểm thử tự động

~~~powershell
$env:LIVE_DEMO_ENABLED = "false"
python -m pytest tests/test_services/test_prompt_classifier.py tests/test_services/test_prompt_routing_classifier.py tests/test_services/test_live_demo.py tests/test_api/test_gateway.py tests/postgres/test_local_model_demo.py -v
python -m pytest tests/ -v
python -m ruff check src/ tests/
~~~

Bộ test dùng classifier và provider giả lập. Các ca gồm nhãn đạt ngưỡng, dưới ngưỡng, classifier lỗi, timeout tính vào deadline, che PII trước khi phân loại, egress bị chặn, model chỉ định, metadata Gateway, trace PostgreSQL và fallback giả lập.

### Kết quả nghiệm thu local (2026-11-21)

Chạy trên nhánh `feature/f01-llm-classifier`, Windows, venv Python 3.13, PostgreSQL Docker, key OpenAI của dự án. Classifier `gpt-4o-mini`, catalog `local_v_504388cd2d86f52aa757bf40`. Playground được kiểm tra trên trình duyệt bằng tài khoản Engineer.

| Bước | Kết quả |
| --- | --- |
| 1. Prompt dễ | PASS. `conversion`, `easy`, confidence 0,9, `openai-gpt-5-nano`, trả `120`, 29 token, 0,00000495 USD, 3321 ms. |
| 2. Prompt so sánh | PASS. `reasoning`, `medium`, confidence 0,7, `openai-gpt-5-mini`, trả 5 gạch đầu dòng, 0,000641 USD, 5743 ms. Lần chạy đầu với giới hạn 256 token trả nội dung rỗng; đã sửa như mô tả ở trên. |
| 3. Timeout giả lập | PASS. Attempt 1 `openai-gpt-5-nano` timeout `SIMULATED_TIMEOUT` sau 1508 ms, 0 token. Attempt 2 `openai-gpt-5-mini` success, 853 ms. Trả `120`, tổng 0,00002475 USD, 3692 ms. View Trace hiển thị đúng hai attempt. |
| 4. Che PII | PASS. `translation`, `easy`, `openai-gpt-5-nano`. Câu trả lời chứa `[EMAIL]`, không chứa địa chỉ gốc. |
| Classifier lỗi | PASS. Với key không hợp lệ, log ghi `classifier_failed type=AuthenticationError`, router dùng rubric và Playground nhận lỗi provider 502 có mã request. |
| Tự động | `python -m pytest tests/ -v` với `LIVE_DEMO_ENABLED=false`: 513 passed. `ruff check src/ tests/` sạch. |

Chưa xác minh: hiệu chuẩn ngưỡng 0,6 trên tập có nhãn, nối policy active F03, ba model qua nhiều provider trên staging và ghi chi phí của lượt classifier vào trace. Chi phí classifier hiện chỉ có trong log.

## T023 — Cấu hình active trên PostgreSQL

1. Dùng PostgreSQL đã chạy migration F03 và tạo app F02. Đặt `LIVE_DEMO_ENABLED=false` để dùng active policy chung cho Playground và Gateway. Điền app đã duyệt egress vào `F01_EXTERNAL_EGRESS_APP_IDS`.
2. Tạo provider với `https://api.openai.com/v1` và `OPENAI_API_KEY`, hoặc `https://generativelanguage.googleapis.com/v1beta` và `GEMINI_API_KEY`. Lưu credential tương ứng ở môi trường backend.
3. Dùng catalog F03 để cấu hình `easy → gpt-5-nano`, `medium/hard → gpt-5-mini` và Gemini dự phòng. Cho `gpt-5-mini` capability `{"chat":true,"max_output_tokens":1536}` theo mốc thử PostgreSQL/MongoDB. Mặc định model khác dùng 256 token. Xác nhận bảng giá và quota staging trước khi bật, đồng thời dùng đúng app đã duyệt.
4. Active candidate bằng evidence held-out F05 và xác nhận Admin. Fixture trong pytest chỉ tạo trạng thái cho DB test. Nếu policy chưa active, endpoint trả `NO_ROUTE`. Đọc [hợp đồng F05](contracts/f01-routing.md#t023--giao-diện-active-và-dữ-liệu-bàn-giao-f05) để chạy lại request và đối chiếu trace.

Ảnh Docker nạp sẵn tokenizer `cl100k_base` cho LiteLLM khi build. Khi chạy trực tiếp ngoài container, nạp cache trước khi nhận request bằng lệnh sau. Lượt này chỉ tải tài nguyên tokenizer đã kiểm hash, không gửi prompt hay credential.

```powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP = "True"
python -c "from litellm.litellm_core_utils.default_encoding import encoding"
```
