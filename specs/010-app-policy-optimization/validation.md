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
