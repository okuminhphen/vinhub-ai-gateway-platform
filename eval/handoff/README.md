# Bàn giao eval định tuyến AIP-01

## Hiện trạng 04/12/2026

1. **Lập ma trận fixed trên dev Clean v2.** Tập có 350 ca, gồm 278 ca chấm tự động. [Dev Router v2](../results/router-v2/DEV_REPORT.md) · [Dev Pair 2](../results/router-pair2/DEV_REPORT.md)
2. **Quyết định có đáng dùng router.** Với Luna/GPT-5.4, oracle đúng 245/278 so với Fixed-Luna 236/278, nên giữ Fixed-Luna làm lựa chọn trên dev. Với Flash-Lite/GPT-5.4, oracle đúng 247/278 so với Fixed Flash-Lite 157/278, nên thử router. [Luna/GPT-5.4](../router_heldout_final.md#kết-quả-dev-ngày-02122026) · [Pair 2](../results/router-pair2/DEV_REPORT.md)
3. **So router trên dev rồi khóa ứng viên.** So rules, logistic, classifier LLM (GPT-5.4 nano, GPT-6 Luna) và kNN embedding với random cùng tỷ lệ gửi model mạnh và oracle. Khóa cấu hình và artifact bằng SHA-256 trước held-out. [So sánh và khóa lượt 1](../router_heldout_final.md) · [Đối chứng dev Pair 2](../results/router-pair2/DEV_REPORT.md)
4. **Công bố kết quả held-out niêm phong sau khi khóa.** Lượt 1 chấm 116 ca tự động. Pair 2 chấm 100 ca tự động ở attempt 2, sau khi attempt 1 bị hủy vì quota và ngân sách. Mỗi tập có một kết quả công bố. [Báo cáo lượt 1](../results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/REPORT.md) · [Cận G-Core lượt 1](../results/heldout-final-published/11ea2775b3e2cba31c981a7d7deffe30dfe9f841bb7c2e67784871f4a53baad7/G_CORE_BOUNDS.md) · [Báo cáo Pair 2](../results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/REPORT.md) · [Cận G-Core Pair 2](../results/heldout-final-published/40d61582284f65190ee9d176e0e23003692fff2d8b9987e03f65edaac7270606/G_CORE_BOUNDS.md)

Bốn bước đã hoàn tất. Các mục dưới đây lưu lại bối cảnh của đợt bàn giao cũ.

## Bối cảnh lịch sử

Cập nhật 26/11/2026. Mục tiêu là chọn classifier cho F01 bằng bằng chứng F05, theo thứ tự **chất lượng > chi phí > độ trễ**. GPT‑5.4 nano v1 là baseline hiện tại của eval. Cấu hình mặc định trong repo vẫn là `F01_CLASSIFIER_MODEL=gpt-4o-mini`. Đọc [prompt giao việc cho Claude Opus](CLAUDE_PROMPT.md) để tiếp tục.

## Hiểu đúng hai phép đo

- **Classifier và quyết định định tuyến.** Classifier trả `task_type`, `difficulty` và `confidence`. F01 áp policy F03 của app để chọn `model_id`. Đo độ khớp nhãn riêng khi có nhãn thật. Để đo chất lượng tuyến, tra xem model được chọn có câu trả lời đạt trên ma trận model cố định đã chấm hay không. Ghi riêng quyết định khi có nhãn và kết quả fallback.
- **End-to-end.** Cho gateway thực thi model đã chọn qua LiteLLM. Chấm câu trả lời cuối hoặc kết quả tool, đo chi phí và thời gian của toàn request, gồm classifier, generator, retry và fallback. Mỗi doanh nghiệp cấp catalog và policy. Cặp model trả lời của pilot là tham số của phép thử.

Các điểm vào chính gồm [classifier F01](../../src/gateway/prompt_classifier.py), [router F01](../../src/gateway/prompt_routing.py), [LiteLLM adapter](../../src/gateway/adapters/litellm_provider.py), [isolated live executor](../../src/evaluation/live_execution.py) và [spec F05](../../specs/006-f05-evaluation-optimization/spec.md).

## Dữ liệu và runner

| Tài sản | Vị trí và cách dùng |
| --- | --- |
| IT Helpdesk và CSKH | [Pilot synthetic](../datasets/routing_pilot). Mỗi app có 200 ca, gồm 160 dev và 40 held-out, cùng `db.json` phục vụ tool lookup. Có 80 ca tool mỗi app, gồm ca không tìm thấy và ca cần hai lượt đọc. |
| Ba bộ người dùng gửi | [Dữ liệu chuẩn hóa](../datasets/routing_supplement), gồm 150 ca trả lời, 131 ca classifier và 24 dòng ca biên. Manifest ghi hash nguồn và ca trùng. Lớp benchmark hợp nhất xử lý theo mục đích chấm của từng bộ. |
| So sánh domain | [48 ca xác nhận](evidence/pilot-cohort-48.json) nằm trong combined dev và có lineage tách khỏi 24 ca tuning. Đây là tập xác nhận pilot đã dùng. Bộ `test.jsonl` của hai app có vai trò held-out riêng và cần kiểm tra lineage trước vòng tới. |
| RouterBench 0-shot | [24 ca smoke](evidence/public-benchmark-smoke.json) với ID, revision, hash, điểm và phí lịch sử. Khi mở rộng, khóa tập câu trước khi đo và tách mẫu smoke đã xem khỏi test mới. [Nguồn RouterBench](https://huggingface.co/datasets/withmartian/routerbench) |
| Chatbot Arena 55K | Cùng file evidence có thống kê đủ 57.477 phiếu. Có 576 trận khớp cặp GPT‑3.5 Turbo/GPT‑4 Turbo lịch sử, gồm 142 hòa. Hai model trả lời hiện tại của pilot không xuất hiện theo tên. Dùng để đo mức đồng ý với người dùng khi có đúng cặp và cách xử lý hòa rõ ràng. [Nguồn Arena](https://huggingface.co/datasets/lmarena-ai/arena-human-preference-55k) |

Chạy từ root bằng Python có dependencies trong `requirements.txt`. Hai lệnh đầu chạy offline. Lệnh thứ ba xem tham số cho CLI classifier live.

```bash
python -m eval.run_pilot
python -m eval.run_combined_routing
python -m eval.run_classifier_eval --help
```

[Cách chạy live, F05 fixture và các tham số](../README.md). Groq dùng `GROQ_API_KEY`, Gemini dùng `GEMINI_API_KEY` và OpenAI dùng `OPENAI_API_KEY` trong môi trường của worktree chạy eval. Với luồng Gateway, catalog và app scope phải xác minh trước khi bật egress ở `F01_EXTERNAL_EGRESS_APP_IDS`. Đọc `--help` của runner để đối chiếu tham số. CLI sản phẩm và evidence dùng đường dẫn tương đối từ root. Các script thử nhanh và logs cục bộ nằm ở `eval/results/f05-pilot/` nếu có trên máy từng chạy. Fresh checkout có dataset, entry point chính thức và evidence bên dưới.

<a name="kết-quả-đã-có"></a>

## Lịch sử · Kết quả đã có

Ghi nhận ngày 26/11/2026, đã được thay bằng các bước ở trên.

Vòng 25/11 đã đối chiếu lại đúng GPT‑5.4 nano v1 trên 48 ca xác nhận và so các chiến lược trên 64 ca text held-out. Trên held-out, GPT‑5.4 mini fixed đạt 55/64, rules-only đạt 44/64 và cả Nano lẫn Qwen đạt 42/64. Kết quả này cập nhật đánh giá khả năng áp dụng routing của pilot. [Báo cáo vòng mới](../results/f05-route-quality/REPORT.md) · [Dữ liệu tổng hợp](../results/f05-heldout-e2e/report.json).


| Lượt đo | Kết quả và quyết định |
| --- | --- |
| Nano v1/v2, 24 dev | v1 chọn tuyến đạt 20/24 so với 19/24 của v2. p95 1,453 s so với 1,875 s. Phí classifier khoảng 118 so với 152 USD/triệu lượt. Giữ v1. [Evidence](evidence/pilot-nano-prompt-comparison.json) |
| Nano/Qwen, 48 ca cùng lượt | Nano 40/48, Qwen 39/48 về chất lượng lựa chọn. Qwen p95 0,625 s so với Nano 1,375 s, phí khoảng 404 so với 121 USD/triệu lượt. Qwen gặp 429 trong hai lượt xác nhận sau. [Evidence](evidence/pilot-classifier-comparison.json) |
| Nano, xác minh end-to-end | Nano chọn tuyến đạt và trả lời đạt 41/48 ở lượt xác minh riêng. Có 23/48 nhãn difficulty khớp ở lượt đó. Lượt so Gemini mới hơn của Nano cũng chọn tuyến đạt 41/48, với 25/48 nhãn difficulty khớp và 1 timeout. [Evidence end-to-end](evidence/pilot-end-to-end.json) · [Ma trận model cố định](evidence/pilot-fixed-matrix-48.json) |
| Gemini 3.5 Flash‑Lite, 48 ca mới | Có 23 nhãn hợp lệ. Policy đạt 41/48 khi tính fallback, với 22 ca đạt qua fallback do lỗi classifier. Sáu bản Gemini khác thiếu nhãn hợp lệ để xếp hạng trên dev. [Evidence](evidence/pilot-classifier-comparison.json) |
| RouterBench, 24 ca | Nano 17/24, bằng fixed-cheap. Fixed-strong 18/24, oracle 20/24. Nano bỏ lỡ cả 3 ca chỉ model mạnh giải được. Gemini 18/24 gồm fallback và chỉ 12 nhãn hợp lệ. Qwen dừng ở lượt 4 do 429. [Evidence](evidence/public-benchmark-smoke.json) |

Trong pilot, easy/medium đi GPT‑OSS 120B. Hard, confidence thấp hơn 0,6 hoặc classifier lỗi đi GPT‑5.4 mini. Timeout classifier 4.000 ms. Cặp này thuộc cấu hình thí nghiệm. Báo cáo matrix ghi 1 kết quả GPT‑OSS 120B chưa quan sát được do 429. Số 85,4% là kết quả pilot trên 48 ca, còn nhãn difficulty khớp và chất lượng lựa chọn là hai chỉ số khác nhau. Phí theo token usage và đơn giá của lượt chạy. Đọc source, coverage và lỗi trước khi so các số.

## Lịch sử · Việc tiếp theo

Ghi nhận ngày 26/11/2026, đã được thay bằng các bước ở trên.

PhungAPP dùng cấu hình F01 và D08 đã duyệt ngày 29/11/2026. Draft `policy_v18` đã validate F03. Dự phòng cả hai lượt hard vừa cap ở 15/15 ca dev. Lượt held-out `eval_dccddbeed30f465f8df8f7c0a210ad78` đạt 59/60, p95 2.297 ms, 0 vi phạm an toàn và chi phí ứng viên 0,01623135 USD. Fixed Gemini chỉ hoàn tất 48/60, nên cổng trả `insufficient_data`. Active vẫn là `policy_v15`. Lượt chạy lại `eval_8198e6f06b434a808f7a39429d990a59` đạt 58/60 nhưng cổng trả `fail` do một vi phạm an toàn. Fixed Gemini có 47/60 ca chấm được và ứng viên thiếu số đo chi phí ở một ca. [Validation và các chỉ tiêu](../../specs/006-f05-evaluation-optimization/validation.md#kết-quả-held-out-v18--29112026)

Vòng 29/11 bổ sung ma trận Clean v1 và thử v4 trên 30 ca dev IT Helpdesk qua F01. V4 đưa cả 2 ca strong-only đi tuyến mạnh, còn v1 bỏ lỡ 1 ca ở ngưỡng 0,60. V4 hai tuyến ở 0,70 và v1 ba tuyến ở 0,70 đều đạt 25/30 khi ghép với ma trận, với lợi thế chi phí nghiêng về v1. Lượt thử classifier quyết toán 0,00786035 USD. [Số đo v4](../results/f05-classifier-v4-dev/REPORT.md)

Cổng `PhungAPP / policy_v11` vẫn chưa đạt. Bằng chứng lịch sử có 53/60 điểm, 3 vi phạm an toàn và thiếu dữ liệu chi phí/delta. Catalog hiện tại đã đổi revision của ba model trong snapshot, nên cần khóa ứng viên mới và trần ngân sách phù hợp trước lượt held-out mới. Clean v1 đạt 32/36 so với 28/36 trên benchmark hai miền riêng. [Validation F05](../../specs/006-f05-evaluation-optimization/validation.md#định-tuyến-và-quality-f04--29112026) · [Clean v1](../results/f05-clean-2domain-heldout/REPORT.md)

1. Khóa manifest 300–500 ca public có revision/hash, phân nhóm và kiểm tra trùng nội dung/lineage. Giữ dev để điều chỉnh. Tách báo cáo public, domain và tool call. So độ phủ của bộ test mới với các nhóm medium và strong-only.
2. Ghim cùng một snapshot catalog và policy cho mọi classifier. Tạo ma trận trả lời một lần cho mỗi cặp case/model qua LiteLLM của fleet hiện tại, chấm bằng predicate/reference hoặc rubric đã duyệt. Tách lỗi provider và kết quả chưa quan sát được. Dùng điểm RouterBench lịch sử cho báo cáo replay riêng.
3. So Nano v1, Qwen và Gemini 3.5 Flash‑Lite trên cùng case IDs. Dùng fixed-cheap, fixed-strong, rules-only và oracle làm đối chứng. Báo độ khớp nhãn khi có nhãn chuẩn, chất lượng tuyến cả có và thiếu fallback, tỷ lệ chọn đúng trên ca strong-only, p50/p95, tỷ lệ lỗi và phí classifier, generator và tổng. Kèm khoảng tin cậy cho so sánh theo cặp và phạm vi ngoại suy.
4. Sau khi khóa ứng viên trên dev, chạy lại hai ứng viên dẫn đầu end-to-end trên tập xác nhận mới, có cả ca tool. Ưu tiên ngưỡng chất lượng đã thống nhất theo nhóm, sau đó xét chi phí và latency. Khi quota chặn, lưu lượt chưa hoàn tất và thời điểm thử lại nếu có, rồi hoàn tất phần còn chạy được. Đề xuất ứng viên và bằng chứng hồi quy để Admin xem xét theo HITL của F03/F05.

Các bản tóm tắt trong `evidence/` chỉ chứa số đo, trạng thái, ID và hash cần đối chiếu. API key, file cấu hình local, download gốc và raw logs nằm ngoài bằng chứng bàn giao. Giữ egress và PII masking trong luồng thật, kể cả với model dự phòng.
