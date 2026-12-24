# VinHub · AI Gateway

VinHub (dự án P-135) triển khai AIP-01 cho các ứng dụng nội bộ cần gọi nhiều nhà cung cấp LLM qua một API chung. AI Engineer tích hợp ứng dụng và kiểm tra kết quả trong Playground. Platform Admin cấu hình chính sách định tuyến, theo dõi hoạt động và xác nhận kích hoạt policy hợp lệ.

[Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Sơ đồ kiến trúc hệ thống](docs/architecture_diagram.md) · [Hợp đồng API](docs/Contracts.md) · [Pitch Deck (PDF)](docs/pitch-deck.pdf) · [Video Demo](docs/video-demo.md) · [Bằng chứng nghiệm thu thủ công](eval/results/manual-evidence.md) · [AI logs](docs/ai-logs/README.md)

### Pitch Deck & Video Demo

- **Pitch Deck (Deliverable 7):** [docs/pitch-deck.pdf](docs/pitch-deck.pdf) · [presentation/README.md](presentation/README.md) · [Google Drive (`slide_p135`)](https://drive.google.com/drive/folders/1-HNXgzsBwSEf3ZhmnAUr_kUX8r3NJPFL)
- **Video Demo (Deliverable 6):** [docs/video-demo.md](docs/video-demo.md) · [Google Drive (`video_demo`)](https://drive.google.com/drive/folders/1VUHNrw-efmua77LFoN4oOYwQXHpixTZq)

### Giao diện Dashboard & Playground

| Playground định tuyến tự động (IRT v3) | Chi tiết Trace & bảo vệ PII |
| --- | --- |
| ![Playground VinHub định tuyến câu dễ](docs/ai-logs/01-cau-de-playground.png) | ![Trace chi tiết và PII đã che](docs/ai-logs/04-pii-da-che-trace.png) |

Biểu tượng VinHub được chuyển thể từ [Waypoints của Lucide](https://lucide.dev/icons/waypoints) theo [giấy phép ISC](https://lucide.dev/license).

## Bài toán

Khi mỗi ứng dụng tự tích hợp provider và chọn một model cố định, việc thay model, xử lý timeout và theo dõi chi phí phải lặp lại ở từng ứng dụng. Một model cũng khó cân bằng chất lượng, chi phí và độ trễ cho các tác vụ có độ khó khác nhau.

## Giải pháp

Ứng dụng gửi request với `model=auto`. Gateway kiểm tra quyền trên ứng dụng và áp Guardrail Policy của app (nếu có). Sau đó Gateway lọc các model hợp lệ theo ràng buộc cứng: model bị tắt hoặc chặn, provider khả dụng và có key, quyền gửi ra ngoài, ngân sách, context và khả năng cần cho request. Gateway gửi hội thoại đã che PII cùng danh sách model hợp lệ sang **router IRT v3**, dịch vụ chọn model do nhóm tự huấn luyện và chạy trong hạ tầng của mình ([router/](router/README.md)). Router đoán xác suất từng model trả lời đúng câu hỏi rồi chọn model có `P − λ × giá` lớn nhất theo chế độ của Routing Policy, kèm chuỗi dự phòng.

Router đoán nhóm câu hỏi, độ khó và độ phân biệt của câu bằng embedding `multilingual-e5-small` và LightGBM chạy tại chỗ, ghép với năng lực từng model theo nhóm (mô hình IRT 2PL), rồi hiệu chỉnh xác suất bằng isotonic. Router không trả lời trong 2 giây hoặc trả kết quả lạ thì Gateway dùng `ROUTER_DEFAULT_MODEL` rồi xếp các model còn lại theo giá và độ trễ. Phần nhóm tự xây gồm router IRT (dữ liệu, huấn luyện, dịch vụ), lọc ứng viên, fallback, guardrail, trace và đo chi phí.

Câu hỏi không rời hạ tầng của nhóm ở bước chọn model. Gateway vẫn che PII và khóa bí mật trong mọi message trước khi gửi router, phòng khi router chạy ở máy khác, và che PII trước từng lượt gọi model sinh câu trả lời, kể cả fallback. Routing Policy và Guardrail Policy là hai loại policy riêng, mỗi loại có phiên bản riêng. Khi đủ điều kiện fallback, Gateway thử model kế tiếp trong chuỗi của router, trong giới hạn của request, và ghi lại từng lượt gọi.

[Định tuyến bằng router IRT](docs/architecture_diagram.md#định-tuyến-bằng-router-irt) · [Kết quả router v3](router/docs/v3/ket_qua_v3.md) · [Vì sao thay Jev bằng router IRT](docs/adr/001-irt-router-thay-jev.md) · [Classifier LLM → Jev → router IRT: lý do và bằng chứng](docs/g3/routing-journey.md) · [Lịch sử thay đổi định tuyến](docs/ROUTING_MIGRATION.md)

| Mã | Tính năng | Người dùng làm được gì |
| --- | --- | --- |
| F01 | Intelligent Auto Routing | Gọi nhiều model qua Gateway và xem lý do định tuyến hoặc fallback. |
| F02 | Tích hợp ứng dụng và API key | Quản lý app trong phạm vi được cấp, tạo và thu hồi Gateway key, thử prompt trong Playground. |
| F03 | Model và routing policy | Quản lý catalog, phiên bản policy và cấu hình fallback. Việc áp dụng hoặc khôi phục policy production cần phiên bản hợp lệ và xác nhận của Platform Admin. |
| F04 | Observability | Xem lịch sử, trace, latency, chi phí và cảnh báo vượt ngưỡng theo quyền truy cập. |
| F05 | Evaluation | So sánh Fixed Model và Intelligent Routing trên cùng bộ thử. Chạy benchmark hoặc hồi quy độc lập qua API và công cụ offline. |

## Guardrails & Safety

| Cơ chế | Hành vi | Code | Test |
| --- | --- | --- | --- |
| Che PII và bí mật trước khi gửi (F01, F05) | Che PII (gồm email, SĐT VN, CCCD 12 số, thẻ thanh toán Luhn và CMND cũ 9 số) cùng 7 nhóm khóa bí mật (OpenAI, Gemini, Groq, GitHub, AWS, Slack, JWT/Bearer) trước khi gửi router IRT và trước từng lượt sinh, kể cả fallback, dù app chưa có guardrail. Eval live định tuyến qua cùng cơ chế. | [prompt_routing.py](src/services/prompt_routing.py), [evaluation_live.py](src/services/evaluation_live.py) | [test_request_pii.py](tests/test_services/test_request_pii.py), [test_prompt_routing_fallback.py](tests/test_services/test_prompt_routing_fallback.py), [test_evaluation_live.py](tests/test_services/test_evaluation_live.py) |
| Lọc PII và bí mật ở đầu ra (F01) | Bí mật khớp mẫu luôn được thay bằng `[SECRET]`. Gateway khôi phục token PII hợp lệ của chính request và chỉ lọc phần nội dung do model sinh ra. `off` giữ PII do model sinh, `mask` che PII và là mặc định. `block` phát sinh `UnsafeContentError` khi phát hiện PII do model sinh. Client nhận HTTP `502` với mã `PROVIDER_ERROR` nếu request còn hạn. Với policy active, đặt chế độ chung bằng `F01_RESPONSE_PII_FILTER`. Ghi đè theo app bằng `F01_RESPONSE_PII_FILTER_OVERRIDES` theo dạng `application_id:off\|mask\|block`, các app cách nhau bằng dấu phẩy. | [prompt_routing.py](src/services/prompt_routing.py), [active_gateway.py](src/services/active_gateway.py), [gateway.py](src/services/gateway.py) | [test_request_pii.py](tests/test_services/test_request_pii.py), [test_prompt_routing.py](tests/test_services/test_prompt_routing.py), [test_active_policy_gateway.py](tests/postgres/test_active_policy_gateway.py) |
| Quyền gửi ra ngoài theo app (F01, F02, F05) | Mỗi app có cột DB `applications.allow_external_egress` (migration 016, mặc định `false`), kết hợp OR với `F01_EXTERNAL_EGRESS_APP_IDS`. Chỉ Platform Admin được bật/tắt qua `PATCH /api/v1/applications/{id}` và ghi audit `application.egress_updated`. App không có quyền thì bộ lọc ứng viên loại model của provider ngoài và không gọi provider ngoài; router ghi `egress_denied`. | [active_gateway.py](src/services/active_gateway.py), [f02_routes.py](src/api/f02_routes.py), [migration 016](migrations/016_f02_application_egress.sql), [prompt_routing.py](src/services/prompt_routing.py) | [test_feature_009.py](tests/test_services/test_feature_009.py), [test_prompt_routing.py](tests/test_services/test_prompt_routing.py), [test_evaluation_live.py](tests/test_services/test_evaluation_live.py) |
| Nhận diện & xử lý prompt injection (F01, F03, F04) | Chuẩn hóa NFKC/loại ký tự ẩn và đối chiếu regex `safety-5` tiếng Anh/Việt trên message người dùng. Mỗi policy chọn `injection_action`: `flag` (mặc định: ghi cờ `prompt_injection` vào trace và `gateway_metadata.safety_flags`, bỏ qua cache, vẫn định tuyến) hoặc `block` (từ chối ngay với HTTP `400 SAFETY_BLOCKED` trước bước chọn model và trước khi gọi provider, lưu trace với chi phí 0). | [prompt_safety.py](src/services/prompt_safety.py), [gateway.py](src/services/gateway.py), [migration 014](migrations/014_f04_safety_flags.sql), [trace-detail.tsx](client/src/app/requests/trace-detail.tsx) | [test_prompt_safety.py](tests/test_services/test_prompt_safety.py), [test_feature_009.py](tests/test_services/test_feature_009.py), [test_safety_flags.py](tests/test_services/test_safety_flags.py), [test_gateway.py](tests/test_api/test_gateway.py) |
| Phiên bản luật an toàn (F03, F05) | Fingerprint runtime gồm `SAFETY_RULES_VERSION` (`safety-5`) và mã băm của bộ regex. Fingerprint dùng để đối chiếu cấu hình runtime và hồ sơ đánh giá đã lưu. | [safety_rules.py](src/services/safety_rules.py), [active_gateway.py](src/services/active_gateway.py), [evaluation_gate.py](src/services/evaluation_gate.py) | [test_safety_rules.py](tests/test_services/test_safety_rules.py) |
| Bảo vệ key provider (F03) | Backend đọc key từ biến môi trường hoặc giải mã từ kho PostgreSQL. API không trả về key đầy đủ và có thể trả bốn ký tự cuối để nhận diện key. | [provider_credentials.py](src/services/provider_credentials.py), [policy.py](src/models/policy.py) | [test_provider_credentials.py](tests/postgres/test_provider_credentials.py) |
| Giới hạn đăng nhập (F02) | Giới hạn theo IP và email. Khóa tạm theo email sau nhiều lần thất bại liên tiếp. Khi chạm giới hạn, API trả `429` kèm `Retry-After`. | [login_guard.py](src/services/login_guard.py), [f02_routes.py](src/api/f02_routes.py) | [test_login_security.py](tests/test_f02/test_login_security.py) |

### Giới hạn hiện tại

- Regex `safety-5` chỉ bắt được các mẫu injection trực tiếp đã khai báo (xem kết quả đo trên `safety-4` với bộ held-out độc lập `deepset/prompt-injections` và `BIPIA` trong [báo cáo nghiệm thu bảo mật & độ tin cậy Feature 009](specs/009-router-safety-global-policy/validation.md)). Cờ `F01_CLASSIFIER_DETECT_INJECTION` (`detect_injection`) ở bộ phân loại hiện là **tính năng thử nghiệm và đang tắt mặc định (`false`)**, chưa tác động tới `flag` hay `block` trên runtime. [Đặc tả F04](specs/005-f04-observability-monitoring/spec.md) · [Đặc tả 009](specs/009-router-safety-global-policy/spec.md)
- Gateway chưa có bộ kiểm duyệt nội dung tổng quát cho câu trả lời, chẳng hạn nội dung bạo lực hoặc độc hại. Eval F05 kiểm tra an toàn nội dung theo điều kiện của từng ca. [Kiểm tra đầu ra F05](src/services/evaluation_runner.py) · [Điều kiện chấm](src/services/evaluation_scoring.py)

## Reliability

| Cơ chế | Hành vi | Code | Test |
| --- | --- | --- | --- |
| Fallback theo policy (F01, F03) | Sau lỗi provider, tuyến tự động chỉ thử model tiếp theo nếu lỗi nằm trong `fallback_on` và còn đủ ngân sách. Mặc định `fallback_on` bật cả năm loại lỗi gồm timeout, `429`, `5xx`, lỗi kết nối và lỗi xác thực provider. Phản hồi rỗng (`OUTPUT_TOKEN_LIMIT`, `EMPTY_COMPLETION`) luôn thử model kế tiếp. | [prompt_routing.py](src/services/prompt_routing.py), [active_gateway.py](src/services/active_gateway.py), [routing.py](src/models/routing.py), [policy.py](src/models/policy.py) | [test_prompt_routing_fallback.py](tests/test_services/test_prompt_routing_fallback.py) |
| Circuit breaker theo provider (F01) | Với policy active, mặc định mở mạch sau 5 lỗi liên tiếp thuộc nhóm timeout, `5xx` hoặc lỗi kết nối. Trong 30 giây, router bỏ qua provider với lý do `provider_circuit_open`. Sau đó cho một lượt thăm dò. Cấu hình bằng `F01_CIRCUIT_FAILURES` và `F01_CIRCUIT_OPEN_SECONDS`. | [prompt_routing.py](src/services/prompt_routing.py), [active_gateway.py](src/services/active_gateway.py) | [test_provider_circuit_breaker.py](tests/test_services/test_provider_circuit_breaker.py) |
| Timeout và retry (F01) | Lời gọi router IRT có timeout riêng (`ROUTER_TIMEOUT_MS`, mặc định 2 giây); router lỗi thì dùng `ROUTER_DEFAULT_MODEL` rồi xếp theo giá và độ trễ. Mỗi lượt sinh có timeout riêng, trong giới hạn thời gian của request. Client OpenAI và LiteLLM đặt `max_retries=0`. Router xử lý lỗi sinh bằng fallback theo policy. | [main.py](src/main.py), [prompt_routing.py](src/services/prompt_routing.py), [litellm_provider.py](src/services/litellm_provider.py) | [test_prompt_routing_fallback.py](tests/test_services/test_prompt_routing_fallback.py), [test_evaluation_live.py](tests/test_services/test_evaluation_live.py), [test_litellm_provider.py](tests/test_services/test_litellm_provider.py) |
| Giới hạn lưu lượng theo app (F01) | Dùng bộ đếm chung khi có `REDIS_URL`. Khi Redis lỗi, Gateway tạm đếm trong bộ nhớ. Request vượt giới hạn nhận `429` kèm `Retry-After`. | [rate_limit.py](src/services/rate_limit.py), [gateway.py](src/api/gateway.py) | [test_rate_limit.py](tests/test_services/test_rate_limit.py), [test_rate_limit_redis.py](tests/test_services/test_rate_limit_redis.py), [test_gateway_rate_limit.py](tests/test_api/test_gateway_rate_limit.py) |
| Ngân sách từng request (F01) | Router bỏ qua model nếu request hết hạn, timeout của lượt gọi vượt thời gian còn lại hoặc chi phí dự kiến vượt ngân sách còn lại. Trace ghi lý do `deadline_exhausted`, `insufficient_time` hoặc `insufficient_cost`. | [routing.py](src/models/routing.py), [prompt_routing.py](src/services/prompt_routing.py) | [test_prompt_routing.py](tests/test_services/test_prompt_routing.py), [test_prompt_routing_fallback.py](tests/test_services/test_prompt_routing_fallback.py) |
| Gateway không khả dụng và health check | Request đã xác thực vào `/v1` nhận `503 NO_ROUTE` nếu chưa có Gateway. `GET /health` trả `200` với `status`, `env`, `router_configured` và `commit_sha` (khi cấu hình `APP_COMMIT_SHA`/`GIT_SHA`). `GET /health/router` kiểm tra trực tiếp trạng thái dịch vụ router IRT (`200` hoặc `503`). | [gateway.py](src/api/gateway.py), [main.py](src/main.py) | [test_f02_persistence.py](tests/postgres/test_f02_persistence.py), [test_routes.py](tests/test_api/test_routes.py) |

### Giới hạn hiện tại

- Circuit breaker và bộ đếm dự phòng khi Redis lỗi nằm trong bộ nhớ của từng tiến trình. Các worker giữ trạng thái riêng trong những trường hợp này. [Circuit breaker](src/services/prompt_routing.py) · [Bộ đếm dự phòng](src/services/rate_limit.py)
- `/health` xác nhận API đang phản hồi. Endpoint chưa kiểm tra trạng thái PostgreSQL, Redis hoặc provider. [Health endpoint](src/main.py)

## Ai chịu trách nhiệm khi định tuyến sai

Gateway chọn model theo policy do người kích hoạt. Khi router chọn model yếu và app trả lời sai, trách nhiệm và cách xử lý chia như sau.

| Vai trò | Chịu trách nhiệm | Công cụ trong P-135 |
| --- | --- | --- |
| Platform Admin | Routing Policy và Guardrail Policy đang chạy trên từng app: danh sách model, chuỗi dự phòng, trần chi phí và độ trễ. Admin kích hoạt hoặc khôi phục policy và phải ghi lý do audit tối thiểu 20 ký tự, 3 từ. | Lịch sử kích hoạt trên Routing Policy, `GET /api/v1/admin/f03/audit`, khôi phục phiên bản trước |
| AI Engineer (chủ app) | Cách app dùng câu trả lời với người dùng cuối, ví dụ có cần người duyệt hay không. Chủ app báo lỗi định tuyến cho Admin kèm request ID. | Request Traces của app mình, header `x-request-id` trên mọi phản hồi `/v1` |
| Product Owner | Quyết định chấp nhận đánh đổi chất lượng lấy chi phí và chốt bằng chứng benchmark dùng để duyệt policy. | Báo cáo trong [docs/g3](docs/g3/README.md) |

Khi có câu trả lời sai:

1. **Phát hiện.** Người dùng hoặc chủ app báo lỗi, hoặc Overview báo vượt ngưỡng chi phí hay độ trễ (F04). Gateway chưa tự phát hiện câu trả lời sai về nội dung.
2. **Truy vết.** Mở trace theo request ID để xem model được chọn, lý do chọn, các lượt dự phòng, phiên bản policy, độ trễ và chi phí.
3. **Khắc phục.** Platform Admin khôi phục phiên bản policy trước hoặc bỏ model yếu khỏi danh sách, ghi lý do kèm request ID. Request mới dùng phiên bản vừa áp dụng, request đang chạy giữ phiên bản cũ.
4. **Ngăn tái diễn.** Thêm prompt lỗi vào bộ benchmark và chạy lại trước khi kích hoạt policy mới.

## Tech stack

| Phần | Công nghệ |
| --- | --- |
| Dashboard | Next.js App Router, React, TypeScript, Tailwind CSS |
| Backend và Gateway | FastAPI, Uvicorn, Pydantic |
| Định tuyến và gọi model | Lọc ứng viên theo policy, router IRT v3 tự host (FastAPI, `multilingual-e5-small`, LightGBM, IRT 2PL), LiteLLM |
| Dữ liệu Gateway | PostgreSQL |
| Kiểm thử và CI | Pytest, Ruff, GitHub Actions |
| Môi trường local | Docker Compose cho hạ tầng hoặc backend |

## Chạy cục bộ

Cần Git, Python 3.11, Node.js và npm. Dùng Docker nếu muốn khởi động PostgreSQL bằng hạ tầng đi kèm repo.

### Cài đặt

**Windows PowerShell**

```powershell
git clone https://github.com/okuminhphen/vinhub-ai-gateway-platform.git
Set-Location vinhub-ai-gateway-platform
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix client ci
Copy-Item .env.example .env
```

**macOS hoặc Linux**

```bash
git clone https://github.com/okuminhphen/vinhub-ai-gateway-platform.git
cd vinhub-ai-gateway-platform
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix client ci
cp .env.example .env
```

### Biến môi trường chính

| Biến | Đặt ở đâu | Khi nào cần |
| --- | --- | --- |
| `DATABASE_URL` | `.env` | Kết nối PostgreSQL để lưu ứng dụng, catalog, policy và trace. Dùng nhóm `POSTGRES_*` trong file mẫu nếu chạy PostgreSQL qua Docker Compose. |
| `POSTGRES_PASSWORD` | `.env` | Đặt trước khi khởi động hạ tầng Docker. |
| `AUTH_SECRET` | `.env` | Ký access token Dashboard. Production yêu cầu chuỗi riêng dài ít nhất 32 ký tự. |
| `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY` | `.env` phía backend | Key các hãng có model trong router. Hãng thiếu key thì Gateway không nạp model của hãng đó và router không chọn tới. `DASHSCOPE_API_KEY` (Qwen) đang tạm tắt. |
| `F01_EXTERNAL_EGRESS_APP_IDS` | `.env` | Danh sách app được duyệt gửi dữ liệu ra provider (dùng song song với cờ `allow_external_egress` theo từng app trong bảng `applications`, Admin bật/tắt trên màn Applications). |
| `F02_DEFAULT_EXTERNAL_EGRESS` | `.env` | Mặc định `false` (fail-closed). Đặt `true` nếu môi trường demo cho phép app mới tạo gửi dữ liệu ra provider ngoài. |
| `ROUTER_URL`, `ROUTER_MODE` | `.env` phía backend | Địa chỉ dịch vụ router IRT (mặc định `http://127.0.0.1:8090`, chạy bằng `docker compose -f infrastructure.yml up -d router`) và chế độ cố định nếu muốn (`sieu_tiet_kiem`, `tiet_kiem`, `can_bang`, `dam_bao`, `dam_bao_cao`). Để trống `ROUTER_MODE` thì chế độ suy từ chiến lược của policy. |
| `ROUTER_TIMEOUT_MS`, `ROUTER_DEFAULT_MODEL`, `ROUTER_CATALOG_TTL_S` | `.env` phía backend | Timeout gọi router (mặc định `2000`), model dùng khi router lỗi (mẫu `gemini-4-hydrogen`) và chu kỳ đọc lại danh sách model của router (mặc định `60` giây). |
| `F01_CLASSIFIER_*` | `.env` | Cấu hình classifier Easy/Medium/Hard của đường định tuyến cũ. Classifier chỉ chạy với policy chỉ có `rules` mà không có `smart_routing` (API vẫn nhận để tương thích, dashboard không tạo loại này; migration 026 đã chuyển policy cũ sang `smart_routing`) và ở chế độ demo `LIVE_DEMO_ENABLED`. `F01_CLASSIFIER_DETECT_INJECTION` mặc định `false`. |
| `LIVE_DEMO_ENABLED` | `.env` | Mặc định `false`. Bật theo quickstart nếu chạy chế độ demo local riêng. |
| `F05_ROUTING_EXPERIMENT_LIVE_APPS` | Gateway | Danh sách ID app được phép chạy A/B live, phân cách bằng dấu phẩy. Để trống thì tắt A/B live. |
| `F04_ALERT_EMAIL_DESTINATIONS`, `F04_ALERT_SLACK_DESTINATIONS` | Management API và worker cảnh báo | Mỗi biến là một JSON object ánh xạ `destination_ref` sang địa chỉ email hoặc URL webhook. Mặc định `{}`. |
| `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT`, `F04_ALERT_SMTP_FROM` | Worker cảnh báo | Cần cho kênh email. SMTP SSL dùng cổng mặc định `465`. |
| `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD` | Worker cảnh báo | Điền khi máy chủ SMTP yêu cầu xác thực. |
| `F04_ALERT_DASHBOARD_URL` | Worker cảnh báo | Tùy chọn URL dashboard HTTPS để đính kèm vào thông báo. |
| `GATEWAY_PUBLIC_BASE_URL` | `.env` phía backend | Origin HTTPS công khai của Gateway (không path) dùng cho endpoint và mẫu `curl` ở tab Code (F02-05). Để trống thì suy ra từ request. Production chỉ nhận `https`. |
| `NEXT_PUBLIC_API_BASE_URL` | `client/.env.local` | Đổi địa chỉ backend của frontend nếu khác mặc định `http://localhost:8000`. |
| `AI_LOG_API_KEY` | `.env` | Key cá nhân trên Phoenix để gửi log AI phục vụ chấm bài. |

[File biến môi trường mẫu](.env.example) · [Cấu hình Gateway với policy active](specs/002-f01-prompt-routing/quickstart.md#t023--cấu-hình-active-trên-postgresql)

### Khởi động

Nếu dùng PostgreSQL bằng Docker, điền `POSTGRES_PASSWORD` rồi chạy:

```bash
docker compose -f infrastructure.yml up -d --wait
```

Chạy dashboard và backend từ thư mục gốc:

```powershell
.\.venv\Scripts\python.exe scripts/run_dev.py
```

Trên macOS hoặc Linux, chạy `make run` hoặc `python scripts/run_dev.py` trong venv. Dashboard mở ở `http://localhost:3000`, API docs ở `http://localhost:8000/docs` và health check ở `http://localhost:8000/health`.

Để chạy stack trong container, khởi động hạ tầng trước rồi chạy `docker compose up -d --build --wait`. Stack gồm Gateway, dashboard và tiến trình F04 riêng. Chạy `docker compose up -d --build --wait backend` để chỉ khởi động Gateway. Frontend dùng `NEXT_PUBLIC_API_BASE_URL` tại lúc build và mặc định gọi `http://localhost:8000` từ trình duyệt.

### Live URL

| Dịch vụ | URL |
| --- | --- |
| Dashboard | https://c5-app-t135.vinhub.duckdns.org/ |
| Gateway (OpenAI-compatible) | https://c5-app-t135.vinhub.duckdns.org/v1 |

Kiểm ngày 09/12/2026: `GET /health` trả `{"status":"ok","env":"production"}`, `GET /v1/models` không kèm Gateway key trả `401`.

Production trên AWS EC2 dùng các service Compose để phục vụ HTTPS và chạy job nền. Xem [hướng dẫn triển khai EC2](deploy/ec2/README.md) và [lịch job và cấu hình thông báo](docs/deploy/https.md#job-nền-trên-ec2).

Cấu hình `NEXT_PUBLIC_API_BASE_URL` trỏ tới Gateway HTTPS trước lúc build dashboard và `CORS_ORIGINS` trỏ tới origin dashboard. Đặt URL Gateway ở GitHub Actions secret `P135_BACKEND_URL` để workflow **Smoke online** kiểm tra `/health`.

### Dev dùng bằng chứng policy_v18

Mục này ghi cấu hình của đường định tuyến cũ theo classifier. Từ ngày 06/12/2026, `model=auto` của policy có `smart_routing` không dùng các tham số `F01_CLASSIFIER_*` dưới đây; từ 10/12/2026 bộ chọn model là router IRT v3.

Dùng checkout từ `origin/develop` chứa migration 009/010 trở lên. Sao chép cấu hình dev được cấp vào `.env` của checkout này. Giữ DSN development, danh sách app được phép egress và `F01_CLASSIFIER_PROVIDER_ID` theo catalog hiện có. Giữ cùng volume/mount dữ liệu dev khi chuyển checkout. Dùng `APP_ENV=development` và `LIVE_DEMO_ENABLED=false`.

| Tham số F01 | Giá trị đã duyệt |
| --- | --- |
| `F01_MAX_COST_USD` | `0.10` USD/request, khoảng `(0, 10]` |
| `F01_CLASSIFIER_MODEL` | `gpt-5.4-nano-2026-03-17` |
| `F01_CLASSIFIER_PRICE_IN` / `F01_CLASSIFIER_PRICE_OUT` | `0.20` / `1.25` USD mỗi triệu token |
| `F01_CLASSIFIER_PROMPT_VERSION` / `F01_CONFIDENCE_THRESHOLD` | `v4` / `0.70` |
| `F01_CLASSIFIER_TIMEOUT_MS` / `F01_ATTEMPT_TIMEOUT_MS` / `F01_REQUEST_TIMEOUT_MS` | `2500` / `25000` / `60000` |
| `F01_MAX_INPUT_TOKENS` | `32768` byte ước lượng bảo thủ theo UTF-8 và phần đóng gói message, khoảng `128–131072` |
| `F01_DEFAULT_OUTPUT_TOKENS` / `F01_MAX_OUTPUT_TOKENS` | `256` / `4096` |
| `F01_GENERATOR_REASONING_EFFORT` | `none` |

Routing policy có thể siết trần đầu vào và trần chi phí của server. Với 60 request/phút và trần mặc định 0,10 USD/request, một app có thể giữ chỗ tới 6 USD trong một phút. Thay đổi `F01_MAX_INPUT_TOKENS` làm fingerprint runtime thay đổi và có thể hiện cảnh báo lệch bằng chứng ở màn Policies.

Dùng `docker compose up -d --build --wait backend` để lấy mã và migration của checkout. Mở **Routing Policy** sau khi `GET /health` trả 200 để xem phiên bản đang áp dụng theo app. Platform Admin cấu hình, lưu bản nháp rồi xác nhận kích hoạt và ghi lý do.

## Thử Gateway

### Playground

1. Tạo tài khoản local theo quickstart F02, đăng nhập với vai trò AI Engineer, rồi tạo hoặc chọn ứng dụng được cấp quyền.
2. Chuẩn bị app demo có model và policy đang hoạt động. Dùng đúng app đã được duyệt trước khi bật lượt gọi provider thật.
3. Mở Playground, chọn app, nhập prompt. Xem **Routing Decision**, sau đó mở **Xem trace đầy đủ** để đối chiếu kết quả và từng lượt gọi.

[Quickstart tài khoản và app F02](specs/003-f02-application-integration/quickstart.md#chạy-với-postgresql) · [Quickstart tích hợp Gateway F01](specs/002-f01-prompt-routing/quickstart.md)

### Prompt mẫu

| Ca thử | Prompt | Kiểm tra trong Playground hoặc trace |
| --- | --- | --- |
| Tác vụ đơn giản | `Convert 2 hours to minutes. Reply with the number only.` | Kết quả mong đợi là `120`. Trong **Routing Decision**, Chế độ là `IRT Router v3`; xem chế độ router (ví dụ `can_bang` hoặc `tiet_kiem`), xác suất trả lời đúng và model được chọn. Chế độ `tiet_kiem` ưu tiên mạnh cho model rẻ; chế độ `can_bang` tối ưu chi phí trung bình theo `P − λ × giá` nên không đảm bảo mọi câu đơn lẻ đều đi model rẻ nhất. |
| So sánh và đề xuất | `Compare PostgreSQL and MongoDB for an internal ticketing system and recommend one in 5 short bullet points.` | Kiểm tra số model hợp lệ, xác suất trả lời đúng của từng model, lý do chọn, độ trễ router và model thực thi. Nguồn quyết định `deterministic_fallback` nghĩa là router không trả lời và Gateway dùng model mặc định. |
| Che PII | `Translate to French: hello, please contact me at mai@example.test` | Dùng địa chỉ tổng hợp. Gateway che email trước khi gửi router IRT và trước lượt gọi model sinh câu trả lời, kể cả khi app chưa gắn Guardrail Policy. |
| Timeout giả lập | `[simulate-timeout] Convert 2 hours to minutes. Reply with the number only.` | Trong chế độ demo local đã bật fault injection, đối chiếu lần timeout và lần gọi dự phòng. |

[Kịch bản và kết quả demo F01](specs/002-f01-prompt-routing/quickstart.md#kịch-bản-trình-bày)

### Gọi API

Tạo Gateway key cho app từ màn **Applications & Keys**. Ví dụ PowerShell đọc key đã đặt trong biến `GATEWAY_API_KEY` của phiên shell.

```powershell
$body = @{
  model = "auto"
  messages = @(
    @{ role = "user"; content = "Convert 2 hours to minutes. Reply with the number only." }
  )
  stream = $false
} | ConvertTo-Json -Depth 4

Invoke-RestMethod -Method Post `
  -Uri "http://localhost:8000/v1/chat/completions" `
  -Headers @{ Authorization = "Bearer $env:GATEWAY_API_KEY" } `
  -ContentType "application/json" `
  -Body $body
```

Khi request thành công, xem model thực thi và `gateway_metadata.request_id` để đối chiếu với trace. Endpoint cần Gateway key hợp lệ và app có cấu hình định tuyến đang hoạt động.

#### Giới hạn hiện tại

Gateway nhận `tools`, `tool_choice`, `parallel_tool_calls`, kết quả tool (`role: "tool"`) và `response_format` kiểu OpenAI. Ứng dụng tự chạy tool rồi gửi kết quả ở lượt sau; Gateway không chạy tool. Endpoint chưa hỗ trợ streaming, `functions`/`function_call` kiểu cũ và `messages[].content` dạng mảng. Lỗi `UNSUPPORTED_PARAMETER` chỉ rõ trường cần bỏ hoặc đổi trong `error.param`.

[Gateway API và schema phản hồi](docs/Contracts.md#32-f01--gateway--intelligent-auto-routing)

## Kiểm thử và đánh giá

[Kết quả đo tải Gateway tháng 12/2026](docs/benchmarks/load-tests-2026-12.md): 65 request/giây trong 15 phút, thành công 58.499/58.500, p95 2,25 giây với provider giả lập 2 giây.

- Chạy `python scripts/check_local.py` từ thư mục gốc để dùng cùng bộ kiểm tra với CI. Xem các tùy chọn chạy từng bước trong [hướng dẫn đóng góp](CONTRIBUTING.md).
- Job backend CI có PostgreSQL test riêng. Khi chạy local, đặt `P135_TEST_POSTGRES_URL` hoặc dùng `python scripts/check_local.py --infra` để chuẩn bị hạ tầng. Các ca PostgreSQL được bỏ qua nếu thiếu URL test.
- `make eval-strict` chạy hồi quy F05 bằng fixture và ghi báo cáo vào `data/evaluation/fixture/`.
- Router đang chạy bộ đoán v6 (từ 15/12/2026): trên 139 request test, `can_bang` đúng 96,4% với 3,7% chi phí so với dùng Gemini 4 Carbon cho mọi câu ([chi tiết](router/README.md)). Số liệu dưới đây và các báo cáo được dẫn là của bản v3 trước đó.
- Router IRT v3 trên 304 câu test (12 model đều trả lời và được chấm): chế độ mặc định `can_bang` đúng 96,4% với 8,7% chi phí so với dùng Gemini 4 Carbon cho mọi câu (98,4%). Ở cùng mức chi phí với Claude Haiku 5.5 (1,7%), router đúng 92,4% so với 90,1%. [Báo cáo đánh giá G3](docs/g3/evaluation-metrics.md#router-irt-v3-đang-chạy) · [Kết quả router v3](router/docs/v3/ket_qua_v3.md)
- Xem [hướng dẫn eval fixture và live](eval/README.md) cùng [hồ sơ benchmark đã lưu](eval/handoff/README.md#kết-quả-đã-có).
- [Bằng chứng nghiệm thu thủ công](eval/results/manual-evidence.md) ghi 5 ca chạy qua Playground và Gateway API. Mỗi ca có thao tác, kết quả mong đợi, output thực tế và nguồn đối chiếu.
- [AI logs](docs/ai-logs/README.md) có ảnh Playground và trace của 5 request qua router IRT: câu dễ đi model rẻ, câu khó đi model mạnh, chuyển sang model dự phòng khi model được chọn lỗi, che PII và gắn cờ prompt injection.

## Cấu trúc repo

| Đường dẫn | Nội dung |
| --- | --- |
| `client/` | Dashboard Next.js |
| `src/api/`, `src/services/`, `src/models/` | Endpoint, logic nghiệp vụ và kiểu dữ liệu Gateway |
| `migrations/`, `tests/`, `eval/` | Migration, kiểm thử và đánh giá |
| `docs/`, `specs/` | Tài liệu hệ thống và đặc tả tính năng |

[Thiết kế database](docs/Database_Design.md) · [Checklist Demo Day](docs/guide/deliverables/checklist.md) · [Technical Guidebook](docs/guide/README.md)

## Nhóm P-135

Dự án khởi đầu trong chương trình AI20K Build Phase và do cả nhóm cùng xây dựng. Lịch sử commit giữ nguyên tác giả của từng thay đổi. Repo này là bản tiếp tục phát triển độc lập.

| Thành viên | Phụ trách |
| --- | --- |
| Kiên | F01 · Định tuyến tự động |
| Linh | F02 · Tích hợp ứng dụng và quản lý API key |
| Hoàng | F03 · Model và routing policy |
| Phụng | F04 · Giám sát Gateway và F05 · Đánh giá định tuyến |

## Cài hook ghi log AI

Thành viên cần key cá nhân từ [Phoenix](https://phoenix.note.transformerlabs.ai/api-keys) cho `AI_LOG_API_KEY`. Chạy lệnh cài hook tương ứng sau khi clone repo.

```bash
bash scripts/setup_hooks.sh
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_hooks.ps1
```

## AI usage logging

Mọi prompt được ghi vào `.ai-log/session.jsonl` và tự động gửi lên grading server
ở bước pre-push.

| Công cụ | Cấu hình | Thời điểm ghi |
|---|---|---|
| Claude Code | `.claude/settings.json` | mỗi prompt (`UserPromptSubmit`) |
| Cursor | `.cursor/hooks.json` | mỗi prompt và khi dừng |
| OpenAI Codex CLI | `.codex/hooks.json` | mỗi prompt và khi dừng (hỗ trợ cả Windows qua `commandWindows`) |
| Gemini CLI | `.gemini/settings.json` | mỗi lượt agent chạy |
| GitHub Copilot | `.github/hooks/hooks.json` | mỗi prompt và cuối session |
| Antigravity IDE | `.agents/hooks.json` | mỗi prompt, kèm lần quét lại lúc `git push` |

Dùng ChatGPT hay công cụ web khác thì log thủ công:

```bash
bash scripts/_pyrun.sh scripts/log_manual.py --tool chatgpt --prompt "What you asked"
```

### Luồng hoạt động

Log đi qua hai chặng: **ghi** (mỗi khi bạn dùng AI) và **gửi** (mỗi khi bạn `git push`).

```mermaid
flowchart LR
    subgraph S1["Chặng 1 · GHI — mỗi khi dùng AI"]
        A["Công cụ AI<br/>Claude Code, Cursor, Codex,<br/>Gemini CLI, Copilot, Antigravity"]
        B["Hook trong repo<br/>gọi scripts/log_hook.py"]
        C[".ai-log/session.jsonl<br/>mỗi event một dòng JSON"]
        A -- "prompt · gọi tool · kết thúc lượt" --> B
        B -- "chuẩn hoá, ghi 1 dòng" --> C
    end

    subgraph S2["Chặng 2 · GỬI — mỗi lần git push"]
        D["git pre-push hook<br/>(cài bằng setup_hooks)"]
        E["scripts/submit_log.py<br/>đọc token trong .env<br/>gửi lô 500 dòng"]
        F[".ai-log/archive/<br/>log đã gửi"]
        G["Gửi lỗi: giữ lại trong<br/>session.jsonl, gửi lần push sau"]
        D --> E
        E -- "thành công" --> F
        E -- "lỗi mạng / token" --> G
    end

    subgraph S3["Hệ thống chấm"]
        H["POST /api/ingest<br/>xác định đội bằng token"]
        I["Kho log · Dashboard"]
        H -- "loại bản trùng" --> I
    end

    C -- "đọc session.jsonl" --> E
    E -- "Authorization: Bearer &lt;AI_LOG_API_KEY&gt;" --> H
```

Một số điểm cần nắm:

- Hook chỉ ghi khi repo có remote `origin`; không có `origin` thì event bị bỏ qua
  (không gắn được với đội nào).
- Token `AI_LOG_API_KEY` trong `.env` quyết định log thuộc đội nào. Trường `repo`,
  `student` trong log chỉ để đối chiếu, không dùng để xác định đội.
- `git push` không bao giờ bị chặn vì lỗi gửi log: log lỗi được giữ lại và gửi lại
  ở lần push sau.

#### Chuyện gì xảy ra khi push

```mermaid
sequenceDiagram
    actor U as Thành viên đội
    participant P as git pre-push
    participant S as submit_log.py
    participant L as .ai-log/
    participant API as /api/ingest

    U->>P: git push
    P->>P: log_antigravity.py --auto ghi thêm prompt Antigravity (nếu có)
    P->>S: chạy submit_log.py
    S->>L: đổi tên session.jsonl thành session.pending.*.jsonl
    Note over L: Event mới phát sinh lúc này ghi vào session.jsonl mới,<br/>không lẫn vào lô đang gửi
    S->>API: POST tối đa 500 dòng, header Authorization: Bearer <AI_LOG_API_KEY>
    alt Gửi thành công
        API-->>S: 202 Accepted (accepted, duplicates)
        S->>L: chép file pending vào archive/YYYY-MM-DD.jsonl, xoá file pending
        S->>L: quá 500 dòng thì phần dư trả lại session.jsonl
        Note over L: Phần dư gửi ở lần push sau
    else Lỗi mạng / 401 / 403
        S->>L: trả toàn bộ file pending lại session.jsonl
        Note over L: Lần push sau tự gửi lại
    end
    P-->>U: push tiếp tục bình thường (exit 0)
```

## Đóng góp

Đọc [CONTRIBUTING.md](CONTRIBUTING.md) trước khi mở PR. Báo lỗ hổng bảo mật theo [SECURITY.md](SECURITY.md). Hướng dẫn review cho `docs/guide/` nằm trong [CODEOWNERS](.github/CODEOWNERS).

## Giấy phép

[MIT](LICENSE).
