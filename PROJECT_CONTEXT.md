# PROJECT_CONTEXT.md (C5)

> Inspire team 001 (Memio) — Quick Rehydrate + Current Invariants.
> Đây là file agent đọc ĐẦU TIÊN khi resume session. Giữ < 60 giây để đọc.

## 0. Quick Rehydrate (≤ 60s)

- **Project** — P-135 làm đề AIP-01, AI Agent Gateway định tuyến model đa nhà cung cấp cho ứng dụng nội bộ. Hai vai trò là Kỹ sư AI và Admin nền tảng. [Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Spec kỹ thuật](docs/team-spec.md)
- **Stack** — Next.js/TypeScript trong `client/`, FastAPI/Pydantic trong `src/`, gọi provider qua LiteLLM, lưu trữ PostgreSQL với migration trong `migrations/`. CI dùng Python 3.11.
- **Dev** — `.\.venv\Scripts\python.exe scripts/run_dev.py` chạy backend và dashboard. Khởi động PostgreSQL bằng `docker compose -f infrastructure.yml up -d --wait`. Chi tiết ở mục "Chạy cục bộ" của [README](README.md).
- **Test**: `python scripts/check_local.py` (cùng bộ kiểm tra với CI). **Eval**: [eval/README.md](eval/README.md) và [handoff eval định tuyến](eval/handoff/README.md).
- **Env**: copy `.env.example` → `.env`. Cần `AUTH_SECRET`, `DATABASE_URL` (PostgreSQL) và key provider khi gọi thật. App được gửi dữ liệu ra ngoài nếu nằm trong `F01_EXTERNAL_EGRESS_APP_IDS` hoặc đang active và có `allow_external_egress=true`.

## 0.1 Current Invariants (để không drift)

- **Nguồn tham chiếu** — Code và test xác nhận hành vi hiện tại. Spec chung và spec tính năng ghi hành vi dự kiến và tiêu chí nghiệm thu. [Spec chung](docs/team-spec.md)
- **Gateway** — Gateway `/v1` và Playground dùng chung luồng F01: kiểm tra quyền app, lấy policy active của app hoặc Global Policy, kiểm tra prompt injection, phân loại và chọn model. Gateway kiểm quyền egress, che PII trước lượt gọi ngoài và ghi trace F04.
- **Policy production** — Chỉ kích hoạt khi có bằng chứng hồi quy F05 đạt trên đúng snapshot ứng viên, đúng fingerprint runtime và Admin xác nhận. Lệch fingerprint chỉ cảnh báo, không chặn traffic.
- **Prompts**: `prompts/*.md` (external, `{{placeholder}}`).
- **Safety** — `src/guardrail/prompt_safety.py` nhận diện prompt injection trước classifier. Policy chọn `flag` hoặc `block`.

## 0.2 Known Ambiguities / Mismatches (inspire team 011)

Liệt kê chỗ doc-vs-code lệch để agent không tin doc stale:
- **Layout** — Từ 16/12/2026 backend chia module theo nghiệp vụ trong `src/` ([bản đồ code](docs/architecture/code-map.md)). [ARCHITECTURE.md](ARCHITECTURE.md) ghi lại cả cấu trúc hiện tại và layout từng được đề xuất.
- **Lưu trữ** — Không có `DATABASE_URL` PostgreSQL thì backend dùng store trong bộ nhớ, dữ liệu mất khi restart, và `/v1` trả `503 NO_ROUTE` (cả `LIVE_DEMO_ENABLED` lẫn active policy đều cần PostgreSQL). Production bắt buộc PostgreSQL.

## 1. Quyết định kỹ thuật (link ADR)

Quyết định đã chốt ngày 29/11/2026:

- **F01 production** — `F01_MAX_COST_USD=0.01` (lượt held-out 60 ca tối đa 1,20 USD); ca hard dùng GPT‑5.4 mini, dự phòng Gemini 3.5 Flash-Lite; classifier GPT‑5.4 nano + prompt v4.
- **Mặc định #27–#29** — `fallback_on` mặc định gồm năm loại lỗi và phải có ít nhất một. Lệch fingerprint chỉ cảnh báo. Redis lỗi thì đếm tạm trong bộ nhớ.
- **D08** — Công bố quality lên Overview từ benchmark development live đã hoàn tất, rubric ghim, độ phủ 100%, hiệu lực 7 ngày.
- **Phạm vi** — Đưa cache phản hồi ([spec 007](specs/007-gateway-response-cache/spec.md)) và phân tích Pareto trên báo cáo benchmark vào G1.

Khi chốt quyết định lớn tiếp theo, thêm mục ADR vào `WORKLOG.md` theo format:
`[ADR-XXX] Context / Options / Decision / Consequences` (inspire team 010).

## 2. Cập nhật file này

Khi đổi stack/invariant → UPDATE FILE NÀY TRƯỚC, rồi mới sửa code. File này là contract
giữa các session agent.
