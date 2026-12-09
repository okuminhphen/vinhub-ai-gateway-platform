# Prompt giao Codex: trần input theo routing policy của từng app (F01/F03)

Làm prompt này sau khi PR của `f01-unsupported-params-codex-prompt.md` đã vào `develop`. Hai việc cùng sửa `docs/Contracts.md` và `tests/test_api/test_gateway.py`.

## Nơi làm việc

- Checkout gốc đang ở nhánh `feature/f04-classifier-cost`, lệch `develop` hơn 100 file và có thay đổi chưa commit. Không làm ở đó, không đụng các file chưa commit của nó.
- Tạo worktree mới từ `origin/develop` mới nhất:

```powershell
git fetch origin
git worktree add .worktrees/f01-policy-input-limit -b codex/f01-policy-input-limit origin/develop
```

- Không tạo junction `.venv` hay `client\node_modules` trong worktree. Chạy Python bằng venv gốc qua đường dẫn tuyệt đối.
- Mỗi nhóm việc bên dưới là một commit riêng. Mở PR vào `develop`. Không force push, không push `develop`, không merge PR, không dùng `--no-verify`.

## Bối cảnh

Số dòng dưới đây theo `origin/develop` tại `bc25ad5`; kiểm tra lại sau khi fetch.

- Trần input hiện là một giá trị env chung cho mọi app: `ActiveRoutingSettings.max_input_tokens` (`F01_MAX_INPUT_TOKENS`, mặc định 2048, chặn cứng `le=8192`) tại `src/services/active_gateway.py:85`.
- `bind_snapshot` (`src/services/active_gateway.py:451`) tính `input_token_bound` rồi trả `400 VALIDATION_ERROR` với thông điệp "The input exceeds the gateway token reservation" khi vượt trần.
- `input_token_bound` (`src/services/litellm_provider.py:54`) là `64 + tổng(32 + số byte UTF-8 của content)`. Đơn vị thực tế là byte, không phải token. Tiếng Việt có dấu tốn 2–3 byte mỗi ký tự có dấu, nên 2048 chỉ đủ cho khoảng 1.300–1.500 ký tự (ước lượng), tính cả system prompt và lịch sử hội thoại.
- Hệ quả: hội thoại vài lượt hoặc prompt có ngữ cảnh RAG bị 400, dù model trong catalog có context 128k trở lên. Admin không điều chỉnh được theo app.
- `PolicyConstraints` (`src/models/policy.py:249`) đã có `max_cost_per_request_usd` và `max_latency_ms`. Hai trường này chỉ siết thêm giới hạn server: runtime lấy giá trị nhỏ hơn (`src/services/active_gateway.py:479`–`484`). Trường mới đi theo đúng mẫu đó.
- Trần chi phí server `max_cost_usd` (`F01_MAX_COST_USD`, mặc định 0,01 USD, `src/services/active_gateway.py:90`) loại model trước khi gọi: `_token_plan` (dòng 216) lấy kích thước input nhân giá input, vượt trần thì bỏ model. Với prompt 20.000 byte, mọi model có giá input trên khoảng 0,50 USD/triệu token đều bị loại, nên nâng trần input mà giữ 0,01 USD thì prompt dài chỉ còn đi được model rẻ hoặc không còn tuyến.
- Người phụ trách đã chốt ngày 08/12/2026: nâng mặc định trần input lên 32768 và mặc định trần chi phí lên 0,10 USD. Quyết định này thay cho mức 0,01 USD chốt ngày 29/11.
- Cột `constraints` của phiên bản policy là `jsonb` (`migrations/001_f02_f03.sql:86`), nên dự kiến không cần migration.

## Việc cần làm

### 1. Schema policy

- Thêm `max_input_tokens: int | None` vào `PolicyConstraints`, mặc định `None`, tối thiểu 128.
- `None` nghĩa là dùng trần server. Giá trị policy chỉ siết thêm: trần hiệu lực là số nhỏ hơn giữa trần server và giá trị policy.
- **`config_hash` không được đổi với policy không đặt trường này.** `src/services/policy.py:374` băm toàn bộ snapshot, nên thêm một khóa `null` sẽ làm đổi hash của mọi phiên bản mới dù nội dung không đổi. Hash đó đang được so khớp ở advisor (`src/services/policy_optimization.py:370`, `387`), A/B (`src/services/active_gateway.py:389`) và bằng chứng F05 (`src/services/activation.py:195`, `src/services/f03_evidence.py:29`). Xử lý sao cho snapshot không đặt trường mới cho ra đúng hash như trước thay đổi, và snapshot đã lưu vẫn đọc được.

### 2. Trần server và trần hiệu lực

- Nới chặn cứng của `F01_MAX_INPUT_TOKENS` từ 8192 lên 131072 và đổi mặc định từ 2048 lên 32768.
- Đổi mặc định của `F01_MAX_COST_USD` từ 0,01 lên 0,10. Giữ nguyên chặn cứng hiện có của biến này.
- Với cấu hình mặc định mới, không cần đặt biến env nào thì Playground và Gateway vẫn nhận được prompt dài và vẫn xét được model có giá input tới 2,50 USD/triệu token.
- Policy đang lưu `max_cost_per_request_usd` thấp hơn vẫn siết như cũ. Không sửa dữ liệu policy; chỉ liệt kê trong báo cáo các policy active trong DB dev đang lưu trần chi phí riêng.
- Dùng trần hiệu lực ở cả `bind_snapshot` và giá trị mặc định của `plan_snapshot` (`src/services/active_gateway.py:476`), gồm lượt gọi không có messages ở dòng 329.
- Không đổi `LiveDemoConfig` trong `src/services/live_demo.py` và `src/services/local_catalog.py`.

### 3. Giữ chỗ chi phí không được phình theo trần

- `classifier_reservation` (`src/services/active_gateway.py:130`) tính theo trần server và được nạp một lần lúc khởi tạo (dòng 277). Với trần 32768 và giá 0,15 USD/triệu token, khoản giữ chỗ này vào khoảng 0,005 USD, tức một nửa trần 0,01 USD/request, kể cả với request rất ngắn.
- Yêu cầu: nâng trần server không được làm giảm ngân sách còn lại của request ngắn. Tính khoản giữ chỗ classifier theo input thực của request khi có messages, và theo trần hiệu lực khi lập kế hoạch không có messages.
- Nếu classifier không còn chạy ở chế độ Jev thì ghi rõ trong báo cáo và vẫn thêm test khóa hành vi.

### 4. Mã lỗi khi vượt trần

- Đổi lỗi vượt trần từ `400 VALIDATION_ERROR` sang `400 INPUT_TOO_LARGE`. Thông điệp tiếng Anh nêu kích thước đo được và trần đang áp dụng cho app, và nói rõ đây là ước lượng bảo thủ theo byte.
- Gateway và Playground dùng chung luồng này, nên kiểm tra chỗ Playground hiển thị lỗi ở client.
- Ca input nằm trong trần nhưng không model nào trong policy chứa nổi hoặc đủ ngân sách: giữ hành vi hiện tại, chỉ thêm test ghi lại hành vi đó.

### 5. Không làm rơi giá trị ở các đường dựng lại `constraints`

PATCH policy thay nguyên object `constraints`, nên mọi nơi dựng lại object này phải mang theo trường mới:

- `client/src/lib/policyEditor.ts` (`constraintsForSave`).
- `client/src/app/(dashboard)/routing-policy/routing-policy-editor.tsx:146`, đang ghi cả ba ràng buộc thành `null` khi lưu.
- Advisor và đề xuất: `src/services/policy_optimization.py` (quanh dòng 271), `src/services/policy_recommendations.py`.
- Bootstrap và nhân bản policy: `src/services/policy_bootstrap.py` và các đường clone trong `src/services/policy.py`.

### 6. API và giao diện Admin

- `runtime_limits` trong `GET /api/v1/admin/routing-policies` (`src/api/admin_policy.py:420`) trả thêm `max_input_tokens` của server.
- Xác định editor routing nào đang dùng được ở `/policies` (tab Routing Policies theo spec 011). Thêm ô "Trần input" ở editor đó, kiểm tra không vượt trần server giống hai ô chi phí và độ trễ, có dòng chú thích về đơn vị. Editor còn lại chỉ cần giữ nguyên giá trị đã lưu.
- Cập nhật kiểu trong `client/src/lib/f03Api.ts` (dòng 71 và 98). Làm theo `client/AGENTS.md`.

### 7. Tài liệu và spec

- `docs/Contracts.md`: ví dụ tạo policy, đoạn "Giới hạn server" về `runtime_limits`, bảng mã lỗi (thêm `INPUT_TOO_LARGE`) và quy định của `/v1/chat/completions`.
- `specs/004-f03-model-routing-policy/spec.md` và `specs/002-f01-prompt-routing/spec.md`: ghi yêu cầu mới, gắn mã F01 và F03.
- `README.md` (dòng 157 và 162) và `.env.example` (dòng 150 và 153): ghi mặc định mới, khoảng giá trị mới và giải thích đơn vị của trần input là byte. Không đổi `LIVE_DEMO_MAX_INPUT_TOKENS` và `LIVE_DEMO_MAX_COST_USD`.
- `specs/002-f01-prompt-routing/plan.md:90` đang ghi trần đề xuất 0,01 USD/request: cập nhật theo quyết định 08/12.
- Ghi một câu về mức chi tối đa mới: với rate limit 60 request/phút, một app có thể giữ chỗ tới 6 USD/phút ở trường hợp xấu nhất.
- `render.yaml` và `deploy/ec2/env.example` để giá trị trống cho hai biến này, tức đặt tay khi deploy. Không sửa hai file đó; ghi trong báo cáo rằng môi trường deploy cần được chỉnh tay sau khi merge.
- `CLAUDE.md`, mục Current Invariants: thêm một dòng về trần input theo policy.
- Thay đổi `F01_MAX_INPUT_TOKENS` làm đổi fingerprint runtime và hiện cảnh báo lệch ở màn Policies. Đây là hành vi đúng; ghi một câu vào tài liệu vận hành.

## Ngoài phạm vi

- Không đổi `LiveDemoConfig` và các biến `LIVE_DEMO_*`.
- Không sửa dữ liệu policy trong DB và không tự chỉnh môi trường deploy.
- Không sửa `egress.max_input_chars` của guardrail và `MAX_PROMPT_CHARS_FOR_JEV`.
- Không thay cách ước lượng token bằng tokenizer thật.
- Không thêm tool calling hay streaming.
- Nếu hóa ra cần đổi schema PostgreSQL thì thêm file migration mới, không sửa file đã có, và nêu trong báo cáo.

## Test

Backend:

- `PolicyConstraints`: nhận `None` và số ≥ 128; từ chối 0, số âm, 127 và chuỗi.
- Hash: một draft cố định không đặt trường mới cho ra đúng `config_hash` như trên `develop` trước thay đổi (ghi giá trị hash vào test). Đặt trường mới thì hash đổi.
- Snapshot đã lưu không có trường mới vẫn đọc được, gồm cả ở `tests/postgres/`.
- Trần hiệu lực: server 8192 và policy 4096 cho 4096; policy 16384 cho 8192; policy `None` cho 8192.
- Mặc định: không đặt env thì `max_input_tokens` là 32768 và `max_cost_usd` là 0,10.
- Chi phí với mặc định mới: prompt 20.000 byte và một model giá input 2,50 USD/triệu token vẫn đủ điều kiện; cùng ca đó với policy đặt `max_cost_per_request_usd` 0,01 thì model bị loại.
- `bind_snapshot`: input nằm giữa 2048 và trần mới đi qua khi server cho phép; vượt trần hiệu lực bị từ chối. Có một ca tiếng Việt nhiều byte và một ca PII làm payload đã che dài hơn bản gốc.
- Giữ chỗ chi phí: với trần server 32768 và request ngắn, danh sách model đủ điều kiện và trần output giống hệt khi trần là 2048.
- API Admin (`tests/test_api/test_admin_policy.py`): tạo và PATCH policy có trường mới; `runtime_limits` có `max_input_tokens`; advisor hoặc clone không làm mất giá trị. Tối thiểu 3 ca.
- API Gateway (`tests/test_api/test_gateway.py`): vượt trần trả 400 `INPUT_TOO_LARGE` kèm `x-request-id` và không gọi provider; hội thoại nhiều lượt trong trần đi qua; hai app có policy khác trần nhận kết quả khác nhau với cùng input. Tối thiểu 3 ca.

Client:

- Cập nhật `client/tests/policy-editor.test.mjs`: giá trị ban đầu, lỗi khi vượt trần server, và lưu không làm mất trường mới.

## Kiểm tra trước khi bàn giao

Chạy trong worktree, thay `<gốc>` bằng đường dẫn checkout gốc:

```powershell
<gốc>\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
<gốc>\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với `P135_TEST_POSTGRES_URL` trỏ tới DB `p135_test` để các test PostgreSQL không bị bỏ qua. Trong `client/`:

```powershell
npm run lint
npm run build
npm run test:routes
```

## Báo cáo bàn giao

- Link PR và commit của từng mục 1–7.
- Cách giữ `config_hash` ổn định ở mục 1, kèm giá trị hash dùng trong test.
- Cách tính giữ chỗ classifier ở mục 3 và kết luận classifier có còn chạy ở chế độ Jev hay không.
- Editor nào đang dùng được ở `/policies` và editor nào chỉ giữ giá trị.
- Danh sách test phải sửa vì hai mặc định mới, và các policy active trong DB dev đang lưu trần chi phí riêng.
- Ảnh hưởng tới lệnh hồi quy F05: `src/manage_regression.py:255` nhân mức giữ chỗ mỗi request với số ca, nên `--budget` cũ có thể không còn đủ. Chỉ báo cáo, không sửa.
- Số passed, skipped, failed thực tế của từng lệnh. Nếu có test lỗi sẵn trên `develop`, nêu tên và bằng chứng là lỗi có từ trước.
- Thời gian che PII và chạy guardrail với một input sát trần 131072 byte, đo một lần trên máy local. Chỉ báo số đo, không tối ưu trong PR này.
- Mọi chỗ bạn phải tự quyết.

## Dọn dẹp

Không xóa worktree sau khi xong. Nếu buộc phải xóa một worktree, kiểm tra `(Get-Item <wt>\.venv -Force).LinkType` và `client\node_modules` trước; nếu là Junction thì gỡ bằng `cmd /c rmdir <path>` rồi mới xóa.
