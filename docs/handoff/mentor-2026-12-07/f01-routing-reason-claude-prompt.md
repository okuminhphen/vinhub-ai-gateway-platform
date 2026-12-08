# Prompt giao Claude Code: "Lý do chọn" đọc được và báo rõ khi câu trả lời đến từ model dự phòng (F01, F04)

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh.

**Thứ tự:** đây là PR thứ 3 trong chuỗi F01. Chỉ bắt đầu sau khi PR `fix/f01-no-route-message` đã merge vào `develop`, vì cả hai cùng sửa `client/src/components/RoutingDecisionPanel.tsx` và `src/services/gateway.py`. Nếu PR đó chưa merge thì dừng và báo.

Mentor test live 07/12 ghi hai điểm:

- "Lý do chọn" chỉ hiện `Dynamic Jev smart routing`, người dùng không hiểu vì sao model đó được chọn.
- Khi provider của model ưu tiên hết quota, câu khó được trả lời bằng model dự phòng rẻ nhất mà Playground chỉ hiện một nhãn nhỏ "Fallback" (lỗi P1: "câu khó bị hạ cấp âm thầm").

Bạn là người triển khai: sửa code, viết test, sửa tài liệu và mở một PR vào `develop`.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md` và `client/AGENTS.md`. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c fix/f01-routing-reason origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree bằng `git worktree add .worktrees/f01-routing-reason -b fix/f01-routing-reason origin/develop`. Trên Windows, không tạo junction `.venv` hay `client\node_modules` trong worktree.
3. Nếu trên GitHub có PR mở khác đang sửa `RoutingDecisionPanel.tsx`, `client/src/app/requests/trace-detail.tsx` hoặc `Gateway._completion`, nêu ra trước khi sửa.

## Bối cảnh

Số dòng theo `origin/develop` tại `9de804d`; tìm lại theo tên nếu đã lệch.

- `RoutingMetadata.reason` (`src/models/observability.py:83`) là `Literal` gồm 9 chuỗi tiếng Anh cố định, có ghi chú "Only known, pre-reviewed text may enter this field". Giá trị này được lưu vào cột `routing_reason` của PostgreSQL. Ba chuỗi của đường Jev gán ở `Gateway._record_trace` (`src/services/gateway.py`, biến `reason_by_source`): `Dynamic Jev smart routing`, `Single eligible model (Jev bypassed)`, `Deterministic policy fallback`.
- Dữ liệu có cấu trúc đã sẵn: `trace.routing_decision` chứa `strategy`, `decision.source`, `decision.selection_probability`, `decision.candidate_count`, `decision_reasons`, `excluded_models`. Dashboard nhận qua `gateway_metadata.routing_decision` (`Gateway._completion`).
- `RoutingDecisionPanel.tsx:42` in thẳng `meta.routing_reason`. Khi `meta.fallback_used`, panel chỉ hiện nhãn "Fallback" và `model ưu tiên → model trả kết quả`, không có lý do.
- `gateway_metadata.call_costs.generation` hiện chỉ gồm `status` và `estimated_cost_usd` của từng lượt (`_completion` dùng `include={"status", "estimated_cost_usd"}`). `RequestAttempt` đã có sẵn `model_id` và `error_code` nhưng chưa trả về, nên client không biết lượt nào lỗi vì gì.
- `client/src/app/requests/trace-detail.tsx:95` cũng in thẳng `routing?.reason`. Trang này đã có dữ liệu từng lượt gọi kèm mã lỗi.
- Phần đầu panel có ghi chú "Chỉ hiển thị dữ liệu backend trả về — không tự suy ra routing ở frontend". Việc này chỉ trình bày lại dữ liệu backend đã trả, không suy diễn thêm.

## Việc cần làm

### 1. Backend: trả đủ dữ liệu từng lượt cho dashboard

- Trong `Gateway._completion`, thêm `model_id` và `error_code` vào mỗi phần tử của `call_costs.generation` (và `classifier` nếu cùng kiểu). Chỉ áp dụng cho nhánh `dashboard=True`.
- Phản hồi `/v1/chat/completions` cho Gateway key không đổi.
- Không đổi các chuỗi trong `Literal` của `RoutingMetadata.reason`, không đổi giá trị lưu trong DB, không thêm migration. Trace cũ phải đọc được như trước.

### 2. Client: câu lý do đọc được

Viết một hàm thuần ở `client/src/lib/` nhận `GatewayMetadata` (hoặc trace) và trả câu hiển thị qua `tr(vi, en)`. Hàm chỉ ghép các trường backend đã trả:

- `decision.source === "jev"`: nêu Jev chọn model nào, xác suất bao nhiêu phần trăm, trong bao nhiêu ứng viên hợp lệ và theo chiến lược nào. Ví dụ: "Jev chọn Gemini 3.5 Flash-Lite với xác suất 85% trong 6 model hợp lệ, theo chiến lược cân bằng."
- `single_candidate`: "Chỉ một model đạt mọi ràng buộc của app nên không cần gọi Jev."
- `deterministic_fallback`: "Jev không khả dụng hoặc trả kết quả không hợp lệ. Gateway chọn theo xếp hạng chi phí và độ trễ của policy."
- Sáu chuỗi cũ (classifier, rubric, model chỉ định…): ánh xạ sang tiếng Việt tương ứng.
- Chuỗi lạ hoặc thiếu dữ liệu: hiện nguyên giá trị backend trả, không đoán.
- Nhãn chiến lược (`balanced`, `cost_optimized`, `quality_optimized`, `latency_optimized`, `custom`) cũng có bản tiếng Việt.
- Không so sánh giá giữa các model và không nhận định "câu dễ/câu khó": backend không trả các dữ liệu đó.

Dùng hàm này ở cả `RoutingDecisionPanel.tsx` (mục "Lý do chọn") và `trace-detail.tsx` (dòng "Lý do định tuyến").

### 3. Client: báo rõ khi câu trả lời đến từ model dự phòng

Khi `fallback_used` là `true`:

- Trong panel, thay khối nhãn "Fallback" bằng một khối cảnh báo liệt kê chuỗi lượt gọi theo thứ tự: tên model (component `ModelName`), kết quả, và lý do lỗi bằng tiếng Việt. Ví dụ: "qwen3.8-27b: bị giới hạn tần suất → gpt-5-mini: bị giới hạn tần suất → gemini-3.5-flash-lite: thành công".
- Ngay dưới câu trả lời trong khung chat của Playground, thêm một dòng cảnh báo: model ưu tiên là gì, vì sao không dùng được, và câu trả lời này đến từ model nào.
- Tìm xem client đã có bảng nhãn cho mã lỗi lượt gọi chưa (xem `client/src/lib/observability.ts` và trang Requests). Có thì dùng lại, chưa có thì thêm cho các mã trong danh sách đó. Mã lạ hiện nguyên mã.
- Dữ liệu cũ không có `model_id`/`error_code` trong `call_costs` thì quay về cách hiển thị hiện tại, không vỡ giao diện.

Làm theo quy trình duyệt UI trong `client/AGENTS.md`.

### 4. Phạm vi không đổi

- Không đổi logic chọn model, thứ tự fallback hay điều kiện fallback.
- Không sửa thông báo `NO_ROUTE` và mục "Ứng viên bị loại" (PR thứ 2 đã làm).
- Không sửa định dạng ngày giờ ở các màn khác.

### 5. Tài liệu

- `docs/Contracts.md`: cập nhật hình dạng `gateway_metadata.call_costs` của Playground.
- `specs/005-f04-observability-monitoring/spec.md` hoặc `specs/002-f01-prompt-routing/spec.md`: một hoặc hai câu về yêu cầu hiển thị lý do và fallback, gắn mã F01/F04.

## Test

Viết test trước, xác nhận đỏ, rồi mới sửa code.

Backend:

- Playground, provider đầu lỗi rồi fallback thành công → `call_costs.generation` có đủ `model_id`, `status`, `error_code` cho từng lượt, đúng thứ tự.
- Playground, không fallback → một lượt, `error_code` là `null`.
- `/v1/chat/completions` cùng tình huống fallback → phản hồi không có `call_costs` (hồi quy).
- Trace cũ có `routing_reason` thuộc 6 chuỗi cũ vẫn đọc được qua API trace.

Client (theo mẫu `client/tests/request-cost.test.mjs`):

- Hàm lý do: ba nguồn Jev, một chuỗi cũ, một chuỗi lạ, và trường hợp thiếu `selection_probability`.
- Render panel với `fallback_used: true` và hai lượt lỗi → thấy đủ ba tên model và nhãn lỗi tiếng Việt.
- Render panel với `call_costs` kiểu cũ (không có `model_id`) → không lỗi, vẫn hiện nhãn Fallback.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`):

```
python -m pytest tests/test_api tests/test_services/test_smart_routing.py -v --tb=short
python -m pytest tests/ -v --tb=short
python scripts/check_local.py
```

- `check_local.py` chạy cả lint, build và test của `client/`. Lần đầu trên máy, chạy `python scripts/check_local.py --infra` (xem `CONTRIBUTING.md`).
- Chạy app local, gửi một prompt thành công và dựng một tình huống fallback bằng provider giả hoặc cơ chế giả lập lỗi sẵn có của repo (không tiêu quota provider thật). Chụp ảnh panel và khung chat trước và sau để đính vào PR.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`, gồm backend, client, test và tài liệu.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: hai điểm mentor nêu, thay đổi ở `call_costs`, ảnh chụp trước và sau, danh sách test, kết quả các lệnh kiểm tra.
- GitHub Actions của repo hiện không chạy (tài khoản chưa bật billing), nên không có CI kiểm PR này. Kết quả `scripts/check_local.py` trên máy bạn là cổng kiểm duy nhất: test PostgreSQL phải chạy thật, không skip, và dán nguyên phần tóm tắt cuối của lệnh vào mô tả PR. Nếu có bước không chạy được, nêu ở đầu mô tả PR để người review chạy lại trước khi merge. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR, không tìm cách sửa nó.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Các câu lý do cuối cùng cho từng nguồn (tiếng Việt và tiếng Anh).
- Số passed, skipped, failed thực tế của từng lệnh.
- Bảng nhãn mã lỗi: dùng lại hay thêm mới, và ở file nào.
- Cách dựng tình huống fallback khi kiểm tra tay.
- Mọi chỗ bạn phải tự quyết.
