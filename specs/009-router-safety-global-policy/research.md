# Research & Technical Decisions: Feature 009

## 1. Quản lý quyền Egress ở cấp Application (DB) thay vì chỉ `.env`

- **Decision**: Thêm cột `allow_external_egress BOOLEAN NOT NULL DEFAULT FALSE` vào bảng `applications` (migration `016_f02_application_egress.sql`), cộng thêm biến cấu hình tùy chọn `F02_DEFAULT_EXTERNAL_EGRESS: bool = False` cho môi trường demo/nội bộ. Ở runtime `ActivePolicyGateway`, ứng dụng được phép egress khi `app.allow_external_egress is True` **hoặc** `app_id in self._egress_apps` (giữ tương thích ngược với `F01_EXTERNAL_EGRESS_APP_IDS`).
- **Rationale**:
  - Đổi quyền egress cho từng ứng dụng diễn ra tức thì qua API/UI Admin, không cần sửa `.env` hay khởi động lại container backend.
  - Giữ nguyên nguyên tắc *fail-closed* mặc định (`False`) cho production, đồng thời cho phép môi trường demo/nhóm chủ động cấu hình `F02_DEFAULT_EXTERNAL_EGRESS=true` nếu đã duyệt.
  - Không làm đổi `f01_runtime_hash` mỗi khi thêm/bớt một app mới (chỉ đổi khi cấu hình runtime cốt lõi đổi).
- **Alternatives considered**:
  - Dùng wildcard `*` trong `F01_EXTERNAL_EGRESS_APP_IDS`: quá thô, không thể tắt egress cho riêng một ứng dụng nhạy cảm và không có audit log theo app.

## 2. Hỗ trợ Global Policy (`application_id = NULL`) trong `manage_regression.py` và `F05GateProvider`

- **Decision**:
  - Khi chạy `manage_regression.py` cho policy có `snapshot.application_id is None`, yêu cầu truyền thêm `--eval-app-id <app_id>` (một ứng dụng `active` có quyền egress hợp lệ dùng làm ngữ cảnh thực thi tập held-out).
  - Trong `BaselineSnapshot` / `CandidateSnapshot` / `GateEvidence`, quy ước `scope = ("global",)` cho policy toàn hệ thống (khác với `scope = (app_id,)` của policy theo ứng dụng).
  - `F05GateProvider` xác thực `binding.scope == ("global",)` khi `snapshot.application_id is None`, và `binding.scope == (snapshot.application_id,)` khi `snapshot.application_id is not None`.
- **Rationale**:
  - Bảo toàn tuyệt đối cổng hồi quy F05 (live, held-out, PASS, khớp `config_hash` và `f01_runtime_hash`, HITL `confirm=true`) — không tạo cửa sau bỏ qua gate.
  - Tách bạch rõ ràng bằng chứng của Global Policy với bằng chứng của App Policy để tránh dùng nhầm chéo phạm vi.
- **Alternatives considered**:
  - Bỏ qua kiểm tra `app_id` khi `application_id is None`: không an toàn vì runner cần một `application_id` thật để kiểm tra trạng thái active và egress lúc thực thi.

## 3. Chế độ `injection_action: "flag" | "block"` trong Policy

- **Decision**: Thêm trường `injection_action: Literal["flag", "block"] = "flag"` vào `PolicyDraft`, `PolicyUpdate`, `PolicySnapshot` (F03) và `routing.PolicySnapshot` (F01). Lưu trong `snapshot_config` JSONB nên không cần migration DB; snapshot cũ thiếu trường này tự đọc là `"flag"` và giữ nguyên `config_hash` cũ (chỉ đưa vào `config_hash` khi khác mặc định hoặc chuẩn hóa rõ như cách đã làm với `fallback_on`).
- **Rationale**:
  - 100% tương thích ngược với mọi policy đã lưu trước đây.
  - Khi đặt `"block"`, `PromptRouter` chặn request ngay trước khi gọi classifier/provider ngoài (nếu regex khớp) hoặc trước khi gọi model sinh câu trả lời (nếu classifier phát hiện indirect injection), trả mã lỗi an toàn `400 SAFETY_BLOCKED` và ghi trace đầy đủ không chứa PII thô.
- **Alternatives considered**:
  - Bật chặn cứng toàn hệ thống bằng biến môi trường: thiếu linh hoạt, dễ gây gián đoạn cho các ứng dụng chỉ muốn theo dõi (`flag`) trước khi siết chặt.

## 4. Phát hiện Indirect Prompt Injection trong `OpenAIPromptClassifier`

- **Decision**: Thêm cờ `F01_CLASSIFIER_DETECT_INJECTION: bool = False` (nằm trong `ActiveRoutingSettings.fingerprint()`). Khi bật, dùng prompt classifier phiên bản mới mở rộng schema JSON strict thêm `"injection_risk": {"type": "boolean"}` (hoặc `"none" | "suspected"`). Khi tắt, giữ nguyên 100% schema/prompt hiện hành.
- **Rationale**:
  - Không phát sinh thêm vòng gọi HTTP/LLM mới nên không tăng latency end-to-end.
  - Có cờ bật/tắt rõ ràng và nằm trong `f01_runtime_hash`, giúp đo A/B offline trên tập BIPIA + held-out trước khi bật production.
- **Alternatives considered**:
  - Chạy thêm một model riêng (Llama Prompt Guard local): cần GPU/RAM bổ sung trên EC2 nhỏ hiện tại và làm tăng độ phức tạp triển khai container.

## 5. Security Benchmark chuẩn Held-out độc lập & Đo Latency Overhead

- **Decision**: Xây dựng runner `eval/safety/run_router_security_benchmark.py` tách rõ 2 tập:
  - Tập phát triển nội bộ (dùng kiểm tra hồi quy nhanh các mẫu đã biết).
  - Tập held-out độc lập từ nguồn ngoài (BIPIA + tập Direct Injection công khai + ≥500 mẫu benign IT/CSKH/dev) chỉ chạy sau khi khóa `SAFETY_RULES_VERSION`.
  - Đo thời gian xử lý `count_pii_redactions` + `detect_prompt_injection` theo `time.perf_counter_ns()` để báo cáo p50/p95 (ms).
- **Rationale**: Tránh hoàn toàn thiên lệch *in-sample bias* (đo lại trên chính bộ đề dùng để viết regex) và đáp ứng tiêu chí độ trễ guardrail `SC-005`.
