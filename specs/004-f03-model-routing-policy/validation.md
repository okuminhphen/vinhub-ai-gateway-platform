# Nghiệm thu F03 Models & Policies

## Sửa theo review PR #100 ngày 02/12/2026

- Admin duyệt preview. Edge chạy frontend production với FastAPI fixture. Form sửa liệt kê hai nhóm tác vụ và hiển thị giá trị ngưỡng chất lượng đã khóa. Admin có thể chọn bỏ hoặc giữ lại từng mục trước khi lưu. [Giao diện khi mở form](evidence/policy-editor-review-legacy-controls.png) · [Sau khi chọn bỏ cả hai mục](evidence/policy-editor-review-removal-pending.png)
- PATCH sau khi chọn bỏ trả 200. Phiên bản mới còn đúng ba tuyến `default` và `quality_floor: null`. Đọc lại lịch sử xác nhận phiên bản cũ vẫn có hai nhóm tác vụ và ngưỡng chất lượng ban đầu. Form tạo không có hai nút bỏ khi chưa có dữ liệu cũ.
- `.\.venv\Scripts\python.exe scripts/check_local.py` chạy với `PYTHONUTF8=1`, PostgreSQL 17 và Redis riêng cho test. Cả bảy bước đạt. Pytest có 1.288 ca đạt và một ca bỏ qua. Bước frontend chạy lint, production build, 15 test Evaluations và `test:routes` đạt 8/8, gồm hai test homepage và sáu test trong `policy-editor.test.mjs`.

## Editor tuyến mặc định ngày 02/12/2026

Admin duyệt hai ảnh preview. Edge chạy bản production ở 1440 px và kiểm tra form ở 390 px. FastAPI dùng catalog và policy tổng hợp trong bộ nhớ. [Tạo policy](evidence/policy-editor-create.png) · [Sửa policy có nhóm tác vụ cũ](evidence/policy-editor-edit-legacy.png)

- Form tạo điền đúng giới hạn do API trả, chọn bốn lỗi fallback và khóa ngưỡng chất lượng. Nhập vượt trần không phát sinh POST. Xóa hai giá trị rồi lưu gửi hai trường `null` và đúng ba tuyến mặc định.
- Form sửa hiển thị số nhóm tác vụ cũ và các ràng buộc đã lưu. PATCH giữ nguyên từng rule ngoài `default`, gồm thứ tự fallback và giá trị ngưỡng chất lượng đã khóa.

Ngày nghiệm thu 2026-11-21. Nhánh `codex/f03-models-policies` lấy `5bf58a3` làm mốc đối chiếu. Base `origin/develop` tại `a8674e7`.

## UI và quyền

- **Models.** Admin tạo provider và ba model bằng Edge trên frontend production build. Admin đổi tên, endpoint và tham chiếu secret của provider, sửa context limit của model và thêm giá có thời gian hiệu lực UTC. Sau khi khởi động lại tiến trình FastAPI, UI đọc lại đúng tên provider, model đã sửa và cả hai bản giá. Khóa tổng hợp trong môi trường backend không xuất hiện trong UI, phản hồi API quản trị hay audit. API từ chối nhập khóa thô dạng Gemini `AQ.` và không trả lại giá trị đã gửi.
- **Policies.** Admin tạo draft với ba mức độ khó và lưu đúng thứ tự fallback. Validate xác nhận cấu hình ban đầu hợp lệ. Test thiết lập bản active bằng fixture ngoài tiến trình backend. Admin sửa qua UI để tạo version mới, giữ bản active ở version cũ. Sau khi restart, UI còn hiển thị riêng cả hai version, lỗi `constraints.quality_floor` và trạng thái cổng F05 đóng.
- **AI Engineer.** Sidebar ẩn hai mục Admin. Mở trực tiếp cả hai màn bị chặn. API trả 403 khi Engineer sửa policy dù biết ID.

## PostgreSQL 17 và consumer

| Trạng thái trước khi chạy | Kết quả |
| --- | --- |
| Schema test mới | Startup áp dụng 001–003. Catalog, bảng giá, draft và audit còn sau restart. Lịch sử migration và checksum giữ nguyên khi startup lần hai. |
| Schema test từ `develop` với 001/002, user/app/key F02 và catalog demo đã seed | Startup thêm migration `003_f03_active_and_audit.sql`. Hai migration trước giữ nguyên checksum và thời điểm áp dụng. App/key, model, giá và snapshot demo còn nguyên. F03 đọc catalog hiện có và tạo draft tiếp nối sequence. Snapshot demo vẫn được đọc qua luồng demo hiện có. |

- **F01.** Reader active ưu tiên bản của app rồi dùng global. App chưa có policy, bị tắt hoặc không tồn tại trả `None`. Tuyến theo task được ưu tiên, task thiếu tuyến riêng dùng `default` cùng độ khó. Việc nối reader vào Gateway thuộc F01 T023.
- **F05.** Reader trả ứng viên theo cặp policy ID/version. Thay endpoint/tham chiếu, metadata model hay lịch giá tạo fingerprint khác khi lưu version mới. Bản ứng viên cũ giữ hash, revision và lịch sử giá cũ. Lịch sử giá ghim ID bản giá và đổi giá ngay tại mốc UTC. [Hợp đồng và ví dụ consumer](contracts/integration.md)
- **Gate.** Các ca PASS/FAIL, sai version/hash, hết hạn, thiếu xác nhận, rollback, ghi đồng thời và lỗi audit chạy qua PostgreSQL. Nguồn fixture chỉ dùng trong test. API mặc định và resolver production từ chối dùng fixture để kích hoạt.

## Lệnh kiểm tra

| Lệnh | Kết quả |
| --- | --- |
| `python -m pytest tests/ -v --tb=short` với `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm | 520 đạt |
| `uvx ruff check src/ tests/` | Đạt |
| `npm run lint` trong `client/` | Đạt |
| `npm run build` trong `client/`, với `NEXT_PUBLIC_API_BASE_URL` trỏ FastAPI thử nghiệm | Đạt |
| Kiểm thử Edge headless với production build, FastAPI và PostgreSQL | Đạt luồng UI, restart và phân quyền |

## Còn chờ tích hợp production

F01 T023 nối Gateway vào reader active. F05 cần profile production đã duyệt, evidence held-out có thể kiểm tra revoke trong giao dịch và nguồn chất lượng có provenance. Cổng activate/rollback đang đóng ở cấu hình mặc định. Nút thử kết nối trên Models chờ tích hợp provider. Nghiệm thu lần này dùng dữ liệu tổng hợp trên PostgreSQL 17 test.

## Bổ sung F03-11 · Xác minh catalog

Ngày kiểm tra 2026-11-23. Nhánh `codex/f03-provider-verification` bắt đầu từ `origin/develop` tại `0757e46`. Tiêu chí PRD, spec, plan, task, API và luồng Models được cập nhật trước khi sửa code tại `5dc916f`.

- **Edge và PostgreSQL 17 thử nghiệm.** Admin xem lại thông tin trong hộp thoại trước khi xác minh provider hoặc model. Lỗi thiếu quyền hiển thị tại Model ID. Timeout cho phép thử lại với dữ liệu đã nhập. Trạng thái xác minh hiển thị trong bảng sau khi lưu, tải lại trang và khởi động lại FastAPI. Kiểm tra hộp thoại trên viewport 420 px, phím Escape và chặn AI Engineer khỏi Models.
- **Fixture HTTP.** `httpx.MockTransport` kiểm tra cặp endpoint và header riêng của OpenAI/Gemini, từ chối chuyển hướng, key thiếu hoặc sai không tạo bản ghi, lỗi quyền model, quota, rate limit, timeout và retry. Probe gửi đúng model ID và prompt tổng hợp cố định. Kết quả kiểm tra audit và log không chứa key fixture. Test PostgreSQL xác nhận model đã xác minh hợp lệ trong draft, cổng kích hoạt vẫn yêu cầu evidence F05 và Engineer nhận 403 trên API quản trị.
- **Migration.** Schema mới áp dụng 001–004. Test nâng cấp từ schema có dữ liệu trước F03-11 áp dụng 004 và giữ hash cấu hình. Playground vẫn dùng model và version active cũ khi chưa có `verified_at`. Draft mới trả lỗi ở các tham chiếu provider chưa xác minh. Chạy lại migration giữ nguyên checksum đã áp dụng.
- **Endpoint thật.** Với cấu hình server của dự án, OpenAI Models và Gemini Models đều trả thành công. Probe OpenAI `gpt-5-nano` trả `PROVIDER_QUOTA_EXCEEDED`. Probe Gemini `gemini-2.5-flash` trả `MODEL_UNAVAILABLE`, sau đó `gemini-3.5-flash-lite` trả văn bản thành công. Các probe thật gọi riêng adapter bằng prompt tổng hợp và không ghi catalog production. [OpenAI Models API](https://developers.openai.com/api/reference/resources/models/methods/list) · [Gemini Models API](https://aistudio.google.com/api-reference/models) · [Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite)
- **Bàn giao.** F01 T023 đã có trên base. Snapshot và cổng hồi quy giữ hợp đồng hiện tại. Nguồn evidence production của F05 và ca sinh văn bản OpenAI với quota đủ còn chờ. [Hợp đồng tích hợp](contracts/integration.md)

| Lệnh hoặc môi trường | Kết quả |
| --- | --- |
| `python -m pytest tests/ -v --tb=short` với `APP_ENV=development`, `LIVE_DEMO_ENABLED=false` và `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm | 560 đạt, 17 cảnh báo thư viện, 297,88 giây |
| `python -m ruff check src tests` | Đạt |
| `npm run lint` và `npm run build` trong `client/` với `NEXT_PUBLIC_API_BASE_URL` trỏ FastAPI thử nghiệm khi build | Đạt |
| Edge headless với production build, FastAPI và PostgreSQL 17 | Đạt trên desktop và mobile, đọc lại được dữ liệu sau restart |

## Review PR #17 · Điều kiện chat và giao dịch probe

Ngày kiểm tra 2026-11-23. HEAD của nhánh và PR khớp mốc `ee4960b` trước khi sửa. Bản cũ tái hiện 7 ca lỗi với PostgreSQL test.

- **P1.** API tạo và xác minh lại từ chối `capabilities.chat=false` trước khi gửi probe. Validate báo đúng trường cho model cũ đã có `verified_at`. Sau khi sửa và xác minh lại model chính, Playground qua FastAPI và policy active gửi đúng model ID đến LiteLLM giả lập. Catalog bỏ trống `chat` vẫn gọi được qua Playground.
- **P2.** Tạm giữ probe ở HTTP fixture trong khi giao dịch ghi thứ hai hoàn tất. Kiểm tra cả tạo provider, xác minh lại provider, tạo model và xác minh lại model. Provider trùng tên chỉ có một bản ghi. Provider bị tắt hoặc model đổi giới hạn token trong lúc chờ trả HTTP 409 và giữ trạng thái do giao dịch song song ghi. Probe thất bại giữ thời điểm xác minh trước đó. Các ca bị chặn không thêm sự kiện audit.
- Tất cả probe và lượt gọi LiteLLM của vòng review dùng fixture. Hai finding được sửa ở backend. Kết quả gọi provider thật và preview Models của lượt triển khai vẫn được ghi ở mục trước.

Lệnh kiểm tra dùng `APP_ENV=development`, `LIVE_DEMO_ENABLED=false` và `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm.

- `python -m pytest tests/postgres/test_f03_verification.py tests/postgres/test_active_policy_gateway.py tests/postgres/test_f03_catalog.py tests/test_api/test_admin_policy.py tests/test_services/test_policy_f03.py tests/test_services/test_catalog_verification.py -q --tb=short` — 64 đạt.
- `python -m pytest tests/ -v --tb=short` — 566 đạt, 17 cảnh báo thư viện, 288,73 giây.
- `python -m ruff check src tests` — đạt.

## T024 · Chọn model từ danh sách hãng

Ngày 2026-11-23, kiểm tra trên worktree từ `develop` tại `8dcb8b5`. Hai provider trong DB local có trạng thái bật và chưa có `verified_at`. Sau khi xác minh provider trong Edge preview, form tải danh sách, cho chọn ID hoặc nhập tay, rồi gọi thử model và lưu catalog PostgreSQL. AI Engineer nhận 403 khi đọc danh sách quản trị. Provider tắt hoặc chưa xác minh không gọi upstream.

- HTTP fixture xác nhận ID chính xác, phân trang Gemini, bỏ model chỉ dùng embedding, bỏ ID trùng/không hợp lệ và không trả metadata upstream hoặc key. Ca lưu model dùng phản hồi sinh văn bản fixture.
- Endpoint thật trả 99 ID từ OpenAI và 49 ID Gemini có `generateContent`. Kiểm tra đọc danh sách không ghi vào DB local. Quyền gọi từng model và quota được kiểm tra ở bước gọi thử sau khi Admin chọn. [OpenAI Models](https://developers.openai.com/api/reference/resources/models/methods/list) · [Gemini Models](https://aistudio.google.com/api-reference/models/list-models)
- Admin duyệt preview Models trong Edge. `npm run lint` và `npm run build` đều đạt.

## F01-07 · Cấu hình loại lỗi được fallback

Ngày 2026-11-29, nhánh `feature/f01-fallback-on-errors` từ `develop` tại `821f0ad`. Ca service, API và PostgreSQL kiểm tra mặc định, PATCH kế thừa, chuẩn hoá thứ tự, `config_hash`, `422` cho loại không hỗ trợ, `FALLBACK_ERRORS_EMPTY`, `DUPLICATE_FALLBACK_ERROR`, chặn kích hoạt và đọc phiên bản lưu trước khi có trường. `python scripts/check_local.py` với PostgreSQL test đạt (857 ca, frontend lint và build). Màn Policies đã thử trên backend demo local và được người giao việc duyệt ngày 2026-11-29; chưa thử ở viewport di động. [Yêu cầu](spec.md#f03-07--loại-lỗi-được-fallback)

## Cổng hồi quy cho cấu hình runtime (F03-09, F03-10)

Ngày 2026-11-29, nhánh `feature/f03-gate-covers-runtime-config` từ `develop` tại `821f0ad`. [Yêu cầu](spec.md#f03-09-f03-10--cổng-hồi-quy-cho-cấu-hình-runtime)

- Bằng chứng ghi qua `src.manage_regression` với executor giả lập trên PostgreSQL test: runtime khớp cho `match`; đổi cấu hình F01 cho `drift`, kích hoạt bị từ chối và log khởi động nêu scope, policy, lượt hồi quy; bằng chứng quá hạn lưu giữ cho `unverified`.
- Khởi động lại backend khi bằng chứng lệch: request Gateway vẫn thành công theo policy active.
- Quy tắc an toàn: test ghim `SAFETY_RULES_VERSION` với regex và mã nguồn hàm chặn; đổi mẫu, cờ hoặc version làm fingerprint đổi.
- `python scripts/check_local.py` với `P135_TEST_POSTGRES_URL` trỏ PostgreSQL 17 thử nghiệm: secrets, lint, docs, tests (785 đạt), eval-gate, frontend đạt.
- Màn Policies đã xem trên backend demo local với bằng chứng giả lập lệch và được người giao việc duyệt ngày 2026-11-29; chưa thử ở viewport di động.

## T017 · Kích hoạt và khôi phục ngày 30/11/2026

- **Live dev.** Gate F03 đọc bằng chứng v15 bằng giao dịch PostgreSQL chỉ đọc. Dưới fingerprint đã duyệt cho v18, preflight trả 409 `CONFLICT`, lý do `SNAPSHOT_MISMATCH`. Active trước và sau đều là `policy_v15`. Admin sau đó đã áp dụng v18 lúc 21:52:40 ngày 30/11/2026 (UTC+7). [Endpoint, run và fingerprint](../../docs/g1/acceptance.md#live-dev--chặn-khôi-phục-v15-khi-sai-fingerprint)
- **Fixture.** Dashboard chạy trên PostgreSQL `p135_acceptance`. Admin áp dụng A, áp dụng B rồi khôi phục A. Audit `policy.rollback` mang ID `audit_32a21add89a8492fbf5365ba96733a95`. Ba trace Playground khớp phiên bản sau mỗi lần đổi. Thiếu bằng chứng, FAIL, quá hạn và thiếu xác nhận đều trả 409, giữ B active. [Run, audit, request ID và ảnh](../../docs/g1/acceptance.md#kích-hoạt-và-khôi-phục--fixture)

### T017 · Xác nhận kích hoạt dev ngày 30/11/2026

Active chuyển `policy_v15` → `policy_v18` lúc 21:52:40 (UTC+7). Admin `usr_7599e0ba9f6249c8949cd4521126e64a` xác nhận lượt `eval_dba77ad8a3094ea29b217f2e39e6a153`. Audit `audit_6bb47e016f5d43e59724eab4ace40628`, action `policy.activate`. Hai trace `req_b24e2ba4dbd84019a460ae4520660730` và `req_faf64b562be04acaafc3d6cb0e061a6b` ghi v18. Backend theo biên bản triển khai là develop `f45d9e0` với fingerprint F01 đã duyệt `43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8`. Cả hai classifier nano timeout 2.532 ms, confidence trống, dùng tuyến hard và chi phí request để `null`. Hồ sơ được đối chiếu trên DB dev chỉ đọc ngày 01/12. [Chi tiết nghiệm thu](../../docs/g1/acceptance.md#kích-hoạt-v18-trên-dev--đã-xác-minh)


## 01/12/2026 — Duyệt giao diện Policies

Người giao việc đã duyệt bản xem thử luồng xác nhận trên desktop và mobile. Preview dùng API fixture với dữ liệu tổng hợp. Đã kiểm tra trạng thái hồi quy, mã lượt gần nhất, người duyệt, trường lý do và điều kiện mở nút xác nhận. Kích hoạt trong preview chạy qua API fixture.

[Trạng thái desktop](evidence/hitl-desktop-status.png) · [Xác nhận desktop](evidence/hitl-desktop-confirm.png) · [Trạng thái mobile](evidence/hitl-mobile-status.png) · [Xác nhận mobile](evidence/hitl-mobile-confirm.png)
