# F03 — Mô hình dữ liệu

[Database Design G1](../../docs/Database_Design.md#f01f03--catalog-giá-và-phiên-bản-policy) và [migration 001](../../migrations/001_f02_f03.sql) mô tả cột và kiểu dữ liệu nền.

| Đối tượng | Quy tắc tích hợp |
| --- | --- |
| Provider | Tên duy nhất, `kind` là `internal` hoặc `external`, trạng thái `active` hoặc `disabled`. `secret_ref` trỏ tới cấu hình server, không chứa key thô. |
| Model | `UNIQUE(provider_id, model_name)`. `context_limit` nullable, lớn hơn 0 khi có giá trị. Model tắt hoặc provider không khả dụng bị loại khỏi routing. |
| Model price | `UNIQUE(model_id, effective_from)`. Giá input/output là Decimal hữu hạn và không âm, đơn vị USD/triệu token, có thể null trong DB. Mức mới có hiệu lực tại `effective_from` UTC. Giữ `model_price_id` khi ghi attempt. |
| Policy và version | `routing_policies.id` định danh chuỗi. `routing_policy_versions.version` là PK của snapshot, `seq` duy nhất và > 0. Mỗi lần sửa lưu version mới, giữ phiên bản đã dùng cho trace/eval. |
| Snapshot hiệu lực | Chứa app scope đã resolve, ID/version/hash cấu hình và các revision cần thiết cho F01/F05. Định danh revision và bảng giá đã ghim theo hợp đồng hai bên xác nhận. |
| Active và activation/audit | Ràng buộc duy nhất theo phạm vi đã chốt. Lịch sử ghi Admin, thời điểm, version trước/sau, hành động và run ID. Active, activation và audit cùng giao dịch. |

FK giữ lịch sử app/model/policy và giá theo [migration 002](../../migrations/002_f04_traces.sql). Tắt hoặc thu hồi bằng cập nhật trạng thái theo domain.
