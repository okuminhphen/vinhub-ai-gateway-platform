# Chuẩn bị lượt held-out Router v2

Cặp đánh giá là GPT-6 Luna (`gpt6_luna`, cheap) và GPT-5.4 (`gpt54`, strong).
Ứng viên đã được khóa sau khi Claude review. Lượt niêm phong do Phụng vận hành.

## H1 · Hiệu chuẩn GPT-4o trên dev

Chia cố định 60 phiếu rubric dev với seed `20261202`. Chấm cả hai biến thể trên 30 phiếu nửa chỉnh, chọn theo agreement rồi κ Cohen và chỉ chấm biến thể thắng trên 30 phiếu nửa kiểm. Mỗi ô ghi agreement và κ so với người chấm. `rater-a` là LLM.

| Judge | Nửa chỉnh (30) | Nửa kiểm (30) | Gộp (60) |
| --- | ---: | ---: | ---: |
| v1 | 26/30 · 0,630 | 22/30 · 0,375 | 48/60 · 0,486 |
| v3a (dẫn chứng đã chuẩn hóa) | 18/30 · 0,174 | — | — |
| v3b (v1 thêm một câu) | 26/30 · 0,630 | 22/30 · 0,375 | 48/60 · 0,486 |
| `rater-a` (LLM) | 25/30 · 0,645 | 29/30 · 0,932 | 54/60 · 0,791 |

v3b thắng ở nửa chỉnh và trượt nửa kiểm (cần agreement ≥ 85% hoặc κ ≥ 0,60). Chi phí hiệu chuẩn là 0,27509750 USD cho 90 lượt, không có khoản chờ đối soát. Không sinh `calibration.json` và không chấm tiếp rubric Luna/GPT-5.4. Kết luận F6 vẫn giới hạn ở nhóm chấm tự động.

## H2 · So sánh ba họ router trên dev

Dùng chung 5 fold gom theo lineage, prompt chuẩn hóa hoặc khuôn pilot. So sánh chỉ trên các cặp có điểm của cả hai model. Chọn số đúng ngoài fold cao nhất với biên chất lượng −3 điểm phần trăm so với Fixed-GPT-5.4, bỏ cấu hình gửi 0% sang strong và phân thắng bại bằng chi phí khi hòa. Logistic và kNN huấn luyện lại trên toàn bộ nhóm đủ điểm sau khi chọn tham số.

Classifier dùng prompt v4, ngưỡng thử 0,50–0,90, trần 64 token đầu ra, reasoning `none`. Ca vượt 2.500 ms, lỗi schema hoặc dưới ngưỡng đi hard. Phí router dùng usage khi có và lấy khoản dự phòng đã ghi sổ khi thiếu usage. Các cấu hình LLM chỉ đủ điều kiện nếu đã phân loại đủ 350 ca dev.

```powershell
python -m eval.compare_router_families fit --matrix <thư-mục-ma-trận-dev-v2> --embeddings <embeddings-dev.json> --labels data/family-labels --output data/family-best
```

Lệnh fit chỉ đọc dữ liệu dev, ghi `report.json` tổng hợp và artifact kèm SHA-256 trong `data/family-best/`. Giữ artifact riêng vì kNN chứa vector dev. Chỉ thêm `--calibration` nếu có tệp v3 đạt.

### Kết quả dev ngày 02/12/2026

Có 278 cặp chấm tự động đủ điểm, chia 5 fold với 68, 66, 48, 48, 48 ca. Cột phí so với strong gồm sinh + router. Khoảng tin cậy bootstrap 95% là delta so với Fixed-Luna, đơn vị điểm phần trăm (đpt).

| Chiến lược | Đúng/cặp | Phí so với strong | Gửi strong | Phí router (USD) | Delta [KTC 95%], đpt |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fixed-Luna | 236/278 | 3,30% | 0,00% | 0 | 0,00 [0,00; 0,00] |
| Fixed-GPT-5.4 | 234/278 | 100,00% | 100,00% | 0 | −0,72 [−3,96; 2,52] |
| Oracle | 245/278 | 6,69% | 3,24% | 0 | +3,24 [1,44; 5,40] |
| rules_best | 236/278 | 4,14% | 1,08% | 0 | 0,00 [0,00; 0,00] |
| llm_best | 237/278 | 65,63% | 35,61% | 0,01919460 | +0,36 [−1,08; 1,80] |
| embedding_best | 238/278 | 11,27% | 8,99% | 0,00042452 | +0,72 [0,00; 1,80] |

Logistic hòa Fixed-Luna về chất lượng. kNN và LLM có điểm quan sát cao hơn và tốn thêm chi phí. Cả hai khoảng tin cậy chứa 0. Các cấu hình được chọn trên chính kết quả dev ngoài fold, nên những khoảng này chưa phải bằng chứng độc lập về lợi thế chất lượng.

| Classifier, prompt v4 | Ca đã gọi | p50 / p95 | Quá 2.500 ms | Sai schema | Có usage |
| --- | ---: | ---: | ---: | ---: | ---: |
| GPT-5.4 nano | 350/350 | 1.266 / 1.750 ms | 5/350 (1,43%) | 0/350 | 345/350 |
| GPT-6 Luna | 350/350 | 1.156 / 1.641 ms | 2/350 (0,57%) | 0/350 | 348/350 |

| Artifact | Cấu hình | SHA-256 |
| --- | --- | --- |
| `rules_best.json` | Logistic, ngưỡng 0,80 | `1ad5a34532a0859ef603701ade8284726a598f5a63b2e0f2775f71c557e4fb5f` |
| `llm_best.json` | Luna v4, ngưỡng 0,90. Easy/medium → Luna, hard → GPT-5.4 | `21575106339191de1008df88402efe2fd2384a8e5f86bd129545c1752fcb5100` |
| `embedding_best.json` | kNN, k=3, ngưỡng 0,70 | `160c3b2c85322bcfba32616edf48fbdd9c7910e6789c82f1fb70a069a8e40079` |

H2 ghi sổ 0,07343400 USD đã quyết toán và 0,00387230 USD dự phòng cho lượt thiếu usage. H1 + H2 đã quyết toán 0,34853150 USD, tổng tính cả dự phòng là 0,35240380 USD. Cộng số đã ghi sổ từ các lượt trước, tổng tính vào trần 1,80 USD là 1,33404500 USD, còn 0,46595500 USD. H3 và bước chuẩn bị H4 có chi phí provider bằng 0.

## H3 · Đăng ký app pilot

Trên một phiên PowerShell đã kết nối PostgreSQL development, dùng ID của Admin đang hoạt động. Lệnh tạo cả hai app và audit trong cùng transaction. Nếu app đã tồn tại với cùng chủ sở hữu và còn hoạt động, lệnh giữ nguyên. App khác chủ hoặc bị tắt làm lệnh dừng.

```powershell
python -m eval.register_pilot_apps --admin-id <id-admin>
$env:F01_EXTERNAL_EGRESS_APP_IDS = 'pilot_it_helpdesk,pilot_cskh'
```

Đã chạy hai lần trên PostgreSQL dev với Admin đang hoạt động sở hữu PhungAPP - IT Helpdesk. Lần đầu tạo `pilot_it_helpdesk` và `pilot_cskh`, lần sau trả `đã có` cho cả hai. `require_egress_app` đạt với allowlist của phiên, mỗi app có một audit `application.create` và 0 Gateway key.

## H4 · Khóa, chạy và công bố sau khi có duyệt

Khóa ứng viên đã được tạo offline ở `data/heldout-candidate.json`. Khóa ghim cấu hình và SHA-256 của ba artifact, model, bảng giá và scorer `reference-v2`. Profile production là GPT-5.4 nano, prompt v4, confidence 0,70, timeout 2.500 ms và trần 64 token đầu ra. Chế độ đã duyệt có `judge_version: null`.

```powershell
python -m eval.run_router_heldout_final --lock --families data/family-best --candidate-lock data/heldout-candidate.json
```

SHA-256 của khóa đã tạo là `ce01251fd97cd204dbee5f92f00c2156daee51f2195b8bb2c703afdfe11c2c47`. Lệnh khóa từ chối ghi đè lên tệp đã có.

### Kiểm tra và chạy bằng PowerShell

Chạy từ worktree chứa `data/family-best/` và khóa đã duyệt. Script dùng Python ở `.venv` của repo gốc, đọc `OPENAI_API_KEY` và `DATABASE_URL` từ `.env` của repo gốc, rồi cấp egress cho `pilot_it_helpdesk,pilot_cskh` trong phiên gọi. Sau khi thoát, script khôi phục allowlist của phiên gọi.

Kiểm tra offline với đường dẫn giả ở ngoài repo, SHA giả định và ngân sách mẫu. `-PreflightOnly` chỉ kiểm tra đường dẫn, định dạng SHA, ngân sách, trạng thái lượt theo SHA, khóa, key và trạng thái hai app trong PostgreSQL. Chế độ này kết thúc trước khi mở nội dung tệp hoặc gọi runner.

```powershell
$fixturePath = Join-Path ([IO.Path]::GetTempPath()) ('p135-preflight-only-' + [guid]::NewGuid().ToString('n') + '.jsonl')
./eval/run_heldout_operator.ps1 -SealedPath $fixturePath -ExpectedSha256 ('b' * 64) -BudgetUsd '0.60' -PreflightOnly
```

Phụng chạy lượt thật bằng đường dẫn tuyệt đối ngoài repo và SHA đã xác nhận, với trần USD của lượt được duyệt.

```powershell
./eval/run_heldout_operator.ps1 -SealedPath $sealedPath -ExpectedSha256 $sealedSha -BudgetUsd $approvedBudget
```

Sau preflight, script gọi runner bằng lệnh tương đương bên dưới và in đường dẫn báo cáo cùng lệnh publish.

```powershell
python -m eval.run_router_heldout_final --families data/family-best --candidate-lock data/heldout-candidate.json --sealed-test $sealedPath --expected-sha256 $sealedSha --budget-usd $approvedBudget
```

Bảy chiến lược là `fixed_cheap`, `fixed_strong`, `rules_only`, `classifier_prod`, `rules_best`, `llm_best` và `embedding_best`. G-Core tính theo từng chiến lược. Cổng chất lượng yêu cầu chênh lệch ít nhất −5 điểm phần trăm so với Fixed-strong, còn phí generator + router tối đa 70% của Fixed-strong. Báo cáo tính bootstrap theo cặp 95% với cả hai baseline trên nhóm cùng đủ điểm.

### Ước tính phí theo số ca tự động

Khi judge tắt, runner chỉ chạy các ca không phải rubric. G-Core áp dụng cho nhóm tự động. G-Core toàn bộ thiếu độ phủ nếu bộ test có rubric.

Chi phí dự kiến bằng chi phí trung bình cho một ca tự động trên dev nhân với số ca tự động thực tế. Trên 278 ca dev, tổng phí của bảy chiến lược trung bình là **0,00275971 USD phí sinh** và **0,00022226 USD phí router** cho mỗi ca. Phí judge bằng 0 USD. Phí sinh lấy từ ma trận đã đo, gồm các lượt sinh của tool. Phí router gồm classifier, embedding và khoản dự phòng khi thiếu usage.

| Số ca tự động (ví dụ) | Sinh (USD) | Router (USD) | Judge (USD) | Tổng (USD) |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 0,27597 | 0,02223 | 0 | 0,29820 |
| 120 | 0,33116 | 0,02667 | 0 | 0,35784 |
| 160 | 0,44155 | 0,03556 | 0 | 0,47711 |

Số ca tự động chưa biết trước. Trần USD của lượt thật cần dư cho chi phí fallback và retry nếu phát sinh. Runner chặn chạy lại cùng SHA ngay khi lượt đã bắt đầu, kể cả khi hết ngân sách hoặc tiến trình dừng giữa chừng.

Tiến độ và báo cáo nằm ở `eval/results/heldout-final/<sha-256>/`, bị Git bỏ qua. Tiến độ dùng số thứ tự ca và metadata.

```powershell
python -m eval.run_router_heldout_final publish --sha256 $sealedSha
```

Lệnh kiểm whitelist và sao chép riêng báo cáo tổng hợp sang `eval/results/heldout-final-published/<sha-256>/` để có thể commit.

## Vận hành Pair 2 khi provider giới hạn tốc độ

Chạy từ worktree chứa thư mục artifact, khóa Pair 2 và lịch sử lượt trước. Dùng cấu hình PostgreSQL và key theo phiên vận hành, với allowlist `F01_EXTERNAL_EGRESS_APP_IDS=pilot_it_helpdesk,pilot_cskh`. Lệnh probe xác minh hai app active và chỉ gửi câu tổng hợp ngắn. Dùng số ca tự động đã biết để ước tính. Nếu biết số ca tool thì truyền thêm `--tool-cases`, nếu thiếu thì lấy cận trên là toàn bộ số ca tự động.

```powershell
python -m eval.run_router_pair2_heldout preflight --families data/family-best-pair2 --candidate-lock data/heldout-candidate-pair2.json --automatic-cases 100
```

Preflight gọi mỗi model trong khóa tối đa một lần, gồm hai model sinh, hai classifier và model embedding. Trần chung là **0,02 USD**. Nếu một probe trả 429, runner dừng preflight ngay. Hạn mức ngày đọc được phải đủ cho ước tính lượt gọi tối đa của từng model. Header vắng mặt nghĩa là chưa xác minh được hạn mức đó. Báo cáo in HTTP status, hạn mức đọc được, số lượt dự kiến, nhịp gọi và ước tính thời gian từ độ trễ probe, **chưa tính retry**. Biên bản và sổ nằm trong `data/pair2-rate-preflight/`. Một lượt preflight khác cần đường dẫn `--output` riêng và ngân sách được duyệt.

Runner Pair 2 yêu cầu preflight đạt với đúng SHA khóa. Theo mặc định, nó dùng `data/pair2-rate-preflight/report.json`. Nếu đặt tên khác, truyền `--rate-preflight <report.json>` khi gọi runner trực tiếp. Mỗi provider có một luồng tuần tự cho cả lượt sinh, classifier và embedding. Khoảng nghỉ tối thiểu của Gemini là 6,5 giây hoặc chậm hơn nếu header RPM yêu cầu. Khi gặp HTTP 429, runner thử lại tối đa 5 lần với backoff lũy thừa và chờ ít nhất `Retry-After` nếu có. Nếu provider yêu cầu chờ hơn 120 giây, runner ghi lỗi cho ca hiện tại và giữ mốc chờ cho các ca sau. Báo cáo đếm retry theo chiến lược và provider trong `overhead.retry_counts`. Thời gian quan sát gồm cả lúc chờ hạ tầng.

Retry này thuộc hạ tầng đo. Trong F01, một lượt logic vẫn có đúng một model và chính sách fallback giữ nguyên. Chỉ khi cạn retry hoặc provider yêu cầu thời gian chờ vượt giới hạn mới ghi `provider_error` cho HTTP 429. Sổ quyết toán 0 USD cho HTTP 429/503 thiếu usage theo F01-07. Lỗi khác thiếu usage tiếp tục giữ khoản dự phòng.

### Hủy lượt hỏng và chạy lại

Chỉ dùng `void` cho lượt Pair 2 đã dừng vì ngân sách hoặc có hơn 5% kết quả `provider_error`. Lượt hoàn tất không thể void. Với lượt cũ chưa lưu SHA khóa, truyền tệp khóa gốc để đối chiếu nội dung đã lưu trước khi tính SHA. Tham số `--results-dir` dùng khi cần chỉ thẳng vào thư mục kết quả của worktree chứa lượt hỏng.

```powershell
python -m eval.run_router_heldout_final void --sha256 $sealedSha --reason $reason --candidate-lock data/heldout-candidate-pair2.json
```

Lệnh chuyển cả thư mục sang `eval/results/heldout-final-void/<sha>-<lần>/` và ghi `VOID.json` với lý do, SHA khóa, thời điểm, số lượt và tổng sổ. Thư mục này bị Git bỏ qua. Sau khi preflight đạt, chạy lại ở cùng worktree tối đa một lần và dùng đúng tệp khóa theo SHA đã lưu. Báo cáo mới có `attempt: 2` và `void_record` trỏ tới biên bản.
