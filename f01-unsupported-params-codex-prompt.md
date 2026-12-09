# Prompt giao Codex: lỗi rõ ràng cho tham số OpenAI mà Gateway chưa hỗ trợ (F01)

Làm prompt này trước prompt `f01-policy-input-limit-codex-prompt.md`. Hai việc cùng sửa `docs/Contracts.md` và `tests/test_api/test_gateway.py`, nên làm lần lượt, không song song.

## Nơi làm việc

- Checkout gốc đang ở nhánh `feature/f04-classifier-cost`, lệch `develop` hơn 100 file và có thay đổi chưa commit. Không làm ở đó, không đụng các file chưa commit của nó.
- Tạo worktree mới từ `origin/develop`:

```powershell
git fetch origin
git worktree add .worktrees/f01-unsupported-params -b codex/f01-unsupported-params origin/develop
```

- Không tạo junction `.venv` hay `client\node_modules` trong worktree. Chạy Python bằng venv gốc qua đường dẫn tuyệt đối.
- Mở PR vào `develop`. Không force push, không push `develop`, không merge PR, không dùng `--no-verify`.

## Bối cảnh

Số dòng dưới đây theo `origin/develop` tại `bc25ad5`.

- `CompletionRequest` (`src/api/gateway.py:60`) kế thừa `PlaygroundRequest` (`src/models/f02.py:179`), cả hai đặt `extra="forbid"`. `ChatMessage` (`src/models/f02.py:173`) chỉ nhận `role` là `system`, `user`, `assistant` và `content` là chuỗi.
- `GatewayRoute` (`src/api/gateway.py:23`) bắt mọi `RequestValidationError` và trả `422 SCHEMA_VALIDATION_ERROR` với thông điệp chung "Request schema is invalid", không nói field nào sai.
- Hệ quả: client dùng OpenAI SDK gửi `tools`, `response_format` hoặc `content` dạng mảng nhận 422 mà không biết nguyên nhân. Riêng `stream: true` đã có mã riêng `400 STREAM_NOT_SUPPORTED` (`src/api/gateway.py:127`).
- `docs/Contracts.md:247` đang ghi "trường ngoài tập hỗ trợ ... trả `422 SCHEMA_VALIDATION_ERROR`". Việc này đổi hợp đồng đó cho một nhóm field cụ thể, nên phải sửa hợp đồng, code và test cùng lúc.

## Việc cần làm

### 1. Mã lỗi mới `400 UNSUPPORTED_PARAMETER`

Chỉ áp dụng cho `POST /v1/chat/completions`. Trả 400 với `error.code = "UNSUPPORTED_PARAMETER"`, `error.type = "invalid_request_error"`, thêm `error.param` chứa tên field, và thông điệp tiếng Anh nêu đúng field, ví dụ `"'tools' is not supported by this gateway"`.

Field cấp request cần nhận diện:

- `tools`, `tool_choice`, `parallel_tool_calls`, `functions`, `function_call`
- `response_format`

Field cấp message cần nhận diện, `param` dạng `messages[<i>].role` hoặc `messages[<i>].content`:

- `role` là `tool`
- `content` là mảng (kiểu multimodal của OpenAI)

Giá trị không có tác dụng thì chấp nhận và bỏ qua, vì nhiều SDK luôn gửi kèm:

- field có giá trị `null`
- `tools: []`
- `response_format: {"type": "text"}`

Mọi trường lạ khác, kiểu sai và enum sai giữ nguyên `422 SCHEMA_VALIDATION_ERROR` như hiện nay.

### 2. Thứ tự xử lý

- Xác thực Gateway key chạy trước. Request thiếu hoặc sai key vẫn trả 401, không lộ thông tin về field.
- Đặt kiểm tra mới ở cùng chỗ và cùng thứ tự với kiểm tra `stream` hiện có (sau `enforce_rate_limit`).
- Không gọi provider, không gọi classifier hay Jev. Hành vi ghi trace giống hệt ca `STREAM_NOT_SUPPORTED`; nếu ca đó không ghi trace thì ca mới cũng không ghi.
- Mọi response lỗi vẫn có header `x-request-id`.

Bạn tự chọn cách cài: khai báo tường minh các field trong `CompletionRequest` rồi kiểm tra trong handler như `stream`, hoặc đọc `exc.errors()` trong `GatewayRoute`. Ưu tiên cách ít code hơn và không nới `extra="forbid"` cho các field khác. Không echo giá trị người dùng gửi vào thông điệp lỗi.

### 3. Phạm vi không đổi

- Playground (`PlaygroundRequest` qua Management API `/api/v1`) giữ nguyên hành vi.
- Không triển khai tool calling, structured output, streaming hay multimodal.
- Không thêm passthrough cho `top_p`, `stop`, `seed`, `n`, `user` và các tham số khác.

### 4. Tài liệu

- `docs/Contracts.md`: thêm dòng `400 UNSUPPORTED_PARAMETER` vào bảng mã lỗi (quanh dòng 61), sửa quy định ở dòng 247 cho khớp, và ghi `error.param`.
- Thêm mục "Giới hạn hiện tại" ngắn vào phần hướng dẫn tích hợp Gateway trong `README.md`: chưa hỗ trợ streaming, tool calling, `response_format` khác `text`, và `content` dạng mảng.
- `specs/002-f01-prompt-routing/spec.md`: ghi yêu cầu mới ở mức một hoặc hai câu, gắn mã F01.
- Nếu tab Integration ở dashboard có hiển thị mẫu gọi API (xem `client/src/lib/f02Api.ts`), thêm một dòng giới hạn ở đó và làm theo `client/AGENTS.md`. Nếu không có chỗ phù hợp thì bỏ qua và ghi vào báo cáo.

## Test

Mở rộng `test_gateway_validates_request_before_dispatch` trong `tests/test_api/test_gateway.py` (dòng 188) hoặc thêm test cạnh nó. Mỗi ca kiểm tra status, `error.code`, `error.param`, header `x-request-id` và `provider.calls == []`.

- `tools` có một function → 400 `UNSUPPORTED_PARAMETER`, `param == "tools"`.
- `response_format: {"type": "json_object"}` → 400, `param == "response_format"`.
- Message có `role: "tool"` → 400, `param == "messages[1].role"`.
- Message có `content` là mảng → 400, `param == "messages[0].content"`.
- `tools: []`, `tools: null`, `response_format: {"type": "text"}` → request đi tiếp bình thường.
- Trường lạ bất kỳ, ví dụ `{"foo": 1}` → vẫn 422 `SCHEMA_VALIDATION_ERROR`.
- Gửi `tools` kèm key sai → 401.
- Playground với cùng body có `tools` → hành vi không đổi so với trước.

## Kiểm tra trước khi bàn giao

Chạy trong worktree, thay `<gốc>` bằng đường dẫn checkout gốc:

```powershell
<gốc>\.venv\Scripts\python.exe -m pytest tests/test_api/test_gateway.py -v --tb=short
<gốc>\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
<gốc>\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với `P135_TEST_POSTGRES_URL` trỏ tới DB `p135_test` để các test PostgreSQL không bị bỏ qua. Nếu có sửa `client/`, chạy thêm `npm run lint` và `npm run build` trong `client/`.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Cách cài đã chọn ở mục 2 và lý do.
- Số passed, skipped, failed thực tế của cả ba lệnh. Nếu có test lỗi sẵn trên `develop`, nêu tên và bằng chứng là lỗi có từ trước.
- Hành vi trace và rate limit thực tế của ca lỗi mới.
- Quyết định về tab Integration ở mục 4.
- Mọi chỗ bạn phải tự quyết.

## Dọn dẹp

Không xóa worktree sau khi xong. Nếu buộc phải xóa một worktree, kiểm tra `(Get-Item <wt>\.venv -Force).LinkType` và `client\node_modules` trước; nếu là Junction thì gỡ bằng `cmd /c rmdir <path>` rồi mới xóa.
