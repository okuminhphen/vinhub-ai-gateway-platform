# Implementation Plan: Agent tối ưu routing policy theo ứng dụng

**Branch** `codex/app-policy-recommendations` · **Date** 2026-12-04 · **Spec** [spec.md](spec.md)  
**Input** Phạm vi FR-011 đã chốt và kế hoạch bàn giao [policy-optimization/plan.md](../../tasks/policy-optimization/plan.md). Nền kiểm tra `origin/develop` tại `bcac9b2`. Bộ đề xuất fallback hiện có ở commit `0b4c15b` trên nhánh thực tế. Mã feature Spec Kit là `010-app-policy-optimization`.

## Summary

Giữ chung bộ phân tích đề xuất theo app cho chatbot theo yêu cầu và worker 24 giờ. Lưu proposal, preference và quyết định Admin. Tạo draft và áp dụng bằng cổng F03/F05. Thêm A/B ở thời điểm chọn snapshot của F01 sau khi thỏa quyền thử, kèm kết quả đưa lại cho phân tích. F04 tiếp tục phát hiện vượt ngưỡng, worker gửi email/Slack qua hàng đợi tách khỏi Gateway.

## Technical Context

| Hạng mục | Thiết kế |
| --- | --- |
| Ngôn ngữ | Python 3.11 trong CI/Docker, TypeScript với Next.js 16.4.6 và React 19.3, Node 24 trong CI |
| Phụ thuộc | FastAPI, Pydantic, psycopg, lớp gọi LLM hiện có và PostgreSQL 17. Dùng adapter chat và thông báo giả lập khi test. Redis tiếp tục phục vụ rate limit/cache hiện có. |
| Lưu trữ | PostgreSQL cho preference, chat, analysis, proposal, experiment, reservation và hàng gửi alert. Tái dùng snapshot/version, activation, trace và held-out evidence. |
| Kiểm thử | Unit, FastAPI/ASGI, PostgreSQL cô lập, contract client, browser fixture và đo p50/p95 Gateway trên cùng cấu hình. |
| Đích triển khai | Gateway/Dashboard hiện có. Chạy worker Python sống ngoài tiến trình web. Đích thứ nhất là app pilot trên môi trường được duyệt. |
| Hiệu năng | Mặc định phân tích 7 ngày mỗi 24 giờ, quét có giới hạn 1.000 trace gần nhất và trả cờ `truncated`. 0 lần gọi LLM từ lịch. Không gọi đối chứng trong A/B. Đo thêm thời gian đường gán nhánh, reservation và cache bypass trước khi duyệt live. |
| Ràng buộc | Thử nghiệm live kiểm tra egress, snapshot, fingerprint và hiệu lực của kết quả held-out. Kích hoạt chính thức dùng xác nhận trực tiếp của F03. Quyết định về số mẫu, cap và kênh live được cấu hình, trạng thái mặc định của live là tắt. |
| Quy mô | Một app/lượt, một A/B đang chạy/app, một diff/rule trong pilot. App thử thứ hai dùng để chứng minh cách ly và quyền. |

## Constitution Check

| Nguyên tắc | Trước và sau thiết kế |
| --- | --- |
| I. Spec dẫn dắt | [Spec](spec.md), [research](research.md), [data model](data-model.md), [contract](contracts/api-and-tools.md) và [quickstart](quickstart.md) định nghĩa hành vi, cổng, dữ liệu, cách kiểm và các thông số vận hành cần chốt. |
| II. Phân tầng | Next.js xử lý phiên nhìn thấy và review. FastAPI xác thực, khóa actor/app, kiểm schema. Tầng service tính toán, điều phối công cụ chat và giữ quyết định F03. Không phục hồi API chat prototype. |
| III. HITL | Tool chat đọc hoặc tính proposal. API Admin tách tạo draft, cho phép thử và kích hoạt. Evidence đạt còn hiệu lực gắn đúng scope/version/hash/fingerprint. Các ca approve và reject có kiểm thử riêng. |
| IV. Kiểm thử | Provider giả lập cho chat, Gateway và hai kênh gửi. PostgreSQL cô lập cho concurrent, lease, outbox và cap. Kiểm browser cho cả tài khoản Admin và quyền bị từ chối. |
| V. Dữ liệu | Metadata theo app, che PII trước mọi egress, secret references và audit. Không đưa raw held-out, prompt Gateway hoặc output provider vào chat hay alert. |

## Project Structure

### Documentation (this feature)

```text
specs/010-app-policy-optimization/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/api-and-tools.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
migrations/
  017_f05_policy_optimization.sql
  018_f05_routing_experiments.sql
  019_f04_alert_delivery.sql
src/
  api/policy_optimization.py
  api/routing_experiments.py
  api/observability.py
  models/policy_optimization.py
  models/routing_experiments.py
  services/policy_recommendations.py
  services/policy_chat.py
  services/policy_optimization.py
  services/postgres_policy_optimization.py
  services/routing_experiments.py
  services/postgres_routing_experiments.py
  services/postgres_observability.py
  services/alert_delivery.py
  services/active_gateway.py
  services/gateway.py
  manage_policy_optimization.py
client/src/
  lib/policy-optimization.ts
  app/(dashboard)/policies/policy-advisor.tsx
  app/(dashboard)/policies/routing-experiments.tsx
tests/
  test_api/
  test_services/
  postgres/
  fixtures/
```

Tên tệp mới là đường dẫn dự kiến để tasks bám vào. Giữ các entry point F03, F04 và F05 hiện có cho validation, held-out, kích hoạt và cảnh báo. Khi một migration khác vào `develop` trước lúc triển khai, lấy số tiếp theo theo thứ tự của repo và cập nhật tasks tương ứng.

## Delivery design

1. **US1 và US2** — dùng MVP để chạy PhungAPP fixture. Bổ sung proposal bền vững, chatbot đọc theo app và panel diff. Duyệt tạo draft thông qua giao dịch F03, rồi đọc báo cáo F05 và xác nhận kích hoạt theo quy trình hiện tại.
2. **US3** — lưu preference theo version và bổ sung policy khởi đầu. Service cho phép seed từ mẫu do server duyệt, catalog còn hợp lệ và baseline phù hợp. Nhắc Admin khi thiếu giới hạn bắt buộc.
3. **US4** — thêm job app/kỳ, lease và một CLI chạy một kỳ để vận hành cron bên ngoài. Hai lần chạy cùng kỳ có một hiệu lực. Đọc được phản hồi A/B và số đo sau kích hoạt khi các phần này có.
4. **US5** — ghim A/B, cấu hình cap, approval và evidence, thêm assignment theo đơn vị, ledger theo nhánh và F04 trace attribution. A/B harness dùng fake provider trước. Live chỉ cấp B khi đủ cấu hình chính sách, có version/fingerprint hợp lệ và giữ ngoài đường chat.
5. **US6** — F04 giữ đánh giá cửa sổ đã đóng. Enqueue cùng transaction alert. Job gửi tách transaction, retry bounded, theo dõi ambiguous và dùng kênh thật khi đích nhận được cấu hình.
6. **Nghiệm thu** — full backend với PostgreSQL cô lập, lint/build client, browser preview trước chốt UI, report thử không lộ dữ liệu. Đánh dấu khác biệt fixture và live.

## Mốc đo trước pilot live

- Chốt trên từng experiment đơn vị phân nhóm, primary metric, cỡ mẫu mục tiêu, delta có ý nghĩa, eligibility, timeout, trần, safety/p95/coverage và cách kết luận. Với live theo Gateway key, kiểm số key distinct cần thiết theo tỷ lệ B và cỡ mẫu khi tạo và bắt đầu. Với live theo request, đánh giá cỡ mẫu từ số request đã quan sát.
- So sánh baseline thực thi một request với fixture chạy A/B tương đương. Ghi p50/p95, tăng truy vấn, provider calls và độ trễ reservation. Nếu chưa đạt cận latency đã duyệt, giữ live tắt.
- UI cần 2–3 hướng preview nếu thêm bố cục/chat làm đổi lớn luồng Policies. Gửi preview để người giao việc chọn và xác nhận theo [client/AGENTS.md](../../client/AGENTS.md).

## Complexity Tracking

Không có ngoại lệ nguyên tắc cần xin duyệt ở giai đoạn thiết kế. Việc bật A/B trên traffic thật và cho phép đích gửi ngoài chỉ thực hiện bằng cấu hình và quyết định của Admin theo spec.

