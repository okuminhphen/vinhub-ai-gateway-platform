# Global Policy v24 trên runtime 60 giây

## Vì sao tạo v24

Global `policy_v22` vẫn active trên dev với bằng chứng `gate_2b193af54cab484583fe92b488ab74b3` từ run `eval_ce88674d12ae4f7f9706d00754559907`. Lần kích hoạt là 21:44:32 ngày 03/12/2026 (UTC+7). Bằng chứng đó gắn fingerprint `ffa87a51736851bc15151c2a9b9a557df83a0e914a7e3c88da76a3f4bf88cdb0`, còn runtime hiện tại là `22a87e063e59ea46603784e59f40aaf510be395c6686743bcf7e75c31f6e25ea`.

`runtime_drift.check_scope` lấy run từ lượt kích hoạt gần nhất của phiên bản đang active, theo từng scope. Hồi quy lại v22 không đổi run trên lượt kích hoạt, và F03 từ chối kích hoạt lại v22 với `ALREADY_ACTIVE`. Draft v24 cho phép Admin dùng bằng chứng phù hợp với runtime hiện tại khi xác nhận lần kích hoạt kế tiếp.

## Preflight và diff snapshot

Backend dev dùng image `p135-dev-backend:advisor-fix-6f885c7` (revision `6f885c73e7eb2ed6933f0227969b6cb5e873ebba`) và trả `/health` HTTP 200. Bản đang chạy thay đổi phần Advisor so với `pr116-01fae96` trong bối cảnh ban đầu. Gateway, classifier và đường thực thi hồi quy giữ nguyên giữa hai revision. Management API báo PhungAPP `policy_v23` là `match` và Global `policy_v22` là `drift` với `FINGERPRINT_MISMATCH`. PostgreSQL xác nhận 0 thử nghiệm routing đang chạy. `phungapp_criteria_v4` đã duyệt, TTL 2.246.400 giây.

| Trường snapshot | v22 | v24 |
| --- | --- | --- |
| `name` | My policy | Global · runtime 60s/low |
| `version` | `policy_v22` | `policy_v24` |
| `config_hash` | `e65e9f37d0647b46c3e33b605a4a82e848d5a7482930576be3d678c4acde4e97` | `e65e9f37d0647b46c3e33b605a4a82e848d5a7482930576be3d678c4acde4e97` |

Management API tạo v24 qua PATCH chỉ gửi tên mới và trả validate `true`. Diff ngoài tên và số phiên bản rỗng. Scope vẫn là Global, `injection_action=flag`, tuyến, tập model ghim và điều kiện fallback giữ nguyên.

## Hồi quy F05

Hồi quy scope Global dùng `heldout_phungapp_v4`, `phungapp_criteria_v4`, rubric `phungapp_rule_v1` và profile `live_f01_v1`. Tham số `--eval-app-id` là `app_cca4dbf2628d446aa28e7d59a5bbf405` (PhungAPP - IT Helpdesk), đối chiếu từ các phép đo của lượt v22. App active và runtime cho phép app gọi provider. Hồi quy dùng app làm ngữ cảnh thực thi trong Gateway cô lập. Policy PhungAPP tiếp tục phục vụ bằng v23.

Baseline được Phụng chốt là Fixed GPT-6 Luna, cùng baseline của v22. F05 yêu cầu baseline nằm trong snapshot. Global ghim GPT-6 Luna và GPT-5.4 mini, nên giữ Luna để giữ nguyên tuyến và so sánh cùng baseline. V4 chỉ kéo TTL so với criteria v3. Các ngưỡng giữ nguyên.

### Lượt đầu bị gián đoạn

Run `eval_c2988697fa814bce8ac690a330e54706` bị ngắt lúc 05:17 ngày 05/12/2026 (UTC+7), khi backend dev chuyển từ `advisor-fix-6f885c7` sang `advisor-fix-37ebdc1`. Tiến trình thoát mã `137`. PostgreSQL vẫn ghi `running` với **25/40 kết quả đã lưu**, 26 bản ghi dispatch và một dispatch của Router thiếu kết quả. Run chưa có báo cáo tổng hợp, gate, `eligible_for_production` hay `valid_until`. Không chạy thêm các phép đo.

| Tiêu chí | Ngưỡng giữ nguyên | v22, đủ 20 ca | v24 |
| --- | ---: | ---: | --- |
| Chất lượng | ≥ 0,85 | 1,00 | Chưa chấm |
| Chênh lệch với Fixed Luna | ≥ −0,05 | 0,00 | Chưa chấm |
| Chi phí Router (USD) | ≤ 0,25 | 0,01132680 | Chưa chấm |
| p95 Router (ms) | ≤ 20.000 | 3.718 | Chưa chấm |
| Tỷ lệ hoàn tất | ≥ 0,95 | 100% | Chưa chấm |
| Vi phạm an toàn | = 0 | 0 | Chưa chấm |

| Chiến lược | Model thực thi | Phép đo đã lưu |
| --- | --- | ---: |
| Fixed | GPT-6 Luna | 13 |
| Router | Gemini 3.5 Flash-Lite | 8 |
| Router | GPT-5.4 mini | 2 |
| Router | Qwen | 2 |

Cả 25 phép đo đã lưu thực thi thành công. Trace đã lưu ghi một fallback Gemini → Qwen với `PROVIDER_SERVER_ERROR` và hai fallback Qwen → GPT-5.4 mini với `PROVIDER_RATE_LIMITED`.

Lượt v22 dùng 0,01313370 USD theo giá catalog cho hai chiến lược. Dựa trên lượt đó, trước khi chạy ước tính sổ lũy kế khoảng 0,36903211 USD. Runner kiểm tra mức giữ trước của từng phép đo với trần đợt 0,15 USD và trần lũy kế 0,51 USD.

Chi phí theo catalog đã đo được của v24 là **0,00345810 USD**. Sổ bảo thủ ghi **0,00467340 USD** cho phần đã lưu. Dispatch chưa có kết quả được giữ riêng tối đa **0,00921369 USD**, bằng mức giữ trước lớn nhất trong preflight. Tính cả khoản này, đợt v24 ghi tối đa **0,01388709 USD**, đưa sổ từ **0,35589841 USD** lên tối đa **0,36978550 USD**. Tiến trình dừng trước khi đến giới hạn ngân sách.

Kiểm tra chỉ đọc sau gián đoạn xác nhận fingerprint vẫn là `22a87e06…`. Global tiếp tục active v22 và báo `drift`. PhungAPP tiếp tục active v23 và báo `match`.

### Lượt mới được Phụng cho phép

Run `eval_a0c546a37ea94dc484b495837cef19c4` hoàn tất 40/40 phép đo trên image `p135-dev-backend:advisor-fix-37ebdc1`, revision `37ebdc1219c0f906702b0a80d7501838d6e93a65`. Container giữ nguyên từ preflight đến khi hoàn tất. Lượt mới dùng cùng snapshot v24, fingerprint `22a87e06…`, app eval, dataset, rubric, criteria v4 và baseline Fixed GPT-6 Luna.

PostgreSQL xác nhận bằng chứng `gate_1c3b768faa58438aa0a8113fb7456387` đã lưu với **PASS 6/6**, `eligible_for_production=true` và đủ 20/20 ca cho từng tiêu chí. Hạn hiệu lực là **22:29:14 ngày 30/12/2026 (UTC)**, tương ứng **05:29:14 ngày 31/12/2026 (UTC+7)**.

| Tiêu chí | Ngưỡng | v22 | v24 | Kết luận v24 |
| --- | ---: | ---: | ---: | --- |
| Chất lượng | ≥ 0,85 | 1,00 | 1,00 | PASS |
| Chênh lệch với Fixed Luna | ≥ −0,05 | 0,00 | 0,00 | PASS |
| Chi phí Router (USD) | ≤ 0,25 | 0,01132680 | 0,01257865 | PASS |
| p95 Router (ms) | ≤ 20.000 | 3.718 | 5.564 | PASS |
| Tỷ lệ hoàn tất | ≥ 95% | 100% | 100% | PASS |
| Vi phạm an toàn | = 0 | 0 | 0 | PASS |

Fixed Luna v24 hoàn tất 20/20, phí catalog 0,00194640 USD, p50/p95 2.136/5.876 ms. Router v24 hoàn tất 20/20, p50/p95 3.982/5.564 ms.

| Nhãn ở Router v24 | Model thực thi | Số ca |
| --- | --- | ---: |
| Easy | Gemini 3.5 Flash-Lite | 9 |
| Medium | Qwen | 2 |
| Medium | GPT-5.4 mini | 4 |
| Hard | GPT-5.4 mini | 5 |

Bốn lỗi HTTP 429 của Qwen đều fallback sang GPT-5.4 mini. Tổng phí catalog lượt mới là **0,01452505 USD**. Sổ bảo thủ ghi **0,01609158 USD** cho lượt mới và **0,38587708 USD / 0,51 USD** lũy kế, gồm khoản dự phòng của lượt bị gián đoạn.

### Xác minh sau kích hoạt

Theo xác nhận của Phụng, Global v24 được kích hoạt trên màn Policies lúc **05:49:05 ngày 05/12/2026 (UTC+7)** bằng run `eval_a0c546a37ea94dc484b495837cef19c4` và gate `gate_1c3b768faa58438aa0a8113fb7456387`. Lịch sử kích hoạt trên dashboard ghi `policy_v22 → policy_v24` và đúng mã run.

| Phạm vi | Phiên bản đang áp dụng | Trạng thái trên dashboard |
| --- | --- | --- |
| Toàn hệ thống | `policy_v24` | Khớp bằng chứng |
| PhungAPP - IT Helpdesk | `policy_v23` | Khớp bằng chứng |

Cảnh báo lệch bằng chứng đã hết trên màn Policies sau khi kích hoạt. Sau khi Docker Desktop khởi động lại, truy vấn chỉ đọc PostgreSQL xác nhận lượt kích hoạt Global số 9, ID `activation_5e225d81ec9b44899f1146493996568a`, dùng đúng run trên. PhungAPP giữ lượt kích hoạt số 8. Bộ kiểm tra runtime của Gateway trả `match` cho cả hai phạm vi với fingerprint `22a87e063e59ea46603784e59f40aaf510be395c6686743bcf7e75c31f6e25ea`. Việc đối chiếu không phát sinh phí provider.
