# WIREFRAME / UI FLOW — AIP-01 AI Agent Gateway
## 1. Nguyên tắc thiết kế UI

- **Desktop-first admin dashboard:** sidebar trái cố định (khoảng 220–240px), topbar có breadcrumb, bộ chọn application/phạm vi dữ liệu, avatar/role, vùng content chính.
- **Visual style** theo ảnh LiteLLM: nền sáng, card trắng, border/xám nhẹ, KPI cards, biểu đồ đơn giản, bảng có lọc; spacing rõ ràng, menu có trạng thái active.
- **Không sao chép feature:** không đưa các menu LiteLLM không nằm trong 5 feature đã chốt (budgets nâng cao, teams, organizations, spend logs nâng cao, A/B test, incident, approval queue...).
- Cùng một **design system** cho hai vai trò; **sidebar và quyền truy cập** thay đổi theo role. Phân quyền được thực thi ở backend.
- **F01 Intelligent Routing là core chạy backend**, được trải nghiệm qua Playground/Trace; **không cần trang “AI Agent” riêng**.
- Con số minh họa trong các mockup **không phải dữ liệu thực**.

## 2. Sơ đồ tính năng và màn hình (chỉ 5 feature)

| Feature | Màn hình / thành phần | Engineer | Admin |
|---|---|---|---|
| **F01 · Intelligent Auto Routing (CORE)** | Hành vi sau khi gửi prompt; routing result panel ở Playground và trace | Sử dụng | Quan sát + policy |
| **F02 · App Integration & API Keys** | `Applications & Keys` + `Playground` | Quản lý app/key của mình | Có thể thử Playground; xem app tổng hợp nếu cần |
| **F03 · Model & Routing Policy** | `Models` và `Policies` | Chỉ xem thông tin model được phép nếu cần | Quản lý |
| **F04 · Observability & Monitoring** | `Overview` + `Request Traces` | Dữ liệu app được phép | Dữ liệu platform |
| **F05 · Routing Evaluation & Optimization** | Báo cáo theo ứng dụng | Xem báo cáo đã được chia sẻ | Chạy benchmark qua API hoặc công cụ offline |

**Màn hình top-level** gồm `Login` (chung), `Overview`, `Applications & Keys`, `Playground`, `Request Traces`, `Models` và `Policies`.

### Sidebar theo role

```text
AI ENGINEER                    PLATFORM ADMIN
──────────────────             ──────────────────
◷ Overview                     ◷ Overview
▦ Applications & Keys          ▦ Applications & Keys
⌘ Playground                   ⌘ Playground
≡ Request Traces               ≡ Request Traces
                               ▤ Models
                               ⚙ Policies
──────────────────             ──────────────────
Profile / Logout               Profile / Logout
```

> Login là một route chung. Overview/Traces/Playground tái sử dụng component và lọc dữ liệu theo role. Admin có thể dùng trang Applications & Keys ở chế độ đọc nếu cần quản trị ứng dụng, **không cần làm trang phụ mới**.

## 3. Sitemap / Navigation

```mermaid
flowchart TD
  L[Login] --> R{Role}
  R --> E[Engineer Overview]
  R --> A[Admin Overview]
  E --> AP[Applications & Keys]
  E --> PG[Playground]
  E --> TR[Request Traces]
  A --> MD[Models]
  A --> MP[Policies]
  MP --> RP[Routing Policies]
  MP --> GP[Guardrail Policies]
  A --> TR
  A --> PG
  AP --> PG
  PG --> TR
```

## 4. UI Flow — 4 luồng cần demo

### Flow A — Engineer tích hợp ứng dụng (F02)

```text
Login (Engineer)
 → Applications & Keys → Create application
 → Generate Gateway Key → Hiển thị key đúng một lần → Copy
 → Xem endpoint + sample request
 → Playground (chọn app) hoặc backend app gọi Gateway API
 → Key bị thu hồi/hết quyền: nhận lỗi xác thực, không gọi provider
```

### Flow B — Intelligent Routing end-to-end (**F01 CORE**, F02, F04)

```text
Engineer → Playground → Chọn application → Nhập prompt → [Send]
 → Gateway authentication + kiểm tra policy/PII
 → Small LLM trả task_type, difficulty (easy/medium/hard) và confidence
 → Router chọn model hợp lệ + ghi routing reason/policy version
 → LiteLLM gọi provider/model
    ├─ Thành công → response
    └─ Timeout / lỗi được phép → fallback có giới hạn → response hoặc error
 → Playground hiển thị Answer + Routing Decision + Metrics
 → [View Trace] → Request Traces → Trace Detail
```

### Flow C — Admin cấu hình và áp dụng policy (F03)

```text
Admin → Routing Policy
 → Cấu hình mục tiêu định tuyến, model hoặc provider và fallback
 → Lưu bản nháp
 → Chọn app cần áp dụng, nhập lý do và xác nhận
 → Backend kiểm tra catalog, công bố phiên bản và ghi lịch sử cho từng app
 → Khi cần, chọn bản cũ và gắn lại cho app cần khôi phục
```

### Flow D — Đánh giá router độc lập (F05)

Admin chạy benchmark qua API hoặc công cụ offline. Engineer có thể mở báo cáo đã chia sẻ cho ứng dụng trong phạm vi được cấp.

## 5. Wireframes Low-Fidelity — layout kiểu LiteLLM

### S0 — Login (cả hai role)

```text
┌──────────────────────────────────────────────────────────────────┐
│                          VinHub AI Gateway                       │
│                                                                  │
│                      ┌────────────────────┐                      │
│                      │ Sign in            │                      │
│                      │ Email [_________]  │                      │
│                      │ Password [______]  │                      │
│                      │ [ Sign in ]        │                      │
│                      └────────────────────┘                      │
└──────────────────────────────────────────────────────────────────┘
```

### S1 — Overview / Monitoring (F04) — **màn hình bám sát phong cách UI ảnh tham chiếu**

```text
┌──────────────────┬────────────────────────────────────────────────────────────────────┐
│ ◈ VinHub         │ Overview / Dashboard                        [App ▾] [7 days ▾]  ◉ │
│                  ├────────────────────────────────────────────────────────────────────┤
│ ▣ Overview       │ Overview                                                            │
│ ▦ Applications   │ Monitor AI Gateway usage, routing & provider health                │
│ ⌘ Playground     │                                                                    │
│ ◷ Request Traces │ ┌────────────────┐ ┌────────────────┐ ┌────────────────┐           │
│                  │ │ Total Requests │ │ Estimated Cost │ │ P95 Latency    │           │
│ Admin only       │ │ 12,450         │ │ $25.70         │ │ 1.8s           │           │
│ ▤ Models         │ └────────────────┘ └────────────────┘ └────────────────┘           │
│ ⚙ Policies       │                                                                    │
│                  │ ┌────────────────┐ ┌────────────────┐                             │
│                  │ │ Error Rate     │ │ Fallback Rate  │                             │
│                  │ │ 1.2%           │ │ 2.0%           │                             │
│                  │ └────────────────┘ └────────────────┘                             │
│                  │                                                                    │
│                  │ ┌────────────────────────────────┐ ┌───────────────────────────┐ │
│                  │ │ Requests over time             │ │ Requests by model         │ │
│                  │ │ [line chart]                   │ │ [bar chart]               │ │
│                  │ └────────────────────────────────┘ └───────────────────────────┘ │
│                  │                                                                    │
│                  │ Recent requests: Time | App | Model | Status | Cost | Latency       │
│ Profile / Logout │ [View all traces]                                                  │
└──────────────────┴────────────────────────────────────────────────────────────────────┘
```

**UI behavior:** Engineer chỉ xem app được phép; Admin xem tổng platform. `Quality` không hiển thị KPI production nếu chưa có nguồn chấm đáng tin cậy; điểm benchmark có trong báo cáo đã chia sẻ theo ứng dụng. Overview mặc định bảy ngày UTC. Biểu đồ đường chuyển được giữa request, chi phí, token, tỷ lệ lỗi và p95. Breakdown provider đếm từng lượt gọi, gồm lượt lỗi và fallback. Số giả lập chỉ dùng wireframe.

### S2 — Applications & Keys (F02)

```text
┌──────────────────┬────────────────────────────────────────────────────────────────────┐
│ Sidebar          │ Applications & API Keys                          [+ Create App]    │
│                  │ ┌────────────────────────────────────────────────────────────────┐ │
│ ▦ Applications * │ │ App name     Environment     Keys       Requests       Action  │ │
│                  │ │ IT Helpdesk  Development     1 active   120            [View] │ │
│                  │ └────────────────────────────────────────────────────────────────┘ │
│                  │ Selected: IT Helpdesk                                               │
│                  │ Gateway endpoint: POST /v1/chat/completions                        │
│                  │ [Generate Key] [Revoke Key]   [Copy sample curl]                   │
│                  │ * Raw key shown only once after generation                         │
└──────────────────┴────────────────────────────────────────────────────────────────────┘
```

**Modal states:** Create App; Confirm Revoke; Key Created (copy once). Key không được lộ lại ở history hoặc API response sau khi tạo.

### S3 — Playground + Routing Decision (F01/F02)

```text
┌──────────────────┬────────────────────────────────────────────────────────────────────┐
│ Sidebar          │ API Playground                     Application: [IT Helpdesk ▾]    │
│                  │ Routing mode: [ AUTO ]                              │
│ ⌘ Playground *   │                                                                    │
│                  │ ┌────────────────────────────────┐ ┌───────────────────────────┐ │
│                  │ │ Prompt                         │ │ Routing Decision          │ │
│                  │ │ [                            ] │ │ Task: incident_analysis   │ │
│                  │ │ [                            ] │ │ Difficulty: HARD          │ │
│                  │ │ [ Send Request ]               │ │ Selected: Model B         │ │
│                  │ │                                │ │ Why: policy quality tier  │ │
│                  │ │ Answer                         │ │ Fallback: not triggered   │ │
│                  │ │ ┌────────────────────────────┐ │ │ Estimated cost: $0.004    │ │
│                  │ │ │ Model response ...         │ │ │ Latency: 1.3s             │ │
│                  │ │ └────────────────────────────┘ │ │ [View Trace]              │ │
│                  │ └────────────────────────────────┘ └───────────────────────────┘ │
└──────────────────┴────────────────────────────────────────────────────────────────────┘
```

**UI behavior:** Send → loading → response/error. `Routing Decision` chỉ có dữ liệu sau khi backend trả; không giả lập routing logic ở frontend. Nếu fallback xảy ra, hiển thị `initial → fallback model` và trạng thái.

### S4 — Request Traces & Detail (F04)

Từ **Overview**, KPI Lỗi mở **Request Traces** ở trạng thái lỗi và KPI Fallback mở danh sách request đã fallback. Giữ bộ lọc app/model/thời gian. Request Traces cho lọc thêm mã lỗi request và trạng thái/mã lỗi từng attempt.

```text
┌──────────────────┬────────────────────────────────────────────────────────────────────┐
│ Sidebar          │ Request Traces                  [App ▾] [Model ▾] [Status ▾]        │
│ ◷ Traces *       │                                                                    │
│                  │ Time       Trace ID     App       Model     Status    Duration     │
│                  │ 10:42      #a81f        Helpdesk  Model B   Success   1.3s         │
│                  │ 10:41      #a81e        Helpdesk  Model C   Fallback  2.9s         │
│                  │                                                                    │
│                  │ [Click row → Details drawer]                                       │
│                  │ ┌────────────────────────────────────────────────────────────────┐ │
│                  │ │ Trace #a81f | task_type | difficulty | policy_version           │ │
│                  │ │ Timeline: auth → classify → route → provider → response         │ │
│                  │ │ Reason | actual model | attempts | tokens | cost | latency       │ │
│                  │ │ Sanitized metadata only; no raw secrets/PII                      │ │
│                  │ └────────────────────────────────────────────────────────────────┘ │
└──────────────────┴────────────────────────────────────────────────────────────────────┘
```

### S5 — Models & Routing Policy (F03) — **Admin only**

Admin dùng **Models** để quản lý provider, model và giá. **Policies** có hai tab Routing và Guardrail. Mỗi thẻ hiển thị phiên bản mới nhất, trạng thái công bố và số app được gắn. Mở số app để xem phiên bản của từng app. Chọn **Áp dụng** để chọn app cần cập nhật. Ở tab Guardrail, Admin có thể gỡ riêng từng gán. Mỗi app dùng một Routing Policy và có thể dùng nhiều Guardrail Policy.

Trong **Models**, form provider hiển thị endpoint chính thức và ô nhập API key. Form model chọn từ provider đã xác minh, rồi chọn model ID hãng cung cấp. Giữ mục nhập ID thủ công và bước xem lại trước khi gọi thử. Bảng hiển thị trạng thái xác minh riêng với trạng thái bật/tắt. Kiểm tra thất bại giữ dữ liệu đã nhập và hiển thị lỗi tại provider hoặc model để Admin xử lý rồi thử lại. Với dữ liệu cũ, Admin có thể nhập key riêng từ form sửa.

```text
┌─────────────────┬────────────────────────────────────────────────┐
│ Sidebar         │ Policies                         [+ Tạo policy] │
│ Models          │ [Routing Policies] [Guardrail Policies]         │
│ Policies        │ ┌────────────────────────────────────────────┐ │
│                 │ │ Routing hỗ trợ khách hàng     Đã công bố  │ │
│                 │ │ ▸ 2 app đang áp dụng        policy_v30    │ │
│                 │ │ [Phiên bản mới] [Lịch sử] [Áp dụng]       │ │
│                 │ └────────────────────────────────────────────┘ │
└─────────────────┴────────────────────────────────────────────────┘
```

**UI behavior:** Hiển thị phiên bản policy và lý do trong bước xác nhận kích hoạt. Form Models có ô nhập API key chỉ dùng khi tạo hoặc thay key. Sau khi lưu, giao diện hiển thị đuôi key đã che. Provider đang dùng trong policy active cần một kết nối ứng viên để thay key qua phiên bản policy mới. Không tạo approval queue hay A/B page.

## 6. States và acceptance criteria cho Wireframe

| Screen | States tối thiểu | Điều kiện chính |
|---|---|---|
| Login | default, invalid credentials, loading | Login đúng role dẫn đến Overview |
| Applications | empty, list, key-created-once, revoked | Key revoke không thể sử dụng |
| Playground | input, loading, success, provider error/fallback | Trả answer + routing metadata đúng backend |
| Traces | empty, list, detail, forbidden | Engineer không mở trace app khác |
| Policies | draft, published, assigned, superseded | Admin lưu bản nháp rồi công bố hoặc chọn app để áp dụng và ghi lý do |
| Overview | loading, empty, populated | KPI khớp dữ liệu truy vết, theo role |

## 7. Mapping với Brief và phạm vi loại bỏ

| Feature | Màn hình | Ghi chú |
|---|---|---|
| F01 Intelligent Auto Routing | S3 + S4 | Core backend, không phát sinh màn hình riêng |
| F02 Application Integration & API Keys | S2 + S3 | Playground là phần của F02 |
| F03 Model & Routing Policy Management | S5 | Cấu hình, lưu bản nháp và xác nhận kích hoạt |
| F04 Observability & Monitoring | S1 + S4 | Shared screens theo role |
| F05 Routing Evaluation & Optimization | Báo cáo theo app | Benchmark độc lập và quyền xem theo ứng dụng |

**Bỏ khỏi bản wireframe cũ:** Policy simulation trên 5.000 traces, Pareto optimizer interactive, multi-step HITL queue, A/B test, cảnh báo email/Slack, trang sự cố/khoanh vùng lỗi, tự học policy, memory preference, ngân sách đa tenant nâng cao. Đây là **hướng phát triển sau**, không phải menu của phiên bản 4 tuần.

## 8. Hướng dẫn dựng Figma / Next.js

- Dùng khung desktop 1440px, sidebar 232px, topbar ~64px, main content có max-width và grid 12 cột.
- Components tái sử dụng: `AppShell`, `SidebarNav`, `Topbar`, `KpiCard`, `ChartCard`, `DataTable`, `StatusBadge`, `ConfirmDialog`, `TraceDrawer`, `RoutingDecisionPanel`.
- Bắt đầu vẽ **S1 Overview** giống tinh thần ảnh LiteLLM để thống nhất visual language; sau đó áp dụng layout cho S2–S6.
- Sidebar hiển thị đúng quyền, nhưng **backend kiểm tra quyền độc lập**; role không được người dùng tự đổi bằng dropdown.
- Mobile chỉ cần usable/responsive cơ bản nếu mục tiêu demo chủ yếu trên desktop.

> **Định hướng UX cuối cùng:** *LiteLLM-inspired dashboard shell, AIP-01-specific features.* Chỉ học cách bố trí giao diện; mọi menu, nút và dữ liệu đều xuất phát từ F01–F05 đã chốt.
