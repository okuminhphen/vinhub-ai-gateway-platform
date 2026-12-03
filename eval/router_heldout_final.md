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

## Vận hành Pair 2 với lượt sinh dùng chung

Pair 2 chạy Fixed-cheap và Fixed-strong trước cho mỗi ca. Các router vẫn tự phân loại và chọn tuyến. Khi một chiến lược gửi đúng payload đã che PII đến đúng model trong cùng ca, runner dùng lại phản hồi, usage và độ trễ lần gọi thật. Ca tool dùng lại từng lượt theo chuỗi payload, rồi vẫn thực hiện tool và chấm theo cách cũ. Lỗi provider cũng dùng lại. F01 vẫn áp dụng fallback theo tuyến đã khóa. Cách đo trên cùng bộ câu trả lời theo model tương tự phương pháp của [RouterBench](https://arxiv.org/abs/2403.12031). Pair 2 dùng cách này để giảm lượt Flash-Lite trong hạn mức miễn phí 500 lượt/ngày của project.

Bộ lưu chỉ tồn tại trong bộ nhớ của từng ca. Báo cáo có `generation_mode: shared_per_case_model`, số lượt gọi thật theo model và số lần dùng lại theo chiến lược. Chi phí mỗi chiến lược gồm phí router thật và phí theo usage của lượt sinh nó dùng. Độ trễ gồm thời gian router thật cộng thời gian đã đo của các lượt sinh đó, kể cả chờ hạ tầng. Sổ ngân sách ghi mỗi cuộc gọi thật một lần.

### Kiểm tra trước khi chạy

Chạy từ worktree `router-pair2` có khóa, artifact và lịch sử void. Người vận hành cung cấp đường dẫn và SHA tập thử. Với `-PreflightOnly`, có thể dùng đường dẫn không tồn tại bên ngoài repo và SHA giả 64 ký tự. Script chỉ kiểm cấu hình, quyền egress, khóa và gửi probe tổng hợp có trần **0,01 USD**.

```powershell
./eval/run_heldout_operator.ps1 -SealedPath $sealedPath -ExpectedSha256 $sealedSha -BudgetUsd $approvedBudget -CandidateLock data/heldout-candidate-pair2.json -AutomaticCases 100 -ToolCases $approvedToolCount -ProviderDailyLimit 'gemini=500' -ProviderDailyRemaining "gemini=$geminiRemaining" -RatePreflight data/pair2-rate-preflight/approved.json -PreflightOnly
```

`-ToolCases` nhận số lượng ca tool đã được xác nhận. Nếu bỏ qua, preflight lấy cận trên là toàn bộ số ca tự động. `-ProviderDailyRemaining` nhận số lượt còn lại do người vận hành xác minh, dùng khi provider thiếu header hạn mức còn lại. Mặc định Gemini là 500 lượt/ngày. Lệnh Python tương ứng nhận `--provider-daily-limit gemini=500` và `--provider-daily-remaining gemini=<số còn lại>`.

Preflight ước lượng một lượt sinh ở cận dưới và tối đa bốn lượt cho mỗi ca tool ở cận trên, mỗi model có chuỗi riêng. Phần OpenAI cộng lượt của Nano, Luna và embedding cho từng ca. Cận trên cộng 10% dự phòng retry, làm tròn lên theo provider. Preflight dừng nếu cận trên vượt 80% số lượt còn lại hoặc chưa xác minh được số dư Gemini. Thời gian ước tính dựa trên nhịp gọi và độ trễ probe, chưa tính retry.

Sau khi preflight đạt, chạy với đường dẫn và SHA thật cùng biên bản vừa tạo.

```powershell
./eval/run_heldout_operator.ps1 -SealedPath $sealedPath -ExpectedSha256 $sealedSha -BudgetUsd $approvedBudget -CandidateLock data/heldout-candidate-pair2.json -RatePreflight data/pair2-rate-preflight/approved.json
```

Runner kiểm SHA khóa và quota trước khi gửi dữ liệu. Mỗi provider có một luồng gọi. Gemini nghỉ tối thiểu 6,5 giây hoặc chậm hơn nếu header RPM yêu cầu. HTTP 429 do tốc độ được thử lại tối đa 5 lần theo backoff và `Retry-After`. Đây là retry của hạ tầng đo, trước khi F01 xử lý lỗi theo policy. HTTP 429 có quota ngày hoặc yêu cầu chờ quá 120 giây làm runner dừng ngay với lý do `hết hạn mức ngày`. Khi Gemini báo hết quota ngày ở preflight, giờ reset dự kiến được in theo giờ Việt Nam, chuyển từ nửa đêm giờ Pacific. [Tài liệu hạn mức Gemini](https://ai.google.dev/gemini-api/docs/rate-limits)

### Hủy lượt hỏng và chạy lại

Dùng `void` cho lượt Pair 2 chưa hoàn tất vì hết ngân sách, quota ngày hoặc có hơn 5% kết quả `provider_error`. Với lượt cũ chưa lưu SHA khóa, truyền tệp khóa gốc để đối chiếu. `--results-dir` chỉ đến thư mục kết quả của worktree chứa lượt hỏng khi chạy lệnh từ nơi khác.

```powershell
python -m eval.run_router_heldout_final void --sha256 $sealedSha --reason $reason --candidate-lock data/heldout-candidate-pair2.json
```

Lệnh chuyển thư mục sang `eval/results/heldout-final-void/<sha>-<lần>/`. `VOID.json` ghi lý do, SHA khóa, thời điểm, số lượt và tổng sổ. Thư mục bị Git bỏ qua. Chạy lại cùng SHA tối đa một lần với đúng khóa và cùng lịch sử void. Báo cáo mới ghi `attempt: 2` và đường dẫn `void_record`.
