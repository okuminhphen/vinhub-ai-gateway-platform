# Prompt giao Codex — sửa review spec 010 (Policy Advisor, A/B, cảnh báo email/Slack)

Làm việc trong worktree `.worktrees/app-policy-recommendations`, nhánh `codex/app-policy-recommendations`. Đọc `AGENTS.md`, `CLAUDE.md`, [spec 010](specs/010-app-policy-optimization/spec.md) và [validation](specs/010-app-policy-optimization/validation.md) trước khi sửa.

## Bước 0 — Giữ an toàn phần đã làm

Worktree đang có 51 file chưa commit. Trước khi sửa, commit nguyên trạng thành một commit WIP, ví dụ `wip(f05): policy advisor, A/B và gửi cảnh báo trước review`. Mỗi nhóm sửa bên dưới là một commit riêng, message ghi mã finding (R1–R10). Không push, không mở PR, không gộp nhánh khác.

## Phạm vi sửa

R1–R7 bắt buộc. R8–R10 làm nếu không ảnh hưởng tới R1–R7. Mỗi mục cần test hồi quy ở tầng thể hiện được lỗi. Test PostgreSQL đặt trong `tests/postgres/`, test logic thuần đặt trong `tests/test_services/`.

### R1 — Proposal cũ phải đóng được và không chặn proposal mới

- **Hiện trạng:** `PolicyAdvisor.decision()` (`src/services/policy_optimization.py:283`) gọi `is_stale()` trước cả `create_draft` lẫn `dismiss`, nên Admin không bỏ qua được proposal cũ. Trạng thái `stale` trong CHECK của migration 017 không bao giờ được ghi. `save_proposal` (`src/services/postgres_policy_optimization.py:48`) trả lại proposal cũ đang ở `pending_review` khi fingerprint trùng.
- **Yêu cầu:**
  - `dismiss` được phép với proposal cũ, vẫn kiểm tra idempotency và ghi audit.
  - `create_draft` với proposal cũ vẫn trả `409 PROPOSAL_STALE`.
  - Khi phát hiện proposal cũ, đổi trạng thái của nó sang `stale` trong DB, trong transaction ghi. Ví dụ: lúc `prepare()` chuẩn bị lưu, hoặc lúc `decision()` từ chối.
  - Một tín hiệu mới cùng fingerprint phải tạo được proposal mới khi bản đang mở đã cũ.
- **Test:** (a) dismiss proposal cũ thành công, gửi lại cùng key trả cùng quyết định; (b) create_draft trên proposal cũ trả 409 và active không đổi; (c) proposal cũ không còn chặn proposal mới cùng diff.

### R2 — `prepare('optimize')` không tạo proposal cũ ngay từ đầu

- **Hiện trạng:** `is_stale()` đòi phiên bản mới nhất của policy bằng phiên bản active (`policy.versions[-1] == base.version`), nhưng `prepare()` (`policy_optimization.py:190`) không kiểm tra điều này. Sau khi Admin duyệt một proposal và tạo draft v21, mọi proposal tối ưu tiếp theo dựa trên v20 đều cũ ngay khi tạo.
- **Yêu cầu:** khi policy riêng của app có draft mới hơn bản active, `prepare('optimize')` không lưu proposal mà trả lý do `pending_draft_exists`. Lý do này phải hiện ở job định kỳ (lưu `skipped` kèm lý do), trong `_grounded_answer` của chatbot (câu tiếng Việt chỉ Admin tới draft đang chờ) và trong UI.
- **Test:** duyệt P1 tạo draft, sau đó chạy `prepare` và `analyze()` cùng kỳ hoặc kỳ sau. Không có proposal mới, kết quả ghi `pending_draft_exists`.

### R3 — A/B live phải ra được kết luận, hoặc bị chặn từ lúc tạo

- **Hiện trạng:** ở chế độ live, đơn vị gán là Gateway key, nhưng `summarize_assignments` (`src/services/routing_experiments.py:170`) đòi `assigned_units >= min_samples_per_arm` (mặc định 30) cho mỗi nhánh. App vài key thì báo cáo luôn `insufficient_units`. `experiment_sources()` vì thế không bao giờ nhận được delta.
- **Yêu cầu (hướng chọn: chặn sớm, không đổi phương pháp thống kê):** `create_experiment` và bước `start` từ chối manifest live khi số key không đủ cho cả hai nhánh theo `share_bps` và `min_samples_per_arm`. Trả `422` với mã rõ ràng, ví dụ `EXPERIMENT_UNDERPOWERED`, kèm số key cần có. Ghi giới hạn này vào spec 010 (FR-010/FR-012), `docs/Contracts.md` và form UI (hiển thị số key tối thiểu).
- **Test:** manifest live với 3 key bị từ chối; manifest đủ key thì tạo được; chế độ fixture (đơn vị là request) không bị ảnh hưởng.

### R4 — Lỗi tool không làm hỏng lượt chat

- **Hiện trạng:** vòng tool trong `run_policy_chat` (`src/services/policy_chat.py:97`) chỉ bắt `KeyError` và `ValidationError`. `PolicyError`, `RoutingError` và lỗi psycopg từ handler thoát ra `post_chat` trước `finish_turn`. Dòng claim giữ `response NULL`, nên phiên chat bị `CHAT_IN_PROGRESS` trong 90 giây.
- **Yêu cầu:**
  - Bắt lỗi trong từng lần gọi tool. Trả cho model `{"error": "<mã an toàn>"}`, không đưa message hay SQL ra ngoài.
  - Lượt chat vẫn kết thúc bằng `finish_turn` với status lỗi (ví dụ `tool_error`) và câu trả lời tiếng Việt.
  - Thêm status mới vào type `ChatTurn` ở client.
  - Nếu chính `post_chat` gặp lỗi ngoài vòng tool, phải nhả claim để retry cùng key không bị khóa 90 giây.
- **Test:** tool `prepare` ném `PolicyError` thì API trả 200 với status lỗi, tin nhắn tiếp theo trong phiên không bị `CHAT_IN_PROGRESS`; tool ném lỗi DB cho kết quả tương tự.

### R5 — A/B không được xếp hàng toàn bộ traffic của app

- **Hiện trạng:**
  - `active_experiment` (`src/services/postgres_routing_experiments.py:18`) lấy `FOR UPDATE` trên dòng experiment ở mọi request Auto.
  - Trong lúc giữ khóa, nhánh B mở thêm kết nối để đọc snapshot và chạy `verify_production_gate`.
  - `settle_trace` lại khóa cùng dòng đó.
  - `_bind_experiment` (`src/services/active_gateway.py:314`) mở một kết nối mới, không qua pool, cho mỗi request của app đã opt-in, kể cả khi không có thử nghiệm.
- **Yêu cầu:**
  - Đọc experiment không khóa.
  - Request nhánh A không lấy khóa dòng.
  - Việc đặt trước chi phí cho B dùng một `UPDATE ... SET cost_committed = cost_committed + %s WHERE ... AND status='running' AND cost_committed + %s <= cap RETURNING ...` nguyên tử.
  - Cache kết quả kiểm gate của B theo (experiment, run, fingerprint) đến `evidence_expiry` thay vì kiểm lại mỗi request.
  - Cache ngắn trạng thái "không có experiment đang chạy" cho app, có thời hạn, ghi rõ trong code.
- **Đo lại:** lặp phép đo p50/p95 trong validation (A/B tắt so với bật) và thêm một lượt đo ≥ 20 request đồng thời. Cập nhật `validation.md` bằng số thực đo.
- **Test:** hai request đồng thời không chờ nhau ở nhánh A; vượt cap vẫn chặn đúng khi nhiều request B cùng đặt trước.

### R6 — Lỗi sổ chi phí A/B không làm mất trace F04

- **Hiện trạng:** `settle_trace` chạy trong cùng transaction ghi trace (`src/services/postgres_observability.py:172`). Mọi lỗi ở đó, kể cả `ValidationError` của `ExperimentManifest` (không phải psycopg `Error`), làm rollback cả request, attempts và lượt phụ, trong khi provider đã trả lời.
- **Yêu cầu:** trace F04 commit độc lập với sổ A/B. Chạy settle trong savepoint hoặc transaction riêng sau khi trace đã commit. Khi settle lỗi, ghi log mức warning kèm mã lỗi, không kèm nội dung, và để reservation cho job dọn ở R7.
- **Test:** giả lập settle ném lỗi (DB và ValidationError) thì trace vẫn được lưu, Gateway trả kết quả bình thường.

### R7 — Dọn reservation treo của nhánh B

- **Hiện trạng:** kho đặt trước cho B (`postgres_routing_experiments.py:66`) chỉ được trả lại khi `settle_trace` chạy. Trace không bao giờ được lưu thì reservation nằm mãi ở `reserved`, `cost_committed` bị đội lên và thử nghiệm dừng sớm vì `cost_cap`.
- **Yêu cầu:**
  - Thêm bước dọn trong `scripts/run_f04_jobs.py` (chạy cùng lịch alert hoặc có lịch riêng). Reservation quá hạn (quá thời gian request tối đa cộng biên an toàn, ghi hằng số) chuyển sang `unknown_usage`.
  - Kiểm tra lại trạng thái cap sau khi dọn.
  - Báo cáo A/B hiển thị số reservation treo hoặc không rõ usage, và không coi các kết luận chi phí là đầy đủ khi còn reservation như vậy.
  - Đổi schema thì thêm migration mới, xem mục Ràng buộc.
- **Test:** reservation không có trace sau hạn được chuyển trạng thái; reservation có trace đến muộn trong hạn vẫn settle đúng; báo cáo ghi đúng coverage.

### R8 (nhỏ) — Phân tích không giữ khóa ghi toàn cục lâu

`analyze()` (`src/manage_policy_optimization.py:46`) và tool `prepare` của chatbot chạy trong `policy_transaction(write=True)`, giữ khóa `(135, 2)` suốt lúc quét trace. Đọc dữ liệu trong transaction chỉ đọc, chỉ lấy khóa ghi ngắn khi lưu proposal và kết quả phân tích. Giữ nguyên bảo đảm không trùng kỳ.

### R9 (nhỏ) — Đề xuất trùng ghi `skipped`

`save_proposal` trả thêm cờ cho biết proposal đã tồn tại. `analyze()` ghi `skipped` với lý do `similar_pending` thay vì `completed`, đúng US4-2. Có test.

### R10 (nhỏ) — Tách system prompt ra file

Chuyển system prompt trong `src/services/policy_chat.py:56` sang `prompts/policy_advisor.md` và nạp giống prompt classifier, theo quy ước Prompts trong `CLAUDE.md`. Nếu prompt thuộc fingerprint runtime thì ghi rõ. Nếu không thuộc thì giải thích lý do trong báo cáo bàn giao.

## Ràng buộc

- Migration 017–019 chưa merge vào `develop` nên được sửa trực tiếp. Ghi trong báo cáo rằng DB test local cần tạo lại. Nếu đã có DB dùng chung chạy các migration này, dừng lại và hỏi trước khi sửa.
- Giữ nguyên các bảo đảm HITL hiện có:
  - Kích hoạt cần held-out PASS đúng snapshot và fingerprint, cộng Admin xác nhận.
  - Bật B live cần duyệt riêng.
  - Áp dụng quy tắc người duyệt thứ hai khi có cấu hình.
- Không gửi prompt Gateway, output thô, PII hay bí mật ra chatbot, log hay thông báo. Câu hỏi chat vẫn phải qua `redact_pii`.
- Đổi hợp đồng API thì cập nhật cùng lúc `docs/Contracts.md`, spec 010, `client/src/lib/policy-optimization.ts` và UI liên quan.

## Ngoài phạm vi (không sửa, chỉ nêu trong báo cáo nếu gặp)

- Chatbot đang bỏ chữ của LLM và trả câu soạn sẵn theo kết quả tool. Câu hỏi tiếp như "Vì sao không dùng mini?" chưa được trả lời đúng ý. Việc đổi cách trả lời cần quyết định nghiệp vụ riêng.
- Email chỉ hỗ trợ SMTP SSL cổng 465, chưa có STARTTLS 587.
- Gửi email/Slack tới đích thật và A/B trên traffic thật.

## Kiểm tra trước khi bàn giao

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v --tb=short
.\.venv\Scripts\python.exe scripts/check_local.py
```

Chạy với PostgreSQL thật (`P135_TEST_POSTGRES_URL`) để test trong `tests/postgres/` không bị bỏ qua. Chạy thêm `npm run lint`, `npm run build` và các suite frontend liên quan trong `client/`.

## Báo cáo bàn giao

Cho mỗi mục R1–R10: commit, file đã đổi, test đã thêm và kết quả. Kèm lệnh đã chạy với số passed/skipped thực tế, số đo latency của R5, những gì chưa xác minh được, và mọi chỗ lệch spec mà bạn phải tự quyết.
