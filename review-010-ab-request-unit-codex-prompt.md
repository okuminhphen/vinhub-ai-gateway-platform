# Prompt giao Codex — A/B live chia theo từng request

## Bối cảnh

A/B định tuyến ở chế độ live hiện chỉ chia theo Gateway key. Mỗi nhánh cần ít nhất `min_samples_per_arm` key (mặc định 30), nên chia 50/50 cần 60 key và chia 10% sang B cần 300 key. App thật thường chỉ có 1–3 key, vì vậy A/B live gần như không dùng được và không demo được. Chế độ fixture chia theo request nhưng chỉ chạy khi `APP_ENV=test`.

**Mục tiêu:** cho phép A/B live chia theo từng request với app đã opt-in. Admin chọn đơn vị chia khi tạo thử nghiệm. Đơn vị `gateway_key` và mọi bảo đảm hiện có giữ nguyên.

## Nhánh làm việc

- Nếu PR #116 (`codex/app-policy-recommendations`) **chưa merge**: làm trên chính nhánh đó, thêm commit mới.
- Nếu PR #116 **đã merge**: tạo nhánh `codex/ab-live-request-unit` từ `origin/develop` mới nhất và mở PR mới vào `develop`.

Không force push, không push `develop`, không merge PR. Đọc `AGENTS.md`, `CLAUDE.md`, [spec 010](specs/010-app-policy-optimization/spec.md) trước khi sửa.

## Việc cần làm

### 1. Model và validate (`src/models/routing_experiments.py`)

- `check_population` chấp nhận hai đơn vị ở chế độ live:
  - `assignment_unit="gateway_key"`: giữ nguyên, bắt buộc có `eligible_key_ids`.
  - `assignment_unit="request"`: `eligible_key_ids` là tùy chọn. Danh sách rỗng nghĩa là mọi Gateway key đang hiệu lực của app đều tham gia. Nếu có danh sách, chỉ các key đó tham gia.
- Chế độ fixture giữ nguyên: chỉ dùng `request` và không có danh sách key.

### 2. Kiểm tra số mẫu (`src/services/routing_experiments.py`)

- `check_live_population` chỉ áp dụng khi `assignment_unit == "gateway_key"`.
- Với đơn vị `request`, không chặn theo số key. Đủ mẫu hay không do báo cáo quyết định (`insufficient_units` đếm theo request).
- Ở `decide_experiment` (start), bước kiểm tra key hợp lệ chạy khi danh sách khác rỗng. Danh sách rỗng thì bỏ qua bước này, nhưng vẫn yêu cầu app opt-in trong `F05_ROUTING_EXPERIMENT_LIVE_APPS`.

### 3. Gán nhánh tại Gateway (`src/services/active_gateway.py`, `_bind_experiment`)

- Chế độ live vẫn yêu cầu `caller.source == "gateway_key"`. Request từ dashboard hoặc Playground không vào thử nghiệm, để dữ liệu so sánh chỉ gồm traffic của app.
- Kiểm key: với `gateway_key` giữ như hiện tại. Với `request`, chỉ kiểm khi `eligible_key_ids` khác rỗng.
- Đơn vị gán: `caller.key_id` khi chia theo key, `request_id` khi chia theo request.
- Các rào hiện có áp dụng như nhau cho cả hai đơn vị: opt-in, gate held-out cho B, trần chi phí, dừng khi B lỗi nhiều, bỏ qua cache, request trùng ID.

### 4. Báo cáo (`summarize_assignments`, `experiment_report`)

- Ghi rõ đơn vị đang dùng (`assignment_unit`) trong kết quả trả về.
- Với đơn vị `request`, phát hiện lệch tỷ lệ (SRM) và `insufficient_units` tính theo số request.
- Thêm cảnh báo không chặn kết luận, ví dụ `request_unit_shared_clients`, để ghi rằng cùng một client có thể nhận cả A và B.

### 5. UI (`client/src/app/(dashboard)/policies/routing-experiments.tsx`, `client/src/lib/policy-optimization.ts`)

- Ở chế độ live, thêm lựa chọn đơn vị chia, mặc định là **Theo request**. Chọn **Theo Gateway key** thì hiện ô nhập key cùng số key tối thiểu như hiện tại.
- Với **Theo request**, ô danh sách key là tùy chọn, kèm ghi chú: để trống thì mọi key của app tham gia.
- Báo cáo hiển thị đơn vị chia và cảnh báo ở mục 4.

### 6. Tài liệu

- Spec 010 (FR-010, FR-012, US5 và mục Assumptions), `docs/Contracts.md`, `specs/010-.../contracts/api-and-tools.md`.
- `specs/010-.../quickstart.md`: thêm mục **Demo A/B live theo request** ghi đủ điều kiện cần:
  - App trong `F05_ROUTING_EXPERIMENT_LIVE_APPS`.
  - Draft B chưa kích hoạt của đúng app.
  - B có lượt hồi quy held-out `live_f01_v1` đạt, đúng fingerprint, đã được duyệt.
  - Admin start thử nghiệm.
  - Gửi request bằng Gateway key, có lệnh mẫu PowerShell `Invoke-RestMethod` tới `/v1/chat/completions` với `model=auto`.
  - Mở báo cáo.
  - Ghi rõ Playground không tính vào thử nghiệm.

## Test bắt buộc

Dùng fixture hiện có và provider giả. Test PostgreSQL đặt ở `tests/postgres/`.

1. Model: live + `request` + danh sách key rỗng hợp lệ; live + `gateway_key` + danh sách rỗng vẫn bị từ chối; fixture giữ nguyên.
2. Tạo và start: live + `request` với app có 1 key không bị `EXPERIMENT_UNDERPOWERED`; live + `gateway_key` với 3 key vẫn bị chặn; app chưa opt-in bị `EXPERIMENT_OPT_IN_REQUIRED`.
3. Gateway: với 1 key và nhiều request, cả hai nhánh đều có request. Request Playground không có attribution. Danh sách key khác rỗng thì key ngoài danh sách đi A và không ghi assignment.
4. Rào an toàn với đơn vị `request`: chạm trần chi phí thì ngừng cấp B; thiếu hoặc mất gate held-out thì không cấp B.
5. Báo cáo: đủ 30 request mỗi nhánh thì có delta; thiếu thì `insufficient_units`; có cảnh báo `request_unit_shared_clients`.
6. Frontend: chọn đơn vị gửi đúng payload, ô key tùy chọn khi chia theo request.

## Kiểm tra trước khi bàn giao

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
.\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với `P135_TEST_POSTGRES_URL`. Trong `client/` chạy `npm run lint`, `npm run build` và các suite liên quan.

## Báo cáo bàn giao

- Nhánh và commit.
- File đã đổi và test đã thêm.
- Số passed/skipped thực tế.
- Kết quả chạy thử các bước demo trong quickstart trên DB cô lập với provider giả.
- Những gì chưa kiểm chứng được và mọi chỗ phải tự quyết.
