# F03 — Hợp đồng tích hợp cần bàn giao

[System Contracts G1](../../../docs/Contracts.md) mô tả API hiện hành. Bảng này ghi yêu cầu bàn giao để các bên xác nhận.

| Bên dùng | Dữ liệu và hành vi |
| --- | --- |
| F02 và Client | Dùng phiên F02. Admin quản lý catalog/policy, validate, xem lịch sử và xác nhận kích hoạt. Engineer chỉ nhận thông tin được phép theo app đã resolve. |
| F01 | Nhận snapshot active đã resolve cho đúng app và ghim suốt request. Snapshot có ID/version, model/rule/fallback, constraints và egress. App ngoài scope hoặc thiếu policy hợp lệ bị chặn trước dispatch. |
| F04 | Chọn giá theo model và `dispatched_at` UTC, giữ ID bản giá của attempt. Tại đúng mốc dùng giá mới, thiếu giá hoặc usage giữ `null`. |
| F05 | Candidate lookup theo policy ID/version, cùng baseline Fixed Model và app IDs hợp lệ. Ghim model/provider revision, classifier/router, prompt/template, sampling/retry, safety/PII và lịch sử giá cho classifier/fallback. `config_hash` F03 là một đầu vào để thống nhất với `candidate_snapshot_hash` F05. |

Activation và rollback giữ request HTTP `{version, evaluation_run_id, confirm}`. Backend dựng `expected_binding`, kiểm tra đúng revision, scope, cấu hình, dataset held-out, rubric và criteria. Kiểm tra lại hiệu lực và revoke trong giao dịch đổi active. [Contract gate F05](../../006-f05-evaluation-optimization/contracts/integration.md#f05--f03-gate-evidence)

Mốc local dùng một app thử và cấu hình riêng để F01 gọi provider. Điều kiện production theo [spec F03](../spec.md) và quy tắc evidence F05.
