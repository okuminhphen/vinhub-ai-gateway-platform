# ADR 001: Thay Jev bằng router IRT v3 tự host

- **Trạng thái**: Đã chốt, chạy trên `main` từ 10/12/2026 (commit `ee9b1db` đến `0b50bb6`)
- **Phạm vi**: F01 (chọn model cho `model=auto`), F03 (catalog), F05 (bằng chứng định tuyến)
- **Người làm**: Kiên (router IRT: dữ liệu, huấn luyện, dịch vụ), nhóm P-135 (tích hợp Gateway, catalog, dashboard)

## Bối cảnh

Từ 06/12 đến 09/12/2026, Gateway chọn model cho `model=auto` bằng Jev, API quyết định của TypeSafe. Gateway gửi tối đa 8 message cuối (6.000 ký tự) cùng mô tả các model hợp lệ, Jev trả xác suất phù hợp, backend cộng điểm giá và độ trễ để chọn. Review mentor ngày 07/12 và 08/12 chỉ ra bốn vấn đề:

1. **Dữ liệu ra bên thứ ba.** Nội dung prompt đi sang TypeSafe ở bước chọn model, trước đó chưa che PII khi app chưa gắn guardrail (L135-1, P0). PR #136 đã che PII, nhưng câu hỏi vẫn rời hạ tầng của nhóm, kể cả với app đã tắt quyền gửi ra ngoài.
2. **Không chứng minh được router đáng tiền hơn model rẻ.** Trên MMLU-Pro public-test 300 câu, router Jev đúng 243 câu với 38% chi phí GPT-5.4, còn luôn dùng Flash-Lite đúng 241 câu với 20% chi phí (L135-4).
3. **Phần AI cốt lõi là dịch vụ ngoài.** Quyết định chọn model do Jev làm, dễ bị xem là lớp bọc quanh TypeSafe (L135-8).
4. **Chưa có dữ liệu sát bài toán.** Jev chỉ được đo trên đề học thuật công khai (L135-12).

Lượt đo thử ngày 09/12 với 5 model (chưa lưu vào repo) cho thấy Jev không lần nào chọn GPT-5.4 hay GPT-5.4-mini. Lời dặn gửi Jev yêu cầu ưu tiên model rẻ, rồi backend lại cộng 20% điểm cho model rẻ, nên chi phí bị tính hai lần.

## Các phương án đã xét

| Phương án | Kết quả |
| --- | --- |
| Giữ Jev, thêm chặn khi app tắt egress | Không giải quyết được (2) và (3). |
| Classifier LLM tự làm theo độ khó (dùng đến 06/12) | Đã đo 29/11–02/12 trên bộ IT Helpdesk/CSKH (`clean_v2`): không cách nào hơn rõ việc luôn dùng một model rẻ; classifier production rơi vào tuyến an toàn ở khoảng 52% số ca. |
| kNN trên embedding | Đo cùng đợt trên: không vượt Fixed-cheap. |
| **Router IRT tự huấn luyện** | Chọn. |

## Quyết định

Gateway gọi dịch vụ router IRT v3 trong thư mục `router/` qua `ROUTER_URL`, chạy trong hạ tầng của nhóm.

- Router nhúng câu hỏi bằng `multilingual-e5-small`, đoán nhóm câu, độ khó và độ phân biệt bằng LightGBM, ghép với năng lực từng model theo nhóm (IRT 2PL), hiệu chỉnh xác suất bằng isotonic, rồi chọn model có `P − λ × giá` lớn nhất. Không gọi dịch vụ ngoài và không cần khóa API.
- Gateway vẫn lọc cứng trước (quyền, egress, guardrail, circuit, context, ngân sách), chỉ gửi router danh sách model hợp lệ cùng hội thoại đã che PII.
- Chiến lược của Routing Policy quyết định chế độ router (`tiet_kiem`, `can_bang`, `dam_bao`). Router lỗi thì Gateway dùng `ROUTER_DEFAULT_MODEL` rồi xếp theo giá và độ trễ.
- Catalog chỉ còn 12 model mà router có số đo năng lực, thuộc 5 provider `irt_*` (migration 027). Migration 028 xóa catalog và trace thời Jev.

## Bằng chứng

Trên 304 câu test (dữ liệu 3.865 request dạng doanh nghiệp, 69% tiếng Việt, 12 model đều trả lời và được chấm), chế độ `can_bang` đúng 96,4% với 8,7% chi phí so với dùng Gemini 4 Carbon cho mọi câu. Ở cùng mức chi phí với Claude Haiku 5.5, router đúng 92,4% so với 90,1% (+7 câu); ở mức của DeepSeek V4 Flash, 96,4% so với 94,4% (+6 câu). Chi tiết và giới hạn: [docs/g3/evaluation-metrics.md](../g3/evaluation-metrics.md#router-irt-v3-đang-chạy).

## Hệ quả

**Được**
- Câu hỏi không rời hạ tầng của nhóm ở bước chọn model. App tắt quyền gửi ra ngoài không còn gửi gì sang bên thứ ba.
- Có bằng chứng router hơn model rẻ ở cùng mức chi phí, trên dữ liệu dạng ứng dụng doanh nghiệp.
- Phần chọn model là của nhóm: dữ liệu, huấn luyện, hiệu chỉnh và dịch vụ đều nằm trong repo hoặc repo `irt-router`.
- Không mất phí gọi API quyết định.

**Phải chấp nhận**
- Router cần khoảng 2 GB RAM trống (`mem_limit: 2g` trong `deploy/ec2/compose.yml`); máy demo t3.small 2 GB không đủ khi chạy chung backend và PostgreSQL, nên bản demo chạy router trên một máy riêng nối qua SSH tunnel.
- Thêm model mới phải đo năng lực model đó trên bộ dữ liệu rồi đăng ký vào router (`router/docs/them_model_moi.md`); catalog không còn tự do như thời Jev.
- Migration 028 xóa catalog và request thời Jev, không quay lại được bằng image cũ. Phải sao lưu DB trước khi deploy.
- Tập test cùng nguồn với tập train và chỉ giữ câu có ít nhất một model làm đúng; router phân nhóm câu hỏi tự nhiên kém hơn (62,9% so với 87,8%). Cần đo thêm trên lưu lượng thật.
- Trace Simulation vẫn xếp lại theo công thức trọng số thời Jev, chưa mô phỏng quy tắc `P − λ × giá` của router.
- Tài liệu cũ về Jev giữ lại làm lịch sử và được đánh dấu: [SMART_ROUTING_ARCHITECTURE.md](../SMART_ROUTING_ARCHITECTURE.md), [ROUTING_BENCHMARK.md](../ROUTING_BENCHMARK.md).

## Liên quan

[Lý do và bằng chứng của cả ba giai đoạn](../g3/routing-journey.md) · [Định tuyến bằng router IRT](../architecture_diagram.md#định-tuyến-bằng-router-irt) · [Lịch sử thay đổi định tuyến](../ROUTING_MIGRATION.md) · [Dịch vụ router](../../router/README.md) · [Phương pháp](../../router/docs/phuong_phap.md) · [Triển khai EC2](../../deploy/ec2/README.md#router-irt)
