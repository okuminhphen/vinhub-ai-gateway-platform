# Kiểm chứng triển khai 010

Worktree feature dùng commit `0b4c15b` trên `origin/develop bcac9b2`. API đọc F04 hiện có chuẩn hóa bằng chứng theo app và version, phát lại ngân sách timeout bằng RequestBudget F01 và trả tối đa năm trace ID mỗi nhóm. Endpoint đọc được giữ lại. Các luồng lưu proposal dùng cùng bộ phân tích và tạo draft qua F03.



## Kết quả theo luồng

| Luồng | Bằng chứng |
| --- | --- |
| Chat và memory | LLM giả gọi tool để đổi fallback hard. Câu hỏi tiếp theo dùng cùng phiên và thấy trace ID của proposal. Chi phí thiếu xuất hiện riêng với dự trù F01. Phiên và proposal cách ly theo actor hoặc app tương ứng. |
| HITL | Hai Admin cùng quyết định cho một proposal chỉ tạo một draft. Retry cùng key trả cùng quyết định. Preference đổi hoặc catalog đổi làm proposal cũ. Bootstrap dựa trên mẫu global có hiệu lực và kết quả validate chặn model bị tắt. |
| Worker UTC | Hai worker cùng kỳ không tạo bản ghi thứ hai. Claim sau hết hạn loại trừ owner cũ. Không có lượt gọi LLM. Chỉ app đã bật preference lịch được phân tích. |
| A/B | Live từ chối app chưa opt-in. Trial fixture thiếu held-out bị từ chối. Trial fixture có gate ghi riêng nhánh gán và nhánh thực thi, bypass cache, chặn cấp B khi chi phí chạm cap và dùng lại A. Báo cáo cảnh báo SRM và thiếu mẫu. |
| Cảnh báo | Cửa sổ thiếu cost không tạo alert. Hai kênh tạo hai delivery, chạy lại không tạo trùng. Lỗi trong transaction cuộn lại alert và outbox. Slack 429 tôn trọng thời gian chờ, timeout mất xác nhận và lease hết hạn hiện trạng thái ambiguous. |

## Kiểm tra

- `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 và Redis cô lập đạt **1.421 passed, 1 skipped**. Ca bỏ qua là benchmark cache Q9 tùy chọn. Ca bổ sung kiểm bootstrap thiếu mẫu, catalog thay đổi, model bị tắt và lỗi model chat đạt **1 passed** khi chạy riêng trên PostgreSQL 17 cô lập.
- `python scripts/check_local.py --only docs,lint`, `npm run lint`, `npm run build`, `npm run test:routes` và `npm run test:evaluations` đạt. Hai suite frontend có 8 và 15 ca.
- Browser Edge dùng API fixture kiểm chọn app, chat, bảng trước/sau, xác nhận draft, xem A/B, trạng thái email/Slack và bố cục 410 px. Admin đã duyệt preview ngày 04/12/2026.
- Đo HTTP Gateway trên cùng fixture với 12 request mỗi cấu hình. A/B tắt có p50 **102,0 ms** và p95 **241,8 ms**. A/B bật có p50 **138,3 ms** và p95 **326,3 ms**. Đây là số đo trên máy local với provider giả, dùng để quan sát phần tăng do truy vấn và ghi attribution.
- Các phép kiểm trên dùng provider và adapter giả. A/B live, chất lượng A/B từ nguồn chấm ngoài và việc giao thông báo đến đích thật chưa có bằng chứng vận hành. [Quickstart](quickstart.md)


## Review R1–R10

Checkpoint trước review là `c9574e4`. Review chạy trong worktree `codex/app-policy-recommendations`.

| Mục | Commit | Thay đổi và bằng chứng kiểm thử |
| --- | --- | --- |
| R1 | `93a2a5e` | `policy_optimization.py`, API và kho proposal cho phép đóng proposal cũ, lưu stale khi từ chối và giải phóng fingerprint. Hai suite PostgreSQL kiểm retry, 409 và cùng fingerprint, 5 ca đạt. |
| R2 | `be83391` | Advisor phát hiện draft mới trước khi đọc metrics. Chat hiển thị hướng dẫn tới draft. Test `test_policy_advisor_acceptance.py` kiểm cả chat và worker dừng với `pending_draft_exists`. |
| R3 | `03d60d5` | Service và form A/B kiểm ngưỡng theo tỷ lệ, số mẫu mục tiêu và điều kiện SRM. Test `test_routing_experiments.py` kiểm manifest ba key bị từ chối, đủ key tạo được, start tái kiểm và chế độ fixture. |
| R4 | `8020592` | Chat và API dùng mã lỗi an toàn, hoàn tất lượt lỗi tool và nhả claim khi bước ngoài tool thất bại. Suite test chat và lưu phiên đạt 10 ca. |
| R5 | `07064e7`, `adbc688` | Gateway, kho A/B và khóa của API dùng ghi nguyên tử cho B. Tra cứu rỗng được cache 1 giây. Kết quả gate được cache đến hạn và tái kiểm nếu revision evidence/approval đổi. Test giữ khóa ledger để kiểm hai request A vẫn hoàn tất, buộc hai request B cùng có mặt trước khi provider trả lời để kiểm trần và kiểm cache. |
| R6 | `b0232d1` | `postgres_observability.py` commit trace trước khi settle. Test `test_routing_settlement_recovery.py` giả lập lỗi cơ sở dữ liệu và validation, xác nhận Gateway vẫn trả thành công với trace đã lưu. |
| R7 | `a7c3ce3` | Migration 020, job F04, kho reservation và báo cáo phân biệt số lượt đang dự trù, số lượt thiếu usage và độ phủ chi phí. Test đối soát trace đã có, giữ khoản dự trù khi thiếu trace, hợp nhất đúng giá trị và bỏ trống delta cost. Suite recovery và lịch F04 đạt 4 ca. |
| R8 | `f325a2a` | Chat và worker quét trace trong transaction đọc. Lúc ghi, Advisor tái kiểm context mới. Test đổi preference giữa hai bước và thử lấy khóa F03 trong lúc quét, suite PostgreSQL đạt 9 ca. |
| R9 | `d765d4d` | Worker ghi `skipped/similar_pending` và giữ ID proposal đã có. Acceptance test chạy kỳ sau khi đã có proposal và kỳ sau nữa khi có draft. |
| R10 | `e0b4c7b` | `prompts/policy_advisor.md` được nạp riêng và kiểm bằng unit test. Prompt này chỉ chạy ở Advisor, không tham gia routing F01 hay fingerprint dùng để kiểm gate. Suite R9–R10 đạt 7 ca. |

### Đo p50/p95 sau review

Đo HTTP Gateway trên máy local với provider fixture. Độ trễ bao gồm đọc snapshot, ghi trace F04 và đối soát ledger khi có A/B.

| Bài đo | A/B tắt, p50 / p95 | A/B bật, p50 / p95 |
| --- | ---: | ---: |
| 12 request tuần tự mỗi cấu hình | 112,2 / 145,3 ms | 147,9 / 208,8 ms |
| 20 request đồng thời mỗi cấu hình | 463,8 / 471,3 ms | 556,7 / 656,5 ms |

### Kiểm tra sau review

- `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 và Redis cô lập đạt **1.432 passed, 1 skipped**. Ca bỏ qua là benchmark cache Q9 tùy chọn.
- `npm run lint`, `npm run build`, `npm run test:routes` (8 ca) và `npm run test:evaluations` (15 ca) đạt.
- `python scripts/check_local.py` đạt secrets, lint, docs, tests, eval-gate và frontend. Bước audit chạy lại bằng `python scripts/check_local.py --only audit` đạt với `PYTHONUTF8=1`. Ở cấu hình PowerShell mặc định, `pip-audit` không đọc được comment UTF-8 trong requirements vì dùng cp1252.

### Nghiệm thu giao diện local

- Browser chạy dữ liệu mẫu ở kích thước desktop và 410 px, kiểm số key tối thiểu đổi từ 300 xuống 60 khi đổi tỷ lệ B từ 10% lên 50%, và hiển thị 1 lượt đang dự trù, 2 lượt thiếu usage. Admin đã duyệt thay đổi UI ngày 04/12/2026.
- Bản demo riêng chạy frontend và API từ worktree sau review. Đã xác minh đăng nhập tự động, chọn app mẫu, hỏi tối ưu và thấy đề xuất kèm nút tạo draft.

### Migration và phạm vi nghiệm thu

- Chạy fixture trên schema PostgreSQL mới. Migration 020 bổ sung thời điểm đặt trước và giữ nguyên checksum 017–019 đã dùng bởi demo local. DB đã áp dụng 017–019 chỉ cần chạy thêm migration 020, DB fixture sạch dùng được từ đầu.
- Dữ liệu thiếu usage tiếp tục giữ khoản dự trù vì lượt gọi có thể đã phát sinh phí. Job đối soát không tự mở lại thử nghiệm đã dừng do cap.
- Chế độ live vẫn cần F05 held-out, đúng fingerprint và phê duyệt Admin. Chưa chạy A/B với traffic thật hoặc gửi email/Slack thật. Cách sinh lời giải thích của chatbot và giới hạn SMTP SSL thuộc phạm vi review sau.


## Kiểm tra sau khi đồng bộ develop cho PR 116

- Merge `origin/develop` tại `a96cd4d` vào nhánh pilot trong commit `48587a3`. Merge tự động, gồm cập nhật classifier Luna và mặc định reasoning của Groq GPT-OSS.
- `python -m pytest tests/ -v --tb=short` với PostgreSQL 17 và Redis cô lập đạt **1.434 passed, 1 skipped**. Ca skip là benchmark cache Q9 tùy chọn.
- `python scripts/check_local.py` đạt toàn bộ bước. Sau đó đồng bộ thêm `origin/develop` tại `fbaa49a`. Phần đồng bộ này chỉ đổi Markdown và được kiểm lại bằng secrets, lint và docs.
- Kiểm tra cấu hình YAML và chạy hai lệnh của cron phân tích, cảnh báo trên DB cô lập. Không có đích gửi trong lần thử.
- `deploy/https/compose.yml` vốn chưa có tiến trình F04 trên `develop`. Cron phân tích hằng ngày được khai báo trong `render.yaml`. Checklist thực thi duy nhất nằm trong [tasks.md](tasks.md).

## Kiểm chứng thật trên dev

### Chuẩn bị và môi trường

- Ngày 04/12/2026 (giờ Việt Nam). Phụng chốt trần **0,30 USD**, mốc dừng **0,24 USD**, và giới hạn lượt này ở E1–E2.
- Backend dev chuyển từ `p135-dev-backend:a96cd4d` sang `p135-dev-backend:pr116-01fae96`. Image mới build từ archive của commit `01fae96`. Đã tính fingerprint trong container tạm trước khi thay service rồi kiểm lại sau khi healthy. Dashboard từ worktree PR chạy bằng `npm run dev -- --hostname 127.0.0.1 --port 3000` với API tại cổng 8000.
- Migration `017`–`020` đã áp dụng. Bản sao `pg_dump -Fc` ở `C:/Users/FPT/AppData/Local/P135-Dev-Backups/p135-pre-pr116-e2e-20261204-231604.dump`. Đã kiểm nội dung danh mục bằng `pg_restore --list`.
- PhungAPP `app_cca4dbf2628d446aa28e7d59a5bbf405` active `policy_v23` trước và sau khi đổi image. Activation `activation_082b472bf74b4765a94e3d6fa2c9b050`, run `eval_1ac1b88ce8dd4ba2b672ff35dc3ec417`, gate `gate_1d24305389354e1f84efe2078a39f00b`. Runtime khớp fingerprint trước và sau `22a87e063e59ea46603784e59f40aaf510be395c6686743bcf7e75c31f6e25ea`. F01 giữ request 60.000 ms, attempt 24.000 ms và trần 0,03 USD/request.
- Global vẫn active `policy_v22`, activation `activation_1bfc9a92b31b4b599b4a034abee6b0f4`. Gate được tra qua `eval_ce88674d12ae4f7f9706d00754559907` ghi fingerprint `ffa87a51…`. Khác biệt với runtime `22a87e06…` đã tồn tại ở cấu hình trước khi đổi image.
- PostgreSQL có một Gateway key còn hiệu lực cho PhungAPP. Thiếu `P135_GATEWAY_TEST_KEY` trong cấu hình đã kiểm tra nên bỏ qua Gateway smoke. Có `OPENAI_API_KEY`; thiếu cấu hình SMTP và tham chiếu đích email/Slack. `F04_ALERT_DASHBOARD_URL` để trống. PhungAPP có quyền egress qua allowlist runtime. Ban đầu không có ngưỡng cảnh báo của app, không có thử nghiệm đang chạy và không có khoản đặt trước treo.

### Ước tính trước khi gọi provider

| Hạng mục | Ước tính |
| --- | ---: |
| Smoke Gateway | Khoảng 0,005 USD theo trace v23 có số đo |
| E1 và E3 | 0 USD |
| E2 | Khoảng 0,010 USD, dùng giá catalog của `gpt-5-nano` và giới hạn vòng gọi/tool của Advisor |
| E4 | Lượt đối chiếu v23 tốn 0,09528750 USD cho 20 ca mỗi chiến lược. CLI cần 1,20 USD dự trù nếu B giữ cap của v23, theo 20 × 2 × 0,03 USD |
| E5 | Khoảng 0,049–0,056 USD cho 60–70 request và một lượt Playground, ngoại suy từ trace đã có số đo, chưa có chi phí B |
| E6 | 0 USD chi phí LLM |

### Kết quả E1–E6

| Hạng mục | Kết quả và bằng chứng | Chi phí thực |
| --- | --- | ---: |
| E1 · Worker | Đạt. Phụng bật lịch, preference phiên bản 2. Lần 1 trả `skipped` với `no_supported_signal`. Đọc 42 trace trong cửa sổ 27/11 00:00 đến 04/12 00:00 UTC và 0 trace đủ điều kiện vì v23 kích hoạt sau mốc chốt kỳ. Lần 2 trả `{}`. DB giữ một bản ghi kỳ với `attempts=1` và 0 đề xuất. | 0 USD |
| E2 · Advisor | Trượt phần gọi tool và phản hồi dựa trên dữ liệu. Cả 4 lượt trong phiên `chat_cc891189522844edac4b029a0efd83d9` trả `ok`, `tools=[]`, cùng một câu hướng dẫn mặc định và không có proposal. Ca che PII đạt khi đối chiếu DB. Model dùng cho các lượt là `gpt-5-nano` theo cấu hình backend. | Chưa đo được theo lượt |
| E3 · Tạo draft B | Skipped theo phạm vi Phụng đã chốt. | 0 USD |
| E4 · Held-out B | Skipped. Trần lượt 0,30 USD thấp hơn dự trù CLI tối thiểu 1,20 USD cho cấu hình đang xét. | 0 USD |
| E5 · A/B live | Skipped. Chưa có B, run held-out của B hoặc Gateway key trong tiến trình. | 0 USD |
| E6 · Email/Slack | Skipped. Thiếu cấu hình đích thử nghiệm và SMTP. | 0 USD |

### Bằng chứng chat Advisor

| Lượt | Giờ nhận (VN) | Trạng thái | Tool đã chạy | Thời gian quan sát |
| --- | --- | --- | --- | --- |
| 1 · Yêu cầu tối ưu diễn đạt tự nhiên | 23:41:45 | `ok` | 0 | Khoảng 5,13 giây đến lúc phản hồi xuất hiện trong DB |
| 2 · Yêu cầu tối ưu nguyên văn | 23:43:27 | `ok` | 0 | Thiếu phép đo |
| 3 · Hỏi lý do fallback hard | 23:44:33 | `ok` | 0 | Dưới 5 giây cho thao tác trình duyệt và chờ phản hồi |
| 4 · Hỏi metrics kèm email tổng hợp | 23:44:44 | `ok` | 0 | Dưới 4 giây cho thao tác trình duyệt và chờ phản hồi |

- DB giữ token che `[EMAIL]` trong câu hỏi thứ tư. Không tìm thấy địa chỉ thô trong lịch sử hay câu trả lời. Code che PII trước khi dựng input gửi model và trước khi lưu phiên. Đối chiếu payload tại phía provider cần telemetry chưa truy cập được.
- Chi phí xác nhận được ngoài E2 là 0 USD. Ước tính cho cả bốn lượt E2 khoảng 0,014 USD theo giả định trong bảng dự toán. Chi phí thật từng lượt và tổng còn thiếu. Trần đã duyệt là 0,30 USD, mốc dừng 0,24 USD.
- Backend cuối lượt vẫn là `p135-dev-backend:pr116-01fae96` và healthy. Dashboard cổng 3000 trả HTTP 200. DB xác nhận PhungAPP active v23, Global active v22, 0 thử nghiệm đang chạy, 0 dự trù treo và 0 ngưỡng F04 của app. Smoke Gateway bỏ qua vì thiếu key trong cấu hình.

### Giới hạn đã phát hiện

- Backend gọi model với các tool đã bind nhưng quyết định gọi tool thuộc về model. Khi không có kết quả tool, nhánh trả lời dựng sẵn có thể vẫn trả `ok` và hiển thị lời hướng dẫn mặc định. Bản ghi không cho biết vì sao model không phát ra tool hợp lệ. DB chat giữ trạng thái, tool và lúc nhận lượt. Endpoint hiện không ghi usage/cost hay thời lượng vào trace F04/F05. Lượt đo chi phí cần telemetry từ provider. Kiểm tra quyền đọc telemetry LangSmith trả HTTP 403. Chưa có phép đo chi phí từng lượt chat.
- Ngưỡng F04 mới có hiệu lực từ lúc tạo hoặc sửa. Job lấy ngưỡng có hiệu lực tại đầu cửa sổ, nên đặt ngưỡng hôm nay không áp ngược vào cửa sổ đã đóng. E6 cần có chi tiêu trong một cửa sổ tương lai sau khi bật ngưỡng và đích nhận.
- Gateway sinh request ID phía server. Gửi lại cùng body qua HTTP là một request mới, nên kịch bản request trùng ID phải kiểm ở tầng Gateway có thể điều khiển ID.
- Kiểm tra tài liệu và lint cục bộ đạt. Chưa đọc được CI từ kết nối GitHub của Codex. Trước production cần xác nhận CI của commit merge, môi trường triển khai đã chọn, bí mật theo môi trường trên server và URL dashboard HTTPS dành cho cảnh báo.

### Đề xuất sau kiểm chứng

- Giữ image PR trên dev để tái hiện và bàn giao lỗi. Dùng Gateway v23 và worker cho phần demo đã kiểm chứng. Chờ Advisor vượt lại E2 và các mục live còn thiếu trước khi lấy lượt này làm bằng chứng merge.
- Sửa bước chọn tác vụ để yêu cầu tối ưu rõ ràng luôn chạy `prepare_policy_proposal` qua luồng đã xác thực. Với câu hỏi về hard fallback, đọc rule đang active và dữ liệu liên quan rồi nêu phần có bằng chứng. Trả trạng thái riêng khi không chạy được tool và hiển thị lý do khi đã chạy tool nhưng dữ liệu chưa đủ.
- Bổ sung telemetry metadata cho mỗi lượt chat để đối chiếu model, tool, thời lượng và usage. Chạy lại ba ca E2, kiểm che PII và phân biệt ca thiếu tín hiệu hợp lệ với ca chưa chạy tool.

## Tái hiện lỗi chọn tool của Advisor

Probe dùng đúng cấu hình dev `gpt-5-nano` ngày 05/12/2026. Mỗi hàng là lượt model đầu tiên, không thực thi tool. Cột token lần lượt là prompt, completion và suy luận.

| Biến thể | Ca | Finish reason | Token | Content rỗng | Tool call |
| --- | --- | --- | --- | --- | --- |
| Cấu hình cũ | Tối ưu | `length` | 535 / 450 / 450 | Có | 0 |
| Cấu hình cũ | Fallback hard | `length` | 541 / 450 / 450 | Có | 0 |
| Cấu hình cũ | Metrics | `length` | 546 / 450 / 450 | Có | 0 |
| `minimal`, 450 token | Tối ưu | `tool_calls` | 535 / 20 / 0 | Có | 1 |
| 1.024 token | Tối ưu | `tool_calls` | 535 / 949 / 896 | Có | 2 |
| `required`, 450 token | Tối ưu | `length` | 535 / 450 / 450 | Có | 0 |
| `minimal`, 1.024 token, `required` | Tối ưu | `tool_calls` | 535 / 30 / 0 | Có | 1 |
| `minimal`, 1.024 token, `required` | Fallback hard | `tool_calls` | 541 / 20 / 0 | Có | 1 |
| `minimal`, 1.024 token, `required` | Metrics | `tool_calls` | 546 / 20 / 0 | Có | 1 |

Cả ba ca cũ dùng trọn 450 completion token cho suy luận. LangChain loại `temperature` khỏi payload GPT-5 và provider không trả lỗi tham số. Thêm `required` riêng chưa vượt qua giới hạn 450 token. Chọn `minimal` và 1.024 token để giữ khoảng trống cho tool call. Kết hợp này chọn đúng tool tối ưu, còn ca metrics cần hướng dẫn chọn tool chính xác hơn. Tổng chi phí suy ra từ usage và giá catalog là **0,00137805 USD**, dưới trần 0,02 USD. Chi phí các lượt E2 ngày 04/12 vẫn thiếu số đo.

## Kiểm chứng lại E2 sau khi sửa

- Dev chạy image `p135-dev-backend:advisor-fix-37ebdc1` ở trạng thái healthy, với migration `021_f05_advisor_chat_model_calls.sql`. Trước khi đổi image, đã sao lưu DB và kiểm danh mục bằng `pg_restore --list`. Dashboard build từ worktree sửa Advisor ở cổng 3519.
- Fingerprint trước và sau E2 là `22a87e063e59ea46603784e59f40aaf510be395c6686743bcf7e75c31f6e25ea`. PhungAPP vẫn active `policy_v23`. Global active `policy_v22` lúc chuẩn bị, sau đó có bản ghi kích hoạt `policy_v24` lúc 05:49:05 ngày 05/12/2026 giờ Việt Nam, với run `eval_a0c546a37ea94dc484b495837cef19c4`. Đợt test Advisor không thực hiện thao tác kích hoạt hay khôi phục policy.
- Ba câu ban đầu được gửi trong **My APP**. Kết quả lần lượt là `blocked/no_app_policy`, `answered` cho ngữ cảnh policy và `answered` cho metrics. Phiên `chat_4adddcb73ae0473d84dd23374575fdd0` có chi phí ghi nhận **0,00084045 USD**. Email giả đã được che trong DB. Phiên này không dùng để nghiệm thu tuyến hard của PhungAPP.

### PhungAPP

Phiên `chat_bba11e89ccbf474db12fcf9fec193fd9`. Hai lượt đầu gửi trên dashboard. Lượt ba tiếp tục cùng phiên qua API Admin loopback khi tab quay về màn đăng nhập. Cột token lần lượt là prompt, completion và reasoning. Tất cả lượt gọi model dùng `gpt-5-nano`.

| Ca | Status / outcome | Reason | Tool đã chạy | Thời gian | Token ghi nhận | USD ghi nhận |
| --- | --- | --- | --- | ---: | --- | ---: |
| 1 · Tối ưu v23 | `ok / no_signal` | `no_supported_signal` | `prepare_policy_proposal` | 3.001 ms | 1.490 / 208 / 0 | 0,00015770 |
| 2 · Lý do fallback hard | `ok / answered` | — | `read_policy_context` | 4.355 ms | 2.031 / 445 / 0 | 0,00027955 |
| 3 · Metrics và che email | `ok / answered` | — | `read_routing_metrics` × 2 | 12.706 ms | 2.334 / 50 / 0 từ hai lần có usage | 0,00013670 đã đo, tổng lượt thiếu usage |

- Cả ba ca đạt kỳ vọng nghiệp vụ. Ca 1 chạy bộ phân tích và trả lý do thiếu tín hiệu, không sinh proposal. Ca 2 đọc đúng tuyến hard mặc định của v23 với chính `gpt-5.4`, dự phòng `openai/gpt-oss-120b`, và báo thiếu trace hard đủ điều kiện đã thử `gpt-5.4-mini` trong mẫu. Ca 3 nêu số request, tỷ lệ lỗi và độ phủ. DB chỉ lưu `[EMAIL]` ở vị trí email giả, và fixture xác minh che trước khi gửi model. Không lượt nào có `no_tool`.
- Hai ca đầu có hai lần gọi model với finish reason `tool_calls → stop`. Ca 3 có `tool_calls → tool_calls → error`. Lần thứ ba lỗi sau 8.054 ms và thiếu usage. API trả chi phí tổng là null, rồi giữ câu trả lời dựa trên kết quả tool đã có.
- Chi phí ghi nhận là **0,00057395 USD** trên PhungAPP và **0,00141440 USD** cho cả hai app, so với trần retest được duyệt **0,05 USD**. Probe tái hiện riêng tốn khoảng **0,00137805 USD**. Tổng có số đo gồm probe là **0,00279245 USD**. Các tổng này thiếu chi phí của một lượt gọi lỗi và không gộp lượt kiểm chứng ngày 04/12 vốn chưa có telemetry.
- Pytest với PostgreSQL và Redis cô lập đạt **1.462 passed, 1 skipped**. `check_local.py` đạt đủ bảy nhóm. Frontend có 10 route test và 15 evaluation test đạt. Đã kiểm tra ba trạng thái chat, tải lại phiên và bố cục di động.
- GitHub Actions trên PR #125 đánh dấu ba job thất bại trước khi runner bắt đầu. Annotations của cả ba job báo tài khoản có lần thanh toán thất bại gần đây hoặc cần tăng hạn mức chi tiêu. PR đang ở draft để chờ CI chạy được. [Lượt CI](https://github.com/AI20K-Build-Phase-Cohort-5/P-135/actions/runs/47439166439)
- Chi phí chat lưu riêng theo app. Nếu đưa vào F04, cần chốt phạm vi tính vào Overview và cảnh báo, cách thể hiện coverage thiếu và nguồn số liệu để tránh tính hai lần.
