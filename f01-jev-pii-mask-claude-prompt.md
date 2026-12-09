# Prompt giao Claude Code: che PII trước mọi lượt gửi sang Jev (F01, P0)

Dán toàn bộ nội dung này vào Claude Code đang mở tại repo P-135 trên máy bạn. Prompt tự đủ ngữ cảnh, không cần tài liệu nào ngoài repo.

Mentor chấm 07/12 ghi đây là lỗi chặn release: prompt gốc có SĐT/CCCD đi sang Jev (TypeSafe, bên thứ ba) khi app chưa gắn Guardrail Policy. Việc này đưa code về đúng yêu cầu đã chốt, không thêm tính năng. Bạn là người triển khai: sửa code, viết test, sửa tài liệu và mở một PR vào `develop`.

## Trước khi bắt đầu

1. Đọc `AGENTS.md`, `CLAUDE.md` và `CONTRIBUTING.md` của repo. Hook ghi log vào `.ai-log/` phải giữ nguyên, không tắt, không dùng `--no-verify`.
2. Chạy `git fetch origin` rồi `git status`.
   - Cây làm việc sạch: `git switch -c fix/f01-jev-pii-mask origin/develop`.
   - Có thay đổi chưa commit: không đụng vào chúng. Tạo worktree riêng bằng `git worktree add .worktrees/f01-jev-pii-mask -b fix/f01-jev-pii-mask origin/develop` và làm trong đó. Trên Windows, không tạo junction `.venv` hay `client\node_modules` trong worktree; gọi Python của venv ở checkout gốc bằng đường dẫn tuyệt đối.
3. Xác nhận lỗi còn tồn tại trên `origin/develop` hiện tại: đọc `Gateway.route` trong `src/services/gateway.py` và `build_jev_payload` trong `src/services/smart_routing/decision_builder.py`. Nếu nội dung gửi Jev đã được che vô điều kiện thì dừng lại và báo, không làm tiếp.
4. Nếu trên GitHub đã có PR mở đụng `src/services/smart_routing/` hoặc đoạn gọi Jev trong `gateway.py`, nêu ra trước khi sửa để tránh hai người sửa cùng chỗ.

## Bối cảnh

Số dòng dưới đây theo `origin/develop` tại `9de804d`. Nếu `develop` đã đi tiếp, tìm lại theo tên hàm.

- Yêu cầu đã chốt: "Che PII trước mọi lượt gọi provider, kể cả classifier, fallback và eval live" (`CLAUDE.md:35`, AC F01 trong `docs/g1/PRD.md:104`, NFR `:172`). Jev là một lượt gửi ra ngoài nên thuộc yêu cầu này.
- `Gateway.route` (`src/services/gateway.py`) chỉ thay `messages` bằng bản đã xử lý trong nhánh `if guardrails:` (dòng 247–270). Sau đó dòng 334 gọi `self.smart_router.route(..., messages=messages, ...)`. App không gắn guardrail thì `messages` là bản gốc.
- `SmartRouter.route` (`src/services/smart_routing/router.py:163-171`) gọi `build_jev_payload` rồi `self.jev_client.decide(payload)`. `build_jev_payload` (`decision_builder.py:106`) chỉ cắt 8 tin nhắn cuối và 6.000 ký tự (dòng 121), không che gì.
- Có guardrail cũng chưa đủ: `src/services/guardrail_engine.py` chỉ che khi `pii.enabled`, `input_action == "mask"`, chỉ các `entities` đã chọn và chỉ message `role == "user"`. Guardrail tắt PII, chỉ chọn email, hoặc PII nằm trong message `system`/`assistant` thì Jev vẫn nhận bản gốc.
- Lớp che lõi đã có sẵn và đang bảo vệ lượt gọi model sinh: `redact_pii`, `contains_pii`, `count_pii_redactions` trong `src/services/prompt_routing.py`, cùng mẫu fail-closed ở `default_payload_guard` (che xong mà còn nhận diện được PII thì không gửi).
- Tài liệu của team tự ghi lỗ hổng: `docs/architecture_diagram.md:182`. Trong khi đó `docs/g3/README.md:21` lại ghi "che PII trước khi gọi Jev".
- Không test nào nhìn vào payload gửi Jev. `MockJevClient` (`tests/test_services/test_smart_routing.py:38`) đã lưu `self.calls` nhưng chưa test nào assert nội dung.

## Việc cần làm

### 1. Che ở ranh giới gửi ra ngoài

Che nội dung message ngay tại nơi dựng payload Jev (trong `SmartRouter.route` trước `build_jev_payload`, hoặc trong chính `build_jev_payload`), không chỉ ở `Gateway`. Lý do: `SmartRouter` còn được dùng ở `eval/run_jev_public_benchmark.py`, `eval/run_gateway_infra_benchmark.py` và `src/main.py`; che ở ranh giới thì mọi nơi gọi đều được bảo vệ.

Yêu cầu:

- Dùng lại `redact_pii` của `prompt_routing.py`. Không viết regex mới, không sao chép danh sách mẫu.
- Che mọi role (`system`, `user`, `assistant`), không phụ thuộc app có guardrail hay không, không phụ thuộc cấu hình PII của guardrail.
- Che trước khi cắt 6.000 ký tự, để một số bị cắt giữa chừng không lọt qua mẫu nhận diện.
- Jev chỉ cần hiểu loại câu hỏi nên dùng marker không đánh số (`[PHONE]`, `[ID_NUMBER]`…) là đủ. Không đưa bảng ánh xạ `RequestPII` của request vào payload Jev.
- `extract_request_metadata` (ước lượng token) chạy trong tiến trình, không phải egress; giữ nguyên đầu vào của nó.
- Không đổi đường gọi model sinh: `PromptRouter` vẫn tự che có đánh số và khôi phục cho người gọi như hiện nay.

### 2. Fail-closed khi không xác minh được bản che

Sau khi che, nếu `contains_pii` vẫn trả `True` trên bất kỳ message nào thì **không gọi Jev**. Request vẫn được phục vụ bằng xếp hạng xác định trước, đúng nhánh đang dùng khi Jev trả kết quả không hợp lệ (`router.py:194`):

- `decision.source` là `"deterministic_fallback"`.
- `decision_reasons` có một dòng nêu rõ Jev bị bỏ qua vì không xác minh được bản che. Không ghi nội dung prompt hay giá trị PII vào lý do, log hay exception.
- `routing_cost_usd` và `routing_latency_ms` của lượt Jev không được tính, vì không có lượt gọi nào.

### 3. Phạm vi không đổi

- Không đổi hành vi Guardrail Policy, không tự gắn guardrail mặc định cho app.
- Không đổi schema, không thêm migration, không đổi hợp đồng API hay trường trace.
- Không sửa thông báo `NO_ROUTE`, "Lý do chọn", mẫu code HTTP hay cổng hồi quy. Các mục đó là việc riêng.
- Không chạy lại benchmark Jev (tốn tiền provider) và không sửa số liệu trong `eval/results/` hay `docs/g3/evaluation-metrics.md`. Lớp che mới có thể làm đổi vài quyết định của Jev trên dữ liệu có chuỗi số giống SĐT/CCCD (ví dụ MATH-500); chỉ cần ghi nhận rủi ro này trong báo cáo.
- Không gọi provider hay Jev thật trong lúc làm. Mọi test dùng client giả.

### 4. Tài liệu

- `docs/architecture_diagram.md:182`: viết lại cho đúng hành vi mới (Jev luôn nhận bản đã che; không xác minh được thì bỏ qua Jev).
- `docs/SMART_ROUTING_ARCHITECTURE.md`: thêm một câu ở dòng mô tả `decision_builder.py` hoặc `router.py` về bước che và fail-closed.
- `specs/002-f01-prompt-routing/spec.md`: ghi yêu cầu ở mức một hoặc hai câu, gắn mã F01, nêu rõ Jev là lượt gửi ra ngoài.
- `CLAUDE.md:35` và `README.md` (dòng mô tả "Che PII và bí mật trước khi gửi"): thêm Jev vào danh sách các lượt được che.
- `docs/g3/README.md:21` và `docs/g3/guardrails-safety.md`: đọc lại, sửa nếu câu chữ còn gắn việc che với điều kiện "app có guardrail".
- Không sửa `docs/g1/PRD.md` trong PR này. Nếu thấy cần, nêu đề xuất trong báo cáo.

## Test

Viết test trước, xác nhận đỏ, rồi mới sửa code. Thêm vào `tests/test_services/test_smart_routing.py`, dùng `MockJevClient.calls` để đọc payload. So chuỗi trên `json.dumps(payload, ensure_ascii=False)` để bắt cả trường lồng nhau. Dữ liệu mẫu dùng đúng câu của mentor: `"nv Trần Thị Test, sdt 0912345678, cccd 001099012345"`.

Tầng `SmartRouter`:

- Message `user` có SĐT và CCCD → payload Jev không chứa `0912345678` hay `001099012345`, có marker che, `decision.source == "jev"`.
- PII nằm trong message `system` và `assistant` → cũng không xuất hiện trong payload.
- Chuỗi PII nằm vắt qua mốc 6.000 ký tự → không có mảnh số nào của nó trong payload.
- Prompt không có PII → nội dung message trong payload giữ nguyên như trước (hồi quy).
- Fail-closed: monkeypatch để `contains_pii` trả `True` sau khi che → `jev.calls == []`, `decision.source == "deterministic_fallback"`, có dòng lý do tương ứng, vẫn chọn được model.

Tầng `Gateway` (theo mẫu `test_gateway_end_to_end_single_target_execution_and_trace`, với provider giả ghi lại payload):

- App **không** gắn guardrail, `model="auto"`, prompt có SĐT và CCCD → payload Jev và payload provider đều không chứa hai chuỗi gốc; request thành công; trace có `pii_masked_count >= 2`.
- App có guardrail nhưng PII tắt, hoặc chỉ chọn `email` → payload Jev vẫn không chứa SĐT và CCCD.
- Provider đầu lỗi, fallback sang model thứ hai → payload của lượt fallback cũng không chứa chuỗi gốc (nếu ca này đã có test phủ thì dẫn tên test trong báo cáo thay vì viết lại).

Tầng PostgreSQL (`tests/postgres/test_active_policy_gateway.py`, cạnh `test_jev_http_cache_model_scope_token_caps_and_guardrail_count`):

- App dùng policy Dynamic Jev, không có gán guardrail nào, gửi prompt có SĐT và CCCD qua API → nội dung gửi tới Jev không chứa hai chuỗi gốc. Bắt payload bằng `monkeypatch` một Jev client giả lên `app.state.gateway.smart_router`, giống cách test bên cạnh thay `response_cache`. Nếu không chèn được điểm bắt mà không sửa code sản phẩm, bỏ ca này và nêu lý do trong báo cáo.

Mỗi test mới phải đỏ trên `origin/develop` trước khi sửa và xanh sau khi sửa, trừ ca hồi quy "không có PII". Ghi lại bằng chứng đỏ → xanh của ít nhất ca `Gateway` không guardrail.

## Kiểm tra trước khi bàn giao

Dùng Python của venv trên máy (Windows: `.\.venv\Scripts\python.exe`, macOS/Linux: `.venv/bin/python`). Dưới đây viết gọn là `python`:

```
python -m pytest tests/test_services/test_smart_routing.py -v --tb=short
python -m pytest tests/ -v --tb=short
python -m pytest eval/test_jev_public_benchmark.py -v --tb=short
python scripts/check_local.py
```

- `eval/test_jev_public_benchmark.py` nằm ngoài `testpaths` nên phải gọi riêng như trên.
- Test PostgreSQL trong `tests/postgres/` bị bỏ qua khi thiếu biến `P135_TEST_POSTGRES_URL`. Repo hiện không có CI chạy thay (xem mục "Commit và PR"), nên các test này phải chạy thật trên máy bạn. Lần đầu, chạy `python scripts/check_local.py --infra` để bật PostgreSQL/Redis và tạo database test riêng (xem `CONTRIBUTING.md`); không trỏ vào DB dev. Nếu máy không chạy được Docker, ghi rõ số test bị skip trong báo cáo và nêu ở đầu mô tả PR rằng phần PostgreSQL chưa được kiểm, để người review chạy lại trước khi merge.
- Không báo "pass" khi chưa chạy. Lệnh nào không chạy được thì nói rõ lệnh đó và lý do.

## Commit và PR

- Một PR duy nhất vào `develop`, gồm code, test và tài liệu. Không tách phần test hay tài liệu thành PR riêng: AGENTS.md yêu cầu đổi hợp đồng thì sửa spec, code và test cùng nhau.
- Commit theo kiểu repo đang dùng, ví dụ `fix(f01): che PII trước khi gửi sang Jev`, `test(f01): …`, `docs(f01): …`.
- Hỏi người dùng trước khi push và trước khi mở PR. Không force push, không push thẳng `develop` hay `main`, không merge PR, không bật auto-merge.
- Mô tả PR gồm: lỗi mentor nêu (P0, PII sang Jev khi app chưa có guardrail), cách sửa, danh sách test mới, kết quả các lệnh kiểm tra, và các điểm chưa xác minh được.
- GitHub Actions của repo hiện không chạy (tài khoản chưa bật billing), nên không có CI kiểm PR này. Kết quả `scripts/check_local.py` trên máy bạn là cổng kiểm duy nhất: dán nguyên phần tóm tắt cuối của lệnh vào mô tả PR. Bỏ qua trạng thái đỏ hoặc "không chạy" của Actions trên PR, không tìm cách sửa nó.

## Báo cáo bàn giao

- Link PR và danh sách commit.
- Vị trí đặt bước che (trong `router.py` hay `decision_builder.py`) và lý do.
- Số passed, skipped, failed thực tế của cả bốn lệnh. Nếu có test lỗi sẵn trên `develop`, nêu tên và bằng chứng là lỗi có từ trước.
- Bằng chứng đỏ → xanh của test `Gateway` không guardrail.
- Ca PostgreSQL: đã thêm hay bỏ, vì sao; đã chạy thật ở local hay bị skip.
- Hai runner eval có đi qua lớp che mới không, và ảnh hưởng dự kiến tới khả năng tái lập số benchmark đã công bố.
- Danh sách file tài liệu đã sửa; đề xuất cho PRD nếu có.
- Mọi chỗ bạn phải tự quyết.
