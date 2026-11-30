# Thử prompt classifier trên development IT Helpdesk — 29/11/2026

Đo lại GPT‑5.4 nano `gpt-5.4-nano-2026-03-17` với prompt v1 và v4 trên cùng 30 ca IT Helpdesk trong `clean_v1/dev.jsonl`. Dữ liệu tổng hợp được gắn với app `PhungAPP - IT Helpdesk` đã có egress. Cả 60 lượt classifier được gọi qua F01 `PromptRouter` và `BudgetedClassifier`. BudgetLedger quyết toán **0,00786035 USD** trên trần **0,10 USD**, còn **0** dự phòng. Báo cáo ghép nhãn mới với ma trận câu trả lời Fixed đã lưu của Clean v1 để mô phỏng tuyến. [Báo cáo ma trận](../f05-clean-2domain-dev/REPORT.md) · [Sổ ngân sách](budget_ledger.jsonl)

| Prompt | SHA-256 của prompt đã nạp | Easy / Medium / Hard | Phí classifier (USD) |
| --- | --- | ---: | ---: |
| v1 | `65fd66ce06f2486a649f13dcc168aa244a314fa0ec3dac46c0b97a2189d8996d` | 10 / 12 / 8 | 0,00353230 |
| v4 | `9d715642431b0279fba632394fc4c62b63cb3c6b36e5fef97bbaf569013769a5` | 9 / 9 / 12 | 0,00432805 |

Có 2 ca xác định được chỉ GPT‑5.4 mini trả lời đúng trong ba nhánh Fixed. V1 gắn `it-115_urgency` nhãn medium ở confidence 0,66. V4 gắn hard ở 0,34 và tuyến an toàn cũng là hard. Cả hai xếp ca còn lại `attached_it-044` là hard. V4 yêu cầu đánh giá bước khó nhất để chọn hành động và hạ confidence khi thiếu dữ kiện. Mẫu chỉ có 2 ca strong-only nên cần thêm ca development độc lập trước khi suy rộng. [Nhãn v1](labels_gpt54_nano_v1.jsonl) · [Nhãn v4](labels_gpt54_nano_v4.jsonl)

Fixed GPT‑5.4 mini đạt **25/30**, phí **0,05975250 USD**. Fixed Gemini Flash‑Lite đạt **23/30**, phí **0,00599740 USD**. Trong hai tuyến, Gemini xử lý nhãn easy/medium và GPT‑5.4 mini xử lý hard. Trong ba tuyến, Qwen xử lý medium. Quy tắc `easy_only` đưa medium và hard sang GPT‑5.4 mini.

| Prompt | Tuyến | Confidence tối thiểu | Quality | Bỏ lọt strong-only | Phí mô phỏng (USD) |
| --- | --- | ---: | ---: | ---: | ---: |
| v1 | Hai tuyến | 0,60 | 24/30 | 1/2 | 0,04627785 |
| v1 | Ba tuyến | 0,70 | 25/30 | 0/2 | 0,05160175 |
| v4 | Hai tuyến | 0,60 | 24/30 | 0/2 | 0,04323620 |
| v4 | Hai tuyến | 0,70 | 25/30 | 0/2 | 0,05835965 |
| v4 | Ba tuyến | 0,70 | 25/30 | 0/2 | 0,05904525 |
| v4 | Hai tuyến | 0,80 | 25/30 | 0/2 | 0,06316755 |
| v4 | Hai tuyến | 0,90 | 25/30 | 0/2 | 0,06379280 |
| v4 | Chỉ easy đi rẻ | 0,60 | 25/30 | 0/2 | 0,06291300 |

Hai tuyến v4 ở 0,70 giữ 25/30 với 10 ca đi Gemini và 20 ca đi GPT‑5.4 mini. Ba tuyến v1 ở 0,70 cũng đạt 25/30 và có chi phí mô phỏng thấp hơn. Ma trận Qwen có 29/30 ca chấm được. Mô phỏng không quan sát lại lỗi, fallback hay độ trễ đầu-cuối cho các cấu hình mới. Chưa có kết quả trên held-out mới cho v4.
