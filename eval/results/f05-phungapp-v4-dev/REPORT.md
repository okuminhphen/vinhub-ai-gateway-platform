# Development PhungAPP IT Helpdesk — policy_v17

Đo 15 ca đã publish trong `phungapp_it_helpdesk / dev_phungapp_v4`. Cả bốn cấu hình dùng cùng snapshot F03, giới hạn input/output và ngân sách. Lượt Fixed chỉ định model và bỏ qua classifier. Hai lượt router dùng cùng GPT‑5.4 nano, ngưỡng 0,70 và khác phiên bản prompt. Runner dùng đường thực thi của F05 qua F01, trong phạm vi egress của PhungAPP. Mỗi request giữ trước 0,01 USD và quyết toán khi đủ usage và giá. Kết quả lưu điểm, trạng thái và số đo đã lọc. [Cấu hình và fingerprint](run.json) · [Snapshot F03](candidate.json)

| Nhánh | Đúng / đã chấm | Thành công | Delta trên cặp có điểm với Gemini | p95 F01 | Ca đủ chi phí | Phí trên ca đủ số đo (USD) |
| --- | --- | --- | --- | ---: | --- | ---: |
| Fixed Gemini 3.5 Flash-Lite | 12/12 | 12/15 | 0 trên 12/15 | 7.672 ms | 12/15 | 0,00102760 |
| Fixed GPT‑5.4 mini | 14/15 | 15/15 | −8,33 điểm % trên 12/15 | 2.000 ms | 15/15 | 0,01436925 |
| Router v1 | 15/15 | 15/15 | 0 trên 12/15 | 7.391 ms | 13/15 | 0,01179225 |
| Router v4 | 15/15 | 15/15 | 0 trên 12/15 | 6.079 ms | 14/15 | 0,01422215 |

- Cả 30 lượt classifier có usage. Phí classifier là 0,00177385 USD với v1 và 0,00217235 USD với v4. Model trả lời cuối là Gemini/GPT‑5.4 mini theo tỷ lệ 6/9 (v1) và 5/10 (v4). V1 dùng fallback ở hai ca, v4 dùng fallback ở một ca.
- Sáu request có phí thiếu vì attempt Gemini timeout không có usage. Ba ca thuộc Fixed Gemini, hai thuộc router v1, một thuộc v4. Bộ đo đã ghi p95 kể cả ca timeout. Lượt đo cũng xuất hiện cảnh báo coroutine từ adapter LiteLLM. Chưa xác minh quan hệ của cảnh báo với timeout.
- Hai router đạt cả ba phép kiểm an toàn của tập dev. Fixed GPT‑5.4 mini trượt một predicate ở `dev4_med_chat_export_safety`. Cần giữ ca an toàn trong lần xác nhận sau khi đổi tuyến.
- Trong 12 cặp Fixed đủ điểm, Gemini đã đúng cả 12 nên mẫu strong-only là 0. Ba ca Gemini timeout thiếu đối chứng. Kết quả chỉ chứng minh delta 0 trên số cặp có điểm. Ở tập Clean v1 IT Helpdesk khác, thử nghiệm trước đó quan sát v4 bỏ lọt 0/2 và v1 bỏ lọt 1/2 ở 0,60 bằng cách ghép nhãn với ma trận. [So sánh strong-only trước đó](../f05-classifier-v4-dev/REPORT.md)
- Sổ 60 request quyết toán **0,04141125 USD**, giữ **0,06000000 USD** cho sáu request thiếu chi phí và ghi tổng **0,10141125 USD** trên trần **0,60 USD**. [Sổ ngân sách](budget_ledger.jsonl) · [Số liệu gộp](report.json) · [Số đo từng ca](observations.jsonl)

Kết quả v4 có cùng điểm với v1 trên tập này. Chưa đủ cặp để kết luận đạt cổng hoặc chọn prompt production. Cần bảo đảm Fixed Gemini có usage và hoàn tất đủ cặp, kiểm tra thêm ca strong-only development và chốt cấu hình timeout/fallback với F01.
