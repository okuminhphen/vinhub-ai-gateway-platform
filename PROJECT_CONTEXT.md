# PROJECT_CONTEXT.md (C5)

> Inspire team 001 (Memio) — Quick Rehydrate + Current Invariants.
> Đây là file agent đọc ĐẦU TIÊN khi resume session. Giữ < 60 giây để đọc.

## 0. Quick Rehydrate (≤ 60s)

- **Project** — P-135 làm đề AIP-01, AI Agent Gateway định tuyến model đa nhà cung cấp cho ứng dụng nội bộ. Hai vai trò là Kỹ sư AI và Admin nền tảng. [Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Spec kỹ thuật](docs/team-spec.md)
- **Stack** — Next.js/TypeScript trong `client/` và FastAPI/LangGraph/LangChain trong `src/`. CI dùng Python 3.11.
- **Dev** — `python -m uvicorn src.main:app --reload` và `npm.cmd --prefix client run dev` trên PowerShell.
- **Test**: `make test`. **Eval**: `python eval/run_eval.py`.
- **Env**: copy `.env.example` → `.env`, thêm `OPENAI_API_KEY` (optional — mock-first).

## 0.1 Current Invariants (để không drift)

- **Nguồn tham chiếu** — Code và test xác nhận hành vi hiện tại. Spec chung và spec tính năng ghi hành vi dự kiến và tiêu chí nghiệm thu. [Spec chung](docs/team-spec.md)
- **Agent flow** — `src/agents/graph.py` chạy guardrail → reason → act → assess → finalize. Tool rủi ro đi qua human review trước khi chạy.
- **Prompts**: `prompts/*.md` (external, `{{placeholder}}`).
- **Safety**: DANGER_KEYWORDS ở `nodes/safety_node.py` (cập nhật theo domain app).

## 0.2 Known Ambiguities / Mismatches (inspire team 011)

Liệt kê chỗ doc-vs-code lệch để agent không tin doc stale:
- Code hiện tại là prototype chat với OpenAI. Danh mục model đa nhà cung cấp, phân quyền ứng dụng, dashboard và cổng hồi quy là phạm vi AIP-01 cần triển khai.

## 1. Quyết định kỹ thuật (link ADR)

Xem `WORKLOG.md` mục ADR. Mỗi quyết định lớn ghi theo format:
`[ADR-XXX] Context / Options / Decision / Consequences` (inspire team 010).

## 2. Cập nhật file này

Khi đổi stack/invariant → UPDATE FILE NÀY TRƯỚC, rồi mới sửa code. File này là contract
giữa các session agent.
