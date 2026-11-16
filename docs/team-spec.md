# P-135 — Spec kỹ thuật chung cho team

Bản `0.2.0` mô tả code hiện có và các phương án kỹ thuật cho AIP-01. Dùng PRD G1 để xác định yêu cầu sản phẩm và spec tính năng để xác định phạm vi nghiệm thu của lần triển khai. [PRD G1](g1/PRD.md) · [Đặc tả AIP-01](../specs/001-aip-01-gateway/spec.md)

## 1. Mục tiêu và phạm vi

P-135 xây dựng **AI Agent Gateway đa nhà cung cấp theo chi phí và chất lượng** cho ứng dụng nội bộ. Kỹ sư AI tích hợp ứng dụng và dùng gateway. Admin nền tảng quản lý model, policy, quan sát và eval. Prototype trong repo hiện có giao diện chat, FastAPI và agent LangGraph gọi OpenAI. Các mục sau ghi hợp đồng của prototype để team có điểm bắt đầu cho F01–F05.

## 2. Ranh giới giữa các tầng

| Tầng | Thư mục | Trách nhiệm |
| --- | --- | --- |
| Frontend | `client/` | Next.js App Router, TypeScript, Tailwind CSS. Hiển thị chat, giữ `session_id` trong cuộc chat và gọi HTTP API. |
| Backend | `src/main.py`, `src/api/`, `src/models/` | FastAPI xử lý HTTP, validation qua Pydantic, điều phối request đến agent và trả JSON. CI đang dùng Python 3.11. |
| AI | `src/agents/`, `src/services/`, `prompts/` | LangGraph quản lý state, kiểm tra input, chọn tool, chờ duyệt khi cần, giới hạn số vòng xử lý và tạo phản hồi. |

Hướng gọi là **frontend → FastAPI → LangGraph → LLM và tools**. Frontend nhận URL backend qua `NEXT_PUBLIC_API_BASE_URL`. `OPENAI_API_KEY` và thiết lập model thuộc cấu hình backend. Môi trường phát triển mặc định dùng frontend cổng `3000`, backend cổng `8000` và `CORS_ORIGINS` của backend cho phép origin frontend.

## 3. Hợp đồng API của prototype

Với Gateway G1 và các giao diện giữa FE, BE, AI và Evaluation, dùng [AIP-01 System Contracts](Contracts.md) để review schema và fixture chung. Schema PostgreSQL và thứ tự migration được đề xuất trong [Thiết kế database](Database_Design.md).

| Method và path | Request | Kết quả |
| --- | --- | --- |
| `GET /health` | Không có body | JSON có `status: "ok"` và `env`. |
| `POST /api/v1/chat` | `message` là chuỗi dài 1–5.000 ký tự. `session_id` là chuỗi tùy chọn. | `response`, `analysis`, `session_id`. Backend tạo mã phiên khi request bỏ trường `session_id`. |
| `POST /api/v1/chat/resume` | `session_id` từ yêu cầu đang chờ và `resume` là `approve` hoặc `reject`. | Cùng dạng phản hồi với `/chat`. Có thể trả về một yêu cầu duyệt tiếp theo. |

Body sau minh họa tin nhắn kế tiếp trong một phiên.

```json
{
  "message": "Tóm tắt giúp tôi",
  "session_id": "mã-phiên-backend-đã-trả"
}
```

Frontend dùng `response` để hiển thị nội dung. `analysis` là trường chẩn đoán của backend. Giá trị `HITL interrupt` báo rằng agent đang chờ quyết định. Mã phiên gắn với checkpointer trong bộ nhớ của tiến trình FastAPI. Lịch sử qua lần tải lại trang và lưu trạng thái qua lần khởi động lại cần một spec tính năng riêng.

[Routes FastAPI](../src/api/routes.py) · [Schema Pydantic](../src/models/schemas.py) · [Kiểu dữ liệu phía client](../client/src/lib/api.ts)

## 4. Tiêu chí kiểm tra prototype

| ID | Hành vi cần kiểm tra |
| --- | --- |
| FE-01 | Người dùng gửi được tin nhắn và thấy phản hồi. Lượt sau gửi lại đúng `session_id` đã nhận. |
| FE-02 | Khi đang chờ, nút gửi ngăn gửi trùng. Khi request lỗi, người dùng thấy thông báo và giữ được nội dung để thử lại. |
| BE-01 | `/chat` kiểm tra độ dài tin nhắn, cấp mã phiên khi cần và trả về đúng ba trường của hợp đồng. |
| BE-02 | `/chat/resume` dùng mã phiên của yêu cầu đang chờ và trả được cả phản hồi cuối lẫn yêu cầu duyệt kế tiếp. |
| AI-01 | Agent kiểm tra đầu vào, dừng ở giới hạn vòng lặp và chỉ thực thi tool rủi ro sau quyết định `approve`. `reject` kết thúc lần thực thi đang chờ. |
| E2E-01 | Giao diện, FastAPI và LangGraph chạy xuyên suốt với LLM giả lập, gồm chat thường, duyệt và từ chối. |

[Test API](../tests/test_api/test_routes.py) · [Test duyệt hành động](../tests/test_agents/test_hitl.py) · [Agent graph](../src/agents/graph.py)

## 5. Chạy và kiểm tra

Từ gốc repo trên Windows, chạy frontend và backend ở hai cửa sổ riêng. Trên macOS hoặc Linux, dùng `npm` và cách kích hoạt `.venv` tương ứng.

```powershell
# Backend và AI
.\.venv\Scripts\Activate.ps1
python -m uvicorn src.main:app --reload

# Frontend
npm.cmd --prefix client ci
npm.cmd --prefix client run dev
```

```powershell
python -m pytest tests -q
python -m ruff check src/ tests/
npm.cmd --prefix client run lint
npm.cmd --prefix client run build
```

Kiểm tra API và LangGraph bằng fixture LLM trong `tests/conftest.py`. Khi đổi luồng chat, thử thêm trên trình duyệt và ghi kết quả theo ID ở mục 4. Test provider thật phụ thuộc vào API key và hạn mức tài khoản.

## 6. Cách team làm tính năng mới

1. Mở repo ở nhánh chứa spec và tạo chat agent tại gốc `P-135`. Codex và Cursor nạp `AGENTS.md`. Claude Code import file này từ `CLAUDE.md`.
2. Với AIP-01 G1, chọn đặc tả hiện có trong [bảng F01–F05 và hợp đồng tích hợp](../specs/001-aip-01-gateway/feature-map.md). Dùng `$speckit-specify` khi cần tạo đặc tả cho một tính năng mới. Team chốt các quyết định ảnh hưởng đến FE, BE hoặc AI trước khi code phần đó.
3. Dùng `$speckit-plan` và `$speckit-tasks`. Mỗi task chỉ rõ tầng, hợp đồng liên quan và cách kiểm tra. Người làm có thể yêu cầu agent triển khai đúng một task và ghi kết quả test vào PR.
4. Dùng `$speckit-implement` hoặc giao task cụ thể trong chat. Khi cần đổi API hay state AI, cập nhật spec tính năng, contract chung và test tương ứng trong cùng thay đổi.

Khi tiếp tục AIP-01 trên một checkout mới, chỉ rõ thư mục của F01, F02, F03, F04 hoặc F05 trong yêu cầu lập kế hoạch để agent chọn đúng spec. Spec Kit lưu tính năng đang chọn trong `.specify/feature.json` của từng checkout.

## 7. Công nghệ và dữ liệu để đánh giá khi lập kế hoạch

Đề bài gợi ý LiteLLM để gọi GPT-4o, Claude, Gemini và model nội bộ qua một giao diện, với LangGraph điều phối định tuyến. Khi lập kế hoạch, team đánh giá classifier dùng model nhỏ và embeddings, PostgreSQL/pgvector, Redis, Langfuse và OpenTelemetry GenAI. FastAPI và Next.js/Tailwind đã có trong repo. Docker trên Render, Railway hoặc VPS là các phương án triển khai được đề bài gợi ý.

- **Routing và chất lượng** — RouterBench và LMSYS Chatbot Arena là nguồn tham chiếu để chọn tác vụ, baseline và chỉ số phù hợp.
- **Truy hồi** — RAGBench và BEIR phù hợp để xem xét nếu phạm vi eval bao gồm tác vụ truy hồi.
- **An toàn và chẩn đoán** — Xem xét BIPIA, HarmBench, Garak và TRAIL theo mục tiêu kiểm thử. Trace nội bộ dùng cho eval phải được phép truy cập và xử lý theo chính sách dữ liệu của team.

Team chốt model khả dụng, thang đo chất lượng, ngưỡng hồi quy, ngân sách và quyền egress trong quá trình lập kế hoạch. Các lựa chọn công nghệ trên là ứng viên để đánh giá.
