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
