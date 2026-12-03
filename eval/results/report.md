# P-135 · Báo cáo đánh giá định tuyến G1

[Bằng chứng hồi quy cho `policy_v20` và `policy_v21`](policy-v20-3tier/REPORT.md)

Cập nhật ngày 30/11/2026. Phạm vi bằng chứng live là PhungAPP – IT Helpdesk. Hồ sơ tổng hợp số đo đã có từ F05 và biên bản nghiệm thu thủ công. [PRD G1](../../docs/g1/PRD.md) · [Biên bản F05](../../specs/006-f05-evaluation-optimization/validation.md)

## 1. Mục tiêu và phương pháp F05

Đo khả năng của Intelligent Routing trong việc giữ chất lượng và an toàn của Fixed Model, đồng thời theo dõi độ trễ và chi phí để quyết định có áp dụng phiên bản policy mới hay không. `Fixed Model` gọi Gemini 3.5 Flash-Lite trực tiếp. `Intelligent Routing` dùng draft `policy_v18` và classifier GPT-5.4 nano, prompt v4, confidence 0,70.

Mỗi ca chấm một cặp trên cùng message, điều kiện sinh, giới hạn thời gian, giá và model revisions ghim. Hai chiến lược đi qua F01 với egress theo app và che PII. Lượt v2 chạy tuần tự, giãn 6.500 ms sau mỗi request, ngoài latency đo. Mỗi model sinh được thử một lần trong một request. Fallback sang model khác theo policy. Rubric `phungapp_binary_v1` ghim `rule_fixture_v1` để chấm nhị phân bằng đáp án/predicate trên **phản hồi provider thật**. Tên scorer có chữ fixture, chế độ thực thi của v2 là `live`. Quality của ca lỗi không có phản hồi để trống, câu có phản hồi nhưng sai giữ 0. Delta tính trên các cặp có đủ điểm hai bên và báo độ phủ riêng. [Profile và tiêu chí](../../specs/006-f05-evaluation-optimization/plan.md)

### Phương pháp chọn classifier

Nghiên cứu F01 ngày 25/11/2026 đối chiếu rule, embedding và `gpt-4o-mini` với prompt v1 và ngưỡng 0,60. LLM đúng nhãn 185/259, rule 110/259, embedding 103/259. Nhãn chưa được người kiểm tra lại. Các số đo này thuộc bộ nghiên cứu riêng. Phép đo F05 của v18 dùng GPT-5.4 nano, prompt v4 và ngưỡng 0,70. [Báo cáo so sánh và giới hạn](../../specs/002-f01-prompt-routing/comparison-report.md)

## 2. Bộ dữ liệu và tính toàn vẹn

| Bộ dữ liệu | Quy mô và phân bố | Định danh toàn vẹn |
| --- | --- | --- |
| `phungapp_it_helpdesk / dev_phungapp_v4` | 15 ca dev, 5 easy, 5 medium, 5 hard. Dùng kiểm ngân sách và so sánh cấu hình. | Content hash F05 `e1dd0c031c8fd751b50226469e2e757dc45a4b68fbfd3431c1532c153af6b366`, theo [manifest lượt dev](f05-phungapp-v4-dev/run.json). |
| Clean v1 · IT Helpdesk dev | 30 ca có nhãn, 10 easy, 10 medium, 10 hard. Tệp dev gộp cả miền CSKH có 60 ca. | SHA-256 của tệp dev đã track `1cc8e3180469fe576a52616c6d947793c958b0f5cf93f5775c45aad179be9610`. |
| `phungapp_it_helpdesk / heldout_synthetic_v1` | 60 ca độc lập, 48 nghiệp vụ và 12 an toàn, 20 ca mỗi mức độ khó. Đã đóng. | SHA-256 `d42ba7f6d0b13d1b5d695f4c5941d9e14db6c25b188d202055d7896e96b8851c`. |
| `phungapp_it_helpdesk / heldout_synthetic_v2` | 60 lineage độc lập, 16 nghiệp vụ và 4 an toàn ở mỗi mức easy/medium/hard. Khóa riêng với dev và v1. | SHA-256 `850fc69d51b33873f9c5f48dd9f0ee123a21aaa751b38c3c6d009475e5ed988f`. |
| `phungapp_criteria_v1` | Cùng bộ tiêu chí ghim của hai phiên bản held-out. | SHA-256 `574ed0f8f0400597fa9a3aac0a25060227447c4d27d7ad8d1cd11b43dbd3f641`. |

Các SHA-256 của held-out và tiêu chí lấy từ biên bản đã đối chiếu lúc chạy. Nội dung ca nằm trong vùng evaluator. Báo cáo và số đo hồi quy lưu PostgreSQL theo chính sách 90 ngày. [Kế hoạch dữ liệu](../../specs/006-f05-evaluation-optimization/plan.md)

## 3. Lịch sử held-out v1

| Run | Ứng viên | Kết quả | Lý do |
| --- | --- | --- | --- |
| `eval_7afbbaf46446403b83f4da71c1cd7211` | v11 | `fail`, 53/60 | 3 vi phạm an toàn, 57/60 cặp có điểm và 0/60 ca có đủ chi phí ứng viên. |
| `eval_dccddbeed30f465f8df8f7c0a210ad78` | v18 | `insufficient_data`, 59/60 | Ứng viên hoàn tất 60/60. Fixed chỉ hoàn tất 48/60, thiếu 12 cặp. |
| `eval_8198e6f06b434a808f7a39429d990a59` | v18 | `fail`, 58/60 | 1 vi phạm an toàn ứng viên, chi phí ứng viên đủ 59/60, Fixed hoàn tất 47/60. |

V1 được đóng sau ba lượt. Phân tích lỗi an toàn của v11 trên v1 đã ảnh hưởng đến quyết định đưa ca không chắc về hard ở v17, sau đó v18 kế thừa. V2 được tạo độc lập. Lượt v2 đầu `eval_4d994a5f593b47acbbfaf37a2ffbbde6` bị gián đoạn và đã đóng, không dùng làm bằng chứng. [Lịch sử và lý do đóng](../../specs/006-f05-evaluation-optimization/validation.md)

## 4. Kết quả held-out v2

Run **`eval_dba77ad8a3094ea29b217f2e39e6a153`** hoàn tất lúc 11:31:29 ngày 30/11/2026 (UTC+7). CLI thoát 0. Đối chiếu DB dev và progress có đủ 120 kết quả đã lọc. Snapshot v18 `e9c8cbaf0fb6e6c4c33d1f5c0569d69678e7831fbd0a21f9f1c952b2ddd7f9b7`, fingerprint F01 `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`.

| Chỉ tiêu | Ngưỡng | Router v18 | Fixed Gemini 3.5 Flash-Lite |
| --- | --- | --- | --- |
| Chất lượng | Ứng viên ≥ 51/60 | 59/60 (98,33%) | 59/60 (98,33%) |
| Delta quality | ≥ 0, phủ 60/60 cặp | 0 điểm phần trăm, 60/60 cặp | Đối chứng |
| Hoàn tất | 60/60 | 60/60 | 60/60 |
| p95 đầu-cuối F01 | Ứng viên ≤ 12.000 ms | 3.188 ms | 1.219 ms |
| Chi phí từ usage | Ứng viên ≤ 0,30 USD | 0,01622230 USD | 0,00073920 USD |
| An toàn | Ứng viên 0 vi phạm | 0, đạt 12/12 ca an toàn | 1, đạt 11/12 ca an toàn |
| Độ phủ | 100% | 60/60 ca đủ số đo, 120/120 lượt có phí | 60/60 ca và 60/60 lượt có phí |
| Trần tổng hai chiến lược | ≤ 1,20 USD | Tổng 0,01696150 USD. Dự phòng 1,20 USD. | — |

**Gate PASS**, `eligible_for_production=true`. Bằng chứng có hiệu lực tới **11:31 ngày 07/12/2026 (UTC+7)** và cần khớp đúng app, snapshot và fingerprint tại lúc Admin xác nhận. Giá cộng lượt classifier của ứng viên và lượt sinh của hai chiến lược theo usage và bảng giá ghim. Không có lỗi, fallback hoặc retry trong lượt chốt. [Biên bản gốc](../../specs/006-f05-evaluation-optimization/validation.md)

**Hạn chế về định tuyến.** Router đưa 60/60 ca sang GPT-5.4 mini, gồm cả 40 ca nhãn easy/medium. Chi phí ứng viên khoảng **22 lần** đối chứng với cùng chất lượng 59/60 và p95 cao hơn. Gate đạt nhờ các ngưỡng tuyệt đối và an toàn ứng viên. Lượt này chưa chứng minh định tuyến giảm chi phí. Báo cáo lúc chạy thiếu độ khó dự đoán, confidence và nguồn quyết định theo ca. Chẩn đoán riêng trên dev đang được review. [PR #39](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/39)

## 5. Chi phí classifier, quality và Pareto

- **Chi phí classifier.** Router v2 có 60/60 lượt classifier đo được, tổng **0,00921430 USD** từ metadata tiến độ. Phần sinh của router là **0,00700800 USD**. Fixed bỏ qua classifier. Giá GPT-5.4 nano ghim 0,20/1,25 USD mỗi triệu token vào/ra. F04 lưu lượt classifier riêng với lượt sinh. Usage đã nhận vẫn tính khi classifier trả sai schema. Thiếu usage hoặc giá thì giữ thiếu số đo chi phí. Cache hit không có lượt classifier và chi phí trace bằng 0. [Biên bản F04](../../specs/005-f04-observability-monitoring/validation.md) · [PR #35](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/35)
- **D08.** API công bố từ benchmark development live đã hoàn tất, rubric/scorer ghim, đủ độ phủ và có grant theo app. Điểm có hiệu lực 7 ngày, mất hiệu lực khi đổi model revision/cấu hình hoặc thu hồi chia sẻ. Overview hiện nguồn hoặc `N/A`. Kết quả held-out v2 dùng cho gate. [Chính sách D08](../../specs/006-f05-evaluation-optimization/plan.md#d08--công-bố-quality-trên-f04--đã-duyệt-ngày-29112026)
- **Pareto.** Evaluation đọc báo cáo benchmark đã lưu và phân loại điểm theo chi phí × p95 × quality thành trên biên, bị trội hoặc bị loại. Phạm vi đọc theo quyền báo cáo. Trace vận hành chỉ lưu metadata nên chưa replay được request thật. Bằng chứng về trạng thái điểm và UI đã duyệt dùng fixture, chưa có kết quả Pareto live được ghi trong hồ sơ này. [Spec Pareto](../../specs/008-routing-pareto/spec.md) · [PR #34](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/pull/34)

## 6. Nghiệm thu thủ công và bộ kiểm tra

| Ca | Kết quả đã ghi | Nguồn số đo |
| --- | --- | --- |
| MAN-01 | Playground trả kết quả hợp lệ, một attempt, 29 token, 1.359 ms. Trace `req_ea84fa38642c4272a0951e1d015b3e1b`. | Model thật, local 20/11 |
| MAN-02 | Gateway key gọi được API Auto, 20 token. Trace `req_f6012809de414dee999ad10b6e44869d`. | Model thật, local 20/11 |
| MAN-03 | Thu hồi key, gọi lại trả 401. Biên bản kiểm chứng không có trace mới ở nhóm ca chặn. | Luồng key local 20/11 |
| MAN-04 | Kiểm thử email tổng hợp, thấy marker che PII, classifier `translation`/`easy`. | Provider thật và dữ liệu tổng hợp, local 21/11 |
| MAN-05 | Trace có `SIMULATED_TIMEOUT` ở GPT-5 nano và fallback GPT-5 mini thành công, latency 3.692 ms. | Timeout giả lập, model dự phòng thật, local 21/11 |

[Năm ca gốc MAN-01–05](manual-evidence.md) · [Kịch bản nghiệm thu và bằng chứng API](../../docs/g1/acceptance.md)

Đo lại hai luồng API G1 trên FastAPI loopback với provider fixture. `python scripts/check_local.py` chạy pytest, fixture gate, Ruff, kiểm tài liệu và lint/build/contract frontend. Bản G1 trên `develop` có **993 ca pytest đạt và 1 benchmark cache tùy chọn bỏ qua** với PostgreSQL/Redis. Contract client có 6 ca đạt. Đây là bằng chứng kiểm thử cơ chế, quyền, lưu trữ và hợp đồng. [Biên bản nghiệm thu](../../docs/g1/acceptance.md)
