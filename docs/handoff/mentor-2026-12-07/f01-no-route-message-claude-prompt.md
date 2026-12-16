# Prompt giao Claude Code: lỗi `NO_ROUTE` nêu được lý do và cách sửa (F01)

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh.

**Thứ tự:** đây là PR thứ 2 trong chuỗi F01. Chỉ bắt đầu sau khi PR "che PII trước khi gửi sang Jev" (nhánh `fix/f01-jev-pii-mask`) đã merge vào `develop`, vì cả hai cùng sửa `src/gateway/smart_routing/router.py`. Nếu PR đó chưa merge thì dừng và báo.

Mentor test live 07/12 ghi lỗi P2: hai app demo trả `"No registered model satisfies the request and application policy constraints."`, bằng tiếng Anh, không có mã request, không nói vì sao và phải sửa gì. Bạn là người triển khai: sửa code, viết test, sửa tài liệu và mở một PR vào `develop`.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md` và `client/AGENTS.md`. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c fix/f01-no-route-message origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree bằng `git worktree add .worktrees/f01-no-route-message -b fix/f01-no-route-message origin/develop`. Trên Windows, không tạo junction `.venv` hay `client\node_modules` trong worktree.
3. Nếu trên GitHub có PR mở khác đang sửa `src/gateway/smart_routing/`, `src/gateway/service.py` hoặc `client/src/components/RoutingDecisionPanel.tsx`, nêu ra trước khi sửa.

## Bối cảnh

Số dòng theo `origin/develop` tại `9de804d`; sau khi PR che PII merge, tìm lại theo tên hàm.

- `SmartRouter.route` (`src/gateway/smart_routing/router.py:110`) ném `NoEligibleModelError` kèm `excluded_models` khi không còn ứng viên. Mỗi phần tử là `ExcludedCandidate(model_id, reason)` (`contracts.py:147`).
- Có 16 mã lý do, sinh ở `_check_hard_constraints` trong `candidate_filter.py`: `model_disabled_or_unavailable`, `blocked_by_guardrail_policy`, `provider_circuit_open`, `provider_not_bound`, `model_not_bound`, `external_egress_denied`, `not_in_allowed_models`, `not_in_allowed_providers`, `vision_not_supported`, `audio_not_supported`, `text_not_supported`, `function_calling_not_supported`, `structured_output_not_supported`, `context_window_exceeded`, `max_output_tokens_exceeded`, `estimated_cost_exceeds_budget`.
- `Gateway.route` (`src/gateway/service.py:349`) bắt lỗi này và ném `RoutingError(503, "NO_ROUTE", str(exc), request_id=request_id)`. Danh sách `excluded_models` bị bỏ.
- `RoutingError` (`src/applications/playground.py:13`) chưa có trường `details`. Envelope lỗi (`src/core/errors.py`, `error_response`) đã có `error.details` và `request_id`, hiện `details` luôn là `null` cho lỗi định tuyến.
- Playground (`client/src/app/(dashboard)/playground/page.tsx:185`) chỉ in `turn.error` là chuỗi thô qua `ErrorNote`. `ApiClientError` (`client/src/lib/f02Api.ts`) đã mang `code`, `requestId` và `details` nhưng trang không dùng.
- Khi định tuyến thành công, `RoutingDecisionPanel.tsx` có mục "Ứng viên bị loại" in thẳng `item.model_id` và `item.reason` dạng mã thô. Mentor cũng ghi nhận điểm này.

## Việc cần làm

### 1. Backend: đưa lý do vào `error.details`

- Thêm `details` tùy chọn vào `RoutingError` và truyền tới `error_response` ở cả `src/gateway/api.py` (`/v1/chat/completions`) lẫn `src/applications/api.py` (Playground).
- Với `NO_ROUTE` do không còn ứng viên, `details` gồm:
  - `reason`: `"NO_ELIGIBLE_MODEL"`.
  - `excluded_reasons`: đếm theo mã lý do, ví dụ `{"external_egress_denied": 3, "provider_circuit_open": 1}`.
  - Riêng lời gọi từ dashboard (`caller.source == "dashboard"`): thêm `excluded_models` là danh sách `{model_id, reason}`. Đây là dữ liệu mà panel đã hiển thị cho người dùng dashboard khi định tuyến thành công.
- Lời gọi qua Gateway key (`/v1`) chỉ nhận phần đếm, không nhận danh sách model: danh sách có thể chứa model nằm ngoài phạm vi của app.
- `error.message` vẫn bằng tiếng Anh như mọi lỗi khác của `/v1`, nhưng cụ thể hơn, ví dụ `"No eligible model: 3 excluded by external_egress_denied, 1 by provider_circuit_open"`. Không đưa nội dung prompt vào thông điệp.
- Mã HTTP `503`, `error.code = "NO_ROUTE"` và header `x-request-id` giữ nguyên.
- Các nguồn `NO_ROUTE` khác (chưa có policy active, policy không khớp app, gateway chưa cấu hình) giữ nguyên hành vi, `details` vẫn `null`.

### 2. Dashboard: hiển thị bằng tiếng Việt, có việc cần làm

- Thêm một bảng ánh xạ ở `client/src/lib/` từ 16 mã lý do sang nhãn và hướng xử lý, dùng `tr(vi, en)` như phần còn lại của client. Ví dụ `external_egress_denied` → "App chưa được phép gửi dữ liệu ra provider ngoài. Platform Admin bật quyền egress cho app ở Applications & Keys." Mã lạ thì hiện nguyên mã kèm câu chung.
- Playground: khi lỗi có `code === "NO_ROUTE"` và `details.reason === "NO_ELIGIBLE_MODEL"`, hiện tiêu đề tiếng Việt, danh sách lý do (gộp theo mã, kèm số model; nếu có `excluded_models` thì hiện tên model bằng component `ModelName`), và mã request để tra cứu. `NO_ROUTE` không có `details` thì hiện một câu tiếng Việt chung kèm mã request.
- `RoutingDecisionPanel.tsx`, mục "Ứng viên bị loại": dùng cùng bảng ánh xạ và `ModelName` thay cho mã thô.
- Làm theo quy trình duyệt UI trong `client/AGENTS.md`.

### 3. Phạm vi không đổi

- Không đổi logic lọc ứng viên, không đổi danh sách mã lý do.
- Không thêm ghi trace cho `NO_ROUTE`. Nếu thấy request `NO_ROUTE` hiện không được lưu trace, chỉ ghi nhận trong báo cáo.
- Không ẩn app khỏi danh sách Playground và không sửa dữ liệu app trên bản live.
- Không sửa dòng "Lý do chọn" hay thông báo fallback: đó là PR thứ 3.

### 4. Tài liệu

- `docs/Contracts.md`: mô tả `error.details` của `NO_ROUTE` cho `/v1` và cho Playground.
- `specs/002-f01-prompt-routing/spec.md`: một hoặc hai câu, gắn mã F01.

## Test

Viết test trước, xác nhận đỏ, rồi mới sửa code.

Backend:

- `SmartRouter`: mở rộng `test_single_candidate_bypass_and_no_eligible_error` trong `tests/test_services/test_smart_routing.py` để kiểm `excluded_models` đủ mã lý do cho từng model.
- `/v1/chat/completions`, 0 model hợp lệ → `503`, `error.code == "NO_ROUTE"`, `details.reason == "NO_ELIGIBLE_MODEL"`, `details.excluded_reasons` đúng số đếm, **không** có `excluded_models`, có `x-request-id`, không lượt gọi provider hay Jev nào.
- Playground, cùng tình huống → có thêm `details.excluded_models`.
- `NO_ROUTE` do chưa có policy active → `details` là `null` (hồi quy).
- Thông điệp lỗi không chứa nội dung prompt.
- Test khóa danh sách: tập mã lý do mà `candidate_filter.py` có thể trả phải trùng với tập mã bảng ánh xạ client biết (đọc file client từ test Python, hoặc xuất danh sách ra một nơi dùng chung). Mục đích là thêm mã mới ở backend mà quên client thì test đỏ.

Client (theo mẫu `client/tests/request-cost.test.mjs` hoặc `policy-editor.test.mjs`):

- Mỗi mã trong 16 mã có nhãn tiếng Việt và tiếng Anh khác rỗng.
- Mã lạ → hiện nguyên mã kèm câu chung, không vỡ giao diện.
- Render khối lỗi `NO_ROUTE` có `excluded_models` → thấy nhãn tiếng Việt và mã request.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`):

```
python -m pytest tests/test_services/test_smart_routing.py tests/test_api -v --tb=short
python -m pytest tests/ -v --tb=short
python scripts/check_local.py
```

- `check_local.py` chạy cả lint, build và test của `client/`. Lần đầu trên máy, chạy `python scripts/check_local.py --infra` để bật PostgreSQL/Redis và tạo database test (xem `CONTRIBUTING.md`).
- Mở Playground ở local, tạo tình huống 0 model hợp lệ (ví dụ app chưa bật egress với policy chỉ có model ngoài) và chụp ảnh khối lỗi mới để đính vào PR.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`, gồm backend, client, test và tài liệu.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: lỗi mentor nêu, hình dạng `error.details` mới, ảnh chụp trước và sau, danh sách test, kết quả các lệnh kiểm tra.
- GitHub Actions của repo hiện không chạy (tài khoản chưa bật billing), nên không có CI kiểm PR này. Kết quả `scripts/check_local.py` trên máy bạn là cổng kiểm duy nhất: test PostgreSQL phải chạy thật, không skip, và dán nguyên phần tóm tắt cuối của lệnh vào mô tả PR. Nếu có bước không chạy được, nêu ở đầu mô tả PR để người review chạy lại trước khi merge. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR, không tìm cách sửa nó.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Hình dạng cuối cùng của `error.details` cho `/v1` và cho Playground.
- Số passed, skipped, failed thực tế của từng lệnh.
- Cách test khóa danh sách mã lý do giữa backend và client.
- Request `NO_ROUTE` hiện có được lưu trace không.
- Mọi chỗ bạn phải tự quyết.
