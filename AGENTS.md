# P-135 — Hướng dẫn cho coding agent

Trước khi sửa frontend, backend hoặc agent AI, hãy đọc đặc tả AIP-01, spec kỹ thuật chung và nguyên tắc dự án. Nếu công việc có spec riêng, đọc `specs/<feature>/spec.md` và các mục liên quan trong `plan.md` hoặc `tasks.md` trước khi sửa code. [Đặc tả AIP-01](specs/001-aip-01-gateway/spec.md) · [Spec kỹ thuật](docs/team-spec.md) · [Nguyên tắc](.specify/memory/constitution.md)

- Frontend nằm ở `client/`. Đọc `client/AGENTS.md` để áp dụng hướng dẫn Next.js và quy trình duyệt UI.
- Backend FastAPI chia module theo nghiệp vụ trong `src/`: `gateway/` (F01), `applications/` (F02), `policy/` và `guardrail/` (F03), `observability/` (F04), `evaluation/` (F05), dùng chung `core/` và `models/`. Mỗi module có `api.py`, service, và `adapters/` cho PostgreSQL hoặc dịch vụ ngoài. [Bản đồ code](docs/architecture/code-map.md)
- Dùng spec để xác định hành vi cần có, code và test để xác minh hành vi hiện tại. Nếu hai bên lệch nhau, xác định phần nào thuộc yêu cầu đang làm và ghi rõ trước khi sửa.
- Với công việc thuộc G1, đọc phần liên quan trong [Brief](docs/g1/Brief.md) và [PRD](docs/g1/PRD.md) trước khi sửa. Khi thay đổi UI hoặc luồng tương tác G1, đối chiếu thêm [Wireframe và luồng UI](docs/g1/Wireframe_UI_Flow.md). Nếu tài liệu G1 và đặc tả tính năng mâu thuẫn, nêu rõ điểm lệch và xác nhận yêu cầu trước khi sửa phần bị ảnh hưởng.
- Khi đổi hợp đồng giữa các tầng, cập nhật spec, code gọi API và test liên quan cùng nhau. Dùng các tiêu chí nghiệm thu để kiểm tra kết quả.
- Gắn thay đổi gateway với mã nghiệp vụ F01–F05. Kiểm tra phạm vi theo vai trò, bảo vệ key và che PII trước khi gọi provider ngoài. Dùng yêu cầu trong đặc tả AIP-01 khi sửa hồi quy hoặc luồng duyệt policy production.
- Khi thiếu quyết định nghiệp vụ, nêu rõ dữ kiện còn thiếu và giới hạn triển khai vào các yêu cầu đã được chốt.

## Kiểm thử

- Thêm hoặc cập nhật unit test khi thêm hoặc đổi logic. Thêm hoặc cập nhật integration test khi đổi cách các phần phối hợp, ví dụ từ FastAPI qua Gateway đến provider giả lập. Áp dụng cả hai khi thay đổi thuộc cả hai trường hợp.
- Khi sửa bug, thêm test hồi quy ở tầng thể hiện được lỗi. Kiểm tra hành vi theo tiêu chí nghiệm thu và các trường hợp lỗi liên quan.
- Tuân theo [hướng dẫn viết test](docs/guide/testing/writing-tests.md): tối thiểu 3 ca kiểm thử khi thay đổi API. Các ca phù hợp đã có có thể tính vào mức tối thiểu.
- Đặt test backend trong `tests/` theo cấu trúc hiện có. Dùng fixture trong `tests/conftest.py` và LLM giả lập khi kiểm tra API hoặc Gateway. Chạy `python -m pytest tests/ -v` trước khi bàn giao thay đổi backend. Toàn bộ bộ test phải pass trước khi push.
- Nếu chỉ đổi tài liệu hoặc hình thức hiển thị, kiểm tra trực tiếp phần đã đổi. Khi bàn giao, ghi lệnh đã chạy, kết quả và các bước chưa xác minh được.
