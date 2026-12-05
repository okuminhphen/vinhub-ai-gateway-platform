# Nghiệm thu US1 · Khoanh vùng lỗi từ trace Gateway

Ngày 05/12/2026. Nghiệm thu bằng fixture tổng hợp trên PostgreSQL và trình duyệt local. [Đặc tả](spec.md) · [Contract](contracts/trace-analysis.md) · [Quickstart](quickstart.md)

| Hành vi | Kết quả |
| --- | --- |
| Lỗi provider | Gemini trả 429 ở lượt gọi đầu 8/20 lần, so với 0/20 kỳ trước. Chênh lệch +40 điểm phần trăm. Có 8 request ảnh hưởng và 8 request thành công nhờ Groq fallback. |
| Từ báo cáo tới trace | Admin trên desktop và engineer được cấp quyền trên mobile mở trace trong hai thao tác. Timeline hiện đúng hai lượt gọi. Engineer ngoài quyền nhận 404 khi truy vấn app khác. |
| Độ phủ và phạm vi | Test kiểm cửa sổ rỗng, mẫu thấp, cửa sổ bị cắt, ranh giới UTC, trace đến sau mốc đọc và trace quá retention còn nằm trong DB. Cờ an toàn và timeout mô phỏng được báo riêng. Cache hit và request đã hủy đứng ngoài mẫu số provider. |
| Hiệu năng local | Đo 20 lần gọi tuần tự qua FastAPI TestClient với PostgreSQL 17, đủ 5.000 trace mỗi cửa sổ, một lượt gọi mỗi trace. p50 0,982 giây, p95 1,206 giây theo nearest-rank, tối đa 1,370 giây. Mục tiêu pilot là p95 ≤ 2 giây. Một lượt đo trực tiếp service khi chạy đồng thời build và suite PostgreSQL cho p95 2,332 giây. |

## Lệnh kiểm tra

- `python -m pytest tests/ -v` · 1.482 ca pass, 1 ca benchmark cache Q9 chạy theo yêu cầu được skip. PostgreSQL và Redis chạy trong container test riêng. Lượt đầu dùng sai tên DB cho fixture rollback. Lượt chạy lại dùng `p135_test` và pass cả 5 ca rollback. Bộ test đầy đủ bắt đầu trước thay đổi cuối cho trace legacy và fixture cache. Hai thay đổi này đã được kiểm lại bằng 20 ca riêng của US1.
- `python -m pytest tests/test_services/test_trace_diagnostics.py tests/test_api/test_trace_diagnostics.py tests/postgres/test_trace_diagnostics.py -q` · 20 ca pass với PostgreSQL test riêng.
- `npm --prefix client run lint` và `npm --prefix client run build` · Pass.
- `npm --prefix client run test:evaluations` · 16 ca pass. `npm --prefix client run test:routes` · 10 ca pass.
- `python scripts/check_local.py --only secrets,lint,docs,eval-gate,audit` · Các bước pass với `PYTHONUTF8=1` trên Windows. npm audit ghi nhận một cảnh báo mức thấp của dependency `minimatch` có sẵn. Ngưỡng CI của bước npm audit là high.

Người giao việc đã duyệt panel Overview sau khi xem ảnh fixture. Dữ liệu live, tải song song ở production, US2 mô phỏng policy và US3 đánh giá cả ba chỉ số nằm ngoài nghiệm thu US1.
