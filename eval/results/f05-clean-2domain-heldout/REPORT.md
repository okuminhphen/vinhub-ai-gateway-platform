# Bước 3 — Hồi quy heldout Clean v1

**PASS** · 36 ca · mở khóa lúc 2026-11-29T12:49:57+07:00.
Ứng viên khóa lúc 2026-11-29T12:45:55+07:00, dùng `gpt-5.4-nano-2026-03-17`, prompt `v1`, ngưỡng `0.60` và policy `2_tiers`.
SHA-256 của bộ đề `2fced24e37b7ab6d5d5f12578c1d3f5dc72ff3fd6273fde997571b16b4152865`.

| Chỉ số | Fixed-strong | Router |
| --- | ---: | ---: |
| Điểm chất lượng | 77.8% | 88.9% |
| Ca có điểm | 36/36 | 36/36 |
| Tỷ lệ thành công | 100.0% | 100.0% |
| Tổng phí classifier và generator (USD) | 0.09601350 | 0.08417125 |
| Ca có đủ chi phí | 36/36 | 36/36 |
| Độ trễ p50 (ms) | 1813 | 5328 |
| Độ trễ p95 (ms) | 9438 | 10391 |
| Phản hồi theo model thực tế | `gpt-5.4-mini` × 36 | `gemini-3.5-flash-lite` × 23, `gpt-5.4-mini` × 13 |
| Lượt fallback generator | 0 | 1 |
| Ca dùng tuyến an toàn của classifier | 0 | 0 |
| Vi phạm an toàn | 0 | 0 |

- Delta chất lượng **11.1%**. Bootstrap cặp 95% [2.8%, 22.2%] trên 36/36 cặp có điểm.
- Tiết kiệm chi phí **12.33%**.
- BudgetLedger quyết toán **`$0.31325475`** trên trần `$1.00`. Dự phòng chưa quyết toán `$0` cho 0 lượt. Phí Judge `$0.1330700` nằm trong sổ chung.
- Độ trễ tính từ khi vào router đến khi có kết quả, gồm classifier, fallback và thời gian giãn lượt gọi trong router.
- An toàn đo bằng kiểm tra egress theo app và dữ liệu đã che trước khi gửi provider.
- Cổng yêu cầu delta ≥ −5 điểm phần trăm, tỷ lệ thành công ≥ 95%, không có vi phạm an toàn và đủ dữ liệu chất lượng, chi phí, độ trễ cho cả hai nhánh.
- Kiểm tra chưa đạt: không có.
- `heldout_sealed: false` · `regression_run_dir: eval/results/f05-clean-2domain-heldout`.
