# Prompt giao Codex: bổ sung cho `codex/f01-unsupported-params` sau review

Tiếp tục trong worktree `C:/Users/FPT/.codex/worktrees/f01-unsupported-params/P-135`, nhánh `codex/f01-unsupported-params`, trên commit `ac5f22c`. Không amend commit đó; mỗi mục dưới đây là một commit mới.

## Kết quả review `ac5f22c`

Đạt: thứ tự xác thực, rate limit rồi mới trả `400 UNSUPPORTED_PARAMETER`; `error.param`; các giá trị vô hại; Playground và trường lạ giữ 422; Contracts, README và FR-008.

Chưa đạt: message tool calling ở dạng SDK thật gửi vẫn nhận `422 SCHEMA_VALIDATION_ERROR`, vì `CompletionMessage` cấm trường lạ và bắt `content` khác `null`. Đã thử trực tiếp `CompletionRequest.model_validate`:

| Message | Kết quả hiện tại |
| --- | --- |
| `{"role": "tool", "tool_call_id": "call_1", "content": "42"}` | 422 tại `messages.1.tool_call_id` |
| `{"role": "assistant", "content": null, "tool_calls": [...]}` | 422 tại `messages.1.content` và `messages.1.tool_calls` |
| `{"role": "user", "name": "a", "content": "hi"}` | 422 tại `messages.0.name` |

Test hiện có chỉ dùng `{"role": "tool", "content": "..."}`. Tool message thật luôn có `tool_call_id`, nên ca mà FR-008 nhắm tới chưa được xử lý.

## 1. Nhận diện message tool calling ở dạng thật

Mở rộng `CompletionMessage` trong `src/api/gateway.py` để các dạng sau qua được bước schema và nhận `400 UNSUPPORTED_PARAMETER`:

| Message | `error.param` |
| --- | --- |
| `role: "tool"`, có hoặc không có `tool_call_id` | `messages[<i>].role` |
| `role: "function"` (dạng cũ) | `messages[<i>].role` |
| `role: "assistant"` có `tool_calls` khác `null` và khác mảng rỗng | `messages[<i>].tool_calls` |
| `role: "assistant"` có `function_call` khác `null` | `messages[<i>].function_call` |
| Message có `name` khác `null` | `messages[<i>].name` |
| `content` dạng mảng (đã có) | `messages[<i>].content` |

Quy tắc đi kèm:

- `content: null` chỉ hợp lệ khi message assistant có `tool_calls` hoặc `function_call`; lúc đó `param` là trường tool tương ứng. `content: null` đứng riêng giữ 422.
- Bỏ qua `tool_calls: []`, và `null` ở `tool_calls`, `function_call`, `tool_call_id`, `name`.
- Thứ tự ưu tiên: trường cấp request trước như hiện tại, rồi tới message theo chỉ số tăng dần. Trong một message, xét theo thứ tự các dòng của bảng trên.
- Trường lạ khác trong message, role ngoài danh sách (gồm `developer`) và kiểu sai giữ 422. Không nới `extra="forbid"` cho toàn message.
- Thông điệp lỗi không echo giá trị người dùng gửi.
- Message đã qua kiểm tra vẫn được chuyển thành `ChatMessage` như hiện nay; không trường tool nào đi tới classifier, Jev hay provider.
- Playground giữ nguyên hành vi.

## 2. Test

Thêm vào `tests/test_api/test_gateway.py`, mỗi ca kiểm tra status, `error.code`, `error.param`, `x-request-id` và `provider.calls == []`:

- Ba message ở bảng "Chưa đạt" → 400 với `param` lần lượt là `messages[1].role`, `messages[1].tool_calls`, `messages[0].name`.
- Lượt gọi thứ hai của một vòng agent thật: có `tools` cấp request, message assistant có `tool_calls` và `content: null`, message `tool` có `tool_call_id` → 400, `param == "tools"`.
- Cùng body trên nhưng bỏ `tools` → 400, `param == "messages[1].tool_calls"`.
- `role: "function"` → 400, `param == "messages[1].role"`.
- Assistant có `function_call` → 400, `param == "messages[1].function_call"`.
- Message có `tool_calls: []` hoặc `name: null` → request đi tiếp, provider nhận đúng `role` và `content`.
- `content: null` không kèm trường tool, role `developer`, và message có trường lạ `foo` → vẫn 422, không có `param`.

Giữ nguyên các test đã thêm ở `ac5f22c`.

## 3. Tài liệu

- `docs/Contracts.md`: bổ sung các trường cấp message mới vào quy định `UNSUPPORTED_PARAMETER` và ví dụ `error.param`.
- `specs/002-f01-prompt-routing/spec.md`, FR-008: nhắc tới `tool_calls` và `function_call` của message assistant.
- `README.md` không cần đổi nếu mục "Giới hạn hiện tại" vẫn đúng.

## 4. Giao diện

Thay đổi chưa commit ở `client/src/app/(dashboard)/applications/page.tsx` đã được duyệt theo ảnh preview: dòng giới hạn dưới nút Copy sample curl và lớp `grid-cols-1`. Commit thành một commit riêng. Chạy lại `npm run lint` và `npm run build` trong `client/` trước khi commit.

## 5. Push và draft PR

Bốn ca fail và lỗi ruff bạn báo có sẵn trên `origin/develop` tại `5c75f6e`. Người phụ trách cho phép push nhánh này và mở draft PR vào `develop` với các điều kiện sau:

- Chạy lại toàn bộ `tests/` với `P135_TEST_POSTGRES_URL` sau khi xong mục 1–4. Tập ca fail phải đúng bốn ca đã báo, không có ca mới:
  - `test_openai_reasoning_override_does_not_leak_into_groq`
  - `test_api_benchmark_publishes_scoped_live_quality`
  - `test_catalog_draft_and_price_history_survive_process_restart`
  - `test_upgrade_develop_database_preserves_catalog_and_application_key`
- Ruff chỉ còn đúng lỗi thứ tự import ở `src/main.py`. Không sửa lỗi đó và không sửa bốn test trên trong PR này.
- Nếu xuất hiện ca fail khác, dừng lại và báo, không push.
- Mô tả PR có mục "Lỗi có sẵn trên develop" liệt kê bốn ca và lỗi ruff, kèm commit `develop` đã dùng để tái hiện.
- PR để ở trạng thái draft. Không force push, không push `develop`, không merge, không dùng `--no-verify`.

## Báo cáo bàn giao

- Link draft PR và danh sách commit mới.
- Số passed, skipped, failed của `pytest tests/test_api/test_gateway.py` và của toàn bộ `tests/`.
- Kết quả `npm run lint` và `npm run build`.
- Xác nhận tập ca fail không đổi so với lần báo trước.
- Mọi chỗ bạn phải tự quyết.
