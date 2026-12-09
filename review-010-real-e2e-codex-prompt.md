# Prompt giao Codex: kiểm chứng thật end-to-end cho PR #116 trên môi trường dev

## Bối cảnh

PR #116 (`codex/app-policy-recommendations`, commit mới nhất `01fae96`) mới được kiểm bằng PostgreSQL cô lập và provider giả. Lượt này chạy **thật** trên môi trường dev, gồm provider LLM thật, Gateway key thật, traffic thật của PhungAPP, email và Slack thật. Kết quả là bằng chứng để quyết định merge PR và đưa lên production.

Đọc `AGENTS.md`, `CLAUDE.md`, [spec 010](specs/010-app-policy-optimization/spec.md) và [quickstart](specs/010-app-policy-optimization/quickstart.md) trước khi làm.

**Trạng thái dev hiện tại** (đối chiếu lại bằng DB trước khi tin):

- Container DB `p135-infra-postgres-1`. Backend `p135-dev-backend-1` chạy image `p135-dev-backend:a96cd4d`.
- Env runtime: `F01_REQUEST_TIMEOUT_MS=60000`, `F01_ATTEMPT_TIMEOUT_MS=24000`, `F01_MAX_COST_USD=0.03`. Fingerprint runtime `22a87e06…`.
- PhungAPP đang active `policy_v23` (gate `gate_1d243053…`). Global đang active `policy_v22`.
- Gemini Flash-Lite dùng gói miễn phí: 500 request/ngày/model, reset khoảng 15:00 giờ VN.
- GPT-5.4 sinh chậm, khoảng 43 token/s. GPT-OSS bị giới hạn 1.024 token output.
- Demo Day ngày 06/12. Sau lượt này, môi trường dev phải về đúng trạng thái demo.

## Ngân sách

- **Trần lượt này: ____ USD** (Phụng điền; Claude đề xuất 0,30 USD). Dừng khi chi tiêu thực đạt 80% trần.
- Sổ chi phí riêng cho lượt này, không cộng vào sổ eval cũ.
- Trước khi gọi provider, ước chi phí từng mục và in bảng ước tính. Tổng ước vượt trần thì dừng và hỏi.
- Ghi chi phí thực sau từng mục (theo trace F04 và F05).

## Quy tắc bắt buộc

- **Bí mật:** Phụng tự điền SMTP password, webhook Slack, Gateway key và API key vào `.env` hoặc biến môi trường tiến trình. Không in, log, commit, chụp màn hình hay đưa các giá trị này vào báo cáo. Không đọc giá trị bí mật ra terminal, chỉ kiểm tra biến có tồn tại.
- **Đích nhận:** chỉ gửi tới email và kênh Slack thử nghiệm do Phụng cung cấp. Không gửi tới người khác.
- **Policy:** không kích hoạt, khôi phục hay đổi policy active của bất kỳ app nào. PhungAPP phải giữ `policy_v23`, global giữ `policy_v22` trong suốt lượt và sau khi kết thúc.
- **Thao tác Admin:** tạo draft từ đề xuất, duyệt criteria, start thử nghiệm và nhập lý do đều do Phụng tự làm trên dashboard. Đến bước này thì dừng, ghi rõ cần bấm gì, chờ Phụng báo xong rồi mới làm tiếp.
- **Dữ liệu:** không chèn trace, alert hay metric giả vào DB dev. Không sửa DB trực tiếp bằng SQL. Đọc DB để lấy bằng chứng thì được.
- **Git:** không force push, không push `develop`, không merge PR. Chỉ commit tài liệu bằng chứng lên nhánh PR #116.
- **Dừng và hỏi** khi: fingerprint khác `22a87e06…`, migration lỗi, backend không healthy, provider trả lỗi 401/403, chi phí chạm 80% trần, hoặc phải tự quyết một điều mà prompt không nêu.

## Giai đoạn 0. Chuẩn bị và sao lưu

1. Ghi lại trạng thái trước khi đổi: image và env (chỉ tên biến) của backend, fingerprint, `f03_active_policy`, `f03_activations` mới nhất, ngưỡng F04 của PhungAPP, số Gateway key còn hiệu lực của PhungAPP (chỉ đếm, không in key).
2. Sao lưu DB dev bằng `pg_dump` vào thư mục ngoài repo và ghi đường dẫn. Migration `017`–`020` chỉ thêm và không gỡ được, nên cần bản này để khôi phục.
3. Kiểm `.env` có đủ các biến dưới đây. Chỉ in **có/không**:
   - `F04_ALERT_SMTP_HOST`, `F04_ALERT_SMTP_PORT` (phải là 465), `F04_ALERT_SMTP_FROM`, `F04_ALERT_SMTP_USERNAME`, `F04_ALERT_SMTP_PASSWORD`
   - `F04_ALERT_EMAIL_DESTINATIONS`, `F04_ALERT_SLACK_DESTINATIONS` (webhook phải thuộc `hooks.slack.com`)
   - `P135_GATEWAY_TEST_KEY` (Gateway key còn hiệu lực của PhungAPP)
   - `OPENAI_API_KEY`
   - Thiếu biến nào thì bỏ qua mục dùng biến đó và ghi **skipped – thiếu cấu hình**.
4. `F04_ALERT_DASHBOARD_URL` chỉ nhận HTTPS. Dashboard dev là `http://localhost:3000`, nên để trống và ghi trong báo cáo rằng email và Slack sẽ không có link.

## Giai đoạn 1. Dựng backend dev từ nhánh PR

1. Build image backend từ `01fae96`, hoặc commit mới nhất của PR #116 nếu Phụng đã duyệt commit mới hơn. Tag `p135-dev-backend:pr116-<sha>`. Giữ nguyên env runtime F01. Thêm `F05_ROUTING_EXPERIMENT_LIVE_APPS=<id PhungAPP>` và các biến F04 ở Giai đoạn 0.
2. Khởi động lại backend và xác nhận migration `017`–`020` đã áp dụng.
3. **Kiểm fingerprint** trên màn Policies hoặc qua API: phải vẫn là `22a87e06…` và v23 hiện "Khớp bằng chứng". Nếu khác thì dừng, quay lại image `a96cd4d` và báo nguyên nhân, ví dụ prompt classifier hoặc `SAFETY_RULES_VERSION` khác giữa nhánh PR và develop.
4. Chạy dashboard từ chính worktree PR để có UI mới, gồm Advisor, A/B và trạng thái gửi cảnh báo. Ghi lệnh và cổng đã dùng.
5. Gửi 1 request smoke bằng Gateway key thật và xác nhận trace ghi đúng `policy_v23`.

## Giai đoạn 2. Kiểm chứng từng phần

### E1. Job phân tích hằng ngày trên trace thật

- Chạy `python -m src.manage_policy_optimization analyze --application-id <PhungAPP>` trên DB dev hai lần liên tiếp.
- Kỳ vọng: 0 lượt gọi LLM, lần thứ hai không tạo đề xuất trùng.
- Ghi kết quả thật, gồm số trace đã đọc, cửa sổ thời gian, có đề xuất hay không và lý do. **Không có đề xuất cũng là kết quả hợp lệ.** Không tạo trace để ép ra đề xuất.
- Có đề xuất thì ghi `proposal_id`, model đổi từ/sang, số mẫu và trace dẫn chứng. Phụng mở Advisor trên dashboard để xem.

### E2. Chatbot Advisor với LLM thật

- Điều kiện: PhungAPP có quyền egress, `OPENAI_API_KEY` có hiệu lực. Ghi model mà `get_llm("classify")` dùng thực tế.
- Phụng hỏi 3 câu trên dashboard; Codex chỉ đọc kết quả. Ba câu:
  - “Tối ưu policy hiện tại cho tôi”
  - “Vì sao hard fallback không dùng GPT-5.4 mini?”
  - Một câu có email giả, ví dụ `test.user@example.com`
- Bằng chứng mỗi lượt: status (`ok`, `tool_error` hoặc `model_unavailable`), tool đã gọi, thời gian và chi phí.
- Đọc bảng session trong DB, xác nhận email giả đã bị che trước khi lưu và trước khi gửi provider.
- Ghi rõ rằng câu trả lời là văn bản soạn sẵn theo kết quả tool, LLM chỉ chọn tool.

### E3. HITL: tạo draft B

- Nếu E1 có đề xuất: Phụng bấm **Tạo draft** trên dashboard. Draft đó là B.
- Nếu không có đề xuất: đề xuất cho Phụng **một** thay đổi so với v23 kèm lý do lấy từ trace thật. Ví dụ: tuyến hard đổi primary sang GPT-5.4 mini và giữ GPT-5.4 làm fallback, vì GPT-5.4 timeout 24 s ở các câu hard dài. Chờ Phụng đồng ý rồi Phụng tạo draft trên dashboard.
- Xác nhận draft B chưa từng active, `config_hash` khác v23, và policy active của PhungAPP vẫn là v23.

### E4. Hồi quy held-out thật cho B

- Chạy `manage_regression --local` cho draft B với profile `live_f01_v1`, cùng dataset và criteria đang dùng cho v23. Phụng đã duyệt criteria v4 với hạn dài hơn thì dùng v4.
- Đặt `--budget` theo phần trần còn lại và giãn nhịp gọi Gemini để không chạm hạn mức ngày.
- Ghi `run_id`, gate, PASS/FAIL từng tiêu chí, chi phí, p95 và fingerprint của run.
- **FAIL thì không làm E5.** Báo kết quả và chờ quyết định.

### E5. A/B live theo request trên traffic thật

- Phụng tạo thử nghiệm trên dashboard với các thông số: chế độ **Live**, đơn vị **Theo request**, 50% B, `min_samples_per_arm` = 30, trần chi phí B do Phụng chọn trong phần trần còn lại, run của E4. Phụng bấm **Xác nhận bắt đầu thử**.
- Codex gửi khoảng 60–70 request qua `/v1/chat/completions` (`model=auto`) bằng `P135_GATEWAY_TEST_KEY`:
  - Dùng bộ khoảng 30 prompt cố định, mỗi prompt gửi 2 lần.
  - Trộn câu easy, medium và hard. Mỗi câu yêu cầu trả lời ngắn (≤ 150 từ) để tránh timeout của GPT-5.4 và giới hạn 1.024 token.
  - Gửi tuần tự, có giãn nhịp.
  - Lưu `request_id` và nhánh được gán của từng request.
- Kiểm trong DB và báo cáo:
  - Cả hai nhánh đều có request.
  - Mỗi request thực thi đúng một policy và bỏ qua cache.
  - Request trùng ID giữ nguyên nhánh.
  - Khoản đặt trước của B đã đối soát hết, không còn khoản treo sau 150 s.
  - Không có request Playground trong thử nghiệm. Gửi 1 request Playground để chứng minh.
- Mở báo cáo A/B và ghi đơn vị chia, số mẫu từng nhánh, kết quả kiểm SRM, cost, p50/p95, tỷ lệ lỗi, cảnh báo `request_unit_shared_clients` và kết luận (đủ bằng chứng hoặc chưa kết luận).
- Ghi thêm p50/p95 thật của request A/B so với request không thuộc thử nghiệm trong cùng khung giờ.
- **Kết thúc:** Phụng bấm dừng thử nghiệm. Xác nhận không còn thử nghiệm đang chạy, request mới đi theo v23 và B vẫn là draft.

### E6. Cảnh báo vượt ngân sách qua email và Slack thật

- Đặt tạm ngưỡng chi phí F04 của PhungAPP thấp hơn chi phí thật đã phát sinh trong một cửa sổ đã đóng. Dùng dashboard hoặc API Admin; Phụng thao tác nếu cần quyền Admin. Không chèn số liệu giả.
- Bật đích email và Slack cho PhungAPP trên Overview.
- Chạy `python -m scripts.run_f04_jobs evaluate-and-deliver` hai lần.
- Kỳ vọng: đúng một alert và đúng một lượt gửi mỗi đích. Lần chạy thứ hai không gửi lại.
- Ghi bằng chứng:
  - Trạng thái gửi từng kênh trong DB (`sent`, `retrying`, `failed` hoặc `ambiguous`).
  - Số lần thử.
  - Phụng xác nhận đã nhận email và tin Slack. Chỉ ghi giờ nhận và nội dung đã che bí mật.
  - Nội dung chỉ gồm app, cửa sổ, ngưỡng, số đo, coverage và link (nếu có).
- **Kết thúc:** khôi phục ngưỡng F04 về giá trị ghi ở Giai đoạn 0. Tắt đích email và Slack nếu Phụng không muốn giữ.

## Giai đoạn 3. Đưa dev về trạng thái demo

1. Hỏi Phụng chọn một trong hai cách:
   - Giữ backend `pr116-<sha>` để demo. Fingerprint phải vẫn `22a87e06…`.
   - Quay lại image `a96cd4d`. Migration `017`–`020` vẫn còn trong DB và không ảnh hưởng code cũ; kiểm lại bằng 1 request smoke.
2. Xác nhận lần cuối bằng DB:
   - PhungAPP active `policy_v23`, global active `policy_v22`.
   - Không còn thử nghiệm A/B đang chạy và không còn khoản đặt trước treo.
   - Ngưỡng F04 đã khôi phục.
3. Gỡ `P135_GATEWAY_TEST_KEY` khỏi biến môi trường tiến trình nếu đã đặt tạm.

## Ghi bằng chứng

- Thêm mục **Kiểm chứng thật trên dev** vào `specs/010-app-policy-optimization/validation.md`. Mỗi mục E1–E6 gồm: kết quả (đạt, trượt hoặc skipped kèm lý do), ID (request, run, gate, proposal, experiment, alert, delivery), chi phí và giới hạn.
- Không ghi bí mật, địa chỉ email thật hay URL webhook. Dùng `destination_ref`.
- Commit lên nhánh PR #116, không force push.

## Báo cáo bàn giao

- Commit đã push.
- Bảng E1–E6 gồm: kết quả, bằng chứng chính, chi phí thực.
- Tổng chi phí so với trần.
- Image backend và dashboard đang chạy lúc kết thúc, fingerprint, và policy active (đọc từ DB).
- Đường dẫn bản sao lưu DB.
- Lỗi phát hiện trong code. Chỉ ghi lại, **không tự sửa** trong lượt này.
- Những gì còn thiếu trước khi lên production: CI, môi trường deploy (Render hay `deploy/https/compose.yml`), secret trên server, `F04_ALERT_DASHBOARD_URL` HTTPS.
- Mọi chỗ bạn đã phải tự quyết.
