# Prompt giao Codex: sửa chatbot Policy Advisor không gọi tool

## Bối cảnh

Kiểm chứng thật ngày 04/12 (E2, phiên `chat_cc891189522844edac4b029a0efd83d9`) cho kết quả: cả 4 lượt chat đều trả `ok` với `tools=[]`. Advisor trả cùng một câu hướng dẫn mặc định cho cả 4 lượt và không tạo proposal. Riêng việc che PII đạt. PR #116 đã merge vào `develop` (`99dbc5a`), nên lỗi này hiện nằm trên `develop`. Commit bằng chứng `71d4027` vẫn kẹt trên nhánh đã merge `codex/app-policy-recommendations`.

**Giả thuyết của reviewer, cần tái hiện để xác nhận hoặc bác bỏ:**

- `src/api/policy_optimization.py` dựng model chat bằng `get_llm("classify", timeout=8, max_retries=0, max_tokens=450)`. Model này lấy từ `MODEL_CLASSIFY`, mà trên dev là `gpt-5-nano`, một model suy luận.
- `src/services/llm.py` truyền `temperature=0.0` và không đặt `reasoning_effort`.
- Với 450 token, phần suy luận có thể dùng hết ngân sách output. Khi đó model trả về rỗng, `finish_reason` có thể là `length`, và không có `tool_calls`.
- `run_policy_chat` gặp reply không có `tool_calls` thì gọi `finish("ok")`. `_grounded_answer({})` trả câu mặc định, nên lỗi bị che dưới trạng thái `ok`.
- Đây là cùng kiểu lỗi đã gặp với GPT-OSS ở Đợt B: token suy luận ăn hết giới hạn output.

Đọc `AGENTS.md`, `CLAUDE.md`, [spec 010](specs/010-app-policy-optimization/spec.md), [contracts](specs/010-app-policy-optimization/contracts/api-and-tools.md) và mục "Kiểm chứng thật trên dev" trong `validation.md` của commit `71d4027` trước khi sửa.

## Nhánh làm việc

- Tạo `codex/fix-policy-advisor-chat` từ `origin/develop` mới nhất.
- Commit đầu tiên: cherry-pick `71d4027` để đưa bằng chứng E1–E2 vào `develop`.
- Mỗi nhóm việc dưới đây là một commit riêng. Mở PR vào `develop`. Không force push, không push `develop`, không merge PR.

## Phạm vi

- Chỉ sửa luồng chat Advisor: `src/api/policy_optimization.py`, `src/services/policy_chat.py`, `prompts/policy_advisor.md`, model và API liên quan, UI chat trong `client/`, và migration mới nếu cần.
- Không đổi Gateway, F01 routing, classifier của F01, worker phân tích, A/B hay cảnh báo.
- Nếu phải sửa `src/services/llm.py`, chỉ được thêm tham số tùy chọn. Hành vi của mọi lời gọi `get_llm` hiện có phải giữ nguyên.
- Không đổi env runtime F01, prompt classifier hay `SAFETY_RULES_VERSION`, vì đổi những thứ này làm fingerprint `22a87e06…` lệch.

## Việc cần làm

### 1. Tái hiện và xác định nguyên nhân

Viết script tạm (không commit) gọi đúng model chat với cùng cấu hình: cùng tham số `get_llm`, cùng `bind_tools`, cùng system prompt, với 3 câu của E2. Ghi cho mỗi lượt:

- `finish_reason`
- `prompt_tokens`, `completion_tokens` và `reasoning_tokens` (nếu provider trả)
- `content` có rỗng không
- Số lượng `tool_calls`
- Lỗi về tham số, ví dụ `temperature` bị từ chối hoặc bị bỏ qua

Chạy thêm biến thể: `reasoning_effort` thấp nhất mà model hỗ trợ, `max_tokens` lớn hơn, và `tool_choice="required"`. Kết luận nguyên nhân bằng số liệu thật, ghi vào báo cáo. Chi phí cho bước này ≤ 0,02 USD.

### 2. Sửa cấu hình model chat

- Với model suy luận, đặt `reasoning_effort` thấp nhất mà model hỗ trợ và chỉ gửi những tham số model chấp nhận. Tham khảo cách `classifier_reasoning_effort` xử lý cho classifier F01.
- Nâng giới hạn output vừa đủ để có tool call sau phần suy luận. Ghi con số và lý do chọn.
- Model chat vẫn đọc từ cấu hình hiện có. Nếu cần biến riêng, ví dụ `F05_ADVISOR_CHAT_MODEL`, thì mặc định phải giữ hành vi cũ, đồng thời cập nhật `.env.example`, `README.md` và `deploy/https/production.env.example`.

### 3. Bắt buộc căn cứ vào tool

- Lượt gọi model đầu tiên của mỗi lượt chat dùng `tool_choice="required"`. Các lượt sau giữ `auto`. Cả 4 tool đều chỉ đọc hoặc tính toán; `prepare_policy_proposal` không tạo policy version.
- Nếu không có tool hợp lệ nào chạy được, trả trạng thái mới `no_tool` kèm câu báo rõ rằng trợ lý chưa đọc được dữ liệu. Không trả `ok` cho trường hợp này.
- Thêm trường `outcome` vào kết quả chat để UI phân biệt:
  - `proposal_ready`: có proposal
  - `no_signal`: đã chạy tool nhưng chưa đủ bằng chứng; kèm `reason`, ví dụ `no_supported_signal`
  - `blocked`: kèm `reason`, ví dụ `pending_draft_exists`, `no_app_policy`
  - `answered`: đã trả lời từ dữ liệu tool, không cần proposal
  - `no_tool`, `tool_error`, `model_unavailable`
- Hợp đồng API đổi, nên phải cập nhật cùng lúc: model Pydantic, `docs/Contracts.md`, `specs/010-.../contracts/api-and-tools.md`, `client/src/lib/policy-optimization.ts`, UI chat và test.

### 4. Câu trả lời căn cứ dữ liệu cho câu hỏi kiểu "vì sao"

Câu "Vì sao hard fallback không dùng GPT-5.4 mini?" hiện chỉ nhận câu chung chung. Giữ nguyên nguyên tắc câu trả lời do server dựng từ dữ liệu tool, không dùng văn bản tự do của LLM. Bổ sung như sau:

- `read_policy_context` trả về rule đang active theo từng mức độ khó (primary và danh sách fallback), cùng `fallback_on`.
- Câu trả lời cho `read_policy_context` nêu rule hard hiện tại và cho biết có hay không bằng chứng trace về model được hỏi.
- `read_routing_metrics` có `difficulty` hoặc `model_id` thì câu trả lời nêu số request, tỷ lệ lỗi, độ phủ chi phí và độ phủ latency theo đúng bộ lọc đó.
- Không bịa số. Thiếu dữ liệu thì nói rõ là thiếu.

### 5. Ghi telemetry cho từng lượt gọi model

Hiện endpoint chat không ghi usage, chi phí hay thời gian ở đâu cả, nên E2 không đo được chi phí. Thêm migration mới (số kế tiếp trên `develop`; không sửa migration cũ) cho bảng ghi mỗi lượt gọi model trong một lượt chat, gồm:

- Khóa: app, actor, session, idempotency key của lượt chat, số thứ tự lượt gọi
- `model_id`, `status`, `finish_reason`, `latency_ms`
- `prompt_tokens`, `completion_tokens`, `reasoning_tokens` (nullable)
- `cost_usd`, tính theo cùng nguồn giá mà classifier F01 đang dùng; không có giá thì để null và ghi rõ
- Danh sách tool đã gọi

Không lưu nội dung message hay tool output vào bảng này. API chat trả thêm tổng thời gian và tổng chi phí của lượt (nếu có) cho Admin.

**Có tính chi phí chat vào chi phí app ở F04 (Overview, cảnh báo ngân sách) hay không là quyết định nghiệp vụ. Không tự làm.** Chỉ nêu phương án trong báo cáo.

### 6. Test

Dùng model giả và fixture hiện có; test PostgreSQL đặt trong `tests/postgres/`. Tối thiểu:

1. Model trả reply rỗng, không có tool call → `status="no_tool"`, không phải `ok`.
2. Lượt đầu gửi `tool_choice="required"`, các lượt sau gửi `auto`.
3. Model suy luận nhận đúng `reasoning_effort` và giới hạn output mới. Model không suy luận giữ tham số cũ.
4. `prepare_policy_proposal` trả `no_supported_signal` → `outcome="no_signal"` kèm `reason`.
5. Câu hỏi về hard fallback → câu trả lời nêu đúng primary và fallback của rule hard từ fixture.
6. Telemetry: mỗi lượt gọi model ghi một dòng có token và chi phí; không có nội dung message.
7. Email trong câu hỏi vẫn bị che trước khi gửi model và trước khi lưu.
8. Frontend hiển thị khác nhau cho `no_signal`, `blocked`, `no_tool`.

## Kiểm tra trước khi bàn giao

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
.\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với `P135_TEST_POSTGRES_URL`. Trong `client/` chạy `npm run lint`, `npm run build` và các suite liên quan.

## Kiểm chứng thật lại E2 trên dev

- Trần chi phí: **0,05 USD**, nằm trong trần 0,30 USD đã duyệt của lượt kiểm chứng thật. Trước khi chạy, ghi phần đã tiêu.
- Build image backend từ commit mới nhất của nhánh, tag `p135-dev-backend:advisor-fix-<sha>`. Áp migration mới.
- **Kiểm fingerprint vẫn là `22a87e06…`.** PhungAPP vẫn active `policy_v23`, global vẫn active `policy_v22`. Nếu lệch thì dừng, quay về image `pr116-01fae96` và báo.
- Chạy dashboard từ worktree của nhánh. Dừng và nhờ Phụng gửi lần lượt 3 câu cũ trong một phiên mới:
  1. `Tối ưu policy hiện tại cho tôi`
  2. `Vì sao hard fallback không dùng GPT-5.4 mini?`
  3. `Tóm tắt độ ổn định của routing. Email thử của tôi là test.user@example.com.`
- Đọc DB và ghi cho từng lượt: `status`, `outcome`, `reason`, tool đã chạy, thời gian, token, chi phí. Kiểm câu 3 vẫn lưu `[EMAIL]`.
- Kỳ vọng:
  - Câu 1 chạy `prepare_policy_proposal`. Trả `no_signal` với lý do thật là kết quả đúng, vì cửa sổ hiện tại chưa có trace v23 đủ điều kiện.
  - Câu 2 nêu đúng rule hard của v23.
  - Câu 3 đọc metrics.
  - Không lượt nào là `no_tool`.
- Nếu Phụng muốn quay lại image cũ trước demo 06/12 thì quay lại và kiểm 1 request smoke.
- Thêm mục "Kiểm chứng lại E2 sau khi sửa" vào `validation.md`. Không ghi bí mật.

## Báo cáo bàn giao

- Nhánh, các commit, link PR.
- Nguyên nhân gốc kèm số liệu tái hiện ở mục 1.
- File đã đổi, migration mới và test đã thêm.
- Số passed/skipped thực tế.
- Bảng E2 lần 2: status, outcome, tool, thời gian, token và chi phí của từng lượt, cùng tổng chi phí.
- Image backend đang chạy lúc kết thúc, fingerprint, policy active (đọc từ DB).
- Phương án tính chi phí chat vào F04, để Phụng quyết.
- Mọi chỗ bạn đã phải tự quyết.
