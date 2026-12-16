# Research — F05 Evaluation & Optimization

Ngày 17/11/2026. Nguồn nghiên cứu là spec/hợp đồng G1 và code trong checkout F04. Hai lượt nghiên cứu độc lập đã đối chiếu script eval và consumer F03/F04. Các lựa chọn dưới đây là thiết kế, chưa có provider run F05.

## 1. Luồng eval và khả năng tái dùng

**Quyết định** — Thêm `eval/run_routing_eval.py` gọi chung dịch vụ F05. Ban đầu giữ runner của prototype. Sau khi prototype được gỡ, `make eval` chạy fixture F05.

**Cơ sở** — Runner prototype từng gọi một graph agent, nạp JSONL, giữ case lỗi và chấm qua `JudgeVerdict`. Nó ghi đè `eval/results/report.md`, lấy pass-rate threshold từ CLI, chưa có dataset version, cặp chiến lược, held-out hay evidence binding. `run_case` tự approve một HITL interrupt, nên port eval F01 cần đường thực thi riêng phù hợp routing. [Runner F05](../../eval/run_routing_eval.py) · [Makefile](../../Makefile)

**Phương án đã xem** — Mở rộng trực tiếp runner prototype sẽ thay luồng chat/tool/HITL mà các caller hiện tại dùng. CLI riêng giữ được hành vi đó và dùng chung dịch vụ với HTTP F05.

| Thành phần | Có thể tận dụng | Việc cần làm khi implement |
| --- | --- | --- |
| Runner prototype đã gỡ | Bootstrap import, dependency injection, typed verdict, giữ case lỗi, cấu trúc report đọc được. | Paired runner, run-specific artifacts, provenance và gate riêng. |
| `rule_judge` | MUST/MUST_NOT và refusal checks cho fixture deterministic. | Đăng ký predicate/scorer có version. Test fixture ghi rõ nguồn. |
| `llm_judge` | `get_llm("judge")` và structured output. | Rubric/schema F05, calibration, ranh giới dữ liệu query/response không tin cậy và kiểm judge với model thực gọi. |
| `judge.py` | Khung batch JSONL. | Script gọi `get_llm()` mặc định generator, trả raw text và lỗi thô. Đưa task sửa cụ thể trước khi dùng lại làm judge thật. |
| `cost_benchmark.py` | Ước ngân sách offline. | Giá static float và token ước tính chỉ phục vụ budget preview. Chi phí kết quả dùng usage và giá theo thời điểm. |
| `thresholds.yaml` | Ví dụ cấu hình criteria. | Runner/judge hiện chưa đọc file. Các giá trị 0,8, 4,0 và 0,50 USD cần D05 review, không kế thừa tự động. |
| Hai dataset mẫu | Ví dụ category, expected/reference và refusal. | Import adapter tường minh vì YAML và JSONL có schema khác nhau. |
| `tests/test_eval_scripts.py` | Hồi quy CLI import/exit code. | Bổ sung test opt-in fixture CLI, giữ `make eval` và `make eval-strict` hoạt động. |

README hiện nói có output timestamped `cases.json`/`judge_input.jsonl` và hàm `_check`, trong khi code runner ghi một report cố định và không có các output đó. Task tài liệu sẽ sửa mô tả đúng thực tế và ghi cách chạy F05 mới. [README](../../eval/README.md) · [Judge](../../eval/judge.py) · [Budget](../../eval/cost_benchmark.py)

## 2. Dataset và tách held-out

**Quyết định** — Publish version có content hash, case lineage và split bất biến. Lưu hash canonical của messages/reference/rubric refs/labels/app scope. Chặn cùng case hoặc nhóm câu tương đương xuất hiện ở development và held-out đã khóa.

**Cơ sở** — Sửa file dataset tại chỗ làm báo cáo cũ không tái lập được. Held-out phải tách khỏi tuning. Cần kiểm trùng theo canonical input hash và nhóm lineage do người quản lý gán. Việc phát hiện mọi paraphrase phụ thuộc review D01.

**Phương án đã xem** — Chỉ dùng tên/version do client gửi thiếu kiểm chứng nội dung. Một file vừa development vừa held-out không đáp ứng spec.

## 3. So sánh chiến lược và measurement

**Quyết định** — Cùng case IDs, repetitions, rubric, tham số request chung và môi trường. Run giữ snapshots. Fixed Model cố định model revision, vẫn qua lớp bảo vệ F01. Intelligent Routing dùng snapshot ứng viên do F03 cấp. Ghi rõ khác biệt có chủ đích giữa fixed route và router.

**Cơ sở** — Chất lượng và cost/latency cần số đo so sánh được. Provider lỗi vẫn tạo result và nằm trong mẫu số success rate. Thiếu số đo giữ null, chấm sai có số đo giữ 0. Gate kiểm coverage riêng.

**Phương án đã xem** — Replay một cached output cho một phía và đo live phía kia trộn nguồn không tương đương. Imported benchmark chỉ được so cặp có lineage phù hợp và giữ nhãn nguồn.

## 4. Scoring, giá và latency

**Quyết định** — Typed scorer trả điểm chuẩn hóa theo rubric có version, source và calibration ref nếu là judge. Tái dùng `get_llm("judge")` sau khi kiểm identity với mọi evaluated model revision. Dùng `Decimal` và F04 `VersionedPricing` trên snapshot giá F03. Run giữ price refs và số tiền đã tính.

**Cơ sở** — `get_llm` hiện chỉ kiểm judge khác `MODEL_GENERATE`, chưa kiểm các model thực thi trong benchmark. F04 đã có logic chọn giá input/output lúc dispatch và null/0. Latency report tách execution end-to-end khỏi judge, có source measured/imported/fixture. Chi phí judge tách riêng để kiểm ngân sách.

**Phương án đã xem** — Giá hardcode hiện tại thiếu version. HTTP success không đủ tạo quality. Substring fixture không chứng minh chất lượng semantic. [LLM](../../src/evaluation/llm.py) · [Pricing F04](../../src/observability/service.py)

## 5. Gate và consumer F03

**Quyết định** — Evidence server-side bất biến, binding candidate fingerprint + policy/version + scope + held-out hash + baseline + rubric/criteria. F03 resolve lại bằng run ID tại giao dịch kích hoạt. Fixture/imported thiếu provenance không đủ điều kiện production.

**Cơ sở** — Hợp đồng activate nhận `evaluation_run_id`, không nhận boolean client để xác nhận pass. Snapshot bao phủ prompt, model/provider revision, classifier/router và safety config. F05 đánh giá, F03 xác thực quyền Admin/xác nhận và đổi active.

**Phương án đã xem** — Chỉ so policy version bỏ sót thay đổi model/prompt/safety. Tự activate từ runner vượt trách nhiệm F05. [Contracts §3.3–3.5](../../docs/Contracts.md)

## 6. Báo cáo app và quality F04

**Quyết định** — Share grant theo report/app. Filter app trước aggregate/group/case lookup. Quality observation có provenance, chỉ projection về `QualityScore(application_id, model_id, score, source)` khi đã kiểm tương thích và quyền.

**Cơ sở** — F04 hiện lọc quality theo model và các app có attempt trong trace đã scope. Nó chưa kiểm rubric, freshness hay model configuration. F05 resolver làm các kiểm tra đó và giữ source ID tra được về report. Điểm của response cuối chỉ gắn model trả response đó. Trace benchmark lưu trong kho eval để metrics traffic F04 không bị cộng thêm.

**Phương án đã xem** — Gán quality toàn router cho mọi attempt làm model timeout có điểm của model fallback. Gắn report toàn hệ thống vào app B làm lộ app A. [QualityScore](../../src/models/observability.py) · [metrics_by_model](../../src/observability/service.py) · [Test scope](../../tests/test_services/test_observability_metrics.py)

## 7. Storage, job và các quyết định mở

**Quyết định** — Fixture repository có cùng transaction/idempotency expectations với adapter thật. Persist run trước khi trả 202. Worker claim run, checkpoint theo case/strategy/repetition, publish report/evidence cùng giao dịch hoàn tất. Provider retries luôn là execution có danh tính riêng, dùng attempt hoàn tất đã lưu khi job được giao lại.

**Cơ sở** — Job có thể bị giao lại, timeout hoặc tiến trình chết sau provider dispatch. Kết quả đã ghi được tái sử dụng, dispatch chưa biết kết quả đánh dấu để xử lý theo retry policy D04, không giả định provider hỗ trợ exactly-once.

**Phương án đã xem** — FastAPI background task và kho memory phù hợp fixture, nhưng thiếu đảm bảo phục hồi run khi restart production. Chọn worker/migration/artifact stack cùng đầu mối G1 ở task tích hợp.

D01–D08 trong [plan](plan.md#quyết-định-cần-xem-trước-triển-khai) giữ nguyên trạng thái cần review theo yêu cầu người giao việc. Các tiêu chí fixture có giá trị cụ thể trong quickstart để thử logic. Rubric, ngưỡng, TTL và hạn mức production được phê duyệt trước lượt chạy đủ điều kiện phát hành.
