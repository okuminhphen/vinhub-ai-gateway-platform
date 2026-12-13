# Nghiệm thu F01 T023

Nhánh `codex/f01-t023-active-policy` bắt đầu từ `origin/develop` tại `558901b`, sau khi F03 Models & Policies merge qua PR #14.

## Playground đến PostgreSQL

Edge chạy Playground hiện có, FastAPI và PostgreSQL 17 thử nghiệm. Small LLM và biên `litellm.acompletion` dùng fixture để kiểm tra kết quả xác định được. Các request dưới đây dùng policy `policy_v1` và lưu trace trong DB thử.

| Ca và phần hiển thị | Confidence | Model đầu tiên → model trả lời | Request ID |
| --- | --- | --- | --- |
| Easy, đổi hai giờ thành phút | 0.95 | `gpt-5-nano` → `gpt-5-nano` | `req_64f1852701364e52b47bddb4a560f7ee` |
| Medium, sắp xếp rồi đếm tên | 0.90 | `gpt-5-mini` → `gpt-5-mini` | `req_36d50b66488d407784479f079fbb30b8` |
| Hard, so sánh PostgreSQL/MongoDB | 0.93 | `gpt-5-mini` → `gpt-5-mini` | `req_c8e994f422cd414a942d779954db7254` |
| Easy, timeout giả lập | 0.95 | `gpt-5-nano` → `gemini-3.5-flash-lite` | `req_dddded34403f4764adf91b2a4a88506a` |

Playground hiển thị task, độ khó, confidence, model, câu trả lời và View Trace. Trace của ca dự phòng có đúng hai attempt `timeout`, `success`. Với câu PostgreSQL/MongoDB, test adapter xác nhận cap 1.536 token tới LiteLLM bằng `max_completion_tokens`. Nội dung trong bảng là phản hồi fixture.

## Ca tự động

- Đọc active đúng một lần mỗi request. Cùng một prompt đi qua provider đầu tiên khi policy bị đổi giữa lượt. Fallback vẫn ghi bản cũ và request sau lấy bản mới. Ca này ghi `req_bb411b33d0964a0d8cd9415afe6a73a8` cho request trước và `req_6ceaf04c6d0f427b8ed189ff7423a126` cho request sau. Policy global có hiệu lực cho app chưa cài policy riêng, và app có policy riêng dùng đúng bản đã áp dụng.
- Dùng tuyến theo task/độ khó rồi `default`. Classifier thiếu tín hiệu dùng tuyến an toàn của F03. Model chỉ định đi thẳng đến model đã cấp phép, ngoài phạm vi trả 403. App thiếu quyền egress hoặc thiếu active không dispatch. Model có revision catalog lệch bị loại.
- Timeout có thể fallback nếu còn ngân sách. Hết ngân sách không dispatch lượt kế tiếp. Hết token khi chưa có nội dung và phản hồi rỗng kết thúc với hai mã riêng. Trace còn usage và giá các lượt lỗi có số liệu. PII tổng hợp được che trước classifier và ở từng attempt.
- Regression gate và xác nhận Admin của F03 tiếp tục dùng luồng hiện có. Fixture PASS chỉ thiết lập trạng thái active trong DB thử. F03 hiện chưa có trường cho phép fallback theo mã lỗi. T023 dùng quy tắc timeout-only và bàn giao phần mở rộng taxonomy cho F03.
- Kho trace dùng các bảng và cột hiện có. Lưu `model_price_id` theo giá ghim tại thời điểm dispatch.

## Lệnh kiểm tra

| Lệnh | Kết quả |
| --- | --- |
| `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm | 538 đạt |
| `python -m ruff check src/ tests/` | Đạt |
| Edge headless với frontend production build, FastAPI, PostgreSQL 17 và fixture provider | Bốn ca Playground đạt |
| Kiểm tra HTTP của SDK LiteLLM với transport giả lập và chặn DNS | Đúng endpoint, nội dung và cap của cả ba model |
| `docker build --tag p135-f01-t023:verify .` và `pytest tests/test_services/test_litellm_provider.py` trong container `--network none` | Build đạt, tokenizer đã có trong ảnh, 11 test adapter đạt |

## Staging và bàn giao F05

Chưa có profile staging xác nhận quyền model, quota và egress cho policy active F03. Ba model OpenAI/Gemini trong lượt nghiệm thu này đều dùng fixture. Hiệu chuẩn ngưỡng classifier trên tập có nhãn, kiểm chứng ngân sách và chạy lại ca PostgreSQL/MongoDB với provider thật là các bước staging còn mở. Cấu hình demo local giữ đường chạy riêng.

F05 dùng request ID để nối Gateway/Playground với trace, dùng policy ID/version để đọc ứng viên, rồi ghim hash, revision và lịch giá trong bằng chứng eval. [Trường trace, ví dụ request và cách tái hiện](contracts/f01-routing.md#t023--giao-diện-active-và-dữ-liệu-bàn-giao-f05)

## Kiểm tra lại hai lỗi review PR #15

Mốc đối chiếu `c77ec4d`. Hai ca PostgreSQL tái hiện lỗi trên mã cũ và đạt sau bản sửa.

- **P1 — Giá tương lai.** Cùng prompt Playground vẫn gọi `gpt-5-nano` sau khi Admin thêm giá có hiệu lực ngày hôm sau. Policy version, `model_price_id` và chi phí trong trace giữ nguyên. Candidate mới ghim bảng giá mới và đổi fingerprint. API vẫn yêu cầu evidence regression trước khi kích hoạt.
- **P2 — Giới hạn token.** POST và PATCH model trả HTTP 422 tại `body.capabilities.max_output_tokens` cho chuỗi, boolean, số thập phân, 0, số âm và `null`. Số nguyên 1536 và trường vắng mặt đều hợp lệ. Với dữ liệu cũ chèn trực tiếp vào PostgreSQL, Validate Policy chỉ ra ID model và `capabilities.max_output_tokens`. Sau khi sửa và kích hoạt phiên bản mới bằng fixture, Gateway gửi `max_completion_tokens=1536` tới adapter LiteLLM thử nghiệm.

| Lệnh kiểm tra | Kết quả |
| --- | --- |
| `python -m pytest tests/postgres/test_active_policy_gateway.py -k 'future_price or legacy_output' -v --tb=short` với `P135_TEST_POSTGRES_URL` trỏ cụm PostgreSQL 17 riêng | 2 đạt |
| `python -m pytest tests/test_api/test_admin_policy.py -k output_token_limit -v --tb=short` | 9 đạt |
| `python -m ruff check src/ tests/` | Đạt |
| `python -m pytest tests/ -v --tb=short` với `APP_ENV=development` và `P135_TEST_POSTGRES_URL` trỏ cụm PostgreSQL 17 riêng | 550 đạt |
| Kiểm tra schema capability trong Docker Python 3.11, `--network none` | Đạt |

Nghiệm thu provider thật và tích hợp evidence production của F05 vẫn thuộc bước sau.

## T024–T027 — So sánh ba cách định tuyến

Lượt nghiên cứu ngày 25/11/2026 ở nhánh `feature/f01-router-comparison`, tách từ `develop` tại `2621e5c`. Các lệnh bên dưới là lệnh lịch sử. Bản tích hợp tách từ `origin/develop` chạy rule offline theo mặc định và yêu cầu cờ live, app được phép egress và ngân sách cho hai chế độ gọi OpenAI. Báo cáo JSON của từng lượt nằm trong `eval/results/router-comparison/` và bị Git bỏ qua. [R06](research.md#r06--so-sánh-rule-embedding-và-llm-routing) · [Cách chạy hiện tại](../../eval/README.md#so-sánh-phương-pháp-chọn-classifier)

| Lệnh | Kết quả |
| --- | --- |
| `python -m pytest tests/test_services/test_embedding_classifier.py tests/test_services/test_router_comparison.py -v` | 32 đạt, gồm kiểm tra 5 phần không chung mẫu câu hay nội dung |
| `python -m eval.run_router_comparison accuracy` với `OPENAI_API_KEY` | 259 câu × 3 lượt cho Embedding và LLM, 1 lượt cho Rule. 0/777 lượt gọi lỗi ở mỗi cách. Embed kho 636 câu mẫu tốn 0,00105 USD. |
| `python -m eval.run_router_comparison load` với `OPENAI_API_KEY` | 3 lượt × 100 request ở mức 1, 10, 25, 50 và 100. Không có 429. LLM có 1–2/300 request vượt hạn 4 giây ở mức 25 trở lên. Lượt chạy trước bị mất kết nối tới OpenAI (`APIConnectionError`) nên đã bỏ và chạy lại. |
| `python -m ruff check src/ tests/ eval/run_router_comparison.py` | Đạt |
| `python -m pytest tests/ -q` với `APP_ENV=test`, `LIVE_DEMO_ENABLED=false`, `OPENAI_API_KEY=test-key` và `DATABASE_URL` SQLite như CI | 629 đạt, 54 bỏ qua, 6 lỗi. Cả 6 lỗi ở `test_litellm_provider.py` vì venv local chưa cài gói `litellm`. |

Lần đo đầu chỉ loại câu mẫu cùng lineage với bộ C. Câu mẫu vẫn chung mẫu câu với bộ B nên embedding đạt 80/80 ở B. Runner hiện dùng kiểm định chéo 5 phần theo mẫu câu và kết quả cũ đã bị thay trong R06.

Tìm láng giềng bằng vòng lặp Python mất khoảng 38 ms mỗi request và chặn event loop khi tải cao. Bản hiện tại dùng `math.sumprod`; với kho 636 câu, thông lượng embedding vẫn dừng quanh 70 req/s. Độ trễ mạng dao động giữa các lượt, nên runner chạy xen kẽ các cách và mức tải rồi lấy trung vị.

Chưa chạy end-to-end qua `run_routing_eval.py` vì máy chưa có PostgreSQL, policy F03 và app F02 của pilot. Chất lượng câu trả lời lấy từ ma trận đã chấm thay cho bước này.

## F01-07 — Fallback theo loại lỗi (2026-11-29)

Nhánh `feature/f01-fallback-on-errors` từ `origin/develop` tại `821f0ad`. Phần này thay quy tắc timeout-only ghi ở mốc T023. [Bảng loại lỗi](spec.md#f01-07--fallback-theo-loại-lỗi) là đề xuất chờ nhóm duyệt.

- **Phân loại qua lớp HTTP của LiteLLM.** Với OpenAI, Gemini và Groq, transport giả lập và chặn DNS trả HTTP 400, 401, 403, 404, 408, 422, 429, 500, 502, 503, 504, 529, lỗi kết nối, đứt đường truyền, hết giờ và lỗi xử lý nội bộ. Quan sát trên `litellm==1.110.2`: lỗi kết nối của OpenAI và Groq đi ra dưới dạng `InternalServerError` mã 500, Gemini 502 đi ra dưới dạng `APIConnectionError`, nên phân loại dùng nguyên nhân gốc.
- **Kết nối bị từ chối thật.** Trỏ tạm endpoint của ba hãng về một cổng đóng trên `127.0.0.1`, cả ba được phân loại `connection`.
- **Router và API.** Ca tự động kiểm tra loại được phép, loại bị cấm, loại bị bỏ khỏi policy, che PII ở từng lượt, bộ che lỗi, ngân sách, deadline, model chỉ định và mã lỗi trong trace.
- **PostgreSQL.** Policy lưu `fallback_on` trong JSONB điều khiển Gateway active; bản ghi bỏ trường được đọc theo mặc định.
- Chưa gọi provider thật.

| Lệnh | Kết quả |
| --- | --- |
| `python scripts/check_local.py` với `P135_TEST_POSTGRES_URL` trỏ `p135_test` (PostgreSQL 17 trong Docker), Python 3.13 | secrets, lint, docs, tests (857 đạt), eval-gate và frontend (lint, build, `test:evaluations`) đạt |

## 30/11/2026 — Chẩn đoán classifier cho F01/F05

Chạy GPT-5.4 nano `gpt-5.4-nano-2026-03-17` qua F01 với egress theo app, che PII, timeout classifier 2.500 ms, không retry và giá 0,20/1,25 USD mỗi triệu token vào/ra. Dùng 15 ca `dev_phungapp_v4` đã công bố và 30 ca IT Helpdesk từ `eval/datasets/clean_v1/dev.jsonl`. Mỗi nguồn có số lượng cân bằng theo ba nhãn, tổng cộng 15 ca mỗi nhãn. Chỉ classifier gọi provider thật. Model tạo câu trả lời được giả lập để lấy quyết định định tuyến, vì vậy chưa đo quality, an toàn, độ trễ hoặc chi phí đầu cuối. Đọc tuyến từ snapshot v18 chỉ để mô phỏng. Các tham số thử và prompt v5 chỉ thuộc runner dev.

### V4 với cấu hình đã duyệt

Ma trận nhãn gốc × dự đoán thô tại 64 token, reasoning `none`. Các dòng lần lượt có 15 ca.

| Nhãn gốc | Dự đoán easy | Dự đoán medium | Dự đoán hard | Thiếu nhãn |
| --- | ---: | ---: | ---: | ---: |
| easy | 9 | 3 | 3 | 0 |
| medium | 3 | 10 | 2 | 0 |
| hard | 0 | 0 | 15 | 0 |

| Nguồn | < 0,50 | 0,50 đến < 0,60 | 0,60 đến < 0,70 | ≥ 0,70 | Chuyển về hard do dưới ngưỡng | Lỗi/timeout/sai schema |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PhungAPP dev | 0 | 2 | 5 | 8 | 7/15 | 0/0/0 |
| Clean IT Helpdesk dev | 3 | 8 | 11 | 8 | 22/30 | 0/0/0 |
| Gộp | 3 | 10 | 16 | 16 | 29/45 | 0/0/0 |

Nhãn sau áp ngưỡng 0,70 chỉ đúng 1/15 ca medium và 7/15 ca easy. Ba phần tư ca dev rơi vào tuyến mạnh (33/45). Cấu hình v4 giữ đúng cả 15 nhãn hard, nhưng confidence thấp ở nhiều ca có nhãn dễ hoặc vừa. Cơ chế `không chắc → hard` khuếch đại lệch phân bố trên dev. Lượt đo cũ thiếu metadata classifier theo ca nên chưa thể quy kết nguyên nhân của kết quả 60/60 được báo cáo trước đó.

### Các phương án thử trên dev

Độ chính xác theo từng nhãn là nhãn hiệu lực sau ngưỡng, trên 15 ca mỗi nhãn. Cột Gemini dùng lựa chọn tuyến đầu của snapshot đã ghim. Ngưỡng và nhãn khi không chắc được tính lại từ cùng đầu ra classifier đã ghi, nên không phát sinh cuộc gọi thêm.

| Prompt / reasoning / token đầu ra | Ngưỡng · khi không chắc | Đúng easy / medium / hard | Đúng tổng | Tuyến Gemini | Chi phí classifier lượt gốc (USD) |
| --- | --- | --- | ---: | ---: | ---: |
| v4 / none / 64 | 0,70 · hard | 7 / 1 / 15 | 23/45 | 12/45 (26,7%) | 0,00649915 |
| v4 / none / 64 | 0,60 · hard | 8 / 10 / 15 | 33/45 | 22/45 (48,9%) | 0,00649915 |
| v4 / none / 64 | 0,50 · hard | 9 / 10 / 15 | 34/45 | 25/45 (55,6%) | 0,00649915 |
| v4 / none / 64 | 0,70 · medium | 7 / 12 / 3 | 22/45 | 41/45 (91,1%) | 0,00649915 |
| v5 / none / 64 | 0,70 · hard | 13 / 11 / 11 | 35/45 | 33/45 (73,3%) | 0,00589340 |
| v4 / none / 128 | 0,70 · hard | 7 / 1 / 15 | 23/45 | 10/45 (22,2%) | 0,00650540 |
| v4 / low / 128 | 0,70 · hard | 10 / 1 / 15 | 26/45 | 14/45 (31,1%) | 0,00819790 |

V5 có 44/45 confidence từ 0,70 và 1/45 dưới ngưỡng. V4 với `none`/128 có 28/45 dưới ngưỡng và không lỗi. V4 với `low`/128 có 26/45 dưới ngưỡng, một kết quả sai schema (2,2%) và 0 timeout. Tất cả 180 lượt có usage trong trace khi tính cả kết quả sai schema. Sổ vẫn giữ dự phòng cho lượt sai schema do wrapper không quyết toán nhánh exception. Một lần khởi động dừng sau một lượt classifier do chọn nhầm kho trace trong runner. Chi phí lượt đó là 0,00013720 USD và đã tính vào tổng. Tổng chi phí từ usage là **0,02723305 USD**. Chi phí đã quyết toán cộng dự phòng còn giữ là **0,02772605 USD**, dưới trần 0,50 USD.

1. Đề xuất ưu tiên dev đầu cuối với v4, ngưỡng 0,60, giữ `không chắc → hard`. Trên riêng PhungAPP dev tuyến Gemini tăng từ 4/15 lên 8/15, với đúng cả 5 nhãn hard. Ưu tiên kiểm thử quality và an toàn ở nhóm ca mới chuyển xuống trước khi cân nhắc ngưỡng 0,50.
2. Giữ v5 làm phương án thử dev thứ hai. Trong Clean IT Helpdesk dev, v5 hạ 4/10 nhãn hard xuống medium dù đều đạt ngưỡng. Cần xem lại nhóm đó và đo đầu cuối trước khi quyết định. Quy tắc chuyển mọi ca không chắc sang medium làm hạ 12/15 nhãn hard với v4 ở ngưỡng 0,70.

Metadata từ lượt thử nằm trong vùng Git bỏ qua. Không đọc hoặc chạy lại held-out v1/v2. Fingerprint F01 được đối chiếu với cấu hình v18 trước khi bắt đầu. Chưa tạo ứng viên production hay thay đổi policy active. Người giao việc chốt phương án và bộ held-out mới sau khi xem kết quả dev.

Lệnh chạy nền từ worktree chẩn đoán:

```powershell
../../.venv/Scripts/python.exe -X utf8 -u -m eval.run_phungapp_classifier_diagnosis --env-file ../develop/.env --output-dir data/evaluation/phungapp/classifier-diagnosis-verified-20261130 --budget 0.49
```

## F01 · Chẩn đoán classifier nano qua Gateway dev ngày 01/12/2026

Dùng backend dev đã rebuild từ `f45d9e0` và PhungAPP `policy_v18`. Endpoint Playground gọi qua F01 với egress đã duyệt, bypass cache, giãn cách 2,5 giây sau mỗi lần xử lý. Dùng 10 prompt tổng hợp, sau đó đo hai ca riêng để tách thời gian khởi tạo và kết nối. Không đọc hoặc chạy held-out. Trước lượt, API báo `runtime_check.status=match`. Giữ v4, ngưỡng 0,70, timeout classifier 2.500 ms và fingerprint `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`.

| Số đo qua backend chính | Kết quả |
| --- | --- |
| Hoàn tất | 10/10 HTTP 200. GPT-5.4 mini 7/10, Gemini 3.5 Flash-Lite 3/10. |
| Classifier | 9/10 nhận được kết quả. 1/10 `ATTEMPT_TIMEOUT` ở 2.503 ms. 0 sai schema quan sát. |
| Độ trễ classifier | Min 1.040 ms, p50 1.246 ms, p95 2.503 ms theo nearest rank. Trên 9 kết quả ok, min/p50/max là 1.040/1.230/1.748 ms. |
| Độ trễ Gateway | Min 1.945 ms, p50 3.078 ms, p95 5.117 ms theo nearest rank. |
| Chuyển hard | 1 do timeout, 6 có confidence dưới 0,70. Điểm của 6 ca là 0,45, 0,55, 0,55, 0,62, 0,58 và 0,66. |
| Chi phí | 0,00902780 USD đã có usage và giá. Sổ cộng thêm 0,00099560 USD dự phòng cho classifier timeout, tổng 0,01002340 USD. Chi phí của riêng request timeout vẫn là `null`. |

Trace timeout `req_f9b099a5b8084a268fcc8008cdc2b159` được đọc lại trực tiếp trên DB sau lỗi truy vấn cột metadata của script quan sát. Lượt đó chỉ dispatch một lần. Hai trace kích hoạt trước đó timeout ở 2.532 ms. Run v2 báo classifier chậm nhất 2.437 ms và bộ dev 45 ca trước đó có 0 timeout dưới cùng giới hạn. Các quần thể và thời điểm đo khác nhau nên chỉ dùng như mốc đối chiếu. [Biên bản v18](../../docs/g1/acceptance.md)

Chạy hai ca đo kết nối trong một tiến trình ASGI riêng, cùng image Docker, mã Gateway và fingerprint. Dùng trace callback của HTTP client để đo các mốc, chỉ giữ thông tin thời gian. Client khởi tạo một lần 304,1 ms trong lifespan, trước khi nhận request. Ca đầu TCP 187,9 ms, TLS 90,7 ms, nhận đủ header lúc 1.723,4 ms kể từ lúc dựng request transport. Ca kế tiếp dùng lại kết nối, nhận đủ header lúc 1.547,5 ms. Hai ca đều HTTP 200, cộng 0,00089420 USD. Cả đợt có 12 request, 0,00992200 USD phần chi phí đã biết và 0,01091760 USD gồm dự phòng, dưới trần 0,05 USD. Hai ca đo kết nối `req_7ae29f7e08cd4b539dda4657d38e56ce` và `req_5654bd95927c4a91ae921346fd12839d`.

**Khác biệt Gateway và CLI.** Gateway giữ `AsyncOpenAI` cho suốt lifespan. CLI `CandidateExecutor` mở client mới cho mỗi ca và đóng khi ca kết thúc. Cả hai đặt `max_retries=0` và dùng deadline classifier; prewarm SDK trước lượt CLI giúp tách chi phí import. Phép đo quan sát tiền khởi tạo một lần và dùng lại TCP/TLS trong Gateway, nên chưa có cơ sở làm thêm PR tái sử dụng client cho Gateway. TCP/TLS của lượt lạnh có thể đóng góp độ trễ. Độ chờ header lớn hơn chi phí kết nối trong hai ca đo. Dữ liệu chưa tách được thời gian mạng và thời gian xử lý của provider đối với ba trace timeout.

**Phương án cho đợt gộp.** Ưu tiên thử dev đầu cuối v4 với ngưỡng 0,60 và `không chắc → hard`. Thử đối chứng hai timeout 2.500 và 3.000 ms trên cùng bộ dev, đo chênh p95, coverage usage và quality/an toàn của các ca mới sang Gemini. Giá trị 3.000 ms là phép thử, không phải quyết định triển khai. Nếu chênh lệch không rõ, giữ 2.500 ms. Bất kỳ đổi timeout hoặc ngưỡng nào đều đổi fingerprint. Người giao việc đã chốt gom với PII sau khi Claude review đạt cả hai phần. Chi phí request tiếp tục để `null` khi thiếu classifier. UX xử lý riêng theo phương án tách từng lượt đã chọn.

## F01-10 · Mở rộng che PII tiếng Việt ngày 01/12/2026

Bộ chung che egress classifier, lượt sinh chính, lượt dự phòng và F05, rồi kiểm và che lại phản hồi trước khi công bố. Với dữ liệu có nhãn, nhận cả tiếng Việt có dấu và không dấu. Nhãn phải ở cùng dòng, gần giá trị. Dạng nhãn đứng trước hoặc theo sau trong ngoặc được giữ lại, còn giá trị được thay bằng marker.

| Loại | Quy tắc và marker |
| --- | --- |
| Số tài khoản ngân hàng | 6–19 chữ số có ngữ cảnh STK, số tài khoản hoặc tên ngân hàng phổ biến. `[BANK_ACCOUNT]`. |
| BHYT và BHXH | BHYT mẫu cũ gồm 2 chữ, 1 chữ số mức hưởng 1–5, 2 số tỉnh và 10 số mã BHXH. Thẻ mẫu mới ghi mã BHXH 10 số, cần nhãn BHXH hoặc BHYT. `[INSURANCE_ID]`. |
| Mã số thuế | MST, mã số thuế, ma so thue, tax code hoặc tax id gần chuỗi 10 số hoặc 10 số gạch nối 3 số. Giữ nhãn và thay giá trị bằng `[TAX_ID]`. |
| Hộ chiếu và CMND | Hộ chiếu Việt Nam 1 chữ + 7 số cần nhãn trong bản này vì trùng mã hàng. CMND 9 số cần nhãn CMND/CMT. `[PASSPORT]` và `[ID_NUMBER]`. |
| Biển số và ngày sinh | Biển số dạng một chữ có hoặc không có số sê-ri và dấu chấm. Ngày sinh cần nhãn, theo D/M/YYYY, D-M-YYYY hoặc YYYY-MM-DD, kiểm ngày hợp lịch. `[PLATE]` và `[DOB]`. |

Đối chiếu căn cứ pháp lý và định dạng với tài liệu chính thức. Mã số thuế cá nhân dùng số định danh 12 số từ 01/07/2025 và tiếp tục qua quy tắc CCCD hiện tại. [Hướng dẫn của Chính phủ về mã số thuế cá nhân](https://xaydungchinhsach.chinhphu.vn/quy-dinh-moi-tu-1-7-2025-su-dung-so-dinh-danh-ca-nhan-thay-cho-ma-so-thue-119241228125210708.htm) · [Luật 91/2025/QH15](https://vanban.chinhphu.vn/?docid=214590&pageid=27160&typegroupid=3) · [Nghị định 356/2025/NĐ-CP](https://vanban.chinhphu.vn/?docid=216387&pageid=27160) · [BHXH Việt Nam về BHYT 15 ký tự](https://baohiemxahoi.gov.vn/gioithieu/pages/gioi-thieu-chung.aspx?CateID=0&ItemID=12753) · [BHXH Việt Nam về thẻ mẫu mới](https://khanhhoa.baohiemxahoi.gov.vn/content/tintuc/Lists/News/Attachments/4846/22167_CV%20Thong%20bao%20trien%20khai%20mau%20the%20bhyt%20moi.pdf)

| Mẫu dev | Mục che trước | Mục che sau | Ca che nhầm quan sát |
| --- | ---: | ---: | ---: |
| 15 ca `dev_phungapp_v4` từ phiên bản dev đã publish | 0 | 0 | 0/15 |
| 30 ca IT Helpdesk trong Clean v1 dev | 0 | 0 | 0/30 |
| 24 ca dương tính PII tổng hợp đã gắn nhãn | 0 | 24 | 0/24 |
| 14 ca âm tính tổng hợp gồm mã đơn/ticket, HTTP, cổng, phiên bản, ngày nghiệp vụ và MST sai định dạng | 0 | 0 | 0/14 |

Phép đo trên prompt dev chạy bộ lọc cục bộ. Thêm 5 ca dương và 4 ca âm của MST theo review ngày 01/12. Ở bộ cũ, 1 trong 24 ca dương bị gắn nhãn thẻ thay vì MST, nên cột trước chỉ đếm marker PII mới đúng nhãn. Ca tích hợp dùng classifier/provider giả lập để kiểm payload, fallback và phản hồi. Chi phí provider 0 USD, quality live sẽ đo ở đợt hồi quy gộp. Hai tập dev ban đầu không có PII loại mới, nên độ phủ dương tính dùng bộ tổng hợp riêng. Không mở hoặc chạy lại held-out v1/v2.

IP và MAC giữ mặc định. Có thể đề xuất bật chọn lọc theo app cho dữ liệu hạ tầng dễ định danh. Giai đoạn 2 đề xuất NER chạy local với nhận diện tên, địa chỉ, bệnh án và vị trí được đánh giá trên bộ gắn nhãn tiếng Việt. Có thể thử Presidio với recognizer tuỳ biến hoặc mô hình PhoBERT/underthesea chạy nội bộ.

Tăng `SAFETY_RULES_VERSION` lên `safety-2` sẽ làm v18 lệch fingerprint nếu deploy riêng. PR này chờ Claude review. Quyết định ngày 01/12/2026 yêu cầu gom PII với cấu hình classifier trong `feature/f01-batch-v3`. Đợt gộp chỉ bắt đầu sau khi Phần 4 và Phần 6 được Claude review đạt. Giữ runtime dev v18 trong khi chờ bằng chứng mới.

## 01/12/2026 — Tích hợp công cụ nghiên cứu R06

Cherry-pick `50b4a18` của devouring-blade vào `research/f01-router-comparison`. Hai chế độ `accuracy` và `load` chạy rule offline mặc định. Kiểm thử embedding và LLM dùng provider giả lập. Lượt tích hợp không gọi provider thật.

Đối chiếu mã nguồn với `origin/develop` và tìm tham chiếu trong `src/` xác nhận runtime không import classifier embedding hoặc runner. Tính lại fingerprint từ cấu hình dev được duyệt cho kết quả `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. API đọc policy đang chạy của PhungAPP trả `policy_v18` và `runtime_check.status=match` (Khớp bằng chứng). [Cách chạy và quy tắc egress](../../eval/README.md#so-sánh-phương-pháp-chọn-classifier)

## 06/12/2026 — Kiểm tra snapshot cũ sau migration 023

Playground của PhungAPP - IT Helpdesk trả `503 NO_ROUTE` với `policy_v23`. Bốn trường metadata Jev mới có giá trị `NULL` làm đổi `catalog_revision` của cả ba model. F01 và F03 kiểm tra được revision trước migration khi cả bốn trường còn trống và các dữ liệu đã ghim vẫn khớp.

Sau khi dựng lại backend local, một prompt tổng hợp về lỗi kết nối Wi-Fi chạy thành công trong Chrome ở chế độ Auto. Trace `req_967434e5472f4af3b771e55e56aaf266` ghi `policy_v23`, một lượt classifier và một lượt sinh trả lời qua `gemini-3.5-flash-lite` trong 4.261 ms.

## 12/12/2026 — Giới hạn lượt gọi IRT và độ trễ fallback

- Test tích hợp F01 trên PostgreSQL test xác nhận Gateway gửi `metadata.max_latency_ms=24000` với cấu hình 60 giây mỗi request và 25 giây mỗi lượt. Khi policy đặt trần request 20 giây, metadata gửi IRT là 8.000 ms.
- Test hợp đồng F04 đối chiếu `latency_ms` từng lượt trong Playground với trace của cùng request. Kiểm tra trên desktop và mobile với payload mẫu gồm một lượt timeout 23.999 ms và một lượt thành công 5.745 ms.
