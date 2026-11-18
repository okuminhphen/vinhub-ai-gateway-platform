# PRD --- AI Agent Gateway định tuyến model đa nhà cung cấp

## 1. Tổng quan sản phẩm

AI Agent Gateway là nền tảng trung gian cho phép các ứng dụng doanh
nghiệp gửi yêu cầu đến nhiều mô hình ngôn ngữ lớn (LLM) thông qua một
API thống nhất. Hệ thống phân tích yêu cầu, lựa chọn model phù hợp theo
loại tác vụ, độ khó, chi phí, độ trễ và chất lượng; thực thi request
thông qua lớp gateway đa nhà cung cấp; đồng thời ghi nhận dữ liệu để
theo dõi và đánh giá hiệu quả định tuyến.

Sản phẩm phục vụ hai nhóm người dùng: - **AI Engineer:** tích hợp ứng
dụng với Gateway, quản lý application/API key, thử nghiệm request và
theo dõi hoạt động của ứng dụng. - **Platform Admin:** quản lý
provider/model, cấu hình routing policy, theo dõi toàn hệ thống và đánh
giá hiệu quả định tuyến.

## 2. Bài toán và nhu cầu

### 2.1. Vấn đề hiện tại

-   Các ứng dụng tự tích hợp và cố định model trong mã nguồn, gây khó
    khăn khi thay đổi nhà cung cấp.
-   Tác vụ đơn giản có thể đang sử dụng model có chi phí cao hơn mức cần
    thiết.
-   Thiếu cơ chế lựa chọn model tập trung dựa trên độ khó và yêu cầu của
    từng request.
-   Khi provider lỗi hoặc timeout, ứng dụng có thể không nhận được phản
    hồi nếu không có cơ chế dự phòng.
-   Khó theo dõi thống nhất chi phí, độ trễ, tỷ lệ lỗi và model được sử
    dụng.
-   Thiếu dữ liệu đánh giá để xác định routing policy có thực sự cân
    bằng được chi phí và chất lượng hay không.

### 2.2. Nhu cầu

1.  Cung cấp một endpoint thống nhất để các ứng dụng kết nối tới nhiều
    LLM provider.
2.  Tự động phân tích request và lựa chọn model phù hợp.
3.  Có cơ chế retry/fallback khi model hoặc provider gặp lỗi.
4.  Cho phép quản trị model, routing policy và cấu hình dự phòng tập
    trung.
5.  Theo dõi request, chi phí, độ trễ và kết quả định tuyến.
6.  Đánh giá định lượng để so sánh Intelligent Routing với phương pháp
    cố định model và hỗ trợ cải thiện policy.

## 3. Mục tiêu sản phẩm

  -----------------------------------------------------------------------
  ID                      Mục tiêu                Kết quả mong đợi
  ----------------------- ----------------------- -----------------------
  G1                      Tích hợp tập trung      Ứng dụng gọi Gateway
                                                  qua một API thống nhất
                                                  thay vì tự tích hợp
                                                  từng provider

  G2                      Định tuyến thông minh   Request được phân loại
                                                  và định tuyến tới model
                                                  phù hợp theo policy

  G3                      Tăng độ tin cậy         Request có thể chuyển
                                                  sang model dự phòng khi
                                                  model chính lỗi hoặc
                                                  timeout

  G4                      Quản trị tập trung      Admin quản lý provider,
                                                  model, routing policy
                                                  và fallback

  G5                      Minh bạch hoạt động     Theo dõi được model
                                                  được chọn, lý do định
                                                  tuyến, cost, latency và
                                                  trạng thái request

  G6                      Đánh giá và cải thiện   So sánh hiệu quả định
                                                  tuyến bằng benchmark và
                                                  dữ liệu đo được
  -----------------------------------------------------------------------

### 3.1. Chỉ số đánh giá

Các ngưỡng cụ thể cần được thống nhất sau khi chạy thử nghiệm trên
provider và bộ dữ liệu được lựa chọn.

  -----------------------------------------------------------------------
  Chỉ số                  Ý nghĩa                 Cách đo
  ----------------------- ----------------------- -----------------------
  Routing accuracy        Mức độ phù hợp của      Đánh giá trên tập
                          quyết định định tuyến   request có nhãn
                          với nhãn/tiêu chí đánh  
                          giá                     

  Response quality        Chất lượng câu trả lời  Benchmark và/hoặc
                          của model được chọn     LLM-as-a-judge đã hiệu
                                                  chuẩn

  Cost per request        Chi phí trung bình của  Token usage × bảng giá
                          một request             model

  Latency                 Thời gian xử lý request Đo từ lúc Gateway nhận
                                                  request đến khi hoàn
                                                  tất

  Success rate            Tỷ lệ request hoàn tất  Request thành công /
                          thành công              tổng request

  Fallback rate           Tỷ lệ request phải      Request có fallback /
                          chuyển sang model dự    tổng request
                          phòng                   

  PII masking             Khả năng che dữ liệu    Bộ test PII tổng hợp và
  effectiveness           nhạy cảm trước khi gửi  kiểm tra payload gửi đi
                          provider ngoài          
  -----------------------------------------------------------------------

## 4. Người dùng và phân quyền

### 4.1. AI Engineer

Người phát triển ứng dụng doanh nghiệp và sử dụng Gateway để gửi request
tới các model.

Quyền và nhu cầu: - Đăng nhập hệ thống. - Tạo và quản lý application
thuộc quyền sở hữu. - Tạo, xem trạng thái và thu hồi API key của
application. - Xem endpoint và hướng dẫn tích hợp. - Gửi prompt qua
Playground với chế độ Auto Routing. - Xem kết quả routing và lịch sử
request của application mình. - Xem cost, latency, token usage và trạng
thái request của application mình.

### 4.2. Platform Admin

Người quản trị và vận hành nền tảng Gateway.

Quyền và nhu cầu: - Đăng nhập với quyền quản trị. - Quản lý tài khoản và
phân quyền. - Xem dữ liệu tổng quan toàn hệ thống. - Quản lý provider,
model, thông tin giá và trạng thái hoạt động. - Cấu hình routing policy
và fallback. - Theo dõi request, trace, chi phí và lỗi trên toàn hệ
thống. - Chạy evaluation, xem báo cáo và quyết định áp dụng policy sau
khi kiểm thử.

### 4.3. Quy tắc phân quyền

  -----------------------------------------------------------------------
  Tài nguyên              AI Engineer             Platform Admin
  ----------------------- ----------------------- -----------------------
  Application             Chỉ application được    Tất cả application
                          cấp quyền               

  Gateway API key         Tạo/thu hồi key của     Quản trị toàn hệ thống
                          application được cấp    
                          quyền                   

  Playground              Sử dụng                 Sử dụng để kiểm thử

  Request history / trace Chỉ request thuộc       Toàn bộ request
                          application được cấp    
                          quyền                   

  Provider / Model        Xem thông tin được phép Xem và chỉnh sửa
                          công khai               

  Routing policy          Xem policy áp dụng cho  Tạo, chỉnh sửa và kích
                          application             hoạt

  Monitoring              Phạm vi application     Toàn hệ thống
                          được cấp quyền          

  Evaluation              Xem báo cáo được chia   Chạy và quản lý
                          sẻ                      evaluation
  -----------------------------------------------------------------------

## 5. Phạm vi chức năng

Sản phẩm được tổ chức thành năm nhóm chức năng chính.

### F01. Intelligent Auto Routing

**Mục đích:** Phân tích request và tự động lựa chọn model phù hợp theo
đặc điểm tác vụ và các ràng buộc vận hành.

#### Yêu cầu chức năng

  -----------------------------------------------------------------------
  ID                      Yêu cầu                 Mô tả
  ----------------------- ----------------------- -----------------------
  F01-01                  Nhận request            Nhận request từ
                                                  application qua Gateway
                                                  API tương thích OpenAI
                                                  Chat Completions

  F01-02                  Task classification     Phân loại loại tác vụ,
                                                  ví dụ: QA, summarize,
                                                  extraction, reasoning,
                                                  coding

  F01-03                  Difficulty              Phân loại độ khó thành
                          classification          easy, medium hoặc hard

  F01-04                  Confidence score        Trả về độ tin cậy của
                                                  kết quả phân loại; khi
                                                  không đủ tin cậy, áp
                                                  dụng phương án an toàn
                                                  theo policy

  F01-05                  Intelligent model       Chọn model dựa trên
                          selection               task type, difficulty,
                                                  policy, chi phí, chất
                                                  lượng, độ trễ và trạng
                                                  thái model

  F01-06                  Model execution         Gửi request tới model
                                                  được chọn thông qua
                                                  LiteLLM

  F01-07                  Retry and fallback      Retry có giới hạn;
                                                  chuyển sang model dự
                                                  phòng khi gặp lỗi được
                                                  cấu hình như timeout,
                                                  rate limit hoặc lỗi
                                                  provider

  F01-08                  Routing explanation     Ghi nhận model được
                                                  chọn và lý do định
                                                  tuyến

  F01-09                  Response metadata       Trả kết quả kèm
                                                  metadata về model,
                                                  route, latency, cost và
                                                  trạng thái fallback

  F01-10                  PII masking             Phát hiện và che thông
                                                  tin cá nhân trước khi
                                                  gửi request tới
                                                  provider bên ngoài
  -----------------------------------------------------------------------

#### Quy tắc nghiệp vụ

-   Khi client gửi `model=auto`, Gateway thực hiện phân loại và định
    tuyến tự động.
-   Khi client gửi model cụ thể, hệ thống chỉ cho phép sử dụng nếu model
    đó được cấu hình và application có quyền truy cập.
-   Model được chọn phải đáp ứng các ràng buộc đang có hiệu lực trong
    routing policy.
-   Nếu classifier có độ tin cậy thấp, hệ thống ưu tiên phương án an
    toàn về chất lượng theo policy đã cấu hình.
-   Fallback chỉ sử dụng các model được khai báo trong chuỗi dự phòng và
    còn khả năng xử lý request.
-   Nếu PII masking thất bại, request không được gửi tới provider bên
    ngoài.
-   Mọi quyết định định tuyến và lần fallback đều phải được ghi nhận để
    phục vụ truy vết.

#### Đầu ra phân loại tham khảo

``` json
{
  "task_type": "incident_analysis",
  "difficulty": "hard",
  "confidence": 0.91
}
```

#### Ví dụ luồng xử lý

1.  Application gửi prompt với `model=auto`.
2.  Gateway xác thực API key và xác định application.
3.  Gateway kiểm tra và che PII nếu cần.
4.  Classifier phân tích task type và difficulty.
5.  Routing Engine đối chiếu kết quả phân loại với policy hiện hành.
6.  LiteLLM gọi model được chọn.
7.  Nếu model lỗi hoặc timeout, Gateway thực hiện fallback theo cấu
    hình.
8.  Gateway trả response và metadata cho application.
9.  Hệ thống ghi trace và metrics.

### F02. Application Integration & API Key Management

**Mục đích:** Cho phép ứng dụng doanh nghiệp đăng ký, xác thực và sử
dụng Gateway thông qua một API thống nhất.

#### Yêu cầu chức năng

  -----------------------------------------------------------------------
  ID                      Yêu cầu                 Mô tả
  ----------------------- ----------------------- -----------------------
  F02-01                  Application management  Tạo, xem, chỉnh sửa
                                                  thông tin và trạng thái
                                                  application

  F02-02                  Gateway API key         Tạo API key gắn với
                          creation                application

  F02-03                  API key revocation      Thu hồi API key khi
                                                  không còn sử dụng hoặc
                                                  có nguy cơ lộ

  F02-04                  API key security        Chỉ hiển thị đầy đủ key
                                                  tại thời điểm tạo; lưu
                                                  key dưới dạng hash và
                                                  không ghi key vào log

  F02-05                  Integration information Hiển thị Gateway
                                                  endpoint, cách xác thực
                                                  và ví dụ request

  F02-06                  API Playground          Cho phép nhập prompt,
                                                  chọn Auto Routing và
                                                  gửi request thử nghiệm

  F02-07                  Application isolation   Engineer chỉ được truy
                                                  cập application và dữ
                                                  liệu thuộc quyền của
                                                  mình
  -----------------------------------------------------------------------

#### Quy tắc nghiệp vụ

-   Mỗi API key phải gắn với một application.
-   API key đã thu hồi không thể tiếp tục xác thực request.
-   API key không được trả lại đầy đủ sau khi người dùng rời khỏi màn
    hình tạo key.
-   Playground phải sử dụng cùng cơ chế routing của Gateway, không giả
    lập kết quả định tuyến ở frontend.
-   Request từ Playground phải được ghi nhận như request thông thường để
    có thể xem trong lịch sử.

#### Ví dụ request

``` bash
curl -X POST https://<gateway-host>/v1/chat/completions \
  -H "Authorization: Bearer <GATEWAY_API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "messages": [
      {"role": "user", "content": "Explain what Redis is"}
    ]
  }'
```

### F03. Model & Routing Policy Management

**Mục đích:** Cho phép Platform Admin quản lý các model có thể sử dụng
và cấu hình nguyên tắc lựa chọn model.

#### Yêu cầu chức năng

  -----------------------------------------------------------------------
  ID                      Yêu cầu                 Mô tả
  ----------------------- ----------------------- -----------------------
  F03-01                  Provider management     Khai báo và quản lý
                                                  provider như OpenAI,
                                                  Gemini, Anthropic hoặc
                                                  provider tương thích

  F03-02                  Provider credentials    Cấu hình thông tin xác
                                                  thực an toàn thông qua
                                                  environment variables
                                                  hoặc secret storage

  F03-03                  Model registry          Thêm, xem, chỉnh sửa và
                                                  bật/tắt model

  F03-04                  Model metadata          Quản lý provider, model
                                                  name, capability,
                                                  context limit và giá
                                                  input/output token

  F03-05                  Routing policy          Cấu hình model ưu tiên
                          configuration           theo task type và
                                                  difficulty

  F03-06                  Routing constraints     Cấu hình giới hạn chi
                                                  phí, yêu cầu chất lượng
                                                  và mục tiêu độ trễ

  F03-07                  Fallback configuration  Cấu hình thứ tự model
                                                  dự phòng cho từng nhóm
                                                  tác vụ hoặc model chính

  F03-08                  Policy validation       Kiểm tra policy có tham
                                                  chiếu model hợp lệ và
                                                  có chuỗi fallback khả
                                                  dụng

  F03-09                  Policy activation       Chỉ kích hoạt policy
                                                  sau khi kiểm thử đạt
                                                  yêu cầu và Admin xác
                                                  nhận

  F03-10                  Policy history          Lưu phiên bản policy và
                                                  người thực hiện thay
                                                  đổi
  -----------------------------------------------------------------------

#### Quy tắc nghiệp vụ

-   Một provider có thể có nhiều model.
-   Chỉ model đang bật và có cấu hình hợp lệ mới được đưa vào danh sách
    ứng viên routing.
-   Policy phải có phương án xử lý khi không có model nào đáp ứng toàn
    bộ ràng buộc.
-   Thay đổi policy đang hoạt động phải được kiểm thử trên tập
    regression trước khi kích hoạt.
-   Việc kích hoạt policy ảnh hưởng tới hoạt động hệ thống phải do
    Platform Admin xác nhận.
-   Provider credentials không được hiển thị lại đầy đủ trên giao diện
    và không được ghi vào log.

#### Ví dụ policy

``` yaml
version: 1
rules:
  - task: summarize
    difficulty: easy
    models:
      - model_fast
      - model_balanced

  - task: incident_analysis
    difficulty: hard
    models:
      - model_strong
      - model_balanced

constraints:
  quality_floor: 0.85
  max_cost_per_request_usd: 0.05
```

Các giá trị trong ví dụ chỉ mang tính minh họa; policy thực tế được cấu
hình theo model và kết quả đánh giá của hệ thống.

### F04. AI Gateway Observability & Monitoring

**Mục đích:** Cung cấp khả năng theo dõi hoạt động của Gateway, hiệu quả
sử dụng model và từng quyết định định tuyến.

#### Yêu cầu chức năng

  -----------------------------------------------------------------------
  ID                      Yêu cầu                 Mô tả
  ----------------------- ----------------------- -----------------------
  F04-01                  Platform overview       Hiển thị tổng request,
                                                  token usage, tổng chi
                                                  phí, latency và tỷ lệ
                                                  lỗi

  F04-02                  Application-level       Cho phép xem metrics
                          metrics                 theo application

  F04-03                  Model-level metrics     Thống kê số request,
                                                  cost, latency và tỷ lệ
                                                  lỗi theo model

  F04-04                  Request history         Hiển thị danh sách
                                                  request và trạng thái
                                                  xử lý

  F04-05                  Request trace detail    Xem task
                                                  classification,
                                                  confidence, policy
                                                  version, model được
                                                  chọn, routing reason và
                                                  fallback chain

  F04-06                  Cost tracking           Tính chi phí dựa trên
                                                  token usage và bảng giá
                                                  model

  F04-07                  Latency tracking        Ghi nhận thời gian xử
                                                  lý và hỗ trợ thống kê
                                                  p50/p95

  F04-08                  Error and fallback      Theo dõi lỗi provider,
                          monitoring              timeout, retry và
                                                  fallback

  F04-09                  Budget threshold        Cho phép Admin thiết
                                                  lập ngưỡng ngân sách
                                                  theo application hoặc
                                                  toàn hệ thống

  F04-10                  Alert                   Hiển thị cảnh báo khi
                                                  chi phí hoặc độ trễ
                                                  vượt ngưỡng đã cấu hình
  -----------------------------------------------------------------------

#### Dữ liệu hiển thị trên Dashboard

  -----------------------------------------------------------------------
  Nhóm                                Chỉ số
  ----------------------------------- -----------------------------------
  Request                             Total requests, success rate, error
                                      rate

  Cost                                Total cost, average cost/request,
                                      cost by model/application

  Latency                             Average latency, p50, p95

  Token                               Input tokens, output tokens, total
                                      tokens

  Routing                             Request distribution by model,
                                      fallback rate

  Quality                             Quality score từ kết quả evaluation
                                      hoặc nguồn đánh giá đã cấu hình
  -----------------------------------------------------------------------

#### Quy tắc nghiệp vụ

-   AI Engineer chỉ xem metrics và trace thuộc application được cấp
    quyền.
-   Platform Admin xem được dữ liệu tổng hợp và chi tiết trên toàn hệ
    thống.
-   Mọi request phải có mã định danh để liên kết request history với
    trace.
-   Chi phí phải được tính theo bảng giá tương ứng với model và thời
    điểm sử dụng.
-   Nội dung prompt/response trong trace phải tuân theo chính sách bảo
    vệ dữ liệu; mặc định không ghi thông tin xác thực và phải che PII
    trước khi lưu nội dung nếu có lưu.

### F05. Routing Evaluation & Optimization

**Mục đích:** Đánh giá chất lượng quyết định định tuyến và xác định cách
cân bằng chi phí, độ trễ và chất lượng tốt hơn.

#### Yêu cầu chức năng

  -----------------------------------------------------------------------
  ID                      Yêu cầu                 Mô tả
  ----------------------- ----------------------- -----------------------
  F05-01                  Evaluation dataset      Quản lý tập prompt đánh
                                                  giá, nhãn task type và
                                                  difficulty nếu có

  F05-02                  Benchmark execution     Chạy cùng một tập
                                                  request qua các chiến
                                                  lược định tuyến cần so
                                                  sánh

  F05-03                  Baseline comparison     So sánh Fixed Model
                                                  Routing với Intelligent
                                                  Routing

  F05-04                  Quality evaluation      Đánh giá chất lượng
                                                  response bằng đáp án
                                                  tham chiếu, tiêu chí
                                                  đánh giá hoặc
                                                  LLM-as-a-judge đã hiệu
                                                  chuẩn

  F05-05                  Cost evaluation         Tính và so sánh chi phí
                                                  theo token usage và
                                                  bảng giá model

  F05-06                  Latency evaluation      Đo và so sánh latency
                                                  của từng chiến lược

  F05-07                  Evaluation report       Hiển thị kết quả theo
                                                  quality, cost, latency,
                                                  success rate và routing
                                                  distribution

  F05-08                  Optimization insight    Chỉ ra nhóm tác
                                                  vụ/model có chi phí
                                                  cao, chất lượng thấp
                                                  hoặc độ trễ lớn để
                                                  Admin xem xét điều
                                                  chỉnh policy

  F05-09                  Regression test         Chạy lại tập kiểm thử
                                                  giữ riêng trước khi
                                                  policy mới được kích
                                                  hoạt
  -----------------------------------------------------------------------

#### Quy tắc nghiệp vụ

-   Các chiến lược được so sánh phải chạy trên cùng tập dữ liệu và điều
    kiện đánh giá tương đương.
-   Kết quả cần hiển thị đồng thời quality, cost và latency; không kết
    luận một policy tốt hơn chỉ dựa trên một chỉ số.
-   Tập held-out được giữ riêng, không sử dụng để điều chỉnh classifier
    hoặc policy.
-   Policy mới phải đạt các ngưỡng regression đã thống nhất trước khi
    được kích hoạt.
-   Kết quả evaluation là cơ sở để Admin điều chỉnh policy; hệ thống
    không tự động thay đổi policy production chỉ dựa trên một báo cáo.
-   Các đề xuất tối ưu phải có số liệu hoặc trace hỗ trợ để người quản
    trị kiểm tra.

#### Bộ dữ liệu và benchmark tham chiếu

  -----------------------------------------------------------------------
  Dataset / Benchmark                 Mục đích sử dụng
  ----------------------------------- -----------------------------------
  RouterBench                         Tham chiếu đánh giá chiến lược lựa
                                      chọn model theo chất lượng và chi
                                      phí

  LMSYS Chatbot Arena                 Tham chiếu dữ liệu so sánh chất
                                      lượng model

  BIPIA / HarmBench / Garak           Tham chiếu kiểm thử an toàn và
                                      prompt injection

  Bộ prompt tổng hợp của nhóm         Đánh giá các tác vụ theo miền
                                      nghiệp vụ và các trường hợp demo

  OpenTelemetry GenAI                 Tham chiếu chuẩn ghi nhận telemetry
                                      cho request LLM
  -----------------------------------------------------------------------

Việc sử dụng dataset cần kiểm tra giấy phép, định dạng và điều kiện truy
cập. Không sử dụng dữ liệu cá nhân hoặc dữ liệu y tế thật trong tập thử
nghiệm.

## 6. Luồng nghiệp vụ chính

### 6.1. AI Engineer tích hợp application và gửi request

1.  AI Engineer đăng nhập.
2.  Tạo application.
3.  Tạo Gateway API key cho application.
4.  Sao chép endpoint và ví dụ tích hợp.
5.  Gửi request từ ứng dụng hoặc Playground với `model=auto`.
6.  Gateway xác thực request và xử lý routing.
7.  Engineer nhận response và xem routing result.
8.  Engineer tra cứu request history và trace của application.

### 6.2. Gateway xử lý Auto Routing

1.  Nhận request từ application.
2.  Xác thực API key và kiểm tra quyền application.
3.  Phát hiện, che PII theo cấu hình.
4.  Classifier xác định task type, difficulty và confidence.
5.  Routing Engine đọc policy đang có hiệu lực.
6.  Chọn model đáp ứng các ràng buộc.
7.  LiteLLM thực thi request.
8.  Khi lỗi/timeout, thử model dự phòng theo policy.
9.  Trả response cùng metadata.
10. Ghi trace và metrics.

### 6.3. Platform Admin quản lý model và policy

1.  Admin đăng nhập.
2.  Thêm hoặc cập nhật provider/model.
3.  Cập nhật capability và pricing.
4.  Cấu hình routing policy và fallback.
5.  Kiểm tra tính hợp lệ của cấu hình.
6.  Chạy regression evaluation.
7.  Xem báo cáo và xác nhận kích hoạt policy.
8.  Theo dõi tác động qua Monitoring.

### 6.4. Platform Admin đánh giá và cải thiện routing

1.  Chọn evaluation dataset.
2.  Chọn chiến lược Fixed Routing và Intelligent Routing cần so sánh.
3.  Chạy evaluation.
4.  Hệ thống tổng hợp quality, cost và latency.
5.  Admin xem báo cáo và các insight.
6.  Admin điều chỉnh policy nếu cần.
7.  Policy mới phải qua regression test trước khi kích hoạt.

## 7. Yêu cầu phi chức năng

  -----------------------------------------------------------------------
  Nhóm                                Yêu cầu
  ----------------------------------- -----------------------------------
  Security                            HTTPS; RBAC; Gateway API key được
                                      lưu dạng hash; provider credentials
                                      được lưu trong environment/secret
                                      storage; không ghi secrets vào log

  Privacy                             Che PII trước khi gửi dữ liệu tới
                                      provider ngoài; không gửi request
                                      ra ngoài nếu bước masking bắt buộc
                                      thất bại

  Reliability                         Có timeout, retry giới hạn và
                                      fallback; ghi nhận lỗi của từng lần
                                      gọi model

  Performance                         Theo dõi overhead của Gateway và
                                      latency từng bước; đặt ngưỡng đo
                                      sau khi có kết quả thử nghiệm

  Observability                       Request có request ID/trace ID; lưu
                                      model, token usage, latency, cost,
                                      status và fallback

  Access control                      Dữ liệu application được phân tách
                                      theo quyền AI Engineer; Admin có
                                      quyền truy cập toàn hệ thống

  Maintainability                     Có thể bổ sung provider/model thông
                                      qua cấu hình và lớp tích hợp thống
                                      nhất

  Reproducibility                     Evaluation dataset, policy và báo
                                      cáo cần có định danh/phiên bản để
                                      đối chiếu kết quả
  -----------------------------------------------------------------------

## 8. Kiến trúc logic

``` mermaid
flowchart TD
    APP["Enterprise Application"] --> API["FastAPI Gateway"]
    UI["Next.js Dashboard"] --> API

    API --> AUTH["Authentication & App Authorization"]
    AUTH --> PII["PII Detection & Masking"]
    PII --> CLASSIFY["Task Classifier"]
    CLASSIFY --> ROUTER["Intelligent Routing Engine"]
    POLICY[("PostgreSQL: Routing Policies")] --> ROUTER
    MODELS[("Provider / Model Registry")] --> ROUTER

    ROUTER --> LITELLM["LiteLLM"]
    LITELLM --> PROVIDERS["OpenAI / Gemini / Anthropic / Other Providers"]
    LITELLM --> FALLBACK["Retry & Fallback"]
    FALLBACK --> LITELLM

    LITELLM --> RESPONSE["Response + Routing Metadata"]
    RESPONSE --> APP

    API --> TRACE["Trace & Metrics"]
    ROUTER --> TRACE
    LITELLM --> TRACE
    TRACE --> DB[("PostgreSQL: Request Metrics")]
    TRACE --> OBS["Langfuse / OpenTelemetry"]

    DB --> DASH["Monitoring Dashboard"]
    DB --> EVAL["Evaluation & Benchmark"]
    EVAL --> REPORT["Evaluation Report"]
    REPORT --> ADMIN["Platform Admin"]
    ADMIN --> POLICY
```

### 8.1. Công nghệ đề xuất

  -----------------------------------------------------------------------
  Thành phần              Công nghệ               Vai trò
  ----------------------- ----------------------- -----------------------
  Backend API             FastAPI                 Gateway endpoint và API
                                                  quản trị

  Multi-provider gateway  LiteLLM                 Chuẩn hóa việc gọi
                                                  nhiều LLM provider

  Agent orchestration     LangGraph hoặc workflow Điều phối các bước xử
                          Python có cấu trúc      lý request

  Task classifier         Small LLM kết hợp đặc   Phân loại task type và
                          trưng request           difficulty

  Vector search (khi cần) PostgreSQL + pgvector   Lưu embedding của ví dụ
                                                  đã gán nhãn để hỗ trợ
                                                  phân loại

  Database                PostgreSQL              Lưu application, API
                                                  key metadata,
                                                  provider/model, policy
                                                  và metrics

  Cache / state           Redis                   Cache hoặc lưu trạng
                                                  thái tạm thời khi cần

  Observability           Langfuse +              Trace và theo dõi
                          OpenTelemetry GenAI     request LLM

  PII masking             Regex / Presidio / NER  Phát hiện và che dữ
                          tiếng Việt              liệu cá nhân

  Frontend                Next.js + Tailwind CSS  Dashboard cho AI
                                                  Engineer và Platform
                                                  Admin

  Deployment              Docker                  Đóng gói và triển khai
                                                  dịch vụ
  -----------------------------------------------------------------------

## 9. Mô hình dữ liệu chính

  -----------------------------------------------------------------------
  Entity                  Trường chính            Mục đích
  ----------------------- ----------------------- -----------------------
  `users`                 id, email, role,        Tài khoản và vai trò
                          created_at              

  `applications`          id, name, owner_id,     Ứng dụng kết nối
                          status, created_at      Gateway

  `api_keys`              id, application_id,     Khóa truy cập Gateway
                          key_hash, key_prefix,   
                          revoked_at              

  `providers`             id, name, base_url,     Nhà cung cấp model
                          secret_ref, status      

  `models`                id, provider_id,        Danh mục model
                          model_name,             
                          capabilities, price_in, 
                          price_out, enabled      

  `routing_policies`      id, version,            Cấu hình định tuyến
                          policy_config, status,  
                          created_by              

  `requests`              id, application_id,     Lịch sử request và kết
                          task_type, difficulty,  quả routing
                          confidence,             
                          chosen_model,           
                          policy_version, status, 
                          cost, latency_ms        

  `request_attempts`      id, request_id,         Các lần gọi model và
                          model_id,               fallback
                          attempt_number, status, 
                          latency_ms, error_type  

  `evaluation_datasets`   id, name, version,      Bộ dữ liệu đánh giá
                          dataset_type,           
                          content_hash            

  `evaluation_runs`       id, dataset_id,         Lần chạy đánh giá
                          strategy, started_at,   
                          completed_at, status    

  `evaluation_results`    id, run_id, model_id,   Kết quả đánh giá
                          quality_score, cost,    
                          latency_ms              

  `audit_logs`            id, actor_id, action,   Nhật ký thay đổi quản
                          target, before_state,   trị
                          after_state, created_at 
  -----------------------------------------------------------------------

## 10. API đề xuất

### 10.1. Gateway API

  ------------------------------------------------------------------------
  Method                  Endpoint                 Mục đích
  ----------------------- ------------------------ -----------------------
  POST                    `/v1/chat/completions`   Nhận request tương
                                                   thích OpenAI Chat
                                                   Completions

  GET                     `/v1/models`             Trả danh sách model
                                                   được phép sử dụng
  ------------------------------------------------------------------------

### 10.2. Application và API Key

  Method   Endpoint                        Mục đích
  -------- ------------------------------- ----------------------------------
  GET      `/api/applications`             Danh sách application theo quyền
  POST     `/api/applications`             Tạo application
  GET      `/api/applications/{id}`        Chi tiết application
  PATCH    `/api/applications/{id}`        Cập nhật application
  POST     `/api/applications/{id}/keys`   Tạo Gateway API key
  DELETE   `/api/keys/{id}`                Thu hồi API key

### 10.3. Provider, Model và Policy

  ---------------------------------------------------------------------------------------------
  Method                  Endpoint                                      Mục đích
  ----------------------- --------------------------------------------- -----------------------
  GET/POST                `/api/admin/providers`                        Xem/thêm provider

  GET/POST                `/api/admin/models`                           Xem/thêm model

  PATCH                   `/api/admin/models/{id}`                      Cập nhật model

  GET/POST                `/api/admin/routing-policies`                 Xem/tạo policy

  PATCH                   `/api/admin/routing-policies/{id}`            Cập nhật policy

  POST                    `/api/admin/routing-policies/{id}/validate`   Kiểm tra policy

  POST                    `/api/admin/routing-policies/{id}/activate`   Kích hoạt policy sau
                                                                        kiểm thử và xác nhận
  ---------------------------------------------------------------------------------------------

### 10.4. Monitoring và Evaluation

  Method   Endpoint                       Mục đích
  -------- ------------------------------ ------------------------------
  GET      `/api/metrics/summary`         Metrics tổng quan theo quyền
  GET      `/api/requests`                Danh sách request
  GET      `/api/requests/{id}`           Chi tiết request/trace
  GET      `/api/evaluations/datasets`    Danh sách evaluation dataset
  POST     `/api/evaluations/runs`        Tạo evaluation run
  GET      `/api/evaluations/runs/{id}`   Xem kết quả evaluation

## 11. Tiêu chí nghiệm thu

### F01. Intelligent Auto Routing

-   [ ] Gateway nhận request qua endpoint thống nhất.
-   [ ] Request `model=auto` được phân loại task type và difficulty.
-   [ ] Routing Engine chọn model theo policy đang hoạt động.
-   [ ] Hệ thống định tuyến được tới ít nhất ba model đã cấu hình.
-   [ ] Có thể kiểm thử retry/fallback bằng cách giả lập timeout hoặc
    lỗi provider.
-   [ ] Response/trace thể hiện model được chọn, routing reason và trạng
    thái fallback.
-   [ ] Request có PII được che trước khi gửi tới provider ngoài.

### F02. Application Integration & API Key Management

-   [ ] AI Engineer tạo và xem được application của mình.
-   [ ] Có thể tạo và thu hồi Gateway API key.
-   [ ] API key không được lưu hoặc hiển thị lại dưới dạng plaintext sau
    khi tạo.
-   [ ] Request có key hợp lệ được xử lý; key không hợp lệ hoặc đã thu
    hồi bị từ chối.
-   [ ] Playground gửi request qua Gateway thật và hiển thị response
    cùng routing result.

### F03. Model & Routing Policy Management

-   [ ] Admin xem và quản lý provider/model.
-   [ ] Có thông tin capability và pricing cho các model được cấu hình.
-   [ ] Admin tạo và chỉnh sửa routing policy.
-   [ ] Admin cấu hình được model dự phòng.
-   [ ] Policy không hợp lệ không thể kích hoạt.
-   [ ] Thay đổi policy phải qua regression test và được Admin xác nhận
    trước khi có hiệu lực.

### F04. AI Gateway Observability & Monitoring

-   [ ] Dashboard hiển thị request count, cost, token usage, latency và
    error rate.
-   [ ] Có thể lọc số liệu theo thời gian, application và model.
-   [ ] Engineer chỉ xem được request/trace thuộc application được cấp
    quyền.
-   [ ] Admin xem được dữ liệu toàn hệ thống.
-   [ ] Request detail thể hiện classification, model, policy version,
    cost, latency và fallback.
-   [ ] Có cảnh báo khi chỉ số chi phí hoặc độ trễ vượt ngưỡng cấu hình.

### F05. Routing Evaluation & Optimization

-   [ ] Có evaluation dataset với thông tin phiên bản.
-   [ ] Chạy được Fixed Model Routing và Intelligent Routing trên cùng
    tập request.
-   [ ] Báo cáo có quality, cost và latency.
-   [ ] Có thể xác định các nhóm tác vụ/model cần xem xét điều chỉnh.
-   [ ] Policy mới phải vượt regression criteria trước khi kích hoạt.
-   [ ] Kết quả evaluation được lưu để đối chiếu các lần chạy.

## 12. Ngoài phạm vi

Các hạng mục sau không thuộc phạm vi chức năng hiện tại:

-   Fine-tuning hoặc tự huấn luyện một LLM nền tảng.
-   Hệ thống multi-agent phức tạp cho nhiều nghiệp vụ độc lập.
-   Tự động triển khai policy production không cần Admin xác nhận.
-   A/B testing traffic production và canary deployment nhiều giai đoạn.
-   Hệ thống billing/chargeback tài chính chính thức.
-   Hệ thống multi-tenant cách ly ở cấp hạ tầng.
-   Tự động phát hiện và khoanh vùng mọi loại suy thoái/lỗ hổng từ
    production trace.
-   RAG nghiệp vụ hoàn chỉnh; pgvector chỉ được sử dụng khi cần hỗ trợ
    phân loại bằng ví dụ tương tự.

## 13. Giả định và điểm cần xác nhận

1.  **Provider/model:** Chốt ít nhất ba model có thể gọi được và có ngân
    sách API phù hợp.
2.  **Classifier:** Chọn Small LLM cụ thể; xác định cách tạo/gán nhãn
    tập request cho task type và difficulty.
3.  **Routing policy:** Thống nhất thứ tự ưu tiên giữa quality, cost và
    latency; xác định cách xử lý khi các ràng buộc xung đột.
4.  **Quality evaluation:** Chốt benchmark, tiêu chí chấm và cách hiệu
    chuẩn LLM-as-a-judge hoặc nhãn tham chiếu.
5.  **Regression threshold:** Thống nhất ngưỡng chất lượng, chi phí, độ
    trễ và an toàn trước khi kích hoạt policy.
6.  **PII:** Chốt các loại PII cần nhận diện, cách che và điều kiện cho
    phép de-mask.
7.  **Deployment:** Chọn môi trường triển khai, quản lý secrets và cấu
    hình domain/HTTPS.
8.  **Retention:** Chốt thời gian lưu request metadata, trace và nội
    dung prompt/response.

## 14. Phạm vi bản đầu và phân công

1.  **Người dùng và vấn đề.** Kỹ sư AI tích hợp LLM cho ứng dụng nội bộ
    và đang phải tự chọn model, xử lý lỗi và theo dõi chi phí cho từng
    ứng dụng. Admin nền tảng cần quản lý model và chính sách định tuyến
    tập trung, đồng thời theo dõi chi phí, độ trễ và chất lượng theo model.
2.  **Model dự kiến.** OpenAI (`gpt-4o-mini`, `gpt-4o`) và Google
    (`gemini-2.5-flash`). Nhóm dự kiến gọi cả ba qua LiteLLM để thử định
    tuyến và fallback. Danh sách sẽ được chốt sau khi kiểm tra quyền truy
    cập và ngân sách API.
3.  **Nguồn câu hỏi đánh giá.** Nhóm dự kiến tự soạn câu hỏi từ các tình
    huống của ứng dụng demo, kèm đáp án hoặc tiêu chí chấm. Nhóm giữ
    riêng một tập câu hỏi để so sánh model cố định với định tuyến tự động
    trên cùng dữ liệu. Cách đánh giá tham chiếu RouterBench.
4.  **Phân công theo tính năng.**

    - **Kiên** phụ trách F01 (định tuyến tự động).
    - **Linh** phụ trách F02 (tích hợp ứng dụng và quản lý API key).
    - **Hoàng** phụ trách F03 (quản lý model và chính sách định tuyến).
    - **Phụng** phụ trách F04 (giám sát Gateway) và F05 (đánh giá và
      tối ưu định tuyến).

5.  **Nghiên cứu.**

    - **Kiên và Hoàng** tìm hiểu cách dùng LiteLLM để gọi model từ nhiều
      nhà cung cấp và thực hiện fallback, đồng thời đánh giá khi nào cần
      LangGraph để điều phối các bước có trạng thái và rẽ nhánh. Hai
      bạn cũng nghiên cứu cách dùng LLM nhỏ để phân loại prompt theo
      loại tác vụ và độ khó, và thử dùng embedding để tìm ví dụ tương
      tự đã gán nhãn nhằm hỗ trợ phân loại.
    - **Phụng và Linh** khảo sát các bộ dữ liệu đánh giá, gồm RouterBench
      và các câu hỏi nhóm tự soạn theo tình huống demo. Hai bạn đề xuất
      nguồn dữ liệu phù hợp, cách gắn đáp án hoặc tiêu chí chấm, và cách
      giữ riêng một tập câu hỏi để so sánh model cố định với định tuyến
      tự động trên cùng dữ liệu.
