# Prompt giao Codex: bổ sung cho PR #132 sau review

Tiếp tục trong worktree `C:/Users/FPT/.codex/worktrees/f01-policy-input-limit/P-135`, nhánh `codex/f01-policy-input-limit`, trên commit `3b490db`. Không amend; mỗi mục là một commit mới. PR #132 giữ ở trạng thái draft.

## Kết quả review `3b490db`

Đạt: mặc định 32768 và 0,10 USD, chặn cứng 131072, trường `constraints.max_input_tokens`, `config_hash` không đổi khi không đặt trường mới, trần hiệu lực, giữ chỗ classifier theo input thực, `400 INPUT_TOO_LARGE`, tài liệu và spec.

Cần sửa: `client/src/app/(dashboard)/routing-policy/routing-policy-editor.tsx` (dòng 161–163) đổi từ luôn gửi `null` sang giữ nguyên giá trị đã lưu của `max_cost_per_request_usd`, `quality_floor` và `max_latency_ms`. Thay đổi này nằm ngoài prompt gốc và không có trong báo cáo bàn giao. Editor này là editor routing duy nhất còn được dùng (`policies/policy-editor.tsx` không còn nơi nào import) và không có ô nào hiển thị ba giá trị đó. Hệ quả là một policy có thể mang trần chi phí hoặc ngưỡng chất lượng mà Admin không thấy và không sửa được.

Hướng xử lý đã chốt: không quay lại cách ghi `null` âm thầm, mà cho Admin thấy và sửa được trần chi phí và trần độ trễ.

## 1. Hiện và cho sửa trần chi phí, trần độ trễ

Thêm hai ô vào `RoutingPolicyEditor`, cùng nhóm với ô "Trần input (byte)":

| Ô | Trường | Trần server lấy từ `runtime_limits` |
| --- | --- | --- |
| Trần chi phí (USD/request) | `constraints.max_cost_per_request_usd` | `max_cost_usd` |
| Trần độ trễ (ms) | `constraints.max_latency_ms` | `request_timeout_ms` |

Hành vi, giống ô trần input:

- Bỏ trống nghĩa là dùng trần server và lưu `null`. Placeholder hiện giá trị server.
- Policy mới để trống cả hai ô. Không điền sẵn giá trị server: nếu lưu cứng giá trị server lúc tạo thì sau này nâng trần server policy vẫn bị kẹt ở mức cũ. Vì vậy không dùng lại `initialConstraintFields` cho policy mới.
- Sửa policy thì hiện giá trị đã lưu. Nhân bản thì lấy giá trị của policy nguồn.
- Trần chi phí là số thập phân lớn hơn 0; trần độ trễ là số nguyên lớn hơn 0. Giá trị mới không được vượt trần server. Giá trị đã lưu vượt trần server hiện tại được giữ khi không sửa, vì runtime vẫn lấy mức nhỏ hơn.
- Dòng chú thích dưới ô trần chi phí: trần thấp có thể khiến prompt dài bỏ qua model đắt hoặc không còn tuyến.
- Đặt logic kiểm tra và dựng `constraints` vào `client/src/lib/policyEditor.ts`, không viết lặp trong component.

## 2. Ngưỡng chất lượng

- Editor routing gửi `quality_floor: null` khi lưu, như hành vi trên `develop`. Policy Jev chưa có nguồn chất lượng; giá trị khác `null` làm validate báo `QUALITY_SOURCE_UNAVAILABLE` và gateway không định tuyến (`constraints.quality_floor is None` trong `plan_snapshot`).
- Nếu policy đang sửa hoặc policy nguồn khi nhân bản có `quality_floor` khác `null`, hiện một dòng thông báo rằng ngưỡng này sẽ bị gỡ khi lưu.

## 3. Test

Cập nhật `client/tests/policy-editor.test.mjs`:

- Policy mới: cả ba ô trống và `constraints` lưu ra có ba giá trị `null`.
- Sửa policy có trần chi phí 0,01 và trần độ trễ 5000: ô hiện đúng giá trị; lưu không đổi gì thì giá trị giữ nguyên.
- Xóa trắng ô trần chi phí rồi lưu thì gửi `null`.
- Nhập trần chi phí cao hơn `max_cost_usd` hoặc trần độ trễ cao hơn `request_timeout_ms` thì báo lỗi và không lưu.
- Giá trị đã lưu vượt trần server hiện tại, không sửa, vẫn lưu được.
- `quality_floor` đang lưu 0,85 thì lưu ra `null`.
- Trần input vẫn được giữ trong mọi ca trên.

Không cần đổi backend. Nếu phải đổi, thêm test API tương ứng và nêu trong báo cáo.

## 4. Tài liệu

- `specs/004-f03-model-routing-policy/spec.md`: sửa dòng F03/F01 vừa thêm để nói editor hiện ba trần (input, chi phí, độ trễ), bỏ trống thì kế thừa server, và gỡ `quality_floor` khi lưu.
- Không xóa `client/src/app/(dashboard)/policies/policy-editor.tsx` trong PR này. Chỉ ghi vào báo cáo là file không còn được dùng.

## 5. Duyệt giao diện

Làm theo `client/AGENTS.md`. Trước khi commit phần giao diện, gửi ảnh preview editor ở 1440 px và 390 px, gồm trạng thái trống, trạng thái có giá trị đã lưu và trạng thái lỗi, rồi chờ người phụ trách duyệt.

## Kiểm tra trước khi bàn giao

Trong `client/`:

```powershell
npm run lint
npm run build
npm run test:routes
```

Push lên nhánh hiện tại sau khi giao diện được duyệt. Điều kiện push như lần trước: tập ca fail của backend phải đúng bốn ca đã biết trên `develop`, ruff chỉ còn lỗi I001 ở `src/main.py`, có ca fail khác thì dừng và báo. Không force push, không push `develop`, không merge, không dùng `--no-verify`.

## Báo cáo bàn giao

- Danh sách commit mới.
- Kết quả ba lệnh `npm`.
- Ảnh preview đã duyệt.
- Xác nhận backend không đổi, hoặc danh sách thay đổi và test nếu có.
- Mọi chỗ bạn phải tự quyết.
