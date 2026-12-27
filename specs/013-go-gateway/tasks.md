# Danh sách việc: Gateway service bằng Go

**Đặc tả**: [spec.md](spec.md) · **Kế hoạch**: [plan.md](plan.md)

**Cách đọc**: Cỡ S là 1–2 file, M là 3–5 file. Mỗi việc là một commit hoặc một PR vào `develop`, và để hệ thống ở trạng thái chạy được. Test viết trước code. Ngoài phần kiểm tra ghi riêng, mọi việc phải qua `scripts/check_local.py` trước khi push.

## Chặng A. Kiểm thử chung và số đo gốc

Chặng này chỉ dùng Python, chưa cần cài Go.

- [x] **T01. Môi trường chạy thử Gateway qua HTTP thật** · M · Cần trước: không
  - Mở tiến trình Gateway Python thật với PostgreSQL và Redis test. Provider và router là máy chủ giả, ghi lại mọi request nhận được.
  - Xong khi:
    - `pytest tests/contract --gateway python` tự dựng dữ liệu, chạy và dọn sạch.
    - Mọi kết nối ra ngoài máy bị chặn, có một test chứng minh.
    - Thiếu PostgreSQL test thì bỏ qua như `tests/postgres`.
  - File: `tests/contract/conftest.py`, `tests/contract/mock_upstream.py`, `tests/contract/python_gateway.py`, `tests/conftest.py`

- [x] **T02. Ca kiểm thử đường vào** · M · Cần trước: T01 · FR-013-01, 02, 03
  - Key sai, key thu hồi, app tắt, JSON hỏng, sai schema, vượt hạn mức, `stream`, tham số chưa hỗ trợ, `/v1/models`.
  - Xong khi:
    - Có ca vi phạm hai điều kiện cùng lúc cho từng cặp liền kề trong thứ tự của FR-013-02.
    - Mỗi ca kiểm tra mã HTTP, `error.type`, `error.code`, header và cấu trúc JSON.
  - File: `tests/contract/test_entry.py`, `tests/contract/test_models.py`

- [x] **T03. Ca kiểm thử trọn một request** · M · Cần trước: T01 · FR-013-09, 13, 14, 15, 17
  - `auto`, model cụ thể, model dự phòng, hết giờ, phản hồi rỗng, router lỗi, PII, prompt injection, guardrail chặn, tool, `response_format`.
  - Xong khi:
    - Provider và router giả không bao giờ nhận được PII gốc.
    - Mỗi ca có đúng một trace trong PostgreSQL, đúng model, đúng chuỗi dự phòng và chi phí.
    - Có đủ năm loại lỗi trong `fallback_on`, cả khi bật và khi tắt.
  - File: `tests/contract/test_completions.py`, `tests/contract/test_safety.py`, `tests/contract/test_traces.py`

- [x] **T04. Ghi mẫu payload LiteLLM gửi cho từng hãng** · S · Cần trước: T01 · FR-013-13
  - Provider giả ghi lại đường dẫn, header (trừ key) và JSON cho OpenAI, Anthropic, DeepSeek, Qwen và Gemini.
  - Xong khi:
    - Mỗi hãng có mẫu cho văn bản, `temperature`, tool, kết quả tool và `response_format`.
    - Chạy lại cho ra file giống hệt.
    - File không chứa key.
  - File: `scripts/export_provider_golden.py`, `gateway/testdata/golden/providers/`, `tests/test_services/test_provider_golden.py`

- [x] **T05. Đo riêng Gateway Python** · M · Cần trước: T01 · SC-013-04, 05
  - Container Linux giới hạn CPU, provider và router giả. Ba tình huống: model cụ thể, `auto`, `auto` có guardrail.
  - Xong khi:
    - Có CPU cho mỗi request, RAM và p95 thời gian Gateway thêm vào, đo ba lượt mỗi tình huống.
    - Có mức request/giây tối đa của một tiến trình.
    - SC-013-04 và SC-013-05 được chốt lại theo số đo.
  - File: `eval/run_gateway_baseline.py`, `eval/gateway_baseline.compose.yml`, `docs/benchmarks/gateway-python-baseline.md`, `specs/013-go-gateway/spec.md`

**Điểm dừng A**
- [ ] `tests/contract` xanh trên Python, cả ở máy và CI
- [ ] Chủ repo xem số đo gốc và quyết định có viết tiếp phần Go hay không

## Chặng B. Nền và phần rủi ro

- [x] **T06. Token nội bộ ở phía Python** · M · Cần trước: A · FR-013-20, 21, 22, 23
  - Hàm ký và hàm kiểm tra JWT EdDSA, hỗ trợ nhiều khóa công khai theo `kid`.
  - Xong khi:
    - Từ chối token thiếu, hết hạn, sai chữ ký, sai service nhận, `kid` lạ và token dùng thuật toán khác EdDSA.
    - Production không khởi động nếu thiếu khóa.
  - File: `src/services/internal_auth.py`, `src/config.py`, `requirements.txt`, `tests/test_services/test_internal_auth.py`

- [x] **T07. Router yêu cầu token** · M · Cần trước: T06 · FR-013-22, SC-013-08
  - FastAPI ký khi gọi router. Router kiểm tra trên mọi endpoint trừ `/health`.
  - Xong khi:
    - Có chế độ chỉ ghi cảnh báo để triển khai bên gọi trước, rồi mới bật bắt buộc.
    - Khi bật bắt buộc, request không có token nhận `401` ở mọi endpoint ngoài `/health`.
    - `tests/contract` vẫn xanh.
  - File: `router/src/irt_router/service/auth.py`, `router/src/irt_router/service/app.py`, `router/requirements.txt`, `src/services/smart_routing/irt_router.py`, `router/tests/test_service_auth.py`

- [x] **T08. Endpoint gói cấu hình** · M · Cần trước: T06 · FR-013-04, 05
  - `GET /internal/v1/gateway-config/{app_id}` dựng từ `Approved` của policy cache.
  - Xong khi:
    - Gói có đủ trường của FR-013-05 và không chứa giá trị key nào, có test kiểm tra.
    - App dùng A/B, policy đời cũ, regex riêng hoặc hãng ngoài năm hãng của T04 có lý do rõ ràng để Go chuyển sang Python.
    - Nginx chặn `/internal/` ở cả ba file cấu hình.
  - File: `src/api/internal_gateway.py`, `src/models/internal_gateway.py`, `src/main.py`, `deploy/ec2/nginx/`, `tests/postgres/test_internal_gateway.py`

- [x] **T09. Khung service Go** · M · Cần trước: A · Cần cài Go
  - Gin, đọc cấu hình, log JSON, `/health`, `/metrics`, tắt êm, Dockerfile, job CI.
  - Xong khi:
    - `go test ./...`, `go vet` và `golangci-lint` sạch. CI chạy thêm `-race` và `govulncheck`.
    - Image chạy không cần root, `/health` trả `200`.
    - `scripts/check_local.py` có bước `go`, và bỏ qua kèm thông báo nếu máy chưa cài Go.
  - `govulncheck` tìm ra 7 lỗ hổng trong `golang.org/x/net` và `quic-go`, hai thư viện mà Gin kéo theo. Đã nâng lên bản vá trong `go.mod`.
  - File: `gateway/cmd/gateway/main.go`, `gateway/internal/config/`, `gateway/internal/httpapi/`, `gateway/Dockerfile`, `.github/workflows/ci.yml`, `scripts/check_local.py`

- [x] **T10. Xuất luật an toàn và mẫu chuẩn** · S · Cần trước: A · FR-013-10
  - Python xuất regex, phiên bản luật, SHA-256 và các cặp vào, ra.
  - Xong khi:
    - Mẫu có tiếng Việt dạng dựng sẵn và dạng tổ hợp, số điện thoại, CCCD, thẻ, email, khóa bí mật và các câu tấn công đã có trong test.
    - CI báo lỗi khi luật Python đổi mà file xuất chưa sinh lại.
  - File: `scripts/export_safety_golden.py`, `gateway/internal/safety/rules.json`, `gateway/testdata/golden/safety/`, `tests/test_services/test_safety_export.py`

- [x] **T11. Che PII và nhận diện prompt injection bằng Go** · M · Cần trước: T09, T10 · FR-013-09, 11
  - Gồm cả khôi phục giá trị gốc trong câu trả lời và lọc PII ở đầu ra.
  - Xong khi:
    - Kết quả giống Python trên 100% mẫu chuẩn.
    - Regex chạy quá thời gian thì request bị chặn, có test.
    - Có `go test -fuzz` cho hàm che, chạy ngắn trong CI.
  - File: `gateway/internal/safety/{rules,pii,injection}.go` và test

- [x] **T12. Guardrail bằng Go** · M · Cần trước: T11
  - Gộp nhiều guardrail, chặn đầu vào, giới hạn model và egress, lọc đầu ra, chặn tool call.
  - Xong khi: kết quả giống Python trên 100% mẫu chuẩn, gồm app gắn nhiều guardrail.
  - File: `gateway/internal/safety/guardrail.go`, `gateway/testdata/golden/guardrail/`, `scripts/export_safety_golden.py`

**Điểm dừng B**
- [x] Mẫu chuẩn an toàn khớp 100%. Nếu không, xử lý theo kế hoạch trước khi viết tiếp
- [x] Kiểm thử của Python, router và Go đều xanh
  - `test_shared_irt_policy_metrics_can_produce_app_draft` có lúc hỏng trên Windows. Test so giờ của PostgreSQL trong Docker với giờ của Windows, và hai đồng hồ lệch nhau gần một giây. Lỗi có từ trước chặng này.

## Chặng C. Đường vào `/v1`

- [x] **T13. Vỏ HTTP và chuyển tiếp sang Python** · M · Cần trước: T09 · FR-013-01, 03, 12
  - Mọi request `/v1` đi qua Go, tạm thời chuyển hết sang Python. Client ngắt kết nối thì hủy luôn lời gọi phía sau.
  - Xong khi:
    - `pytest tests/contract --gateway go` xanh toàn bộ nhờ chuyển tiếp.
    - Log không có prompt, key hoặc query string, có test.
  - File: `gateway/internal/httpapi/{server,errors,forward}.go`, `tests/contract/conftest.py`

- [x] **T14. Kiểm tra key và hạn mức** · M · Cần trước: T13 · FR-013-07, 08
  - Truy vấn qua `sqlc`, dùng chung khóa Redis và đoạn Lua với Python.
  - Xong khi:
    - Key thu hồi mất hiệu lực ở request kế tiếp. Hành vi khi PostgreSQL mất kết nối giống Python.
    - Python và Go cùng bắn vào một app không vượt hạn mức chung.
    - Request chuyển sang Python chỉ bị trừ hạn mức một lần.
  - File: `gateway/internal/auth/{key,ratelimit}.go`, `gateway/queries/`, `gateway/sqlc.yaml`, `gateway/internal/store/`

- [x] **T15. Kiểm tra schema và thứ tự lỗi** · M · Cần trước: T14 · FR-013-02
  - Xong khi:
    - Các ca lỗi trong `tests/contract/test_entry.py` xanh khi Go tự trả lời, không gọi sang Python.
    - Thông báo lỗi và tên trường sai giống Python.
  - File: `gateway/internal/httpapi/{schema,completions}.go` và test

- [x] **T16. Lấy gói cấu hình và phục vụ `/v1/models`** · M · Cần trước: T08, T14 · FR-013-06
  - Ký token nội bộ, giữ gói theo app, so mã phiên bản Redis.
  - Xong khi:
    - Đổi policy trên dashboard có hiệu lực ở request kế tiếp.
    - Python tắt thì Go dùng gói cũ đúng giới hạn, sau đó trả `503`.
    - Nhiều request cùng lúc của một app chỉ gọi Python một lần.
  - File: `gateway/internal/runtimeconfig/`, `gateway/internal/auth/token.go`, `gateway/internal/httpapi/models.go`

**Điểm dừng C**
- [x] `tests/contract` xanh trên cả Python và Go trong CI
- [x] Go từ chối request lỗi mà không cần Python

## Chặng D. Gọi model và định tuyến

- [x] **T17. Gọi OpenAI, Anthropic, DeepSeek và Qwen** · M · Cần trước: T04, T09 · FR-013-16
  - Bốn hãng dùng chung định dạng, khác nhau ở một số trường.
  - Đã gọi thật ngày 24/12/2026: `gpt-6.2-sol` và `gpt-6.2-astra` nhận `tool_choice: "required"` và trả tool call. Chưa thử `auto`, `none` và chỉ định tên tool.
  - Xong khi:
    - Payload giống mẫu của T04 từng trường.
    - Phân loại lỗi giống Python cho timeout, 401, 402, 429, 5xx, mất kết nối và JSON hỏng.
    - Đổi địa chỉ hãng bị bỏ qua khi không phải môi trường test.
  - File: `gateway/internal/provider/{client,openai_compat,errors}.go` và test

- [x] **T18. Gọi Gemini** · M · Cần trước: T17
  - Đổi định dạng tin nhắn, tool, `response_format` và mức suy luận sang API của Google.
  - Xong khi:
    - Payload giống mẫu của T04 từng trường.
    - Vòng gọi tool nhiều lượt giữ đúng chữ ký mà Google yêu cầu.
  - File: `gateway/internal/provider/gemini.go`, test

- [x] **T19. Trần token và chi phí** · S · Cần trước: T16 · FR-013-18, 24
  - Xong khi:
    - Giống Python trên 100% mẫu chuẩn, gồm giá bằng 0, giá sắp đổi, vượt trần và giới hạn ngữ cảnh.
    - Không có `float64` trên đường tính tiền.
  - File: `gateway/internal/routing/budget.go`, `scripts/export_routing_golden.py`, `gateway/testdata/golden/budget/`

- [x] **T20. Chọn model qua router IRT** · M · Cần trước: T07, T16, T19 · FR-013-13, 15
  - Lọc model, gọi router, xếp thứ tự dự phòng, giữ model trong vòng gọi tool.
  - Xong khi:
    - Cùng phản hồi của router thì cùng model, cùng thứ tự và cùng lý do loại như Python.
    - Router lỗi, chậm hoặc trả model lạ đều có ca kiểm thử.
  - File: `gateway/internal/routing/{candidates,irt,decision}.go`, `gateway/testdata/golden/routing/`

- [x] **T21. Chuỗi dự phòng và ngắt mạch** · M · Cần trước: T17, T18, T20 · FR-013-14, 25
  - Xong khi:
    - Các ca dự phòng, hết giờ và phản hồi rỗng của T03 xanh.
    - Ngắt mạch mở và đóng theo cùng ngưỡng với Python.
    - Độ trễ từng lượt được báo về router. Báo lỗi không làm hỏng request.
  - File: `gateway/internal/routing/{attempts,breaker,latency}.go` và test

- [x] **T22. Ghi trace, Go tự phục vụ request** · M · Cần trước: T12, T21 · FR-013-17, 19, 27
  - Nối toàn bộ luồng. Đây là lúc Go bắt đầu tự trả lời thay vì chuyển sang Python.
  - Xong khi:
    - Trace của Go đọc được bằng `RequestTrace` và hiện đúng trên dashboard.
    - Redis lỗi thì trace nằm trong file tạm và được gửi lại, không mất và không trùng.
    - FastAPI gửi trace của Go sang Langfuse sau khi lưu vào PostgreSQL (chủ repo đồng ý 25/12/2026). Mỗi request có đúng một trace trên Langfuse, dù Go hay Python trả lời.
    - `tests/contract --gateway go` xanh, và provider giả xác nhận chính Go gọi tới.
  - File: `gateway/internal/{completion,trace}/`, `gateway/internal/httpapi/completions.go`, `src/services/{trace_pipeline,langfuse_telemetry}.py`

- [x] **T23. Cache phản hồi** · M · Cần trước: T22 · FR-013-28
  - Dùng chung Redis, HMAC, Fernet, TTL và thế hệ với Python. Kiểm tra điều kiện bỏ qua, quyền model, hạn mức và trace nguồn.
  - Go cũ hoặc gói cũ vẫn chuyển app bật cache sang Python. Go mới chỉ tự phục vụ khi đủ cấu hình.
  - Nghiệm thu bằng mẫu từ `python -m scripts.export_request_golden`, unit test Go và `tests/contract` với cả hai Gateway, gồm đọc chéo hai chiều và đổi app hoặc policy.
  - File chính gồm `gateway/internal/{cache,fernet,completion,runtimeconfig}/`, `src/services/active_gateway.py` và test.

**Điểm dừng D**
- [x] SC-013-01 và SC-013-02 đạt
- [x] Rà soát bảo mật phần che PII, token nội bộ và key trước khi đi tiếp (25/12/2026). Tìm ra và đã sửa: body vượt trần vẫn chạy mọi regex che PII, tốn tới 9 giây CPU mỗi request.

## Chặng E. So sánh hai bản

- [x] **T24. So 1.000 request giữa Python và Go** · S · Cần trước: T22 · SC-013-03
  - Router thật, provider giả, không tốn tiền.
  - Xong khi: cùng model, cùng chuỗi dự phòng và cùng chi phí ở cả 1.000 request. Mỗi điểm lệch có nguyên nhân và được sửa.
  - Kết quả (25/12/2026): đạt. Còn sáu request lệch ở nội dung gửi `gemini-4-neon`, do lỗi đã biết của bản Python.
  - File: `eval/compare_gateways.py`, `docs/benchmarks/gateway-go-same-answers.md`

- [x] **T25. Đo Go cùng điều kiện với T05** · S · Cần trước: T22 · SC-013-04, 05
  - Xong khi: có bảng so sánh CPU, RAM, p95 và mức tối đa, cùng máy và cùng tải. Kết quả ghi nguyên trạng, kể cả khi không đạt mục tiêu.
  - Kết quả (25/12/2026): đạt cả hai tiêu chí khi máy đo không bận việc khác. Tìm ra và đã sửa: Go từ chối request lành khi CPU quá tải.
  - File: `eval/run_gateway_baseline.py`, `docs/benchmarks/gateway-go-vs-python.md`

**Điểm dừng E**
- [ ] Chủ repo xem kết quả và quyết định có chuyển traffic hay không

## Chặng F. Chuyển traffic

- [x] **T26. Cấu hình triển khai và đường lui** · M · Cần trước: E · SC-013-07
  - Thêm Gateway Go vào Docker Compose, chia tỷ lệ bằng Nginx, tài khoản PostgreSQL chỉ đọc cho Go.
  - Xong khi:
    - Diễn tập trên máy: từ 100% Go về 0% trong một phút, không rớt request đang chạy.
    - Có hướng dẫn từng lệnh để tăng, giảm và kiểm tra.
  - Kết quả 27/12/2026: về 0% trong khoảng hai giây, không rớt request. Xem [hướng dẫn và kết quả diễn tập](../../docs/deploy/go-gateway-cutover.md).
  - File: `deploy/ec2/compose.gateway.yml`, `deploy/ec2/go-share.sh`, `deploy/ec2/nginx/`, `deploy/ec2/postgres/gateway-role.sql`, `deploy/ec2/env.example`, `eval/rehearse_go_cutover.py`, `docs/deploy/go-gateway-cutover.md`

- [ ] **T27. Tăng traffic 5%, 25%, 50%, 100%** · Cần trước: T26 · SC-013-06
  - Chủ repo duyệt từng mức. Trước mức 5% có một lượt thử ngắn với model thật, cũng cần duyệt vì tốn tiền.
  - Xong khi: mỗi mức giữ 24 giờ, tỷ lệ lỗi không cao hơn Python.

- [ ] **T28. Gỡ route `/v1` khỏi Python và cập nhật tài liệu** · M · Cần trước: T27 cộng bảy ngày ổn định ở 100%
  - Xong khi:
    - Không còn app nào phải chuyển sang Python.
    - Playground vẫn chạy bình thường.
    - `docs/team-spec.md`, `docs/Contracts.md`, `CLAUDE.md` và `README.md` mô tả đúng hai service.
  - File: `src/main.py`, `src/api/gateway.py` và các tài liệu trên

**Điểm dừng F**
- [ ] Mọi tiêu chí SC-013 đạt
- [ ] Bắt đầu viết đặc tả cho streaming và giai đoạn 2
