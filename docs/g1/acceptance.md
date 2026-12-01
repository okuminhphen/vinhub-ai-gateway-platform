# Kịch bản nghiệm thu AIP-01 · G1

Đối chiếu ba luồng trong [PRD §8](PRD.md#8-điều-kiện-hoàn-thành-g1). Kết quả API dưới đây dùng FastAPI trên `127.0.0.1:8017` từ `python -m tests.fixtures.g1_integration_preview --scenario pass`, với provider và policy fixture. Request ID của lượt demo thuộc store trong bộ nhớ. Bằng chứng live lịch sử có nguồn ghi riêng. Giữ ảnh, status, request ID và run ID trong biên bản. Che token, key và nội dung nhạy cảm trước khi lưu bằng chứng.

## Luồng 1 · Engineer tích hợp app

| Thao tác | Vai trò | Kết quả mong đợi | Bằng chứng cần lưu | Trạng thái |
| --- | --- | --- | --- | --- |
| Đăng nhập dashboard, kiểm scope app trong Applications & Keys. | AI Engineer | Phiên hợp lệ và chỉ thấy app được cấp. | Ảnh danh sách app, vai trò và status đăng nhập. | API đăng nhập fixture 200. Phiên trình duyệt hai vai trò trên stack đích chờ. |
| Tạo app demo và key, gửi `GET /v1/models` rồi `POST /v1/chat/completions` với `model=auto`. | AI Engineer | Tạo app/key trả 201, hoàn tất request 200 và có request ID. | Mã app và key dạng metadata, request ID, status. | API fixture đạt. `req_bf57420799904f6192d23de9c8c4cf53`. API live lịch sử [MAN-02](../../eval/results/manual-evidence.md). |
| Gửi prompt tổng hợp từ Playground, mở View Trace và so mã request. | AI Engineer | Response và trace có cùng ID, app và model. | Ảnh Playground và Trace, request ID. | API fixture đạt. `req_856ea6ec76c048799f56cb8667abaedd`. Demo live trước có [MAN-01](../../eval/results/manual-evidence.md). Xác nhận trình duyệt stack đích chờ. |
| Dùng tài khoản Engineer thứ hai yêu cầu cùng app/trace. | Engineer ngoài app | Playground và Trace trả 404. | Hai status 404, role và request ID trace được kiểm. | API fixture đạt với trace `req_efeb9942b4304f8881db1383361164bb`. |
| Thu hồi key rồi dùng lại key đó gọi Gateway. | AI Engineer | Thu hồi trả 204, request tiếp theo trả 401. | Status 204/401 và số lượt gọi phía provider nếu kiểm tại egress. | API fixture đạt. Kiểm chứng không có trace mới trên luồng live ghi tại MAN-03. |

## Luồng 2 · Định tuyến, fallback, PII và quan sát

| Thao tác | Vai trò | Kết quả mong đợi | Bằng chứng cần lưu | Trạng thái |
| --- | --- | --- | --- | --- |
| Chạy prompt tổng hợp cho easy, medium, hard với policy đã áp dụng trên môi trường thử. | AI Engineer | Response đi ba model thuộc ít nhất hai provider và có trace. | Active version, model/provider, request ID từng mức. | API fixture đạt: easy `model_economy` → `req_bf57420799904f6192d23de9c8c4cf53`, medium `model_balanced` → `req_ce9c2ef818ba4ea29238e5815270a158`, hard `model_strong` → `req_ee7b87e09dba44c08fd1fc2a05d6a535`, trên hai adapter provider giả lập. Chờ ba model thật trên staging. |
| Mô phỏng timeout ở model ưu tiên, dùng email tổng hợp để quan sát che PII. | AI Engineer | Lượt chính timeout, lượt fallback thành công. Kiểm đầu egress từng attempt chỉ có marker đã che. | Trace attempts, mã lỗi và bộ đếm PII. Lưu kết quả phép kiểm che tại egress, không lưu payload. | API fixture `req_efeb9942b4304f8881db1383361164bb`: `model_strong` `ATTEMPT_TIMEOUT`, `model_balanced` success, `pii_masked_count=1`. FastAPI TestClient `req_df331f3175d84ecca7978e667ed4dcbe`: provider fixture quan sát marker và không nhận email gốc ở 2/2 lượt. [Test egress](../../tests/test_services/test_prompt_routing_integration.py) · [MAN-04/05](../../eval/results/manual-evidence.md) |
| Mở cùng Request ID và đối chiếu Overview theo hai vai trò. | Engineer có quyền, Platform Admin | Hai vai trò được đọc trace của app. Engineer ngoài scope không thấy kết quả, số lượt model/chi phí/latency khớp nguồn. | Ảnh Overview/Trace hai phiên, bộ lọc app, request ID và cách tính chi phí. | HTTP fixture: chủ app 200, Admin 200, Engineer ngoài app 404. Đã kiểm ba phiên trên trình duyệt với PostgreSQL fixture. Phiên live trên stack đích còn chờ. [Kết quả F04](#phiên-trình-duyệt-f04--fixture) |

## Luồng 3 · Benchmark, cổng hồi quy và policy

| Thao tác | Vai trò | Kết quả mong đợi | Bằng chứng cần lưu | Trạng thái |
| --- | --- | --- | --- | --- |
| Chạy benchmark trong Evaluation, so Fixed Model và Intelligent Routing. | Platform Admin | Có run ID, đủ cặp, nguồn, quality/cost/p95 và báo cáo Pareto nếu benchmark tương thích. | Run ID, batch snapshot, ảnh Evaluation, độ phủ. | Fixture UI/API có bằng chứng. So sánh live đã có ở báo cáo F05. Chạy lại màn Evaluation trên stack đích chờ. [Báo cáo F05](../../eval/results/report.md) |
| Xem kết quả hồi quy không đạt và thử xác nhận thiếu duyệt trên môi trường thử tách biệt. | Platform Admin | Cổng từ chối, active version giữ nguyên. | Mã gate/status, run ID nếu có, active version trước/sau. | Dashboard fixture chặn bốn ca và API trả 409. Live v1 đã ghi FAIL và insufficient data. [Ảnh và mã lỗi fixture](#kích-hoạt-và-khôi-phục--fixture) [Biên bản F03](../../specs/004-f03-model-routing-policy/validation.md) |
| Mở báo cáo v2 đã hoàn tất, validate v18, đối chiếu fingerprint, xác nhận trên Policies trong thời hạn. | Platform Admin | Hợp lệ, đúng fingerprint, PASS và còn hiệu lực thì Admin có thể áp dụng. | Run ID, ảnh gate và cấu hình, active version trước/sau, audit record. | Có evidence v2 PASS trên DB dev. Admin đã áp dụng v18 lúc 21:52:40 ngày 30/11/2026. Hai trace kiểm tra đều ghi v18. |
| Kiểm điều kiện khôi phục v15 dưới cấu hình đã duyệt cho v18. Demo áp dụng và khôi phục trên stack riêng. | Platform Admin | Live dev chặn bằng chứng sai fingerprint. Fixture áp dụng A, B rồi khôi phục A và ghi audit. | Run ID, hạn, hai fingerprint, active trước/sau. Lưu audit, request ID và ảnh fixture. | Preflight chỉ đọc trên DB dev trả 409 `SNAPSHOT_MISMATCH`. Dashboard fixture hoàn tất A → B → A. |


### Live dev · Chặn khôi phục v15 khi sai fingerprint

Ngày 30/11/2026, đọc PostgreSQL dev bằng `policy_transaction(write=False)` và xác nhận `transaction_read_only=on`. Đọc active một lần trước preflight và một lần sau bằng giao dịch chỉ đọc mới. Cả hai lần đều là `policy_v15` cho app `app_cca4dbf2628d446aa28e7d59a5bbf405`.

| Mục | Kết quả |
| --- | --- |
| Endpoint theo hợp đồng khi khôi phục | `POST /api/v1/admin/routing-policies/policy_f97f181ad5ba48e7ba0730d115847648/rollback`. Preflight chạy trực tiếp `F05GateProvider` và cùng bộ định dạng lỗi F03 trên DB chỉ đọc. Endpoint ghi trên dev không được gọi. |
| Kết quả preflight | HTTP 409 `CONFLICT`, `error.details.reason=SNAPSHOT_MISMATCH`, mã phản hồi preflight `req_99d5d671ff9d48e18cf01e2715c020fc`. Mã này do bộ định dạng tạo, không phải request Gateway. |
| Bằng chứng v15 | `eval_8f7cef23ea4540e0b73f333c1037e1e3`, PASS theo fingerprint gốc, hết hạn 10:41:30 ngày 04/12/2026 (UTC+7). |
| Fingerprint của v15 | `b002814e7a50245cf8fb80e9efb64ab00ffedb43b3b57e88e972e8342c2c0467` |
| Fingerprint được duyệt cho v18 | `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8` |
| Bằng chứng v18 | `eval_dba77ad8a3094ea29b217f2e39e6a153`, PASS theo fingerprint đã duyệt, hết hạn 11:31:29 ngày 07/12/2026 (UTC+7). |

### Kích hoạt v18 trên dev · Đã xác minh

1. Mở **Policies** cho PhungAPP – IT Helpdesk, policy `policy_f97f181ad5ba48e7ba0730d115847648`. Ghi active trước thao tác. Mở phiên bản `policy_v18` với run PASS ở trên.
2. Chọn **Kiểm tra cấu hình**, đối chiếu fingerprint của backend đích với giá trị đã duyệt. Xác minh snapshot `e9c8cbaf0fb6e6c4c33d1f5c0569d69678e7831fbd0a21f9f1c952b2ddd7f9b7`, rubric `phungapp_binary_v1`, tiêu chí `phungapp_criteria_v1` và `eligible_for_production=true`. Nếu catalog, fingerprint hoặc hiệu lực không còn khớp thì dừng trước xác nhận.
3. Admin tích xác nhận và chọn **Kích hoạt phiên bản** trước **11:31 ngày 07/12/2026 (UTC+7)**. Theo quyết định ngày 30/11, demo khôi phục thành công dùng stack fixture.
4. Sau khi Admin báo đã áp dụng, đối chiếu DB dev bằng kết nối chỉ đọc rồi gửi một request tổng hợp qua Gateway. Ghi request ID và phiên bản quan sát trên trace. [Biên bản F05 live](../../specs/006-f05-evaluation-optimization/validation.md)

| Active trước | Active sau | Thời điểm | Người xác nhận | Audit ID | Request ID và phiên bản trên trace |
| --- | --- | --- | --- | --- | --- |
| `policy_v15` | `policy_v18` | 21:52:40 ngày 30/11/2026 (UTC+7) | `usr_7599e0ba9f6249c8949cd4521126e64a` | `audit_6bb47e016f5d43e59724eab4ace40628` | `req_b24e2ba4dbd84019a460ae4520660730` và `req_faf64b562be04acaafc3d6cb0e061a6b` đều ghi `policy_v18`. |

Ngày 01/12/2026, đối chiếu bằng giao dịch PostgreSQL chỉ đọc. Audit `policy.activate` trỏ đến lượt `eval_dba77ad8a3094ea29b217f2e39e6a153`. Bản ghi kích hoạt `activation_fbec805eb8cc416ca2d2450314340861` và trạng thái active đều khớp. Theo biên bản triển khai, backend chạy develop `f45d9e0` với cấu hình F01 đã duyệt và fingerprint `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. DB xác nhận fingerprint này trong evidence của lượt được audit liên kết.

Cả hai request thành công. Classifier GPT‑5.4 nano timeout ở 2.532 ms với `ATTEMPT_TIMEOUT`, thiếu confidence và usage. Quy tắc không chắc chọn hard, nên cả hai lượt sinh chạy theo tuyến hard của v18. Chi phí request là `null`. Chi phí hai lượt sinh đã biết lần lượt là 0,00006975 và 0,0003045 USD. Đối chiếu lần này dùng hai trace có sẵn.

### Kích hoạt và khôi phục · Fixture

Dashboard Next.js và các router API thật chạy trên loopback bằng `python -m tests.fixtures.g1_rollback_preview`. PostgreSQL riêng `p135_acceptance` giữ snapshot, báo cáo, audit và trace. Các kết quả phát sinh từ provider giả lập và bộ dữ liệu F05 fixture được theo dõi trong repo. Harness dùng định dạng báo cáo live mà màn Policies yêu cầu để thực hiện xác nhận. Mọi run, request và ảnh ở mục này là dữ liệu tổng hợp. Fingerprint fixture ghim giống nhau cho A và B, `c68d45a5693784843aabe9c35f34ed73a52c26017e59f600e48b9255e53554ce`. Có 0 lượt gọi provider thật. Chương trình từ chối `APP_ENV=production` và kiểm tên DB trước khi ghi. [Harness](../../tests/fixtures/g1_rollback_preview.py) · [Test API](../../tests/postgres/test_g1_rollback_preview.py)

Để chạy lại, đặt `P135_ACCEPTANCE_DATABASE_URL` trỏ DB loopback riêng `p135_acceptance` rồi chạy harness ở cổng 8018. Chạy frontend ở `127.0.0.1:3153` với `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8018` và `NEXT_PUBLIC_G1_DEMO=1`. Harness in manifest chỉ chứa ID. Dùng tài khoản tổng hợp khai báo trong harness, chọn app theo `app_id` trong manifest.

Giao diện dùng nút kích hoạt chung. Khi phiên bản đích cũ hơn bản active, F03 ghi action `rollback` và sự kiện `policy.rollback`. Bốn ca từ chối kiểm trên cùng dashboard và đối chiếu bằng endpoint `POST .../rollback` trên fixture. Cả bốn lượt đều giữ nguyên lịch sử kích hoạt.

App `app_4e18cddf31694970b3ef36a09e11dfb4`, policy `policy_c244a913e2e3463ea2b3c941e29e513f`. Mỗi lần đổi bản trả 200 và được kiểm lại bằng một request Playground 200 cùng trace PostgreSQL.

| Thao tác | Active trước → sau | Run ID | Audit ID | Request ID của trace | Ảnh |
| --- | --- | --- | --- | --- | --- |
| Kích hoạt A (`activate`) | Chưa có → `policy_v3` | `eval_97c0f7c4fa55407c89de877ecca48548` | `audit_0f5de2211c484fb194249b4132a60dac` | `req_b9a6badd9d314d299cda20b9b38bcd13` | [Policies](evidence/rollback-01-a-policies.png) · [Playground](evidence/rollback-01-a-playground.png) |
| Kích hoạt B (`activate`) | `policy_v3` → `policy_v4` | `eval_739a38cb8bfd479b8346a3170a9aaa60` | `audit_ab63945f6738438ca6554fbdfe9686d9` | `req_b175045d0d3741058dc55f501c9e75d3` | [Policies](evidence/rollback-02-b-policies.png) · [Playground](evidence/rollback-02-b-playground.png) |
| Khôi phục A (`rollback`) | `policy_v4` → `policy_v3` | `eval_97c0f7c4fa55407c89de877ecca48548` | `audit_32a21add89a8492fbf5365ba96733a95` | `req_be5ef512d5464a1aa8feadccebe9f5da` | [Policies](evidence/rollback-03-restore-a-policies.png) · [Playground](evidence/rollback-03-restore-a-playground.png) |

Cả bốn lần trả HTTP 409 với mã ngoài `CONFLICT`. Bảng ghi lý do chi tiết của API. Màn Policies hiện lỗi hoặc giữ nút kích hoạt bị vô hiệu theo từng ca.

| Ca | Active trước → sau | Lý do | Run ID | Request ID của lỗi | Ảnh |
| --- | --- | --- | --- | --- | --- |
| Thiếu bằng chứng | `policy_v4` → `policy_v4` | `EVIDENCE_MISSING` | `eval_fixture_missing` | `req_90270b4652e44f02b35cbdd9a48987d5` | [Policies](evidence/rollback-block-missing.png) |
| Bằng chứng FAIL | `policy_v4` → `policy_v4` | `GATE_FAILED` | `eval_af3ba6af0209493f8706dbe3f8ee3d14` | `req_a4025242df7a40988b554c296d3e423f` | [Policies](evidence/rollback-block-fail_a.png) |
| Bằng chứng hết hạn | `policy_v4` → `policy_v4` | `EVIDENCE_EXPIRED` | `eval_d6a6a7a723324810b6e021ac7413780b` | `req_862f2644568c456ba38726c56fdd42f7` | [Policies](evidence/rollback-block-expired_a.png) |
| Chưa tích xác nhận | `policy_v4` → `policy_v4` | `CONFIRMATION_REQUIRED` | `eval_97c0f7c4fa55407c89de877ecca48548` | `req_a6e0d6a6d1eb46daa9c95e045dc33b1d` | [Policies](evidence/rollback-block-pass_a.png) |

### Phiên trình duyệt F04 · Fixture

Ba phiên Edge độc lập mở Overview và Request Traces với cùng app fixture. Request đem đối chiếu là `req_be5ef512d5464a1aa8feadccebe9f5da`.

| Vai trò | Metrics theo app | Danh sách Requests theo app | Trace theo ID | Kết quả Overview | Ảnh |
| --- | --- | --- | --- | --- | --- |
| Platform Admin | 200 | 200 | 200 | 3 request | [Overview](evidence/rollback-role-admin-overview.png) · [Requests và Trace](evidence/rollback-role-admin-requests.png) |
| Engineer trong scope | 200 | 200 | 200 | 3 request | [Overview](evidence/rollback-role-engineer-in-overview.png) · [Requests và Trace](evidence/rollback-role-engineer-in-requests.png) |
| Engineer ngoài scope | 404 | 404 | 404 | 0 request trong Overview của Engineer ngoài scope | [Overview](evidence/rollback-role-engineer-out-overview.png) · [Requests và Trace](evidence/rollback-role-engineer-out-requests.png) |

T033 còn chờ hai vai trò trên stack live và xác minh Langfuse staging. T017 và T044 ghi nhận riêng kết quả fixture và lần xác nhận của Admin trên dev. [F03 T017](../../specs/004-f03-model-routing-policy/validation.md) · [F05 T044](../../specs/006-f05-evaluation-optimization/validation.md)
