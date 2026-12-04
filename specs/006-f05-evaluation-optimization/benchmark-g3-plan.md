# Kế hoạch benchmark G3 — P-135

**Ngày** 2026-12-04 · **Demo Day** 2026-12-06 · **Phạm vi** F01, F03 và F05

## Tiêu chí trước khi chạy

Dùng **giữ ít nhất 95% chất lượng Fixed-strong và giảm ít nhất 40% tổng chi phí** cho kết luận chính trên held-out mới. Ghi tiêu chí trong báo cáo trước khi xem kết quả mới. Báo riêng từng mục tiêu nếu chỉ đạt một. [Báo cáo G3](../../eval/results/f05-g3-benchmark/REPORT.md)

- **Giữ chất lượng** = số ca Router v2 làm đúng chia cho số ca Fixed-strong làm đúng trên cùng tập. Nếu Fixed-strong đúng 55/64, Router cần ít nhất `ceil(0,95 × 55) = 53/64`. Tính lại số câu cần đạt theo kết quả Fixed-strong của tập mới.
- **Tiết kiệm** = `1 − tổng phí Router v2 / tổng phí Fixed-strong`, trên cùng danh sách ca. Tổng phí gồm classifier, mọi lượt sinh, retry và fallback. Nếu giá hoặc usage bắt buộc thiếu, ghi độ phủ và đánh dấu chưa đủ bằng chứng để kết luận đạt.
- **Đối chứng định tuyến bằng luật**. Cùng prompts, pool model, cách chấm và giới hạn như Router v2. Các chiến lược đều giữ đầu ra do model trả về. Báo delta chất lượng và chi phí với Rules-only bên cạnh so sánh Fixed-strong.
- **Fallback** = số request phải đi theo đường dự phòng chia cho số request đã chạy. Tách classifier lỗi hoặc thiếu tự tin, và generator lỗi dẫn tới lần thử model khác. Ca được chọn đi model mạnh ngay từ đầu được ghi vào tỷ lệ gửi Strong. Nếu fallback vượt 20%, báo điểm, phí và độ phủ riêng cho nhóm fallback và nhóm còn lại. Giữ cả kết quả end-to-end trên toàn tập.
- **Khả năng tái hiện**. Lưu dataset/revision, case IDs/SHA, code Git SHA và diff nếu có, ID/phiên bản classifier và generator, hash prompt/scorer, rule/threshold, policy version/config hash, bối cảnh chạy, giá và cài đặt retry/fallback. Tách lỗi thực thi, đáp án sai và ca chưa chạy.

## Thứ tự đến Demo Day

| Mốc | Việc làm | Bàn giao và tiêu chí |
| --- | --- | --- |
| **T0 · 04/12 trước 23:59** | Ghi tiêu chí vào `REPORT.md` và đóng gói cấu hình đối chứng. | Ngưỡng có trước kết quả mới. Báo lại đúng baseline cũ và vai trò chẩn đoán của các ca đã xem. |
| **B1 · 05/12** | Replay ma trận đã lưu với confidence từ 0,50 đến 0,95, bước 0,05. Giữ cùng danh sách 64 ca, dùng kết quả generator và confidence đã lưu. | Một hình có trục X là phí trên cùng 64 ca và trục Y là tỷ lệ đúng. Có Fixed-cheap, Fixed-strong, Rules-only và Oracle. Có CSV hoặc JSON làm nguồn cho hình. Không gọi API. |
| **B2 · 05/12** | Mở rộng RouterBench 0-shot lên tối thiểu 300 ca chấm được cho cả hai model lịch sử. Loại 24 ca đã xem theo ID/hash, lấy mẫu theo nhóm tác vụ và khóa manifest trước khi chạy. | Báo tỷ lệ đúng, chi phí lịch sử, tỷ lệ gửi Strong, độ phủ và kết quả Rules-only. Replay dùng đầu ra đã lưu. Báo riêng phí router nếu có lượt phân loại thật. |
| **B3 · từ 04/12 đến 06/12** | Học xác suất Cheap trả lời đúng bằng ma trận dev. Dùng dữ liệu dev để học, validation dev để chọn ngưỡng, rồi khóa phiên bản trước khi mở held-out mới. | Held-out mới ≥60 ca có đủ baseline và số đo chi phí. Bảng so Fixed-cheap, Fixed-strong, Rules-only, Router hiện tại và Router v2 trên cùng IDs. Báo đạt/trượt từng mục tiêu và chênh lệch theo cặp. |
| **B4 · mở rộng của P-135** | Dùng MMLU-Pro, HumanEval+ và MATH-500 để đo Fixed-cheap, Fixed-strong và Router. Chạy trên app dev có egress phù hợp. | Báo từng bộ. Chạy smoke trước để chốt ngân sách của lượt mở rộng 420/164/500. |

B1 và B2 có thể làm cùng lúc với chuẩn bị dữ liệu và mô hình B3. Đầu vào chính của Demo Day là B1–B3. B4 dùng để so định tuyến trên ba bộ đề công khai.

## B1 — Đường chi phí và chất lượng từ ma trận lưu

Dùng `eval/results/f05-heldout-e2e/` với `answers_*.jsonl`, `labels_*.jsonl` và `manifest.json`. Manifest ghi `openai/gpt-oss-20b` là Fixed-cheap, `openai/gpt-oss-120b` là tầng rẻ trong policy thí nghiệm, `gpt-5.4-mini` là Fixed-strong và `gpt-5.4-nano-2026-03-17` là classifier Nano đã đo. Dùng đúng tuyến của strategy lịch sử khi replay, ghi rõ hai model cheap có vai trò khác nhau.

Chấm dựa trên ô ma trận của model được chọn. Tính phí classifier từ số đo đã lưu, phí generator theo usage và đơn giá của lượt gốc, ghi tỷ lệ phủ giá/usage. Oracle chọn model rẻ nhất trong số model từng làm đúng câu đó. Đã đối chiếu **56/64** là số ca có ít nhất một model đúng. Chi phí của Oracle chỉ đưa lên hình khi đủ dữ liệu giá. Mọi điểm trên hình là replay để chẩn đoán. Mốc **52/64** của bản chỉnh `medium → mạnh` thuộc tập đã xem. [Ma trận và manifest](../../eval/results/f05-heldout-e2e/manifest.json) · [Báo cáo lịch sử](../../eval/results/f05-route-quality/REPORT.md)

## B2 — RouterBench 0-shot

Dùng đúng cặp lịch sử `gpt-3.5-turbo-1106` và `gpt-4-1106-preview` đã có trong smoke 24 ca. Lọc các prompt có điểm và chi phí cho cả hai model, loại các dòng trùng và 24 ca smoke, lấy mẫu theo nhóm dữ liệu và ghi revision/SHA. Dùng Fixed-cheap, Fixed-strong, Rules-only và Router v2 chạy local để replay trên cùng 300 ca. Báo tỷ lệ đúng, phí lịch sử, tỷ lệ gửi Strong và phân bố theo nhóm. Nếu Router hiện tại cần gọi classifier để lấy quyết định, chỉ bổ sung khi đã có quyết định lưu hoặc có ngân sách tương ứng. [RouterBench chính thức](https://huggingface.co/datasets/withmartian/routerbench) · [Smoke 24 ca](../../eval/handoff/evidence/public-benchmark-smoke.json)

## B3 — Router v2 và held-out mới

1. Dựng tập dev từ ma trận đã chấm, với nhãn `cheap_correct` trên từng câu. Dùng đặc trưng có lúc nhận request, chẳng hạn từ/ngữ trong prompt, độ dài và loại tác vụ xác định được. Thử mô hình nhẹ chạy local trước. Giữ Rules-only làm đối chứng.
2. Tách validation dev theo nhóm tình huống. So các ngưỡng trên validation dev. Chọn mức đạt mục tiêu chất lượng và có tổng phí thấp nhất trong các mức đủ điều kiện. Nếu chưa có mức đủ điều kiện, khóa cấu hình tốt nhất theo chất lượng trước rồi báo kỳ vọng trượt. Ghi ngưỡng và hash artifact trước khi mở kết quả test mới.
3. Khóa ít nhất 60 prompt mới theo hai miền IT Helpdesk và CSKH, ưu tiên phân bổ cân bằng, kiểm tra trùng câu và nhóm tình huống với tất cả tập đã xem. Ghim bộ chấm, app, model revisions, giá, policy và cấu hình runtime. Tái sử dụng dữ liệu lời giải khi dựng ma trận dev. Chạy end-to-end các chiến lược trên held-out chính để đo đúng chi phí, fallback và độ trễ.
4. Xuất một bảng dùng can thiệp tối thiểu khi demo. Các cột gồm số đúng/tổng, tỷ lệ giữ so với Strong, tổng USD và độ phủ, tiết kiệm so với Strong, tỷ lệ gửi Strong, fallback và p95. Báo chênh lệch theo cặp và ví dụ Router làm sai câu Strong đúng. Sau khi xem kết quả, mọi chỉnh sửa trở về dev và cần held-out khác cho lần xác nhận tiếp theo.

Khóa phần phát sinh phí riêng cho B3 trước lượt đo. Nếu chưa có egress hoặc thiếu số liệu end-to-end, ghi trạng thái B3 là chưa xác nhận và dùng kết quả B1/B2 để trình bày phần đã hoàn tất.

Màn Evaluation Metrics đọc báo cáo tổng hợp B3 qua API dành cho Platform Admin. Sau khi chạy thủ tục xuất báo cáo B3, dùng **Tải lại B3** để cập nhật bảng năm chiến lược và hai kết luận theo ngưỡng. [Hợp đồng F05](../../docs/Contracts.md#35-f05--evaluation)

## B4 — Benchmark ba bộ công khai

Mentor gợi ý một bộ tùy chọn. Team P-135 chọn làm thêm cả ba bộ để nhìn chênh lệch theo trắc nghiệm, lập trình và toán. Router dùng GPT-6 Luna để phân loại và chọn giữa Gemini 3.5 Flash-Lite, GPT-5.4 mini. Hai model trả lời cũng chạy cố định làm đối chứng. B3 vẫn là lượt xác nhận chính trên dữ liệu mới của hai app. Đã khóa mẫu pilot và thử scorer. Lượt smoke live 45 request có trần 0,50 USD và đang chờ egress ở dev. [Cấu hình F05](plan.md#cấu-hình-đã-chốt-cho-benchmark-công-khai) · [Báo cáo smoke offline](../../eval/results/f05-public-benchmark-smoke/REPORT.md)
