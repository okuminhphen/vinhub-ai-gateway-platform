# PRODUCT BRIEF — AIP-01 AI Agent Gateway
## 1. Executive Summary

AIP-01 xây dựng một **AI Agent Gateway** dùng chung cho các ứng dụng doanh nghiệp. Thay vì gắn cứng một LLM vào từng ứng dụng, developer tích hợp một Gateway API; Gateway **phân tích loại/độ khó request bằng LLM nhỏ**, chọn model từ danh sách được phép theo routing policy, gọi model qua **LiteLLM**, thực hiện fallback khi gặp lỗi phù hợp và trả kết quả về ứng dụng. Các quyết định được ghi trace để quản trị và so sánh bằng benchmark.

**Điểm khác biệt cốt lõi:** Gateway **tự quyết định model xử lý task**, không chỉ proxy request tới model do client chỉ định. Giải pháp sử dụng **AI-assisted policy routing** (LLM classifier + logic lựa chọn có thể giải thích), chưa tuyên bố ML router tự học hoặc tối ưu Pareto đầy đủ.

## 2. Bối cảnh và vấn đề

- Các ứng dụng nội bộ thuộc nhiều domain (IT Helpdesk, chăm sóc khách hàng, bán hàng...) thường gọi trực tiếp từng provider và cố định model trong code.
- Task đơn giản có thể dùng model quá đắt; task khó có thể không được đáp ứng tốt.
- Mỗi ứng dụng tự triển khai xử lý lỗi, quản lý khóa truy cập và theo dõi usage.
- Thiếu dữ liệu định lượng để biết routing mới có hiệu quả hơn một model cố định hay không.

## 3. Mục tiêu và giá trị

1. Cho phép **ít nhất một ứng dụng demo** kết nối Gateway qua API key thay vì giữ provider key.
2. Phân loại request thành **task type + difficulty**, tự chọn model phù hợp theo policy trong **ít nhất ba model**.
3. Xử lý **timeout / lỗi provider / fallback** có giới hạn và trả response thống nhất.
4. Cung cấp dữ liệu quan sát: request, model thực tế, routing reason, token, chi phí ước tính, latency, error/fallback.
5. Chạy **evaluation so sánh Fixed Model vs Intelligent Routing** trên cùng test set, với quality và cost (latency khi có số liệu đo đáng tin cậy).

**Giả thuyết cần kiểm chứng:** Intelligent Routing có thể giảm cost/request đạt chất lượng so với fixed-model baseline; đây là giả thuyết nghiên cứu, **không phải kết quả đã đạt**.

## 4. Đối tượng sử dụng và phân quyền

| Vai trò | Nhu cầu | Phạm vi quyền |
|---|---|---|
| **AI Engineer** | Tạo app, lấy Gateway API key, thử prompt, xem kết quả routing, theo dõi request | Chỉ các application được gán quyền |
| **Platform Admin** | Quản trị model / routing policy / fallback, theo dõi toàn hệ thống, chạy evaluation | Toàn bộ platform; không hiển thị plaintext provider secrets |

**End user** chỉ sử dụng ứng dụng doanh nghiệp; không cần có tài khoản Gateway. **RBAC và đăng nhập** là năng lực nền tảng dùng chung, không tính thành một feature sản phẩm độc lập. Hệ thống sử dụng tài khoản được cấp cho hai vai trò; không làm màn hình quản lý user toàn diện.

## 5. Năm feature đã chốt

### F01 — Intelligent Auto Routing (**CORE**)

- Nhận request `model=auto` từ Gateway API hoặc Playground.
- Thực hiện authentication, kiểm tra chính sách dữ liệu và hạn chế PII trước khi gọi provider ngoài.
- **Small LLM Task Classifier** trả `task_type`, `difficulty` (`easy`, `medium`, `hard`) và `confidence`. Khi phân loại lỗi hoặc có độ tin cậy thấp, dùng phương án an toàn theo policy.
- **Routing Engine** kiểm tra model đủ điều kiện (capability, provider allowlist, policy) rồi lựa chọn theo profile cost/quality/latency được cấu hình hoặc benchmark; ghi **routing reason**.
- Gọi **ít nhất 3 model** qua LiteLLM và fallback khi lỗi/timeout với giới hạn số lần gọi.
- Response về client kèm trace ID; client không bắt buộc biết chi tiết routing.

**Định nghĩa khả năng định tuyến thông minh:** LLM hiểu request + engine áp dụng policy có ngữ cảnh; **không** cam kết self-learning/fine-tuning/ML quality predictor trong phạm vi triển khai.

### F02 — Application Integration & API Key Management

- Engineer tạo application và nhận Gateway API key (**hiển thị đầy đủ một lần**).
- Thu hồi / tạo key mới; không tiết lộ provider key.
- Cung cấp endpoint và ví dụ request tích hợp đơn giản.
- **API Playground** trong cùng feature: chọn app, nhập prompt, gửi `model=auto`, xem response và quyết định định tuyến.

### F03 — Model & Routing Policy Management

- Admin xem/quản lý danh sách **ba model cấu hình cho demo**, provider, trạng thái, capability và thông tin cost được ghi rõ nguồn.
- Cấu hình policy theo `easy`, `medium`, `hard`, danh sách model hợp lệ và thứ tự dự phòng.
- **Thay đổi production policy chỉ qua kiểm thử hồi quy tối thiểu và xác nhận thủ công của Admin**; ghi policy version và audit record. Không làm hàng chờ HITL nhiều bước.
- Provider credentials lưu dưới dạng server-side secrets/env, **không** xây giao diện xem plaintext key.

### F04 — AI Gateway Observability & Monitoring

- Dashboard **Engineer: dữ liệu app của mình; Admin: toàn hệ thống**.
- KPI: request count, tokens, estimated cost, latency (P50/P95 khi có dữ liệu), error rate, fallback rate.
- Request History + Trace Detail: timestamp, application, model đã chọn/thực gọi, classification, routing reason, policy version, duration, outcome và fallback chain.
- Trace mặc định lưu **metadata tối thiểu**, không log plaintext secrets hoặc PII; nội dung prompt chỉ hiển thị nếu được cho phép và đã làm sạch.

### F05 — Routing Evaluation & Optimization

- Chạy **offline evaluation** từ tập test cố định, tách biệt dữ liệu tham khảo/training.
- So sánh **Fixed Model baseline** và **Intelligent Router** trên cùng các prompt và cùng cách chấm điểm.
- Báo cáo quality, cost và latency **chỉ khi dữ liệu thực sự có**; không gán quality score cho mọi request production chỉ dựa vào HTTP success.
- Xác định nhóm prompt/router decision yếu và đề xuất điều chỉnh policy **thủ công**.
- Regression gate tối thiểu: nếu chất lượng dưới ngưỡng, lỗi an toàn hoặc cost vượt giới hạn thì **không áp dụng policy mới**.

**Dataset tham chiếu:** RouterBench (router evaluation/cost-quality); LMSYS Arena (tham khảo preference). Bộ RAGBench/BEIR, BIPIA/HarmBench/Garak, TRAIL là nguồn tham khảo hoặc kiểm thử mở rộng theo mức phù hợp, **được lựa chọn theo mức độ liên quan đến hệ thống**. OpenTelemetry GenAI là chuẩn traces, không phải dataset.

## 6. Phạm vi triển khai

| Chức năng triển khai | Hướng phát triển tiếp theo |
|---|---|
| 2 role, đăng nhập và RBAC | Quản trị user/organization phức tạp |
| 5 feature F01–F05 | A/B traffic splitting, tự rollout, tự rollback |
| Small LLM classifier + policy-based routing | Fine-tune LLM; train ML Quality Predictor |
| ≥3 model endpoints; fallback có giới hạn | Tự học policy, tối ưu Pareto tự động |
| Playground, key, history, dashboard, offline eval | Alerts email/Slack, incident RCA dashboard |
| PII safeguards, secrets, regression gate tối thiểu | RAG platform, multi-agent tool orchestration |

**pgvector / LangGraph / Redis:** Công nghệ tùy chọn. Chỉ bổ sung pgvector nếu có tập task mẫu đã gán nhãn và đánh giá được ích lợi so với classifier không retrieval; chỉ dùng LangGraph nếu cần state/branching thực sự; Redis được bổ sung khi có nhu cầu rõ ràng.

## 7. Kịch bản demo end-to-end

1. Engineer đăng nhập, tạo app `IT Helpdesk`, tạo Gateway key.
2. Gọi Gateway API hoặc Playground với prompt đơn giản. Classifier gán `easy` và router chọn model theo policy.
3. Gửi prompt phân tích sự cố phức tạp. Classifier gán `hard` và router chọn model tương ứng.
4. Mô phỏng timeout model chính; Gateway fallback model được phép và lưu trace.
5. Engineer xem trace của app, Admin xem monitoring tổng hợp và chạy đánh giá Fixed vs Intelligent.
6. Admin thử sửa policy: chạy regression gate, **FAIL thì không kích hoạt**, PASS thì Admin xác nhận mới áp dụng.

## 8. Tiêu chí nghiệm thu

| ID | Tiêu chí |
|---|---|
| AC-01 | Login và API authorization tách đúng AI Engineer/Admin; Engineer không thấy app không được phép |
| AC-02 | Tạo, sử dụng và thu hồi Gateway API key được; key thu hồi không còn gọi API thành công |
| AC-03 | Playground và ứng dụng demo gọi chung Gateway API `model=auto` và nhận response/trace ID |
| AC-04 | Classifier trả `task_type`, `difficulty` hợp lệ; có xử lý lỗi classifier |
| AC-05 | Gateway có ≥3 model cấu hình; test được chọn model khác nhau theo policy/difficulty |
| AC-06 | Test giả lập lỗi/timeout chứng minh fallback có giới hạn, không lặp vô hạn |
| AC-07 | Trace có model, lý do định tuyến, trạng thái, duration, estimated cost khi xác định được |
| AC-08 | Dashboard hiển thị số liệu từ request thật; không trình bày mock là số liệu production |
| AC-09 | Eval cố định so sánh Fixed vs Intelligent, có mô tả dataset/methodology/metric |
| AC-10 | Thay đổi policy áp dụng được **chỉ sau regression PASS + Admin confirm**; có thể quay về policy trước đó bằng cấu hình đã lưu |
| AC-11 | Provider key không lộ ở browser/log; PII bị chặn/che theo policy trước lời gọi ra ngoài |

**Ngưỡng chất lượng/chi phí/độ trễ:** Nhóm phải chốt sau benchmark ban đầu; không tự tuyên bố số liệu mục tiêu là kết quả đạt được.

## 9. Kiến trúc và luồng vận hành

```mermaid
flowchart TD
  A[Enterprise App / API Playground] --> B[FastAPI Gateway: Auth + PII Rules]
  B --> C[Small LLM Task Classifier]
  C --> D[Policy + Intelligent Router]
  D --> E[LiteLLM: provider + fallback]
  E --> F[Selected Model]
  F --> G[Gateway Response to App]
  B --> H[Traces / Metrics]
  D --> H
  E --> H
  H --> I[Dashboard + Offline Evaluation]
  I --> J[Candidate Policy + Regression Gate]
  J --> K[Admin Confirm / Reject]
  K -. approved .-> D
```

**Techstack ưu tiên:** Next.js + Tailwind; FastAPI; LiteLLM; PostgreSQL; small LLM provider; tracing bằng Langfuse hoặc OpenTelemetry-compatible instrumentation; Docker deployment. Không xây lại LiteLLM proxy từ đầu.

## 10. Kế hoạch triển khai trong phạm vi triển khai

| Tuần | Trọng tâm | Mốc kiểm chứng |
|---|---|---|
| 1 | Chốt Brief/PRD/UI; auth/RBAC, app/key, kết nối 3 model | Gọi được Gateway API từ app demo |
| 2 | F01 classifier, router, fallback; F02 Playground | Luồng `prompt → route → model → response` chạy end-to-end |
| 3 | F03 config, F04 traces/dashboard, F05 benchmark pipeline | So sánh baseline và router bằng số liệu |
| 4 | Regression, bảo mật, tích hợp, sửa lỗi, deploy, demo | Online demo + report eval + tài liệu đầy đủ |

**Chia vai trò:** Lead Fullstack: Gateway/F02/integration; Fullstack 2: frontend F02–F04; AI Architecture: F01/F03; Data Science: F05 và hỗ trợ classifier datasets. Cả nhóm cùng test.

## 11. Rủi ro và kiểm soát

| Rủi ro | Biện pháp |
|---|---|
| Dataset benchmark không đại diện model đang deploy | Đánh dấu giới hạn; thu thập eval bổ sung trên model thực tế |
| Classifier phân loại sai | Eval độc lập; safe fallback khi không chắc chắn |
| Model chậm hoặc hết quota | Timeout/fallback có giới hạn; demo có kịch bản lỗi giả lập |
| Chi phí cao, latency tăng do classifier | Đo tổng chi phí/latency bao gồm classifier; đặt quota thử nghiệm |
| PII/API key lộ | Secrets server-side; PII policy; traces tối giản; test redaction |
| Scope creep | Chỉ triển khai F01–F05, phát triển sâu F01+F05 hơn giao diện phụ |

## 12. Quyết định / thông tin cần chốt trong PRD

- [ ] Chọn ba model/provider có thể demo, giá và quota thực tế.
- [ ] Chọn model nhỏ cho classifier và mô tả rubric độ khó.
- [ ] Chốt bộ benchmark, thước đo quality, ngưỡng regression.
- [ ] Chốt các trường được phép ghi vào trace và mức lưu PII.
- [ ] Chốt phương thức xác nhận policy của Admin và kế hoạch rollback.

> **Nguyên tắc:** Năm feature là phạm vi chức năng đã thống nhất; mọi yêu cầu ngoài phạm vi đưa vào backlog. Brief này là đầu vào của PRD, wireframe/UI flow và technical design.
