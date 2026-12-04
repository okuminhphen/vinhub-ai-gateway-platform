# Báo cáo benchmark G3 — P-135

**Ngày ghi tiêu chí** 2026-12-04, giờ Việt Nam. **Trạng thái** B1 và B2 đã chạy offline. B3 đã khóa ứng viên và tập mới, đang chờ xác nhận end-to-end. [Kế hoạch G3](../../../specs/006-f05-evaluation-optimization/benchmark-g3-plan.md)

## Ngưỡng đạt ghi trước lượt chạy

Router v2 đạt mục tiêu khi trên cùng một tập held-out **mới ít nhất 60 ca**:

1. **Giữ ≥95% chất lượng Fixed-strong.** Chia số câu Router v2 đúng cho số câu Fixed-strong đúng; cả hai dùng cùng case IDs và bộ chấm. Ví dụ với Fixed-strong 55/64, tối thiểu là **53/64**.
2. **Giảm ≥40% tổng chi phí so với Fixed-strong.** Tổng phí gồm classifier, generator, retry và fallback. Kết luận đạt cần đủ số liệu chi phí và lượt chạy theo phạm vi đã khóa.

Báo thành công hay thất bại của từng mục tiêu và mức chênh lệch. Giữ một đối chứng định tuyến dùng luật từ khóa trên cùng dữ liệu. Báo tỷ lệ gửi Strong và tỷ lệ fallback. Nếu fallback vượt 20%, tách riêng nhóm fallback trong báo cáo. Lưu dataset revision/SHA, model IDs và phiên bản, code SHA, chính sách và cấu hình chạy.

## Đối chiếu với dữ liệu đã xem

Trên 64 ca lịch sử, Fixed-strong **55/64**, Rules-only **44/64**, Nano và Qwen cùng **42/64**. Oracle **56/64** được đối chiếu từ hợp các ca đúng trong ma trận đã lưu. Bản đổi `medium → mạnh` đạt **52/64** khi replay tập này sau khi đã xem kết quả. B1 dùng các số cũ để chẩn đoán. B3 dùng tập mới để ra kết luận theo ngưỡng trên. [Ma trận 64 ca](../f05-heldout-e2e/manifest.json) · [Báo cáo chất lượng lịch sử](../f05-route-quality/REPORT.md)

## B1 — Đường chi phí và chất lượng, 64 ca lịch sử

Đủ giá và usage trên 64 ca chung của mọi điểm đã vẽ. Kết quả replay không phát sinh phí API.

| Chiến lược | Model | Số đúng | Accuracy | Tổng phí lịch sử (USD) | Fallback classifier | p50 / p95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fixed-cheap (oss20) | `oss20` | 39/64 | 60,9% | 0,002118 | — | 577 / 20.697 |
| Fixed-cheap (oss120) | `oss120` | 41/64 | 64,1% | 0,004590 | — | 635 / 20.849 |
| Fixed-strong (mini54) | `mini54` | 55/64 | 85,9% | 0,028899 | — | 1.037 / 1.458 |
| Rules-only | `oss120` / `mini54` | 44/64 | 68,8% | 0,018056 | — | 773 / 2.744 |
| Oracle | `oss20` / `oss120` / `mini54` | 56/64 | 87,5% | 0,012857 | — | 627 / 2.744 |
| Router · confidence 0,60 | `oss120` / `mini54` + `nano54` (classifier) | 42/64 | 65,6% | 0,016366 | 6/64 | 1.546 / 21.677 |
| Router · confidence 0,80 | `oss120` / `mini54` + `nano54` (classifier) | 53/64 | 82,8% | 0,034330 | 49/64 | 1.951 / 2.512 |
| Router · confidence 0,95 | `oss120` / `mini54` + `nano54` (classifier) | 55/64 | 85,9% | 0,036509 | 62/64 | 1.971 / 2.512 |

Model ID theo manifest gồm `openai/gpt-oss-20b` (`oss20`), `openai/gpt-oss-120b` (`oss120`), `gpt-5.4-mini` (`mini54`) và `gpt-5.4-nano-2026-03-17` (`nano54`). [Manifest nguồn](../f05-heldout-e2e/manifest.json)

Độ trễ Router cộng số đo đã lưu của classifier và generator trên từng ca. Replay dùng các số đo của từng lượt và không chạy song song qua F01.

Fixed-cheap (oss20) có 4 ca trên 10.000 ms ghi nhận HTTP 429 và kết thúc với `outcome=success`. Đó là `cs-225_sla` (20.697 ms), `it-101_decision` (20.781 ms), `it-119_extract` (20.844 ms) và `it-132_guidance` (20.882 ms). Trên 60 ca còn lại, p95 là 696 ms.

Fixed-cheap (oss120) cũng có 4 ca ghi nhận HTTP 429 rồi hoàn tất gồm `cs-226_decision` (21.062 ms), `it-101_extract` (20.978 ms), `it-119_urgency` (20.910 ms) và `it-138_decision` (20.849 ms). Router ở ngưỡng 0,50–0,60 gửi cả bốn ca này đến `oss120`. Sau khi cộng độ trễ classifier, chúng kéo p95 của Router lên 21.677 ms. p95 của Fixed-cheap (oss120) trên 60 ca còn lại là 882 ms. Bảng chính vẫn tính đủ 64 ca cho mỗi chiến lược.

Không ngưỡng nào trong dải 0,50–0,95 đạt đồng thời hai mục tiêu. Mức 0,80 giữ 96,4% số câu đúng của Fixed-strong (mini54) và chi phí cao hơn 18,8%. Cả 49 ca đi tuyến dự phòng ở mức này đều do confidence dưới ngưỡng. JSON chứa kết quả và phí của nhóm fallback và nhóm còn lại. Các số fallback của replay chỉ phản ánh phía classifier. [Biểu đồ](b1-cost-quality.png) · [CSV](b1-cost-quality.csv) · [Số đo chi tiết](b1-replay.json)

## B2 — RouterBench 0-shot, 300 ca

Nguồn khớp SHA của smoke 24 ca. Manifest giữ 900 ca train, 300 validation và 300 test từ 86 nhóm test, tách theo ID và hash prompt. Loại 24 ca smoke. Cặp lịch sử là `gpt-3.5-turbo-1106` và `gpt-4-1106-preview`. Router nhận văn bản và ra quyết định local. Bảng dùng chi phí generator có sẵn của RouterBench và không phát sinh phí API.

| Chiến lược | Số đúng | Tổng phí lịch sử (USD) | Gửi Strong |
| --- | ---: | ---: | ---: |
| Fixed-cheap | 164/300 | 0,049386 | 0/300 |
| Fixed-strong | 214/300 | 0,810750 | 300/300 |
| Rules-only | 212/300 | 0,658773 | 284/300 |
| Oracle | 228/300 | 0,380145 | 136/300 |
| Router v2 | 214/300 | 0,810750 | 300/300 |

Không ngưỡng nào đạt cả hai mục tiêu trên validation. Theo quy tắc đã ghi, phiên bản khóa ưu tiên số đúng và chọn ngưỡng 1,00. Trên test, Router giữ 100% điểm Strong và tiết kiệm 0%. Kết quả này áp dụng cho cặp model lịch sử. [Manifest](b2-manifest.json) · [Khóa ngưỡng](b2-router-lock.json) · [Báo cáo](b2-replay.json)

## B3 — Router v2 trên dữ liệu nội bộ

Đã huấn luyện logistic regression dùng từ đơn và cặp từ trong prompt để dự đoán Gemini 3.5 Flash-Lite trả lời đúng. Chia dev theo lineage thành 42 ca train và 18 ca validation. Khóa ngưỡng **0,55**. Trên validation dev, Router và GPT-5.4 mini cùng đúng **16/18**. Chi phí mô phỏng theo bảng giá của lượt cũ giảm **47,6%** (0,018139 USD so với 0,034608 USD).

Tập mới có 30 ca IT Helpdesk và 30 ca CSKH tổng hợp, soạn cho bước xác nhận và chấm bằng JSON tham chiếu. Đã đối chiếu 390 bản ghi cũ theo ID, hash prompt và lineage có sẵn. Ứng viên đã ra quyết định offline cho đủ 60 ca, chọn Cheap 48 và Strong 12. Chất lượng, chi phí live, fallback generator và p95 trên tập này vẫn chưa có số đo. Kiểm tra dev cho thấy cả PhungAPP và app CSKH thử đều chưa được cấp egress và CSKH chưa có policy active. Lượt B3 cần cấu hình này và ngân sách riêng. [Khóa Router nội bộ](b3-router-lock.json) · [Manifest held-out](b3-heldout-manifest.json) · [Dữ liệu 60 ca](../../datasets/g3_heldout_v1/cases.jsonl)

## Chạy lại

Các lệnh sai khác về dữ liệu sẽ dừng ở kiểm tra hash. Môi trường đã chạy dùng Python 3.12, matplotlib 3.11.2 và scikit-learn 1.9.1.

B2 và B3 được chép nguyên byte, không chạy lại khi đưa benchmark lên nhánh này. `code_base_sha` trong manifest B2 và khóa B3 là `87e7b061b75a19eff5b01c3cd5b41dde2fb3e8c8`, commit của checkout local lúc tạo dữ liệu và không có trong các refs remote đã fetch.

`training_provenance` trong khóa B3 ghi SHA-256 của ba file kết quả Clean dev ở dạng CRLF. Git lưu các file này ở dạng LF, nên SHA trên checkout Linux có thể khác. Trường này chỉ ghi nguồn dữ liệu huấn luyện. Kiểm tra khi chạy B3 dùng SHA được ghim riêng cho dataset held-out và file khóa Router.

```text
python -m eval.run_benchmark_g3 b1
python -m eval.run_benchmark_g3 b2 --matrix <routerbench.jsonl>
python -m eval.run_benchmark_g3 b3-fit
python -m eval.run_benchmark_g3 b3-freeze
python -m eval.run_benchmark_g3 b3-pick --prompt "<prompt>"
python -m eval.run_benchmark_g3 b3-report --observations <live-observations.jsonl>
```

Tạo `routerbench.jsonl` bằng `eval/export_routerbench_g3.py` với tệp 0-shot chính thức, chạy trong container không mạng có pandas và mount nguồn chỉ đọc. Script xác minh SHA trước khi đọc tệp.

### Xác nhận B3 qua Gateway

Chạy preflight trước và chỉ bỏ `--preflight-only` sau khi đã xác nhận app, policy, đơn giá và trần dành riêng cho B3. Tệp giá là JSON theo tên model, mỗi giá trị chứa `input` và `output` tính theo USD trên một triệu token. Bao gồm classifier và tất cả model của hai policy, kể cả model dự phòng.

```text
python -m eval.run_benchmark_g3_live --it-app IT_APP --it-policy IT_VERSION --cskh-app CSKH_APP --cskh-policy CSKH_VERSION --actor-id ADMIN_ID --prices data/g3-prices.json --budget-usd B3_APPROVED_USD --run-dir data/g3-live --preflight-only
python -m eval.run_benchmark_g3 b3-report --observations data/g3-live/observations.jsonl
```

Mỗi cặp ca/chiến lược đi qua F01 với snapshot đã ghim. Fixed chạy model chỉ định. Rules-only và Router v2 dùng hai model đối chứng và tuyến dự phòng của lượt thử. Router hiện tại dùng policy active đã ghim và classifier đang cấu hình trong môi trường dev. Sổ ngân sách giữ khoản dự trù trước mỗi dispatch. Kết quả chỉ lưu điểm và hash câu trả lời, phí đã quyết toán, model, độ trễ và lý do fallback. Nếu một dispatch đã được ghi sổ mà tiến trình chưa ghi kết quả, runner dừng khi resume để tránh gửi lại.

Preflight của dev hiện dừng với `External egress is disabled for it-helpdesk, cskh`. Đã kiểm tra đường chạy bằng provider giả lập, gồm che PII ở cả hai lượt, fallback và ghi phí các lượt gọi.

### Evaluation Metrics trên dashboard

Platform Admin mở **Evaluation → Evaluation Metrics**. Sau khi runner xuất `b3-evaluation.json`, chọn **Tải lại B3** để đọc kết quả. Với backend chạy trong container, mount tệp tổng hợp vào container và đặt `EVALUATION_G3_REPORT_PATH` theo đường dẫn mount. Khi chưa có tệp, bảng hiển thị trạng thái **Chưa có số đo live**. Preview thiếu dữ liệu và preview có báo cáo fixture đã được duyệt ngày 2026-12-04. [Hợp đồng API](../../../docs/Contracts.md#35-f05--evaluation)

`python -m pytest tests/ -v --tb=short` với PostgreSQL 16 riêng cho test có 972 ca đạt và 6 ca bỏ qua. Frontend lint, build và 6 ca hợp đồng Evaluation đều đạt. Edge đã kiểm tra bảng desktop/mobile, tải lại báo cáo từ fixture, kết luận ngưỡng, lỗi nguồn và từ chối AI Engineer.

B4 tiếp tục là mục tùy chọn. Đã có manifest và kiểm tra scorer offline. Lượt live B4 chưa phát sinh chi phí. [Smoke ba bộ công khai](../f05-public-benchmark-smoke/REPORT.md)
