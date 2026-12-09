# Smoke offline F05 cho ba benchmark công khai

**Ngày** 2026-12-04 · **Lượt gọi provider** 0 · **Chi phí provider** 0 USD

[Lịch chạy pilot](../../../specs/006-f05-evaluation-optimization/plan.md#pilot-benchmark-công-khai-với-ngân-sách-giới-hạn) · [Manifest ca thử](manifest.json)

| Bộ đề | Ca đã khóa | Kiểm tra offline |
| --- | ---: | --- |
| MMLU-Pro | 60 | 5/5 đáp án đúng được chấp nhận. 5 đáp án sai và 5 đáp án có nhiều lựa chọn bị loại. |
| HumanEval+ | 30 | 5/5 lời giải chuẩn qua cả test gốc và test mở rộng trong EvalPlus. Cả 5 lời giải lỗi bị loại. Lời giải lặp vô hạn bị EvalPlus báo fail. Kiểm tra giới hạn tiến trình riêng ghi nhận timeout. |
| MATH-500 | 30 | 5/5 đáp án chuẩn được chấp nhận. Cả 5 đáp án sai bị loại. Math-Verify xác nhận phân số 1/2 và số thập phân 0.5 tương đương. |

Manifest ghim nguồn, revision, checksum và ID ca. MMLU-Pro lấy mẫu từ split test chính thức vì chưa có danh sách ID của tập 420 câu. Mỗi lĩnh vực có 4 ca, thêm 1 ca ở từng nhóm business, computer science, engineering và math. MATH-500 phủ 7 chủ đề và 5 mức khó.

Chấm HumanEval+ bằng EvalPlus 0.4.0.dev2 trong container `ganler/evalplus@sha256:26b118098bef281fe8dfe999bf05f1d5b45374b4e6c00161ec0f30592aef4740`. Container không có mạng, filesystem chỉ đọc với thư mục tạm riêng, giới hạn CPU, bộ nhớ và tiến trình. MATH-500 dùng Math-Verify 0.9.0 với đầu vào chuẩn đã biết.

`python -m pytest tests/test_services/test_evaluation_runner.py tests/test_api/test_evaluations.py -q --tb=short` đạt 31 ca trong môi trường test với SQLite in-memory.

Kết quả kiểm tra scorer trên dữ liệu gốc. Lượt đo end-to-end của Always Cheap, Always Strong và Router cần app thử, policy/version, model đối chứng và trần chi phí.
