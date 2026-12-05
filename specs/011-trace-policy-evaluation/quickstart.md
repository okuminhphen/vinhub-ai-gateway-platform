# Kiểm tra sau khi triển khai

Chạy trên môi trường local hoặc CI với database test riêng, fixture và provider giả lập. Bộ ca production chỉ dùng khi có duyệt. Khi kiểm policy production, luồng hồi quy và xác nhận Admin hiện có vẫn áp dụng.

## US1

1. Chuẩn bị app A và app B. Seed hai cửa sổ liên tiếp của app A với 0/20 và 8/20 lỗi Gemini 429. Tám request lỗi ở cửa sổ hiện tại đều thành công qua fallback Groq. Thêm ca classifier, guardrail, timeout mô phỏng, trace thiếu metadata và ca khác app.
2. Đăng nhập Admin vào Overview của app A. Nhóm Gemini hiện +40 điểm phần trăm, tám request bị ảnh hưởng, tám được cứu. Mở trace mẫu và kiểm attempt 429 rồi attempt Groq thành công.
3. Kiểm bằng engineer chỉ có quyền A, rồi đổi sang B. Quyền ngoài app không trả số liệu hoặc trace. Thử cửa sổ dưới mức mẫu, cửa sổ bị cắt và request có nhiều attempt.
4. Benchmark báo cáo ở giới hạn 5.000 trace mỗi cửa sổ và ghi p95 trên PostgreSQL test.

## US2

1. Dùng hai policy version fixture cùng app và ít nhất ba trace, gồm ca primary lỗi + fallback thành công, ca thiếu usage hoặc latency, ca cần model chưa quan sát.
2. So từng kịch bản trong Evaluations. Đối chiếu tổng cost và p95 với kết quả tính tay theo [contract](contracts/trace-analysis.md). Xác nhận quality chưa đo, ca thiếu có lý do và hai phía dùng đúng giao các ca. Kiểm giả lập để khẳng định không có lượt gọi provider.
3. Thử truy vấn policy khác app, snapshot lệch, ranh giới thời gian và tập bị cắt.

## US3

1. Đăng ký fixture manifest còn hiệu lực gắn một bộ ca đã xử lý PII với trace cùng app. Chạy hai benchmark F05 fixture cùng dataset, rubric, scorer, điều kiện chạy và bảng giá, mỗi lượt một snapshot router.
2. Mở báo cáo so sánh. Kiểm cost, quality, p95, Pareto và mở trace cho ca quality giảm hoặc có tín hiệu an toàn.
3. Thử báo cáo khác rubric, khác tập ca, hai snapshot trùng, thiếu usage, manifest bị thu hồi, trace quá retention hoặc người dùng sai scope. Báo đúng trạng thái và chỉ trả bằng chứng còn quyền.

## Lệnh xác minh

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ -v
npm --prefix client run lint
npm --prefix client run build
.\.venv\Scripts\python.exe scripts/check_local.py
```

Khi test PostgreSQL, đặt `P135_TEST_POSTGRES_URL` cho DB test riêng. Ghi kết quả và bước chưa xác minh vào `validation.md` của feature khi triển khai.
